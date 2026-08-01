"""基于 Jina Reader 的网页全文提取，带降级机制。"""
from __future__ import annotations

import logging

import httpx

from src.models import ContentSource, RawItem
from src.utils.http import get_with_retry

log = logging.getLogger("ai-infra-digest")

_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"


async def extract_full_content(
    http: httpx.AsyncClient,
    item: RawItem,
    timeout: float = 30.0,
    api_key: str = "",
    retries: int = 3,
    backoff: float = 1.5,
) -> RawItem:
    """尝试用 Jina Reader 抓全文；任何失败都降级到 native_summary。永不抛出。

    直接修改并返回同一个 item。
    """
    if not item.url:
        item.full_content = item.native_summary
        item.content_source = ContentSource.NATIVE
        return item

    jina_url = f"https://r.jina.ai/{item.url}"
    headers = {"User-Agent": _UA}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    try:
        r = await get_with_retry(http, jina_url, headers=headers, timeout=timeout,
                                 retries=retries, backoff=backoff)
        if r.status_code == 200 and r.text.strip():
            item.full_content = r.text
            item.content_source = ContentSource.JINA
            return item
        log.warning("Jina 返回 %s (%s...)", r.status_code, item.url[:50])
    except Exception as e:  # noqa: BLE001 - 降级，绝不崩溃
        log.warning("Jina 抓取失败 (%s...): %s", item.url[:50], e)

    # 降级：使用原生摘要
    item.full_content = item.native_summary
    item.content_source = ContentSource.NATIVE
    return item
