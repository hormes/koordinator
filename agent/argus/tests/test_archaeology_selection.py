"""考古选文单测：url 防幻觉校验、条数截断、空简报组 prompt。"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from src.models import AnalysisResult, AnalyzedItem, RawItem, SourceType
from src.processors.archaeology import build_user_prompt, parse_published, select_picks
from src.processors.llm.base import LLMClient

NOW = datetime.now(timezone.utc)

CANDIDATES = [
    {"url": "https://a/1", "title": "Post 1", "source_name": "Dan Luu", "published_at": "2019-05-01T00:00:00+00:00",
     "summary": "A classic essay on branch prediction and CPU internals."},
    {"url": "https://a/2", "title": "Post 2", "source_name": "Chip Huyen", "published_at": None},
    {"url": "https://a/3", "title": "Post 3", "source_name": "Tri Dao", "published_at": "2023-01-01T00:00:00+00:00",
     "summary": "s" * 1000},
]


class FakeLLM(LLMClient):
    """返回预设 picks 的假客户端。"""

    def __init__(self, picks):
        self.picks = picks
        self.last_user = ""

    async def analyze(self, item, system_prompt, max_chars=8000):
        raise NotImplementedError

    async def complete_json(self, system, user, schema, schema_name):
        self.last_user = user
        return {"picks": self.picks}


def _today_item() -> AnalyzedItem:
    it = RawItem(source_type=SourceType.RSS, source_name="s", title="Fresh",
                 url="https://fresh", published_at=NOW)
    return AnalyzedItem(item=it, relevance_score=8, section=it.section,
                        analysis=AnalysisResult(title="Fresh", category="Inference/Serving",
                                                one_sentence_takeaway="fresh takeaway"))


def test_hallucinated_url_dropped():
    llm = FakeLLM([{"url": "https://invented/x", "reason": "r"},
                   {"url": "https://a/1", "reason": "经典"}])
    picks = asyncio.run(select_picks(llm, "sys", [], CANDIDATES, 2))
    assert [(e["url"], r) for e, r in picks] == [("https://a/1", "经典")]


def test_truncated_to_count_and_dedup():
    llm = FakeLLM([{"url": "https://a/1", "reason": "r1"},
                   {"url": "https://a/1", "reason": "dup"},
                   {"url": "https://a/2", "reason": "r2"},
                   {"url": "https://a/3", "reason": "r3"}])
    picks = asyncio.run(select_picks(llm, "sys", [], CANDIDATES, 2))
    assert [e["url"] for e, _ in picks] == ["https://a/1", "https://a/2"]


def test_empty_candidates_or_zero_count():
    llm = FakeLLM([{"url": "https://a/1", "reason": "r"}])
    assert asyncio.run(select_picks(llm, "sys", [], [], 2)) == []
    assert asyncio.run(select_picks(llm, "sys", [], CANDIDATES, 0)) == []


def test_prompt_with_empty_today():
    prompt = build_user_prompt([], CANDIDATES, 2)
    assert "(empty — no fresh items today)" in prompt
    assert "https://a/1" in prompt and "https://a/3" in prompt


def test_prompt_includes_summary_truncated():
    prompt = build_user_prompt([], CANDIDATES, 2)
    assert "A classic essay on branch prediction" in prompt  # 有摘要的候选展示摘要
    assert "s" * 200 in prompt and "s" * 201 not in prompt   # prompt 侧截断到 200 字符


def test_prompt_includes_today_items():
    prompt = build_user_prompt([_today_item()], CANDIDATES, 2)
    assert "Fresh: fresh takeaway" in prompt
    assert "Select EXACTLY 2 posts." in prompt


def test_parse_published_fallback():
    assert parse_published(CANDIDATES[0]).year == 2019
    # 缺失/非法日期兜底为当前时间（tz-aware）
    assert parse_published(CANDIDATES[1]).tzinfo is not None
    assert parse_published({"published_at": "not-a-date"}).tzinfo is not None
