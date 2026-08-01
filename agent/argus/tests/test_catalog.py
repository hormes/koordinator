"""CatalogStore（目录式）单测：幂等入库、采样排除、14 天轮回、落盘往返、GC、旧版迁移。"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from src.models import RawItem, SourceType
from src.processors.catalog import CatalogStore, open_catalog

NOW = datetime.now(timezone.utc)
FEED_A = "https://a.example/feed.xml"
FEED_B = "https://b.example/rss/"


def _raw(url: str, title: str = "t", source: str = "Blog A", summary: str = "") -> RawItem:
    return RawItem(source_type=SourceType.RSS, source_name=source, title=title,
                   url=url, published_at=NOW, native_summary=summary)


def test_add_idempotent_and_dedup_by_url(tmp_path):
    c = CatalogStore(tmp_path / "catalog")
    c.load()
    assert c.add(FEED_A, [_raw("https://a/1", "A", summary="first summary"), _raw("https://a/2", "B")]) == 2
    # 重复 add：不新增，但标题/摘要更新
    assert c.add(FEED_A, [_raw("https://a/1", "A v2", summary="updated summary")]) == 0
    assert len(c) == 2
    sampled = {e["url"]: e for e in c.sample(10)}
    assert sampled["https://a/1"]["title"] == "A v2"
    assert sampled["https://a/1"]["summary"] == "updated summary"


def test_add_truncates_long_summary(tmp_path):
    c = CatalogStore(tmp_path / "catalog")
    c.load()
    c.add(FEED_A, [_raw("https://a/1", "A", summary="x" * 2000)])
    entry = c.sample(10)[0]
    assert len(entry["summary"]) == 500  # 无句读兜底硬截到 500


def test_add_preserves_recommended_at(tmp_path):
    c = CatalogStore(tmp_path / "catalog")
    c.load()
    c.add(FEED_A, [_raw("https://a/1", "A")])
    c.mark_recommended(["https://a/1"])
    c.add(FEED_A, [_raw("https://a/1", "A v2")])  # 再次入库不能清掉推荐状态
    assert c.sample(10, exclude_recommended_days=14) == []


def test_sample_across_feeds_excludes_recent_recommended(tmp_path):
    c = CatalogStore(tmp_path / "catalog")
    c.load()
    c.add(FEED_A, [_raw("https://a/1", "A1")])
    c.add(FEED_B, [_raw("https://b/1", "B1", source="Blog B"), _raw("https://b/2", "B2", source="Blog B")])
    c.mark_recommended(["https://b/1"])
    urls = {e["url"] for e in c.sample(10, exclude_recommended_days=14)}
    assert urls == {"https://a/1", "https://b/2"}  # 跨 feed 采样，近期已推荐排除


def test_recommended_recycles_after_ttl(tmp_path):
    dir_ = tmp_path / "catalog"
    dir_.mkdir(parents=True)
    expired = (NOW - timedelta(days=15)).isoformat()
    (dir_ / "blog-a.json").write_text(json.dumps({
        "feed_url": FEED_A, "source_name": "Blog A",
        "entries": [{"url": "https://a/1", "title": "E", "source_name": "Blog A",
                     "published_at": None, "added_at": expired, "recommended_at": expired}],
    }), encoding="utf-8")
    c = CatalogStore(dir_)
    c.load()
    assert {e["url"] for e in c.sample(10, exclude_recommended_days=14)} == {"https://a/1"}


def test_save_creates_per_feed_files_and_reload(tmp_path):
    dir_ = tmp_path / "catalog"
    c = CatalogStore(dir_)
    c.load()
    c.add(FEED_A, [_raw("https://a/1", "A")])
    c.add(FEED_B, [_raw("https://b/1", "B", source="Blog B")])
    c.mark_recommended(["https://a/1"])
    c.save()

    files = sorted(p.name for p in dir_.glob("*.json"))
    assert len(files) == 2  # 每个订阅一个文件
    assert any(n.startswith("Blog_A") for n in files) and any(n.startswith("Blog_B") for n in files)

    c2 = CatalogStore(dir_)
    c2.load()
    assert len(c2) == 2
    assert c2.feed_urls == {FEED_A, FEED_B}
    assert {e["url"] for e in c2.sample(10, exclude_recommended_days=14)} == {"https://b/1"}


def test_gc_removes_inactive_feed_files(tmp_path):
    dir_ = tmp_path / "catalog"
    c = CatalogStore(dir_)
    c.load()
    c.add(FEED_A, [_raw("https://a/1", "A")])
    c.add(FEED_B, [_raw("https://b/1", "B", source="Blog B")])
    c.save()
    assert len(list(dir_.glob("*.json"))) == 2

    removed = c.gc(active_feed_urls={FEED_A})  # B 已退订
    assert len(removed) == 1 and "Blog B" in removed[0]
    assert c.feed_urls == {FEED_A}
    files = list(dir_.glob("*.json"))
    assert len(files) == 1 and files[0].name.startswith("Blog_A")  # 磁盘文件同步删除


def test_gc_noop_when_all_active(tmp_path):
    c = CatalogStore(tmp_path / "catalog")
    c.load()
    c.add(FEED_A, [_raw("https://a/1", "A")])
    assert c.gc(active_feed_urls={FEED_A, FEED_B}) == []
    assert len(c) == 1


def test_open_catalog_migrates_legacy_file(tmp_path):
    # 旧版扁平 catalog.json：两个源，其一带推荐状态；一个源已不在配置中
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    rec = (NOW - timedelta(days=1)).isoformat()
    (data_dir / "catalog.json").write_text(json.dumps({"entries": [
        {"url": "https://a/1", "title": "A1", "source_name": "Blog A",
         "published_at": None, "added_at": rec, "recommended_at": rec},
        {"url": "https://a/2", "title": "A2", "source_name": "Blog A",
         "published_at": None, "added_at": rec, "recommended_at": None},
        {"url": "https://gone/1", "title": "G", "source_name": "Gone Blog",
         "published_at": None, "added_at": rec, "recommended_at": None},
    ]}), encoding="utf-8")
    feeds = [{"name": "Blog A", "url": FEED_A, "catalog": True},
             {"name": "No Catalog", "url": "https://x/feed"}]

    c = open_catalog(tmp_path, feeds)
    assert len(c) == 2                                # Gone Blog 无法匹配被跳过
    assert c.feed_urls == {FEED_A}
    assert not (data_dir / "catalog.json").exists()   # 原文件改名 .bak
    assert (data_dir / "catalog.json.bak").exists()
    # 推荐状态被保留：a/1 仍在冷却期内
    assert {e["url"] for e in c.sample(10, exclude_recommended_days=14)} == {"https://a/2"}
    # 再次 open 不会重复迁移
    c2 = open_catalog(tmp_path, feeds)
    assert len(c2) == 2


def test_corrupted_file_skipped(tmp_path):
    dir_ = tmp_path / "catalog"
    dir_.mkdir(parents=True)
    (dir_ / "bad.json").write_text("{not valid json", encoding="utf-8")
    (dir_ / "no-feed-url.json").write_text(json.dumps({"entries": []}), encoding="utf-8")
    c = CatalogStore(dir_)
    c.load()
    assert len(c) == 0
