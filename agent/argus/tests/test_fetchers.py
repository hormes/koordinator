"""fetchers：时间工具 / RSS 解析与窗口过滤 / arXiv 查询构造 / GitHub 条目组装 单测。

RSS 走 httpx.MockTransport 喂本地 XML 样本（feedparser 真实解析）；
GitHub 用鸭子类型的最小 fake 对象替代 PyGithub 网络层。
"""
from __future__ import annotations

import asyncio
import time
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path
from types import SimpleNamespace

import httpx
from github.GithubException import RateLimitExceededException

from src.config import AppConfig, EnvConfig, RetryConfig
from src.fetchers.arxiv_fetcher import ArxivFetcher
from src.fetchers.base import parse_feed_time, within_window
from src.fetchers.github_fetcher import GitHubFetcher
from src.fetchers.rss_fetcher import RSSFetcher
from src.models import SourceType

NOW = datetime.now(timezone.utc)
NAIVE_NOW = NOW.replace(tzinfo=None)  # 无时区时间，验证 naive → UTC 归一化


def _cfg(**kw) -> AppConfig:
    kw.setdefault("retry", RetryConfig(attempts=0))  # 测试不做真退避重试
    return AppConfig(root=Path("/tmp"), env=EnvConfig(), **kw)


# ---- base 时间工具 ----

def test_parse_feed_time():
    st = time.gmtime()
    dt = parse_feed_time({"published_parsed": st})
    assert dt is not None and dt.tzinfo is not None
    assert parse_feed_time({"updated_parsed": st}) is not None  # published 缺失时用 updated
    assert parse_feed_time({}) is None


def test_within_window():
    assert within_window(NOW - timedelta(hours=1), 24)
    assert not within_window(NOW - timedelta(hours=48), 24)
    assert not within_window(None, 24)
    # naive 时间按 UTC 处理
    assert within_window(NAIVE_NOW, 24)


def test_fetcher_retry_kw_from_config():
    cfg = _cfg(retry=RetryConfig(attempts=2, backoff=2.0))
    f = RSSFetcher(http=None, cfg=cfg, window_hours=24)
    assert f._retry_kw() == {"retries": 2, "backoff": 2.0}


# ---- RSS ----

def _rss_xml(entries: list[tuple[str, str, datetime | None]]) -> str:
    """构造最小 RSS 2.0 文档：(title, link, pub_date)。"""
    items = []
    for title, link, pub in entries:
        date = f"<pubDate>{format_datetime(pub)}</pubDate>" if pub else ""
        items.append(
            f"<item><title>{title}</title><link>{link}</link>{date}"
            f"<description>&lt;p&gt;sum of {title}&lt;/p&gt;</description></item>"
        )
    return ("<?xml version='1.0'?><rss version='2.0'><channel><title>t</title>"
            + "".join(items) + "</channel></rss>")


def _rss_transport(routes: dict[str, httpx.Response]) -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        return routes[str(request.url)]

    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_rss_fetch_window_dedup_catalog_and_failures():
    old = NOW - timedelta(days=400)
    u1, u2, u_bad, u_mal = ("https://a/feed", "https://a/feed2",
                            "https://bad/feed", "https://mal/feed")
    routes = {
        # u1：窗口内 1 条 + 过期 1 条 + 无日期 1 条（跳过）
        u1: httpx.Response(200, text=_rss_xml([
            ("fresh", "https://a/p1", NOW),
            ("stale", "https://a/p2", old),
            ("undated", "https://a/p3", None),
        ])),
        # u2：与 u1 重复的 URL（同源多分类去重）
        u2: httpx.Response(200, text=_rss_xml([("fresh dup", "https://a/p1", NOW)])),
        u_bad: httpx.Response(500),          # 拉取失败 → 该源返回空
        u_mal: httpx.Response(200, text="definitely not xml <<<"),  # 解析失败
    }
    cfg = _cfg(rss=[
        {"name": "a-blog", "urls": [u1, u2], "catalog": True},
        {"name": "bad", "url": u_bad},
        {"name": "mal", "url": u_mal},
    ])
    http = _rss_transport(routes)
    fetcher = RSSFetcher(http, cfg, window_hours=24)
    items = asyncio.run(fetcher.fetch())

    assert [i.url for i in items] == ["https://a/p1"]  # 窗口过滤 + URL 去重
    it = items[0]
    assert it.source_type == SourceType.RSS and it.source_name == "a-blog"
    assert it.native_summary == "sum of fresh"  # HTML 已清洗
    # catalog 源全量入库（不受窗口限制），按 feed url 分组；无日期条目仍跳过
    assert {u.rsplit("/", 1)[-1] for u in fetcher.catalog_entries} == {"feed", "feed2"}
    assert len(fetcher.catalog_entries[u1]) == 2
    # 非 catalog 源不积累
    assert u_bad not in fetcher.catalog_entries


# ---- arXiv ----

def test_arxiv_build_query():
    cfg = _cfg(arxiv={"categories": ["cs.DC", "cs.PF"], "keywords": ["LLM serving"],
                      "max_results": 10})
    f = ArxivFetcher(http=None, cfg=cfg, window_hours=24)
    query, max_results = f._build_query()
    assert query == '(cat:cs.DC OR cat:cs.PF) AND (all:"LLM serving")'
    assert max_results == 10


def test_arxiv_query_categories_only():
    f = ArxivFetcher(http=None, cfg=_cfg(arxiv={"categories": ["cs.DC"]}), window_hours=24)
    assert f._build_query() == ("(cat:cs.DC)", 50)


def test_arxiv_effective_window_takes_max():
    f = ArxivFetcher(http=None, cfg=_cfg(arxiv={"window_hours": 72}), window_hours=24)
    assert f._effective_window == 72
    f2 = ArxivFetcher(http=None, cfg=_cfg(arxiv={"window_hours": 12}), window_hours=24)
    assert f2._effective_window == 24  # 不会窄于全局窗口


def test_arxiv_empty_config_fetches_nothing():
    f = ArxivFetcher(http=None, cfg=_cfg(arxiv={}), window_hours=24)
    assert asyncio.run(f.fetch()) == []  # 无查询条件 → 不发请求直接返回


# ---- GitHub（fake PyGithub 对象）----

class _Paged:
    def __init__(self, items):
        self._items = items

    def get_page(self, n):
        return self._items


class _FakeG:
    def __init__(self, repos: dict | None = None, search=None):
        self._repos = repos or {}
        self._search = search or _Paged([])

    def get_repo(self, name):
        r = self._repos[name]
        if isinstance(r, Exception):
            raise r
        return r

    def search_repositories(self, query, sort):
        if isinstance(self._search, Exception):
            raise self._search
        return self._search


def _gh_fetcher() -> GitHubFetcher:
    return GitHubFetcher(http=None, cfg=_cfg(), window_hours=24)


def test_github_releases_window_and_naive_tz():
    releases = _Paged([
        SimpleNamespace(published_at=NAIVE_NOW, tag_name="v1.0",  # naive → 视为 UTC
                        html_url="https://gh/r/v1.0", body="<b>notes</b>"),
        SimpleNamespace(published_at=NOW - timedelta(days=30), tag_name="v0.9",
                        html_url="https://gh/r/v0.9", body=""),
    ])
    g = _FakeG(repos={"org/repo": SimpleNamespace(get_releases=lambda: releases)})
    out = _gh_fetcher()._releases(g, ["org/repo"])
    assert [i.title for i in out] == ["org/repo v1.0"]  # 过期 release 被窗口过滤
    assert out[0].native_summary == "notes"
    assert out[0].published_at.tzinfo is not None


def test_github_releases_isolates_single_repo_failure():
    fresh = _Paged([SimpleNamespace(published_at=NOW, tag_name="v2",
                                    html_url="https://gh/ok/v2", body=None)])
    g = _FakeG(repos={"bad/repo": ValueError("boom"),
                      "ok/repo": SimpleNamespace(get_releases=lambda: fresh)})
    out = _gh_fetcher()._releases(g, ["bad/repo", "ok/repo"])
    assert [i.extra["repo"] for i in out] == ["ok/repo"]  # 单 repo 失败不拖垮整源


def test_github_releases_stop_on_rate_limit():
    g = _FakeG(repos={"a/a": RateLimitExceededException(403, {"message": "rate limit"}, {})})
    assert _gh_fetcher()._releases(g, ["a/a", "b/b"]) == []  # 限流 → 提前返回，不再碰后续 repo


def test_github_topics_search():
    g = _FakeG(search=_Paged([
        SimpleNamespace(pushed_at=NAIVE_NOW, full_name="x/hot",
                        html_url="https://gh/x/hot", description="desc", stargazers_count=42),
        SimpleNamespace(pushed_at=NOW - timedelta(days=9), full_name="x/cold",
                        html_url="https://gh/x/cold", description=None, stargazers_count=1),
    ]))
    out = _gh_fetcher()._topics(g, ["llm-inference"])
    assert [i.title for i in out] == ["x/hot"]
    assert out[0].source_name == "topic:llm-inference"
    assert out[0].extra == {"stars": 42, "topic": "llm-inference"}


def test_github_fetch_empty_config_offline():
    f = GitHubFetcher(http=None, cfg=_cfg(github={"repos": [], "topics": []}), window_hours=24)
    assert asyncio.run(f.fetch()) == []  # 空配置全程不出网
