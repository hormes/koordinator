"""LLM 工厂：key 清洗 / provider 分派 / 单后端与多后端池构造 单测。

只构造客户端不发请求（SDK 构造本身离线），验证装配逻辑。
"""
from __future__ import annotations

from pathlib import Path

import pytest

from src.config import AppConfig, EnvConfig, LLMBackendConfig
from src.processors.llm.claude import ClaudeClient
from src.processors.llm.factory import _clean_key, _resolve_single_key, build_llm_client
from src.processors.llm.openai_compatible import OpenAICompatibleClient


def _cfg(env: EnvConfig | None = None, **kw) -> AppConfig:
    return AppConfig(root=Path("/tmp"), env=env or EnvConfig(), **kw)


# ---- key 清洗 ----

def test_clean_key_strips_whitespace():
    assert _clean_key("  sk-abc \n", "openai") == "sk-abc"


def test_clean_key_rejects_non_ascii():
    with pytest.raises(ValueError, match="非 ASCII"):
        _clean_key("sk-abc\u3000def", "gemini")  # 全角空格是复制粘贴常见问题


# ---- provider → env key 解析 ----

def test_resolve_single_key_per_provider():
    env = EnvConfig(anthropic_api_key="ak", openai_api_key="ok",
                    gemini_api_key="gk", llm_api_key="lk")
    cfg = _cfg(env)
    assert _resolve_single_key(cfg, "claude") == "ak"
    assert _resolve_single_key(cfg, "openai") == "ok"
    assert _resolve_single_key(cfg, "gemini") == "gk"
    assert _resolve_single_key(cfg, "deepseek") == "lk"  # 其余 provider 用通用 key


def test_resolve_single_key_falls_back_to_generic():
    cfg = _cfg(EnvConfig(llm_api_key="lk"))
    assert _resolve_single_key(cfg, "claude") == "lk"


# ---- 单后端构造 ----

def test_build_single_openai_backend():
    cfg = _cfg(EnvConfig(llm_provider="openai", openai_api_key="sk-test"))
    pool = build_llm_client(cfg)
    assert len(pool.backends) == 1
    b = pool.backends[0]
    assert b.name == "openai:gpt-4.1"  # 默认模型
    assert isinstance(b.client, OpenAICompatibleClient)
    assert b.client.supports_json_schema is True


def test_build_single_deepseek_requires_base_url():
    cfg = _cfg(EnvConfig(llm_provider="deepseek", llm_api_key="sk-test"))
    with pytest.raises(ValueError, match="base_url"):
        build_llm_client(cfg)


def test_build_single_deepseek_with_base_url():
    cfg = _cfg(EnvConfig(llm_provider="deepseek", llm_api_key="sk-test",
                         llm_base_url="https://api.deepseek.com"))
    b = build_llm_client(cfg).backends[0]
    assert b.name == "deepseek:deepseek-chat"
    assert b.client.supports_json_schema is False  # DeepSeek 走 json_object


def test_build_single_claude_backend():
    cfg = _cfg(EnvConfig(llm_provider="claude", anthropic_api_key="sk-ant",
                         llm_model="claude-test-1"))
    b = build_llm_client(cfg).backends[0]
    assert isinstance(b.client, ClaudeClient)
    assert b.client.model == "claude-test-1"  # env 覆盖默认模型


# ---- 多后端池构造 ----

def test_build_backend_pool(monkeypatch):
    monkeypatch.setenv("TEST_FACTORY_KEY", "sk-from-env")
    cfg = _cfg(
        EnvConfig(llm_api_key="sk-fallback"),
        llm={"backends": [
            {"provider": "openai", "api_key_env": "TEST_FACTORY_KEY", "rpm": 5},
            {"provider": "deepseek", "base_url": "https://api.deepseek.com"},
        ]},
    )
    pool = build_llm_client(cfg)
    assert [b.name for b in pool.backends] == ["openai:gpt-4.1#0", "deepseek:deepseek-chat#1"]
    assert pool.backends[0].limiter.min_interval == 12.0  # rpm=5 → 每 12s 一次
    assert pool.backends[1].limiter.min_interval == 0.0   # 未配 rpm → 默认不限速
    assert pool.cooldown == cfg.retry.backend_cooldown


def test_backend_config_model_defaults():
    b = LLMBackendConfig()
    assert b.provider == "gemini" and b.rpm is None
