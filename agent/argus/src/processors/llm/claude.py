"""Claude 客户端：通过强制 tool-use 得到结构化输出。

注意：Opus 4.8 / Sonnet 5 拒绝 temperature/top_p/budget_tokens，这里一律不传。
"""
from __future__ import annotations

import logging

from anthropic import AsyncAnthropic

from src.models import AnalysisResult, RawItem
from src.processors.llm.base import LLMClient
from src.processors.llm.openai_compatible import _to_analysis
from src.processors.llm.schemas import COMBINED_SCHEMA

log = logging.getLogger("ai-infra-digest")


class ClaudeClient(LLMClient):
    def __init__(self, api_key: str, model: str, max_retries: int = 10):
        # AsyncAnthropic 会自动读取 ANTHROPIC_API_KEY；显式传入更清晰
        self.client = (
            AsyncAnthropic(api_key=api_key, max_retries=max_retries)
            if api_key else AsyncAnthropic(max_retries=max_retries)
        )
        self.model = model

    async def _tool_call(self, system: str, user: str, schema: dict, tool_name: str) -> dict:
        tool = {
            "name": tool_name,
            "description": "Emit the structured result.",
            "input_schema": schema,
        }
        resp = await self.client.messages.create(
            model=self.model,
            max_tokens=2048,
            system=system,
            tools=[tool],
            tool_choice={"type": "tool", "name": tool_name},
            messages=[{"role": "user", "content": user}],
        )
        for block in resp.content:
            if getattr(block, "type", None) == "tool_use":
                return dict(block.input)
        return {}

    async def complete_json(self, system: str, user: str, schema: dict, schema_name: str) -> dict:
        """通用结构化调用：强制 tool-use 返回符合 schema 的 JSON。"""
        return await self._tool_call(system, user, schema, schema_name)

    async def analyze(self, item: RawItem, system_prompt: str,
                      max_chars: int = 8000) -> tuple[int, str, AnalysisResult]:
        data = await self._tool_call(system_prompt, item.llm_text(max_chars), COMBINED_SCHEMA, "emit_analysis")
        score = int(data.get("score", 0))
        reason = str(data.get("reason", ""))
        return score, reason, _to_analysis(data, item.title)
