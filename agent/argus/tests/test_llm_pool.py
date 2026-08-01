"""LLM 后端池 / 分析管道 / 结果映射 单测。

不 mock SDK：用继承 LLMClient 的最小 fake 后端驱动池与分析器的真实逻辑。
"""
from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone

import pytest

from src.models import AnalysisResult, RawItem, SourceType
from src.processors.llm.base import LLMClient
from src.processors.llm.openai_compatible import _to_analysis
from src.processors.llm.pool import Backend, MultiLLMClient, RateLimiter, _is_rate_limit
from src.processors.llm_analyzer import LLMAnalyzer

NOW = datetime.now(timezone.utc)


def _raw(title="t", **kw) -> RawItem:
    base = dict(source_type=SourceType.RSS, source_name="s", title=title,
                url=f"https://x/{title}", published_at=NOW)
    base.update(kw)
    return RawItem(**base)


class FakeLLM(LLMClient):
    """固定打分的假后端；score 由标题里的数字决定，便于覆盖阈值分支。"""

    def __init__(self, name="fake"):
        self.name = name
        self.calls = 0

    async def analyze(self, item, system_prompt, max_chars=8000):
        self.calls += 1
        score = int(item.title) if item.title.isdigit() else 9
        return score, "reason", AnalysisResult(title=item.title, category="Other",
                                               one_sentence_takeaway="tk")

    async def complete_json(self, system, user, schema, schema_name):
        self.calls += 1
        return {"picks": []}


class FailLLM(LLMClient):
    def __init__(self, exc: Exception):
        self.exc = exc
        self.calls = 0

    async def analyze(self, item, system_prompt, max_chars=8000):
        self.calls += 1
        raise self.exc

    async def complete_json(self, system, user, schema, schema_name):
        self.calls += 1
        raise self.exc


# ---- RateLimiter / 限流判定 ----

def test_rate_limiter_enforces_interval():
    async def _run():
        rl = RateLimiter(rpm=6000)  # 间隔 0.01s
        t0 = time.monotonic()
        for _ in range(3):
            await rl.wait()
        return time.monotonic() - t0

    assert asyncio.run(_run()) >= 0.02  # 3 次调用至少隔出 2 个间隔


def test_rate_limiter_disabled_when_rpm_zero():
    async def _run():
        rl = RateLimiter(rpm=0)
        t0 = time.monotonic()
        for _ in range(100):
            await rl.wait()
        return time.monotonic() - t0

    assert asyncio.run(_run()) < 0.1


def test_is_rate_limit_detection():
    class E429(Exception):
        status_code = 429

    assert _is_rate_limit(E429("x"))
    assert _is_rate_limit(Exception("429 Too Many Requests"))
    assert _is_rate_limit(Exception("RESOURCE_EXHAUSTED: quota"))
    assert _is_rate_limit(Exception("Rate limit reached"))
    assert not _is_rate_limit(Exception("connection reset"))


# ---- MultiLLMClient ----

def test_pool_requires_backends():
    with pytest.raises(ValueError):
        MultiLLMClient([])


def test_pool_round_robin():
    a, b = FakeLLM("a"), FakeLLM("b")
    pool = MultiLLMClient([Backend("a", a, rpm=0), Backend("b", b, rpm=0)])

    async def _run():
        for _ in range(4):
            await pool.analyze(_raw("9"), "sys")

    asyncio.run(_run())
    assert (a.calls, b.calls) == (2, 2)


def test_pool_failover_and_cooldown_on_rate_limit():
    limited = FailLLM(Exception("429 Too Many Requests"))
    ok = FakeLLM("ok")
    backends = [Backend("limited", limited, rpm=0), Backend("ok", ok, rpm=0)]
    pool = MultiLLMClient(backends, cooldown=60)

    score, _, _ = asyncio.run(pool.analyze(_raw("8"), "sys"))
    assert score == 8  # 转移到健康后端
    assert backends[0].cooldown_until > time.monotonic()  # 限流后端进入冷却

    asyncio.run(pool.analyze(_raw("8"), "sys"))
    assert limited.calls == 1  # 冷却期内不再被选中
    assert ok.calls == 2


def test_pool_non_rate_limit_failure_moves_on_without_cooldown():
    broken = FailLLM(RuntimeError("boom"))
    ok = FakeLLM("ok")
    backends = [Backend("broken", broken, rpm=0), Backend("ok", ok, rpm=0)]
    pool = MultiLLMClient(backends, cooldown=60)

    asyncio.run(pool.complete_json("s", "u", {}, "n"))
    assert backends[0].cooldown_until == 0.0  # 普通失败只转移，不冷却
    assert ok.calls == 1


def test_pool_raises_when_all_backends_fail():
    pool = MultiLLMClient([Backend("x", FailLLM(RuntimeError("dead")), rpm=0)], cooldown=0.01)
    with pytest.raises(RuntimeError, match="dead"):
        asyncio.run(pool.analyze(_raw(), "sys"))


# ---- LLMAnalyzer ----

def test_analyzer_splits_kept_rejected_failed():
    client = FakeLLM()
    analyzer = LLMAnalyzer(client, prompts={"analyze_system": "sys"}, min_score=7)
    items = [_raw("9"), _raw("3")]

    kept, rejected, failed = asyncio.run(analyzer.analyze_all(items))
    assert [a.item.title for a in kept] == ["9"]
    assert [i.title for i in rejected] == ["3"]
    assert failed == []
    assert kept[0].relevance_score == 9
    assert kept[0].section == items[0].section  # 板块随源类型带出


def test_analyzer_isolates_single_item_failure():
    class HalfBroken(FakeLLM):
        async def analyze(self, item, system_prompt, max_chars=8000):
            if item.title == "bad":
                raise RuntimeError("llm down")
            return await super().analyze(item, system_prompt, max_chars)

    analyzer = LLMAnalyzer(HalfBroken(), prompts={}, min_score=7)
    kept, rejected, failed = asyncio.run(analyzer.analyze_all([_raw("bad"), _raw("8")]))
    assert [a.item.title for a in kept] == ["8"]
    assert [i.title for i in failed] == ["bad"]  # 失败条目单独返回，不写去重历史


# ---- _to_analysis 容错映射 ----

def test_to_analysis_normalizes_llm_output():
    an = _to_analysis({
        "category": "Not-A-Category",           # 未知类目 → Other
        "key_innovations": "single string",     # 字符串 → 单元素列表
        "one_sentence_takeaway": "tk",
    }, fallback_title="fallback")
    assert an.category == "Other"
    assert an.key_innovations == ["single string"]
    assert an.title == "fallback"  # 缺 title 用原标题兜底


def test_to_analysis_caps_innovations_at_five():
    an = _to_analysis({"key_innovations": [str(i) for i in range(9)]}, "t")
    assert len(an.key_innovations) == 5
