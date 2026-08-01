"""models / config / 文件名工具 / 失败判据 单测。"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError

from src.config import AppConfig
from src.models import DigestSection, RawItem, SourceType
from src.pipeline import PipelineReport
from src.utils.text import sanitize_filename, truncate_at_sentence, url_hash

NOW = datetime.now(timezone.utc)


def _raw(**kw) -> RawItem:
    base = dict(source_type=SourceType.RSS, source_name="s", title="t",
                url="https://x", published_at=NOW)
    base.update(kw)
    return RawItem(**base)


# ---- models ----

def test_section_mapping():
    assert _raw(source_type=SourceType.GITHUB).section == DigestSection.PROJECTS
    assert _raw(source_type=SourceType.ARXIV).section == DigestSection.PAPERS
    assert _raw(source_type=SourceType.RSS).section == DigestSection.BLOGS


def test_dedup_key():
    assert _raw(arxiv_id="2401.01234").dedup_key == "arxiv:2401.01234"
    assert _raw(url="https://blog/x").dedup_key == "https://blog/x"


def test_llm_text_prefers_full_content_and_truncates():
    it = _raw(native_summary="short", full_content="A" * 100)
    assert it.llm_text(10) == "A" * 10
    assert _raw(native_summary="short").llm_text() == "short"


def test_display_title_defined_for_all_sections():
    for sec in DigestSection:
        assert sec.display_title


# ---- config ----

def test_appconfig_defaults():
    cfg = AppConfig(root=Path("/tmp"))
    assert cfg.retry.attempts == 3
    assert cfg.analyzer.min_score == 7
    assert cfg.analyzer.max_llm_chars == 8000
    assert cfg.concurrency.jina == 8
    assert cfg.mail.port == 465


def test_appconfig_rejects_bad_types():
    with pytest.raises(ValidationError):
        AppConfig.model_validate({"root": "/tmp", "retry": {"attempts": "abc"}})


# ---- 文件名 ----

def test_sanitize_filename_deterministic():
    a = sanitize_filename("vLLM v0.25.0 Release", "https://github.com/r/1")
    b = sanitize_filename("vLLM v0.25.0 Release", "https://github.com/r/1")
    assert a == b
    assert a.endswith("-" + url_hash("https://github.com/r/1"))


def test_sanitize_filename_same_url_different_titles_share_hash():
    h = url_hash("https://u")
    assert sanitize_filename("Title A", "https://u").endswith(f"-{h}")
    assert sanitize_filename("Another Title", "https://u").endswith(f"-{h}")


# ---- 句子边界截断 ----

def test_truncate_within_limit_unchanged():
    assert truncate_at_sentence("short text.", 100) == "short text."


def test_truncate_extends_forward_to_sentence_end():
    text = "A" * 95 + " tail of sentence. Next sentence starts here."
    out = truncate_at_sentence(text, 100, slack=30)
    assert out.endswith("tail of sentence.")  # 向后补完整句，略超 limit
    assert len(out) > 100


def test_truncate_falls_back_to_previous_sentence():
    # limit 后 slack 内无句末 → 回退到 limit 前最后一个句末
    text = "First sentence. " + "B" * 300
    out = truncate_at_sentence(text, 100, slack=20)
    assert out == "First sentence."


def test_truncate_hard_cut_when_no_punctuation():
    assert len(truncate_at_sentence("x" * 2000, 500)) == 500


def test_truncate_cjk_and_url_dot():
    text = "第一句话。第二句很长" + "字" * 100
    assert truncate_at_sentence(text, 10, slack=5) == "第一句话。"
    # URL 里的点不算句末：若误判，向后搜索会停在 URL 中途；正确行为是回退到前一个真句末
    text2 = "Intro. abc https://x.y/z.w " + "q" * 200
    assert truncate_at_sentence(text2, 15, slack=20) == "Intro."


# ---- 失败判据 ----

def test_cert_error_detected_for_fail_fast():
    import ssl

    import httpx

    from src.utils.http import _is_cert_error

    err = httpx.ConnectError("connect failed")
    err.__cause__ = ssl.SSLCertVerificationError("certificate verify failed: unable to get local issuer")
    assert _is_cert_error(err)                                   # 包裹在 cause 链里的证书错误
    assert _is_cert_error(Exception("[SSL: CERTIFICATE_VERIFY_FAILED] boom"))  # 消息匹配兜底
    assert not _is_cert_error(httpx.ConnectError("dns resolution failed"))     # 普通连接错误照常重试


def test_report_all_fetchers_failed():
    r = PipelineReport(fetcher_total=3, fetcher_failed=3)
    assert any("抓取源" in f for f in r.failures())


def test_report_llm_failure_rate():
    assert PipelineReport(llm_total=10, llm_failed=6).failures()
    assert not PipelineReport(llm_total=10, llm_failed=5).failures()
    assert any("全部失败" in f for f in PipelineReport(llm_total=4, llm_failed=4).failures())


def test_report_email_failed():
    r = PipelineReport(email_attempted=True, email_sent=False)
    assert any("邮件" in f for f in r.failures())
    assert not PipelineReport(email_attempted=True, email_sent=True).failures()


def test_report_zero_new_items_is_ok():
    assert PipelineReport(fetcher_total=3, fetcher_failed=1, items_fetched=5, items_new=0).failures() == []
