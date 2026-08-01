"""官方博客 RSS 抓取（NVIDIA、K8s、PyTorch、Anthropic 等）。"""
from __future__ import annotations

import asyncio
import logging

import feedparser

from src.fetchers.base import Fetcher, parse_feed_time, within_window
from src.models import RawItem, SourceType
from src.utils.http import get_with_retry
from src.utils.text import clean_summary

log = logging.getLogger("ai-infra-digest")

_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0 Safari/537.36"


class RSSFetcher(Fetcher):
    source_type = SourceType.RSS

    async def fetch(self) -> list[RawItem]:
        feeds = self.cfg.rss
        # 每个源支持单个 url 或多个 urls（多分类聚合）；catalog 标记的源额外积累全量条目
        tasks = []
        for f in feeds:
            urls = f.get("urls") or ([f["url"]] if f.get("url") else [])
            for u in urls:
                tasks.append((f["name"], u, self._fetch_one(f["name"], u, catalog=bool(f.get("catalog")))))
        results = await asyncio.gather(*(t[2] for t in tasks), return_exceptions=True)

        items: list[RawItem] = []
        seen: set[str] = set()  # 同名源跨分类可能重复，按 URL 去重
        counts: dict[str, int] = {}
        for (name, _url, _), r in zip(tasks, results):
            if isinstance(r, Exception):
                log.warning("RSS 源抓取失败 %s: %s", name, r)
                continue
            n = 0
            for it in r:
                if it.url in seen:
                    continue
                seen.add(it.url)
                items.append(it)
                n += 1
            counts[name] = counts.get(name, 0) + n
        for name, n in sorted(counts.items(), key=lambda kv: -kv[1]):
            log.info("RSS 源 %s: 窗口内 %d 条", name, n)
        log.info("RSS: 收集到 %d 条窗口内文章", len(items))
        return items

    async def _fetch_one(self, name: str, url: str, catalog: bool = False) -> list[RawItem]:
        # 用 httpx 拉取（处理重定向/TLS/UA/gzip），再交给 feedparser 解析字节
        try:
            resp = await get_with_retry(
                self.http, url, timeout=30, headers={"User-Agent": _UA}, **self._retry_kw()
            )
            resp.raise_for_status()
        except Exception as e:  # noqa: BLE001 - 单源失败不影响整体
            log.warning("RSS 拉取失败 %s: %s", name, e)
            return []

        feed = await asyncio.to_thread(feedparser.parse, resp.content)
        if getattr(feed, "bozo", 0) and not feed.entries:
            log.warning("RSS 源解析异常 %s: %s", name, getattr(feed, "bozo_exception", ""))
            return []

        out: list[RawItem] = []
        for entry in feed.entries:
            pub = parse_feed_time(entry)
            if pub is None:
                continue  # 无发布时间的条目无法入库/判窗口，跳过
            summary = clean_summary(entry.get("summary", "") or entry.get("description", ""))
            item = RawItem(
                source_type=SourceType.RSS,
                source_name=name,
                title=entry.get("title", "(无标题)"),
                url=entry.get("link", ""),
                published_at=pub,
                native_summary=summary,
            )
            if catalog:
                # 全量入库，不受窗口限制；按 feed url 分组（catalog 目录按订阅拆文件）
                self.catalog_entries.setdefault(url, []).append(item)
            if within_window(pub, self.window_hours):
                out.append(item)
        return out
