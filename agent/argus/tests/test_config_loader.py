"""config_loader：YAML+env 装配 与 warn_missing 提示逻辑 单测。"""
from __future__ import annotations

import logging
from pathlib import Path

import pytest
from pydantic import ValidationError

from src.config import AppConfig, EnvConfig
from src.utils.config_loader import load_config, warn_missing


@pytest.fixture()
def config_dir(tmp_path: Path, monkeypatch) -> Path:
    """临时配置目录 + 隔离 .env 加载与相关环境变量。"""
    monkeypatch.setattr("src.utils.config_loader.load_dotenv", lambda *a, **k: None)
    for var in ("LLM_PROVIDER", "LLM_MODEL", "EMAIL_TO", "SMTP_HOST", "MAIL_PROVIDER"):
        monkeypatch.delenv(var, raising=False)
    (tmp_path / "prompts.yaml").write_text("analyze_system: 打分提示词\n", encoding="utf-8")
    return tmp_path


def _write_sources(config_dir: Path, content: str) -> None:
    (config_dir / "sources.yaml").write_text(content, encoding="utf-8")


def test_load_config_merges_yaml_and_env(config_dir, monkeypatch):
    _write_sources(config_dir, (
        "window_hours: 48\n"
        "retry: {attempts: 5, backoff: 2.0}\n"
        "rss:\n"
        "  - {name: blog, url: https://x/feed}\n"
        "llm: {provider: deepseek, base_url: https://api.deepseek.com}\n"
    ))
    monkeypatch.setenv("LLM_PROVIDER", " DeepSeek ")   # 应 strip + lower
    monkeypatch.setenv("EMAIL_TO", "a@x.com, b@y.com,")  # 逗号分隔 + 去空项

    cfg = load_config(config_dir)
    assert cfg.window_hours == 48
    assert cfg.retry.attempts == 5 and cfg.retry.backoff == 2.0
    assert cfg.rss[0]["name"] == "blog"
    assert cfg.llm.provider == "deepseek"
    assert cfg.env.llm_provider == "deepseek"
    assert cfg.env.email_to == ["a@x.com", "b@y.com"]
    assert cfg.prompts["analyze_system"] == "打分提示词"


def test_load_config_empty_yaml_uses_defaults(config_dir):
    _write_sources(config_dir, "")  # 空文件 → {} → 全默认
    cfg = load_config(config_dir)
    assert cfg.window_hours == 24
    assert cfg.retry.attempts == 3
    assert cfg.rss == []


def test_load_config_rejects_bad_types(config_dir):
    _write_sources(config_dir, "retry: {attempts: not-a-number}\n")
    with pytest.raises(ValidationError):
        load_config(config_dir)


# ---- warn_missing ----

def _cfg(**env_kw) -> AppConfig:
    return AppConfig(root=Path("/tmp"), env=EnvConfig(**env_kw))


def _warnings(cfg: AppConfig, caplog) -> str:
    with caplog.at_level(logging.WARNING, logger="ai-infra-digest"):
        warn_missing(cfg)
    return caplog.text


def test_warn_missing_all_credentials(caplog):
    text = _warnings(_cfg(), caplog)
    assert "LLM API key" in text
    assert "GITHUB_TOKEN" in text
    assert "RESEND_API_KEY" in text  # 无 host → 默认 resend 一路
    assert "EMAIL_TO" in text


def test_warn_missing_smtp_credentials(caplog):
    text = _warnings(_cfg(smtp_host="smtp.x.com"), caplog)
    assert "SMTP_USER" in text
    assert "RESEND_API_KEY" not in text  # 只检查当前生效的 provider


def test_warn_missing_quiet_when_configured(caplog):
    cfg = _cfg(llm_api_key="k", github_token="t",
               resend_api_key="re", email_to=["a@x.com"])
    text = _warnings(cfg, caplog)
    assert text == ""
