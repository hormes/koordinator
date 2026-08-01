"""带重试的 httpx 异步请求封装。

对瞬时故障（超时、连接/传输错误、429、5xx）做指数退避 + 抖动重试，
并尊重响应里的 Retry-After 头。用于所有出站 httpx 调用。
"""
from __future__ import annotations

import asyncio
import logging
import random
import ssl

import httpx

log = logging.getLogger("ai-infra-digest")

_RETRY_STATUS = {429, 500, 502, 503, 504}


def _is_cert_error(e: Exception) -> bool:
    """SSL 证书验证失败是确定性错误，重试无意义，应立即抛出。"""
    seen: set[int] = set()
    cur: BaseException | None = e
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        if isinstance(cur, ssl.SSLError):
            return True
        cur = cur.__cause__ or cur.__context__
    return "certificate_verify_failed" in str(e).lower()


def _retry_after_seconds(resp: httpx.Response) -> float | None:
    val = resp.headers.get("Retry-After")
    if not val:
        return None
    try:
        return float(val)  # 秒数形式
    except ValueError:
        return None  # HTTP-date 形式暂不解析，走退避


async def get_with_retry(
    client: httpx.AsyncClient,
    url: str,
    *,
    retries: int = 3,
    backoff: float = 1.5,
    max_sleep: float = 30.0,
    **kwargs,
) -> httpx.Response:
    """GET 并在瞬时故障时重试。

    retries 为“额外重试次数”，故总尝试 = retries + 1。
    对 4xx（除 429）等不可重试错误直接抛出。
    """
    attempt = 0
    while True:
        try:
            resp = await client.get(url, **kwargs)
            if resp.status_code in _RETRY_STATUS and attempt < retries:
                delay = _retry_after_seconds(resp) or min(max_sleep, backoff ** attempt)
                delay += random.uniform(0, 0.5)  # 抖动，避免同步重试风暴
                log.warning("HTTP %s %s，%.1fs 后重试(%d/%d)", resp.status_code, url[:60], delay, attempt + 1, retries)
                await asyncio.sleep(delay)
                attempt += 1
                continue
            return resp
        except (httpx.TimeoutException, httpx.TransportError) as e:
            if _is_cert_error(e):
                raise  # 证书错误不会因重试好转，直接失败给上层降级
            if attempt >= retries:
                raise
            delay = min(max_sleep, backoff ** attempt) + random.uniform(0, 0.5)
            log.warning("请求异常 %s (%s)，%.1fs 后重试(%d/%d)", type(e).__name__, url[:60], delay, attempt + 1, retries)
            await asyncio.sleep(delay)
            attempt += 1
