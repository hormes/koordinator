"""OpenAI 兼容客户端，覆盖 DeepSeek 与 OpenAI。"""
from __future__ import annotations

import json
import logging

from openai import AsyncOpenAI

from src.models import AnalysisResult, RawItem
from src.processors.llm.base import LLMClient
from src.processors.llm.schemas import CATEGORIES, COMBINED_SCHEMA

log = logging.getLogger("ai-infra-digest")


class OpenAICompatibleClient(LLMClient):
    def __init__(
        self,
        api_key: str,
        model: str,
        base_url: str = "",
        supports_json_schema: bool = False,
        max_retries: int = 10,
    ):
        kwargs = {"api_key": api_key, "max_retries": max_retries}
        if base_url:
            kwargs["base_url"] = base_url
        self.client = AsyncOpenAI(**kwargs)
        self.model = model
        self.supports_json_schema = supports_json_schema

    async def complete_json(self, system: str, user: str, schema: dict, schema_name: str) -> dict:
        """请求一次 JSON 输出并解析；解析失败重试一次。"""
        if self.supports_json_schema:
            response_format = {
                "type": "json_schema",
                "json_schema": {"name": schema_name, "schema": schema, "strict": True},
            }
            sys = system
        else:
            # DeepSeek 仅支持 json_object：把 schema 写进 prompt
            response_format = {"type": "json_object"}
            sys = f"{system}\n\nReturn ONLY a JSON object matching this schema:\n{json.dumps(schema)}"

        for attempt in range(2):
            resp = await self.client.chat.completions.create(
                model=self.model,
                temperature=0,
                response_format=response_format,
                messages=[
                    {"role": "system", "content": sys},
                    {"role": "user", "content": user},
                ],
            )
            content = resp.choices[0].message.content or "{}"
            try:
                return json.loads(content)
            except json.JSONDecodeError:
                if attempt == 0:
                    sys = sys + "\n\nYour previous reply was not valid JSON. Return valid JSON only."
                    continue
                raise
        return {}

    async def analyze(self, item: RawItem, system_prompt: str,
                      max_chars: int = 8000) -> tuple[int, str, AnalysisResult]:
        data = await self.complete_json(
            system_prompt, item.llm_text(max_chars), COMBINED_SCHEMA, "analysis"
        )
        score = int(data.get("score", 0))
        reason = str(data.get("reason", ""))
        return score, reason, _to_analysis(data, item.title)


def _to_analysis(data: dict, fallback_title: str) -> AnalysisResult:
    category = data.get("category", "Other")
    if category not in CATEGORIES:
        category = "Other"
    ki = data.get("key_innovations", [])
    if isinstance(ki, str):
        ki = [ki]
    return AnalysisResult(
        title=str(data.get("title") or fallback_title),
        category=category,
        one_sentence_takeaway=str(data.get("one_sentence_takeaway", "")),
        key_innovations=[str(x) for x in ki][:5],
        infra_impact=str(data.get("infra_impact", "")),
    )
