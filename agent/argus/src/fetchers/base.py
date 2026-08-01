"""抓取器抽象基类与共享时间处理工具。"""
from __future__ import annotations

import logging
import time
from abc import ABC, abstractmethod
from datetime import datetime, timedelta, timezone

import httpx

from src.config import AppConfig
from src.models import RawItem, SourceType

log = logging.getLogger("ai-infra-digest")


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def parse_feed_time(entry) -> datetime | None:
    """从 feedparser entry 解析发布/更新时间，归一化为 tz-aware UTC。"""
    st = entry.get("published_parsed") or entry.get("updated_parsed")
    if not st:
        return None
    # struct_time (UTC) -> epoch -> aware UTC datetime
    return datetime.fromtimestamp(time.mktime(st), tz=timezone.utc)


def within_window(published_at: datetime | None, hours: int) -> bool:
    """判断时间是否落在过去 hours 小时窗口内。None 视为不在窗口内。"""
    if published_at is None:
        return False
    if published_at.tzinfo is None:
        published_at = published_at.replace(tzinfo=timezone.utc)
    return published_at >= now_utc() - timedelta(hours=hours)


class Fetcher(ABC):
    """抓取器抽象基类。单源抓取失败只记录日志、不向上抛出。"""

    source_type: SourceType

    def __init__(self, http: httpx.AsyncClient, cfg: AppConfig, window_hours: int = 24):
        self.http = http
        self.cfg = cfg
        self.window_hours = window_hours
        # 带 catalog 标记的源解析出的全部条目（不受窗口限制），按 feed_url 分组，供考古目录积累
        self.catalog_entries: dict[str, list[RawItem]] = {}

    def _retry_kw(self) -> dict:
        """从配置取重试参数，供 get_with_retry 使用。"""
        return {"retries": self.cfg.retry.attempts, "backoff": self.cfg.retry.backoff}

    @abstractmethod
    async def fetch(self) -> list[RawItem]:
        """返回过去 window_hours 内发布/更新的条目。"""
        raise NotImplementedError
