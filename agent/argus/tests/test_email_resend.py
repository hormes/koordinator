"""邮件补发与可重入语义单测：归档重建 roundtrip / 当日归档快捷路径 / --force / resend 子命令。

pipeline 级测试沿用 test_pipeline 的离线 stub 模式（fetcher/Jina 不出网），
邮件用 monkeypatch 替换 Mailer.send，渲染走真实模板。
"""
from __future__ import annotations

import asyncio
import json
import shutil
from datetime import date, datetime, timezone
from pathlib import Path

from src import pipeline
from src.config import AppConfig, ArchaeologyConfig, EnvConfig
from src.delivery.mailer import Mailer
from src.fetchers.arxiv_fetcher import ArxivFetcher
from src.fetchers.github_fetcher import GitHubFetcher
from src.fetchers.rss_fetcher import RSSFetcher
from src.models import AnalysisResult, AnalyzedItem, ContentSource, RawItem, SourceType
from src.pipeline import RunOptions, run
from src.processors.artifact_exporter import ArtifactExporter, load_archived_items

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime.now(timezone.utc)


# ---- 归档重建 roundtrip ----

def _analyzed(title: str, url: str) -> AnalyzedItem:
    it = RawItem(source_type=SourceType.RSS, source_name="s", title=title, url=url,
                 published_at=NOW, native_summary="sum",
                 full_content="full", content_source=ContentSource.JINA)
    return AnalyzedItem(item=it, relevance_score=8,
                        analysis=AnalysisResult(title=title, category="Other",
                                                one_sentence_takeaway="tk"),
                        section=it.section)


def test_load_archived_items_roundtrip(tmp_path):
    day = date(2026, 8, 1)
    items = [_analyzed("A", "https://x/a"), _analyzed("B", "https://x/b")]
    ArtifactExporter(tmp_path / "artifacts").export(day, items)

    loaded = load_archived_items(tmp_path / "artifacts", "2026-08-01")
    assert [a.item.url for a in loaded] == ["https://x/a", "https://x/b"]
    assert loaded[0].analysis.one_sentence_takeaway == "tk"
    assert loaded[0].section == items[0].section
    assert loaded[0].item.full_content == "full"  # 无损快照


# ---- pipeline 级：可重入快捷路径与 --force ----

def _raw(title: str, url: str) -> RawItem:
    return RawItem(source_type=SourceType.RSS, source_name="s", title=title,
                   url=url, published_at=NOW, native_summary="native sum")


def _cfg(tmp_path: Path) -> AppConfig:
    # 邮件路径需要真实模板渲染；把项目模板拷进临时 root
    tdir = tmp_path / "templates"
    tdir.mkdir(exist_ok=True)
    shutil.copy(ROOT / "templates" / "email_template.html.j2", tdir)
    return AppConfig(root=tmp_path, env=EnvConfig(email_to=["a@x.com"], resend_api_key="re_x"),
                     archaeology=ArchaeologyConfig(enabled=False))


def _stub_fetchers(monkeypatch, rss_items: list[RawItem], counter: dict | None = None):
    async def rss_fetch(self):
        if counter is not None:
            counter["fetch"] = counter.get("fetch", 0) + 1
        return rss_items

    async def empty_fetch(self):
        return []

    monkeypatch.setattr(RSSFetcher, "fetch", rss_fetch)
    monkeypatch.setattr(GitHubFetcher, "fetch", empty_fetch)
    monkeypatch.setattr(ArxivFetcher, "fetch", empty_fetch)

    async def no_jina(http, item, **kw):
        item.full_content = item.native_summary
        item.content_source = ContentSource.NATIVE
        return item

    monkeypatch.setattr(pipeline, "extract_full_content", no_jina)


def test_email_failure_still_commits_history_and_exits_nonzero(tmp_path, monkeypatch):
    """归档即定稿：邮件失败不回滚内容状态，退出码非零。"""
    _stub_fetchers(monkeypatch, [_raw("A", "https://x/a")])
    monkeypatch.setattr(Mailer, "send", lambda self, subject, html: False)

    report = asyncio.run(run(_cfg(tmp_path), RunOptions(no_llm=True)))

    assert report.email_attempted and not report.email_sent
    assert any("邮件发送失败" in f for f in report.failures())
    history = json.loads((tmp_path / "data" / "history.json").read_text(encoding="utf-8"))
    assert [e["url"] for e in history["seen"]] == ["https://x/a"]


def test_retry_run_shortcuts_to_resend_only(tmp_path, monkeypatch):
    """重试 run：当日归档已存在 → 不抓取/不分析，只补发邮件。"""
    counter: dict = {}
    _stub_fetchers(monkeypatch, [_raw("A", "https://x/a")], counter)
    monkeypatch.setattr(Mailer, "send", lambda self, subject, html: False)
    asyncio.run(run(_cfg(tmp_path), RunOptions(no_llm=True)))  # 第一轮：邮件失败，归档已产出
    assert counter["fetch"] == 1

    sent: list[str] = []

    def ok_send(self, subject, html):
        sent.append(subject)
        assert "AI Infra Digest" in html  # 走了真实模板渲染
        return True

    monkeypatch.setattr(Mailer, "send", ok_send)
    report2 = asyncio.run(run(_cfg(tmp_path), RunOptions(no_llm=True)))  # 第二轮（重试）

    assert counter["fetch"] == 1  # 未再抓取
    assert len(sent) == 1 and "（补发）" in sent[0]
    assert report2.email_sent and report2.failures() == []


def test_force_bypasses_shortcut_and_history(tmp_path, monkeypatch):
    """--force：改了代码逻辑后重跑——无视当日归档与去重历史，全量重新执行。"""
    counter: dict = {}
    _stub_fetchers(monkeypatch, [_raw("A", "https://x/a")], counter)
    sent: list[str] = []
    monkeypatch.setattr(Mailer, "send", lambda self, s, h: sent.append(s) or True)
    asyncio.run(run(_cfg(tmp_path), RunOptions(no_llm=True)))  # 第一轮：成功交付

    report2 = asyncio.run(run(_cfg(tmp_path), RunOptions(no_llm=True, force=True)))

    assert counter["fetch"] == 2  # 真的重新抓取了
    assert report2.items_new == 1  # 历史中已有 A，但 --force 无视历史重新处理
    assert len(sent) == 2 and "（补发）" not in sent[1]  # 第二封是全新简报，非补发


def test_shortcut_skipped_for_local_testing(tmp_path, monkeypatch):
    """--no-email 本地测试不走快捷路径：反复跑完整链路不受当日归档影响。"""
    counter: dict = {}
    _stub_fetchers(monkeypatch, [_raw("A", "https://x/a")], counter)
    asyncio.run(run(_cfg(tmp_path), RunOptions(no_llm=True, no_email=True)))
    asyncio.run(run(_cfg(tmp_path), RunOptions(no_llm=True, no_email=True)))
    assert counter["fetch"] == 2  # 两次都跑了完整链路


# ---- cli resend 子命令 ----

def _archive(tmp_path: Path, day: str) -> None:
    ArtifactExporter(tmp_path / "artifacts").export(
        date.fromisoformat(day), [_analyzed("A", "https://x/a")])


def test_resend_command_defaults_to_today(tmp_path, monkeypatch):
    from src.cli import resend_command

    cfg = _cfg(tmp_path)
    today = NOW.date().isoformat()
    _archive(tmp_path, today)

    sent: list[str] = []
    monkeypatch.setattr(Mailer, "send", lambda self, s, h: sent.append(s) or True)
    assert resend_command(cfg) == 0
    assert len(sent) == 1 and today in sent[0] and "（补发）" in sent[0]
    assert not (tmp_path / "data").exists()  # 不写任何状态


def test_resend_command_with_date(tmp_path, monkeypatch):
    from src.cli import resend_command

    cfg = _cfg(tmp_path)
    _archive(tmp_path, "2026-08-01")

    sent: list[str] = []
    monkeypatch.setattr(Mailer, "send", lambda self, s, h: sent.append(s) or True)
    assert resend_command(cfg, day="2026-08-01") == 0
    assert len(sent) == 1 and "2026-08-01" in sent[0]


def test_resend_command_without_archive_fails(tmp_path, monkeypatch):
    from src.cli import resend_command

    monkeypatch.setattr(Mailer, "send", lambda self, s, h: True)
    assert resend_command(_cfg(tmp_path), day="1999-01-01") == 1  # 无档可发，退出码非零
