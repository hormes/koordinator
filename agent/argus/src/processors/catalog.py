"""考古目录：低频大牛博客的全量文章元数据池（data/catalog/ 目录，按订阅拆分文件）。

每个 feed 一个 JSON 文件：{"feed_url", "source_name", "entries": [...]}，
文件名 = sanitize_filename(source_name, feed_url)（可读名 + feed URL hash，稳定）；
主键是文件内容里的 feed_url，源改名不会产生新文件。
只存元数据不存正文；entry 以文章 url 为主键。
写入来源：① backfill-catalog 子命令一次性补全；② 每日抓取时被动积累。
退订清理：从 sources.yaml 删掉订阅后跑 `backfill-catalog --gc`，或手删对应文件。
"""
from __future__ import annotations

import json
import logging
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.models import RawItem
from src.utils.text import sanitize_filename, truncate_at_sentence

log = logging.getLogger("ai-infra-digest")

# 入库摘要长度上限（句子边界截断，实际长度可能略超；供选文 prompt 使用）
_SUMMARY_MAX_CHARS = 500


def _parse_ts(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(s)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except (ValueError, TypeError):
        return None


class CatalogStore:
    def __init__(self, dir_path: Path):
        self.dir = Path(dir_path)
        # feed_url -> {"source_name": str, "path": Path|None, "entries": {url: entry}}
        self._feeds: dict[str, dict] = {}

    # ---- 加载 / 保存 ----

    def load(self) -> None:
        self._feeds = {}
        if not self.dir.exists():
            return
        for fp in sorted(self.dir.glob("*.json")):
            try:
                data = json.loads(fp.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError) as e:
                log.warning("catalog 文件读取失败，跳过 %s: %s", fp.name, e)
                continue
            feed_url = data.get("feed_url", "")
            if not feed_url:
                log.warning("catalog 文件缺少 feed_url，跳过: %s", fp.name)
                continue
            self._feeds[feed_url] = {
                "source_name": data.get("source_name", ""),
                "path": fp,
                "entries": {e["url"]: e for e in data.get("entries", []) if e.get("url")},
            }

    def save(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        for feed_url, feed in self._feeds.items():
            path = feed["path"] or self.dir / f"{sanitize_filename(feed['source_name'] or 'feed', feed_url)}.json"
            feed["path"] = path
            entries = sorted(feed["entries"].values(), key=lambda e: e.get("added_at") or "")
            path.write_text(
                json.dumps({"feed_url": feed_url, "source_name": feed["source_name"],
                            "entries": entries}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        log.info("catalog 已更新：%d 个订阅，共 %d 篇文章", len(self._feeds), len(self))

    # ---- 写入 ----

    def _ensure_feed(self, feed_url: str, source_name: str = "") -> dict:
        feed = self._feeds.setdefault(feed_url, {"source_name": source_name, "path": None, "entries": {}})
        if source_name:
            feed["source_name"] = source_name
        return feed

    def add(self, feed_url: str, items: list[RawItem]) -> int:
        """按文章 url 幂等入库到指定 feed，返回新增条数。

        已存在的更新标题/摘要但保留 added_at/recommended_at。
        """
        if not feed_url or not items:
            return 0
        feed = self._ensure_feed(feed_url, items[0].source_name)
        now = datetime.now(timezone.utc).isoformat()
        added = 0
        for it in items:
            if not it.url:
                continue
            summary = truncate_at_sentence(it.native_summary or "", _SUMMARY_MAX_CHARS)
            old = feed["entries"].get(it.url)
            if old:
                old["title"] = it.title or old.get("title", "")
                if summary:
                    old["summary"] = summary
                continue
            feed["entries"][it.url] = {
                "url": it.url,
                "title": it.title,
                "summary": summary,
                "source_name": it.source_name,
                "published_at": it.published_at.isoformat() if it.published_at else None,
                "added_at": now,
                "recommended_at": None,
            }
            added += 1
        return added

    def mark_recommended(self, urls: list[str]) -> None:
        now = datetime.now(timezone.utc).isoformat()
        wanted = set(urls)
        for feed in self._feeds.values():
            for url in wanted & feed["entries"].keys():
                feed["entries"][url]["recommended_at"] = now

    # ---- 读取 ----

    def sample(self, n: int, exclude_recommended_days: int = 14) -> list[dict]:
        """跨所有订阅随机抽 n 条候选，排除近 exclude_recommended_days 天内已推荐的。"""
        cutoff = datetime.now(timezone.utc) - timedelta(days=exclude_recommended_days)
        pool = []
        for feed in self._feeds.values():
            for e in feed["entries"].values():
                rec = _parse_ts(e.get("recommended_at"))
                if rec is not None and rec >= cutoff:
                    continue
                pool.append(e)
        if len(pool) <= n:
            return list(pool)
        return random.sample(pool, n)

    def __len__(self) -> int:
        return sum(len(f["entries"]) for f in self._feeds.values())

    @property
    def feed_urls(self) -> set[str]:
        return set(self._feeds)

    # ---- 清理 ----

    def gc(self, active_feed_urls: set[str]) -> list[str]:
        """删除不在活跃订阅集合中的 feed（内存 + 磁盘文件），返回被清理的订阅描述。"""
        removed: list[str] = []
        for feed_url in list(self._feeds):
            if feed_url in active_feed_urls:
                continue
            feed = self._feeds.pop(feed_url)
            if feed["path"] is not None:
                Path(feed["path"]).unlink(missing_ok=True)
            removed.append(f"{feed['source_name'] or '(未命名)'} <{feed_url}> ({len(feed['entries'])} 篇)")
        return removed


def open_catalog(root: Path, rss_feeds: list[dict]) -> CatalogStore:
    """构造并加载目录式 catalog；发现旧版单文件 data/catalog.json 时自动迁移。"""
    store = CatalogStore(root / "data" / "catalog")
    store.load()
    legacy = root / "data" / "catalog.json"
    if legacy.exists():
        _migrate_legacy(legacy, store, rss_feeds)
    return store


def _migrate_legacy(legacy: Path, store: CatalogStore, rss_feeds: list[dict]) -> None:
    """旧版扁平 catalog.json → 按 source_name 映射到配置中 catalog 源的首个 url 拆分。

    保留 added_at/recommended_at；无法匹配来源的条目跳过并告警。
    迁移后原文件改名 catalog.json.bak（不删数据）。
    """
    name_to_url: dict[str, str] = {}
    for f in rss_feeds:
        if not f.get("catalog"):
            continue
        urls = f.get("urls") or ([f["url"]] if f.get("url") else [])
        if urls:
            name_to_url[f["name"]] = urls[0]

    try:
        entries = json.loads(legacy.read_text(encoding="utf-8")).get("entries", [])
    except (json.JSONDecodeError, OSError) as e:
        log.warning("旧版 catalog.json 读取失败，跳过迁移: %s", e)
        return

    migrated = skipped = 0
    for e in entries:
        if not e.get("url"):
            continue
        feed_url = name_to_url.get(e.get("source_name", ""))
        if not feed_url:
            skipped += 1
            continue
        feed = store._ensure_feed(feed_url, e.get("source_name", ""))
        if e["url"] not in feed["entries"]:  # 原样保留 added_at/recommended_at
            feed["entries"][e["url"]] = e
            migrated += 1
    store.save()
    legacy.rename(legacy.with_suffix(".json.bak"))
    log.info("旧版 catalog.json 已迁移到 data/catalog/：%d 条迁入、%d 条无法匹配来源被跳过；原文件已改名 .bak",
             migrated, skipped)
