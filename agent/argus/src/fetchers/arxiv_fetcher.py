"""arXiv 论文抓取 (cs.DC, cs.PF)。使用官方 arxiv 客户端（内置 3s 间隔、
空页/429 自动重试、分页），比裸 feedparser 更能扛 arXiv API 的抽风。

arxiv 是同步阻塞库，整段抓取包在 asyncio.to_thread 里执行。
"""
from __future__ import annotations

import asyncio
import logging
import re

import arxiv

from src.fetchers.base import Fetcher, within_window
from src.models import RawItem, SourceType
from src.utils.text import clean_summary

log = logging.getLogger("ai-infra-digest")

_VERSION_RE = re.compile(r"v\d+$")


class ArxivFetcher(Fetcher):
    source_type = SourceType.ARXIV

    @property
    def _acfg(self) -> dict:
        return self.cfg.arxiv

    @property
    def _effective_window(self) -> int:
        """arXiv 窗口 = max(全局窗口, sources.arxiv.window_hours)。

        论文不像博客每天都有，故允许用 arxiv.window_hours 把窗口“放宽”；
        取 max 保证既能比全局更宽，又不会窄于 --window 显式放宽的值。
        """
        return max(int(self.window_hours), int(self._acfg.get("window_hours") or 0))

    def _build_query(self) -> tuple[str, int]:
        acfg = self._acfg
        cats = acfg.get("categories", [])
        kws = acfg.get("keywords", [])
        max_results = int(acfg.get("max_results", 50))

        cat_expr = " OR ".join(f"cat:{c}" for c in cats)
        kw_expr = " OR ".join(f'all:"{k}"' for k in kws)
        parts = [p for p in (f"({cat_expr})" if cat_expr else "", f"({kw_expr})" if kw_expr else "") if p]
        return " AND ".join(parts), max_results

    async def fetch(self) -> list[RawItem]:
        query, max_results = self._build_query()
        if not query:
            return []
        retry = self.cfg.retry
        num_retries = max(3, retry.attempts)
        delay = float(self._acfg.get("delay_seconds", 3.0))  # 官方规定 >=3s
        window = self._effective_window

        out = await asyncio.to_thread(self._collect, query, max_results, window, num_retries, delay)
        log.info("arXiv: 收集到 %d 篇窗口内论文", len(out))
        return out

    def _collect(self, query: str, max_results: int, window: int,
                 num_retries: int, delay: float) -> list[RawItem]:
        """阻塞式抓取（在 to_thread 中运行）。结果按提交时间降序，遇到超窗即停。"""
        client = arxiv.Client(
            page_size=min(100, max_results),
            delay_seconds=delay,
            num_retries=num_retries,
        )
        search = arxiv.Search(
            query=query,
            max_results=max_results,
            sort_by=arxiv.SortCriterion.SubmittedDate,
            sort_order=arxiv.SortOrder.Descending,
        )
        out: list[RawItem] = []
        try:
            for paper in client.results(search):
                # 按提交时间降序，一旦超出窗口，后面只会更旧 → 提前结束
                if not within_window(paper.published, window):
                    break
                short_id = paper.get_short_id()  # e.g. 2401.01234v2
                arxiv_id = _VERSION_RE.sub("", short_id)
                out.append(
                    RawItem(
                        source_type=SourceType.ARXIV,
                        source_name=f"arXiv {paper.primary_category}",
                        title=clean_summary(paper.title),
                        url=paper.entry_id,
                        published_at=paper.published,
                        native_summary=clean_summary(paper.summary),
                        pdf_url=paper.pdf_url,
                        arxiv_id=arxiv_id,
                        extra={"authors": [a.name for a in paper.authors]},
                    )
                )
        except Exception as e:  # noqa: BLE001 - 单源失败不影响整体，返回已收集部分
            log.warning("arXiv 抓取出错（返回已收集的 %d 篇）: %s", len(out), e)
        return out
