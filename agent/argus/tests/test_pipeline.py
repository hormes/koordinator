"""jina_extractor 降级 与 pipeline 编排 单测。

pipeline 端到端跑真实的去重/归档/状态提交链路（临时目录），
仅把三个 fetcher 的 fetch 和 Jina 提取替换为离线 stub，不出网。
"""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path

import httpx

from src import pipeline
from src.config import AppConfig, ArchaeologyConfig, EnvConfig
from src.fetchers.arxiv_fetcher import ArxivFetcher
from src.fetchers.github_fetcher import GitHubFetcher
from src.fetchers.rss_fetcher import RSSFetcher
from src.models import AnalysisResult, AnalyzedItem, ContentSource, DigestSection, RawItem, SourceType
from src.pipeline import PipelineReport, RunOptions, passthrough_analyze, run
from src.processors.jina_extractor import extract_full_content

NOW = datetime.now(timezone.utc)


def _raw(title="t", url="https://x/p", **kw) -> RawItem:
    base = dict(source_type=SourceType.RSS, source_name="s", title=title,
                url=url, published_at=NOW, native_summary="native sum")
    base.update(kw)
    return RawItem(**base)


# ---- jina_extractor ----

def _jina_client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_jina_success_sets_full_content():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("Authorization")
        return httpx.Response(200, text="# Full article text")

    it = asyncio.run(extract_full_content(_jina_client(handler), _raw(), api_key="jk"))
    assert it.full_content == "# Full article text"
    assert it.content_source == ContentSource.JINA
    assert seen["url"] == "https://r.jina.ai/https://x/p"  # 经 Jina Reader 代理
    assert seen["auth"] == "Bearer jk"


def test_jina_non_200_falls_back_to_native():
    it = asyncio.run(extract_full_content(
        _jina_client(lambda r: httpx.Response(451)), _raw(), retries=0))
    assert it.full_content == "native sum"
    assert it.content_source == ContentSource.NATIVE


def test_jina_transport_error_never_raises():
    def handler(request):
        raise httpx.ConnectError("net down")

    it = asyncio.run(extract_full_content(_jina_client(handler), _raw(), retries=0))
    assert it.content_source == ContentSource.NATIVE


def test_jina_skips_empty_url():
    it = asyncio.run(extract_full_content(None, _raw(url="")))  # 不该发起任何请求
    assert it.full_content == "native sum"
    assert it.content_source == ContentSource.NATIVE


# ---- passthrough / report ----

def test_passthrough_analyze_wraps_items():
    out = passthrough_analyze([_raw(native_summary="s" * 300)])
    a = out[0]
    assert a.relevance_score == 0
    assert a.analysis.category == "Other"
    assert len(a.analysis.one_sentence_takeaway) == 200  # 摘要截断占位
    assert a.section == out[0].item.section


def test_report_summary_states():
    r = PipelineReport(items_fetched=5, items_new=2, llm_total=2, llm_failed=1, kept=1)
    assert "fetch=5" in r.summary() and "email=skipped" in r.summary()
    assert "email=sent" in PipelineReport(email_attempted=True, email_sent=True).summary()
    assert "email=failed" in PipelineReport(email_attempted=True).summary()


# ---- pipeline.run 端到端（离线）----

def _pipeline_cfg(tmp_path: Path) -> AppConfig:
    return AppConfig(root=tmp_path, env=EnvConfig(),
                     archaeology=ArchaeologyConfig(enabled=False))


class _FakeMailer:
    """有收件人的假 mailer：让 run() 的快捷路径判定（mailer.recipients）为真。"""

    recipients = ["t@example.com"]

    @classmethod
    def from_cfg(cls, cfg, templates):
        return cls()

    def send(self, subject, html):
        return True

    def render(self, day, items):
        return "<html/>"


def _write_archive(tmp_path: Path, day: str, items: list[AnalyzedItem]) -> Path:
    day_dir = tmp_path / "artifacts" / day
    day_dir.mkdir(parents=True, exist_ok=True)
    path = day_dir / "raw_data.json"
    path.write_text(
        json.dumps([a.model_dump(mode="json") for a in items], ensure_ascii=False),
        encoding="utf-8",
    )
    return path


def _stub_fetchers(monkeypatch, rss_items: list[RawItem]):
    async def rss_fetch(self):
        return rss_items

    async def empty_fetch(self):
        return []

    monkeypatch.setattr(RSSFetcher, "fetch", rss_fetch)
    monkeypatch.setattr(GitHubFetcher, "fetch", empty_fetch)
    monkeypatch.setattr(ArxivFetcher, "fetch", empty_fetch)

    async def no_jina(http, item, **kw):
        item.full_content = item.native_summary
        item.content_source = ContentSource.NATIVE
        return item

    monkeypatch.setattr(pipeline, "extract_full_content", no_jina)


def test_run_no_new_items(tmp_path, monkeypatch):
    _stub_fetchers(monkeypatch, [])
    report = asyncio.run(run(_pipeline_cfg(tmp_path), RunOptions(no_llm=True)))
    assert report.items_fetched == 0 and report.kept == 0
    assert report.failures() == []
    assert (tmp_path / "data" / "history.json").exists()  # 状态文件照常落盘
    assert not (tmp_path / "artifacts").exists()  # 无内容不归档


def test_run_no_llm_archives_and_commits(tmp_path, monkeypatch):
    items = [_raw("A", "https://x/a"), _raw("B", "https://x/b")]
    _stub_fetchers(monkeypatch, items)
    opts = RunOptions(no_llm=True, no_email=True, limit=1)  # limit 截取 1 条

    report = asyncio.run(run(_pipeline_cfg(tmp_path), opts))
    assert report.items_fetched == 2
    assert report.items_new == 1 and report.kept == 1
    assert report.failures() == []

    day = datetime.now(timezone.utc).date().isoformat()
    assert (tmp_path / "artifacts" / day / "digest.md").exists()  # 已归档
    history = json.loads((tmp_path / "data" / "history.json").read_text(encoding="utf-8"))
    assert [e["url"] for e in history["seen"]] == ["https://x/a"]  # 交付后写入去重历史

    # 第二次运行：同批条目全部命中去重
    report2 = asyncio.run(run(_pipeline_cfg(tmp_path), RunOptions(no_llm=True, no_email=True)))
    assert report2.items_new == 1  # 仅剩未提交过的 B


def test_run_no_commit_leaves_state_untouched(tmp_path, monkeypatch):
    _stub_fetchers(monkeypatch, [_raw("A", "https://x/a")])
    opts = RunOptions(no_llm=True, no_email=True, no_commit=True)
    report = asyncio.run(run(_pipeline_cfg(tmp_path), opts))
    assert report.kept == 1
    assert not (tmp_path / "data" / "history.json").exists()  # 不污染去重历史


def test_run_fetcher_exception_counted(tmp_path, monkeypatch):
    async def boom(self):
        raise RuntimeError("source down")

    _stub_fetchers(monkeypatch, [])
    monkeypatch.setattr(RSSFetcher, "fetch", boom)
    report = asyncio.run(run(_pipeline_cfg(tmp_path), RunOptions(no_llm=True)))
    assert report.fetcher_failed == 1
    assert report.failures() == []  # 单源失败不算致命


# ---- 可重入快捷路径：归档定稿判定 ----

def _counting_fetchers(monkeypatch, items):
    """stub 三个 fetcher 并记录 fetch 调用次数，供快捷路径命中与否的断言。"""
    called = {"n": 0}

    async def rss_fetch(self):
        called["n"] += 1
        return items

    async def empty(self):
        return []

    monkeypatch.setattr(RSSFetcher, "fetch", rss_fetch)
    monkeypatch.setattr(GitHubFetcher, "fetch", empty)
    monkeypatch.setattr(ArxivFetcher, "fetch", empty)

    async def no_jina(http, item, **kw):
        item.full_content = item.native_summary
        item.content_source = ContentSource.NATIVE
        return item

    monkeypatch.setattr(pipeline, "extract_full_content", no_jina)
    return called


def _finalized_item() -> AnalyzedItem:
    return AnalyzedItem(
        item=_raw("A", "https://x/a"),
        relevance_score=8,
        analysis=AnalysisResult(title="A", category="C", one_sentence_takeaway="take",
                                key_innovations=[], infra_impact=""),
        section=DigestSection.PROJECTS,
    )


def test_run_shortcut_resends_when_archive_finalized(tmp_path, monkeypatch):
    """当日归档存在且可加载 → 走补发快捷路径：不再抓取，只发邮件。"""
    day = datetime.now(timezone.utc).date().isoformat()
    _write_archive(tmp_path, day, [_finalized_item()])
    called = _counting_fetchers(monkeypatch, [])
    monkeypatch.setattr(pipeline, "Mailer", _FakeMailer)

    report = asyncio.run(run(_pipeline_cfg(tmp_path), RunOptions()))
    assert called["n"] == 0  # 未抓取
    assert report.email_attempted and report.email_sent
    assert report.items_fetched == 0


def test_run_broken_archive_falls_back_to_full_run(tmp_path, monkeypatch):
    """归档存在但损坏（导出中途崩溃）→ 视为未定稿，落回完整流程并重建归档。"""
    day = datetime.now(timezone.utc).date().isoformat()
    day_dir = tmp_path / "artifacts" / day
    day_dir.mkdir(parents=True)
    (day_dir / "raw_data.json").write_text('{"broken": ', encoding="utf-8")  # 半成品
    called = _counting_fetchers(monkeypatch, [_raw("A", "https://x/a")])
    monkeypatch.setattr(pipeline, "Mailer", _FakeMailer)

    report = asyncio.run(run(_pipeline_cfg(tmp_path), RunOptions(no_llm=True)))
    assert called["n"] == 1  # 完整重跑而非补发
    assert report.items_fetched == 1 and report.kept == 1
    assert report.email_attempted and report.email_sent
    # 半成品已被完整归档覆盖，可正常重建
    items = json.loads((day_dir / "raw_data.json").read_text(encoding="utf-8"))
    assert len(items) == 1
