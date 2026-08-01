"""基于 data/history.json 的 URL/标题去重器。

记录两类状态：
  pushed   已跑完全流程并推送 → 永久过滤
  rejected LLM 成功打分但低于 min_score → REJECTED_TTL_DAYS 内过滤，过期允许"改判"
向后兼容：旧格式记录（无 status 字段）一律视为 pushed。
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.models import AnalyzedItem, RawItem

log = logging.getLogger("ai-infra-digest")

STATUS_PUSHED = "pushed"
STATUS_REJECTED = "rejected"
REJECTED_TTL_DAYS = 14


def _norm_title(title: str) -> str:
    return " ".join((title or "").lower().split())


def _parse_ts(s: str) -> datetime | None:
    try:
        dt = datetime.fromisoformat(s)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except (ValueError, TypeError):
        return None


class Deduplicator:
    def __init__(self, history_path: Path, max_entries: int = 2000):
        self.history_path = Path(history_path)
        self.max_entries = max_entries
        self._entries: list[dict] = []
        self._keys: set[str] = set()
        self._titles: set[str] = set()

    def load(self) -> None:
        if not self.history_path.exists():
            self._entries = []
        else:
            try:
                data = json.loads(self.history_path.read_text(encoding="utf-8"))
                self._entries = data.get("seen", [])
            except (json.JSONDecodeError, OSError) as e:
                log.warning("history.json 读取失败，视为空: %s", e)
                self._entries = []

        cutoff = datetime.now(timezone.utc) - timedelta(days=REJECTED_TTL_DAYS)
        self._keys, self._titles = set(), set()
        for e in self._entries:
            # 旧格式无 status → 视为 pushed（永久过滤）
            if e.get("status", STATUS_PUSHED) == STATUS_REJECTED:
                seen_at = _parse_ts(e.get("seen_at", ""))
                if seen_at is None or seen_at < cutoff:
                    continue  # rejected 过期，允许重新分析
            self._keys.add(e.get("key", e.get("url", "")))
            self._titles.add(_norm_title(e.get("title", "")))

    def filter_new(self, items: list[RawItem], ignore_history: bool = False) -> list[RawItem]:
        """保留从未推送/近期未拒绝的条目（按 dedup_key，辅以标题归一化）。同批内也去重。

        ignore_history=True（--force）：无视历史记录，仅同批内去重（改了代码逻辑后重跑用）。
        """
        fresh: list[RawItem] = []
        seen_keys = set() if ignore_history else set(self._keys)
        seen_titles = set() if ignore_history else set(self._titles)
        for it in items:
            key = it.dedup_key
            nt = _norm_title(it.title)
            if key in seen_keys or (nt and nt in seen_titles):
                continue
            fresh.append(it)
            seen_keys.add(key)
            if nt:
                seen_titles.add(nt)
        log.info("去重: %d -> %d 条新条目", len(items), len(fresh))
        return fresh

    def _append(self, key: str, url: str, title: str, date: str, status: str) -> None:
        self._entries.append(
            {
                "key": key,
                "url": url,
                "title": title,
                "date": date,
                "status": status,
                "seen_at": datetime.now(timezone.utc).isoformat(),
            }
        )

    def commit_pushed(self, pushed: list[AnalyzedItem]) -> None:
        """记录实际跑完全流程且已交付的条目（仅更新内存，save() 落盘）。"""
        for a in pushed:
            self._append(a.item.dedup_key, a.item.url, a.item.title,
                         a.item.published_at.isoformat(), STATUS_PUSHED)

    def commit_rejected(self, rejected: list[RawItem]) -> None:
        """记录 LLM 打分低于阈值的条目，TTL 内不再重复分析（仅更新内存）。"""
        for it in rejected:
            self._append(it.dedup_key, it.url, it.title,
                         it.published_at.isoformat(), STATUS_REJECTED)

    def save(self) -> None:
        """裁剪到 max_entries 后写回磁盘。"""
        self._entries = self._entries[-self.max_entries :]
        self.history_path.parent.mkdir(parents=True, exist_ok=True)
        self.history_path.write_text(
            json.dumps({"seen": self._entries}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        log.info("history.json 已更新，共 %d 条记录", len(self._entries))
