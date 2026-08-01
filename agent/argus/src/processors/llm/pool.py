"""多路后端 LLM 池：轮询 + 每后端独立限流 + 429 冷却故障转移。

把多个 provider/key 组合成一个 LLMClient，等效吞吐 = 各后端 RPM 之和，
并在某后端触发限流/报错时自动跳到下一个，规避免费额度的 RPM 限制。
"""
from __future__ import annotations

import asyncio
import logging
import time

from src.models import AnalysisResult, RawItem
from src.processors.llm.base import LLMClient

log = logging.getLogger("ai-infra-digest")


class RateLimiter:
    """每 60 秒最多 rpm 次（rpm<=0 表示不限速）。强制相邻请求间隔 60/rpm 秒。"""

    def __init__(self, rpm: int):
        self.min_interval = 60.0 / rpm if rpm and rpm > 0 else 0.0
        self._lock = asyncio.Lock()
        self._next = 0.0

    async def wait(self) -> None:
        if self.min_interval <= 0:
            return
        async with self._lock:
            now = time.monotonic()
            gap = self._next - now
            if gap > 0:
                await asyncio.sleep(gap)
                now = time.monotonic()
            self._next = max(now, self._next) + self.min_interval


def _is_rate_limit(e: Exception) -> bool:
    """粗略判断异常是否为限流/配额类（429 / RESOURCE_EXHAUSTED / quota）。"""
    code = getattr(e, "status_code", None) or getattr(getattr(e, "response", None), "status_code", None)
    if code == 429:
        return True
    s = str(e).lower()
    return "429" in s or "resource_exhausted" in s or "rate limit" in s or "quota" in s


class Backend:
    def __init__(self, name: str, client: LLMClient, rpm: int):
        self.name = name
        self.client = client
        self.limiter = RateLimiter(rpm)
        self.cooldown_until = 0.0  # monotonic 时间戳，之前不可用


class MultiLLMClient(LLMClient):
    """持有一组后端，轮询分发；限流/失败则冷却该后端并转移到下一个。"""

    def __init__(self, backends: list[Backend], cooldown: float = 20.0):
        if not backends:
            raise ValueError("MultiLLMClient 需要至少一个后端")
        self.backends = backends
        self.cooldown = cooldown
        self._cursor = 0
        names = ", ".join(b.name for b in backends)
        log.info("LLM 后端池: %d 个后端 [%s]，冷却 %.0fs", len(backends), names, cooldown)

    def _next_index(self) -> int:
        i = self._cursor % len(self.backends)
        self._cursor += 1  # asyncio 单线程，读后自增之间无 await，安全
        return i

    async def _dispatch(self, call):
        """轮询分发通用循环：call(client) 为实际调用；限流/失败则冷却该后端并转移。"""
        n = len(self.backends)
        last_err: Exception | None = None

        for _round in range(2):  # 第 1 轮尽力找可用后端；第 2 轮等冷却结束再试
            for _ in range(n):
                b = self.backends[self._next_index()]
                if b.cooldown_until > time.monotonic():
                    continue
                try:
                    await b.limiter.wait()
                    return await call(b.client)
                except Exception as e:  # noqa: BLE001 - 转移到下一个后端
                    last_err = e
                    if _is_rate_limit(e):
                        b.cooldown_until = time.monotonic() + self.cooldown
                        log.warning("后端 %s 限流，冷却 %.0fs", b.name, self.cooldown)
                    else:
                        log.warning("后端 %s 调用失败，转移: %s", b.name, e)

            # 本轮所有后端都不可用：睡到最近的冷却结束再试一轮
            waits = [b.cooldown_until - time.monotonic() for b in self.backends]
            wait = min([w for w in waits if w > 0], default=0.0)
            if wait <= 0:
                break
            await asyncio.sleep(wait + 0.1)

        raise last_err or RuntimeError("所有 LLM 后端不可用")

    async def analyze(self, item: RawItem, system_prompt: str,
                      max_chars: int = 8000) -> tuple[int, str, AnalysisResult]:
        return await self._dispatch(
            lambda c: c.analyze(item, system_prompt, max_chars=max_chars)
        )

    async def complete_json(self, system: str, user: str, schema: dict,
                            schema_name: str) -> dict:
        return await self._dispatch(
            lambda c: c.complete_json(system, user, schema, schema_name)
        )
