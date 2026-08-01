"""Deduplicator 单测：旧格式兼容、rejected TTL、同批去重、落盘往返。"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from src.models import AnalysisResult, AnalyzedItem, RawItem, SourceType
from src.processors.deduplicator import Deduplicator

NOW = datetime.now(timezone.utc)


def _raw(url: str, title: str = "t") -> RawItem:
    return RawItem(source_type=SourceType.RSS, source_name="s", title=title,
                   url=url, published_at=NOW)


def _analyzed(url: str, title: str = "t") -> AnalyzedItem:
    it = _raw(url, title)
    return AnalyzedItem(item=it, relevance_score=8, section=it.section,
                        analysis=AnalysisResult(title=title, category="Other",
                                                one_sentence_takeaway="x"))


def _write_history(path, entries):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"seen": entries}), encoding="utf-8")


def test_legacy_entries_treated_as_pushed(tmp_path):
    hp = tmp_path / "history.json"
    # 旧格式：无 status/seen_at
    _write_history(hp, [{"key": "https://a", "url": "https://a", "title": "Old A", "date": "2026-01-01"}])
    d = Deduplicator(hp)
    d.load()
    fresh = d.filter_new([_raw("https://a", "Old A"), _raw("https://b", "New B")])
    assert [i.url for i in fresh] == ["https://b"]


def test_rejected_filtered_within_ttl_and_released_after(tmp_path):
    hp = tmp_path / "history.json"
    recent = (NOW - timedelta(days=1)).isoformat()
    expired = (NOW - timedelta(days=30)).isoformat()
    _write_history(hp, [
        {"key": "https://recent", "url": "https://recent", "title": "Recent R", "status": "rejected", "seen_at": recent},
        {"key": "https://expired", "url": "https://expired", "title": "Expired R", "status": "rejected", "seen_at": expired},
    ])
    d = Deduplicator(hp)
    d.load()
    fresh = d.filter_new([_raw("https://recent", "Recent R"), _raw("https://expired", "Expired R")])
    # TTL 内的 rejected 被过滤，过期的允许重新分析
    assert [i.url for i in fresh] == ["https://expired"]


def test_batch_internal_dedup(tmp_path):
    d = Deduplicator(tmp_path / "history.json")
    d.load()
    fresh = d.filter_new([_raw("https://x", "Same"), _raw("https://x", "Same"), _raw("https://y", "Same")])
    # 同 URL 去重 + 标题归一化去重
    assert len(fresh) == 1


def test_commit_and_reload_roundtrip(tmp_path):
    hp = tmp_path / "history.json"
    d = Deduplicator(hp)
    d.load()
    d.commit_pushed([_analyzed("https://p", "Pushed P")])
    d.commit_rejected([_raw("https://r", "Rejected R")])
    d.save()

    data = json.loads(hp.read_text(encoding="utf-8"))
    statuses = {e["url"]: e["status"] for e in data["seen"]}
    assert statuses == {"https://p": "pushed", "https://r": "rejected"}
    assert all("seen_at" in e for e in data["seen"])

    d2 = Deduplicator(hp)
    d2.load()
    # pushed 与 TTL 内 rejected 都应被过滤
    assert d2.filter_new([_raw("https://p", "Pushed P"), _raw("https://r", "Rejected R")]) == []


def test_max_entries_trim(tmp_path):
    hp = tmp_path / "history.json"
    d = Deduplicator(hp, max_entries=3)
    d.load()
    d.commit_rejected([_raw(f"https://u{i}", f"T{i}") for i in range(5)])
    d.save()
    data = json.loads(hp.read_text(encoding="utf-8"))
    assert len(data["seen"]) == 3
    assert data["seen"][-1]["url"] == "https://u4"
