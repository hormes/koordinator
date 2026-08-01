"""LLM 后端工厂：按配置构造单后端或多后端池。"""
from __future__ import annotations

import os

from src.config import AppConfig
from src.processors.llm.base import LLMClient
from src.processors.llm.pool import Backend, MultiLLMClient

_DEFAULT_MODELS = {
    "deepseek": "deepseek-chat",
    "openai": "gpt-4.1",
    "claude": "claude-opus-4-8",
    "gemini": "gemini-2.0-flash",
}

# 需要显式 base_url 的 provider（缺失即报错，不在代码里硬编码默认端点）
_NEEDS_BASE_URL = {"gemini", "deepseek"}


def _clean_key(api_key: str, provider: str) -> str:
    """去掉首尾空白；若仍含非 ASCII 字符（复制粘贴常见问题）给出明确报错。"""
    key = (api_key or "").strip()
    for i, ch in enumerate(key):
        if ord(ch) > 127:
            raise ValueError(
                f"{provider} API key 含非 ASCII 字符（位置 {i}: {ch!r}，如全角空格/零宽字符/中文标点）。"
                "请从控制台重新复制纯净的 key 到 .env。"
            )
    return key


def _build_single_client(provider: str, model: str, base_url: str,
                         api_key: str, max_retries: int) -> LLMClient:
    """按 provider 构造单个底层客户端。"""
    provider = provider.lower()
    model = model or _DEFAULT_MODELS.get(provider, "")
    if provider in _NEEDS_BASE_URL and not base_url:
        raise ValueError(
            f"provider={provider} 需要 base_url，请在配置的 llm.base_url / backends[].base_url 填写"
            "（或设置环境变量 LLM_BASE_URL）。"
        )
    if provider == "claude":
        from src.processors.llm.claude import ClaudeClient

        return ClaudeClient(api_key=_clean_key(api_key, provider), model=model, max_retries=max_retries)

    from src.processors.llm.openai_compatible import OpenAICompatibleClient

    return OpenAICompatibleClient(
        api_key=_clean_key(api_key, provider), model=model, base_url=base_url,
        supports_json_schema=(provider == "openai"), max_retries=max_retries,
    )


def _resolve_single_key(cfg: AppConfig, provider: str) -> str:
    """单后端模式下按 provider 从 env 取 key。"""
    env = cfg.env
    if provider == "claude":
        return env.anthropic_api_key or env.llm_api_key
    if provider == "openai":
        return env.openai_api_key or env.llm_api_key
    if provider == "gemini":
        return env.gemini_api_key or env.llm_api_key
    return env.llm_api_key


def build_llm_client(cfg: AppConfig) -> MultiLLMClient:
    """构造 LLM 客户端（统一返回后端池）。

    - 配置了 llm.backends 列表 → 多后端池（轮询 + 每后端限流 + 429 冷却转移）。
    - 否则 → 由 env/llm 块合成单后端（env 的 LLM_* 覆盖 sources.yaml 的 llm 块）。
    API key 只从环境变量读取；backends 里用 api_key_env 指定读哪个环境变量。
    """
    env = cfg.env
    max_retries = cfg.retry.llm_max_retries
    default_rpm = cfg.concurrency.llm_rpm

    backends: list[Backend] = []
    if cfg.llm.backends:
        for i, b in enumerate(cfg.llm.backends):
            provider = (b.provider or "gemini").lower()
            model = b.model or _DEFAULT_MODELS.get(provider, "")
            api_key = os.getenv(b.api_key_env, "") if b.api_key_env else env.llm_api_key
            rpm = b.rpm if b.rpm is not None else default_rpm
            client = _build_single_client(provider, model, b.base_url, api_key, max_retries)
            backends.append(Backend(name=f"{provider}:{model}#{i}", client=client, rpm=rpm))
    else:
        provider = (env.llm_provider or cfg.llm.provider or "gemini").lower()
        model = env.llm_model or cfg.llm.model or _DEFAULT_MODELS.get(provider, "")
        base_url = env.llm_base_url or cfg.llm.base_url
        api_key = _resolve_single_key(cfg, provider)
        client = _build_single_client(provider, model, base_url, api_key, max_retries)
        backends.append(Backend(name=f"{provider}:{model}", client=client, rpm=default_rpm))

    return MultiLLMClient(backends, cooldown=cfg.retry.backend_cooldown)
