"""LLM 分析管道：并发调用后端池，按 min_score 过滤。"""
from __future__ import annotations

import asyncio
import logging

from src.models import AnalyzedItem, RawItem
from src.processors.llm.base import LLMClient

log = logging.getLogger("ai-infra-digest")


class LLMAnalyzer:
    def __init__(self, client: LLMClient, prompts: dict, min_score: int = 7,
                 concurrency: int = 5, max_llm_chars: int = 8000):
        self.client = client
        self.prompts = prompts
        self.min_score = min_score
        self.max_llm_chars = max_llm_chars
        self.sem = asyncio.Semaphore(concurrency)

    async def analyze_all(
        self, items: list[RawItem]
    ) -> tuple[list[AnalyzedItem], list[RawItem], list[RawItem]]:
        """单遍：每条一次调用完成打分 + 提炼。

        返回 (kept, rejected, failed)：
          kept     成功打分且 score >= min_score
          rejected 成功打分但 score <  min_score（可写入去重历史，避免重复分析）
          failed   LLM 调用异常（不写历史，下次运行重试）
        """
        system = self.prompts.get("analyze_system", "")
        rejected: list[RawItem] = []
        failed: list[RawItem] = []

        async def _one(it: RawItem) -> AnalyzedItem | None:
            async with self.sem:
                # 限流已下沉到各后端（MultiLLMClient），此处只控整体并发
                log.info("LLM 分析: [%s] %s", it.source_name, it.title[:80])
                try:
                    score, _reason, analysis = await self.client.analyze(
                        it, system, max_chars=self.max_llm_chars
                    )
                except Exception as e:  # noqa: BLE001 - 单条失败只丢该条
                    log.warning("分析失败 (%s...): %s", it.title[:40], e)
                    failed.append(it)
                    return None
            if score < self.min_score:
                rejected.append(it)
                return None
            return AnalyzedItem(
                item=it,
                relevance_score=score,
                analysis=analysis,
                section=it.section,
            )

        results = await asyncio.gather(*(_one(i) for i in items))
        kept = [r for r in results if r is not None]
        log.info("LLM 分析: %d 条 -> 保留 %d / 低分 %d / 失败 %d (score>=%d)",
                 len(items), len(kept), len(rejected), len(failed), self.min_score)
        return kept, rejected, failed
