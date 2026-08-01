"""LLM 客户端抽象基类。"""
from __future__ import annotations

from abc import ABC, abstractmethod

from src.models import AnalysisResult, RawItem


class LLMClient(ABC):
    """统一的 LLM 接口，屏蔽 DeepSeek / OpenAI / Claude / Gemini 差异。"""

    @abstractmethod
    async def analyze(self, item: RawItem, system_prompt: str,
                      max_chars: int = 8000) -> tuple[int, str, AnalysisResult]:
        """一次调用完成相关性打分 + 结构化提炼。

        返回 (score 1-10, reason, AnalysisResult)。请求数相比两阶段减半。
        max_chars 限制送给 LLM 的正文长度（来自 analyzer 配置）。
        """
        raise NotImplementedError

    @abstractmethod
    async def complete_json(self, system: str, user: str, schema: dict,
                            schema_name: str) -> dict:
        """通用结构化调用：按 schema 返回一个 JSON 对象（供考古选文等非 analyze 形状的任务）。"""
        raise NotImplementedError
