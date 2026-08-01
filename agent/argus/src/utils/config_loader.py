"""配置加载：合并 YAML 源配置、提示词与环境变量，产出强类型 AppConfig。"""
from __future__ import annotations

import logging
import os
from pathlib import Path

import yaml
from dotenv import load_dotenv

from src.config import AppConfig, EnvConfig

log = logging.getLogger("ai-infra-digest")

_ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = _ROOT / "config"


def _load_yaml(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def _load_env() -> EnvConfig:
    return EnvConfig(
        llm_provider=os.getenv("LLM_PROVIDER", "").strip().lower(),
        llm_api_key=os.getenv("LLM_API_KEY", ""),
        llm_model=os.getenv("LLM_MODEL", ""),
        llm_base_url=os.getenv("LLM_BASE_URL", ""),
        anthropic_api_key=os.getenv("ANTHROPIC_API_KEY", ""),
        openai_api_key=os.getenv("OPENAI_API_KEY", ""),
        gemini_api_key=os.getenv("GEMINI_API_KEY", ""),
        github_token=os.getenv("GITHUB_TOKEN", ""),
        jina_api_key=os.getenv("JINA_API_KEY", ""),
        mail_provider=os.getenv("MAIL_PROVIDER", "").strip().lower(),
        resend_api_key=os.getenv("RESEND_API_KEY", ""),
        smtp_host=os.getenv("SMTP_HOST", ""),
        smtp_port=os.getenv("SMTP_PORT", ""),
        smtp_user=os.getenv("SMTP_USER", ""),
        smtp_password=os.getenv("SMTP_PASSWORD", ""),
        email_from=os.getenv("EMAIL_FROM", ""),
        email_to=[e.strip() for e in os.getenv("EMAIL_TO", "").split(",") if e.strip()],
    )


def load_config(config_dir: Path | None = None) -> AppConfig:
    """加载并校验配置。yaml 类型/结构非法时直接抛 ValidationError（启动即失败）。"""
    load_dotenv(_ROOT / ".env")
    cdir = config_dir or CONFIG_DIR

    sources = _load_yaml(cdir / "sources.yaml")
    prompts = _load_yaml(cdir / "prompts.yaml")

    return AppConfig.model_validate(
        {
            "root": _ROOT,
            "window_hours": sources.get("window_hours", 24),
            "arxiv": sources.get("arxiv", {}),
            "github": sources.get("github", {}),
            "rss": sources.get("rss", []),
            "retry": sources.get("retry", {}),
            "concurrency": sources.get("concurrency", {}),
            "llm": sources.get("llm", {}),
            "mail": sources.get("mail", {}),
            "analyzer": sources.get("analyzer", {}),
            "archaeology": sources.get("archaeology", {}),
            "env": _load_env(),
            "prompts": prompts,
        }
    )


def warn_missing(cfg: AppConfig) -> None:
    """对缺失的可选凭证给出提示（不抛异常，便于本地跑局部流程）。

    邮件 provider 同时看 env 和 sources.yaml 的 mail 块，只检查当前生效的那一路。
    """
    env = cfg.env

    # LLM：常见 key 有任意一个即可（多后端池用 api_key_env 自定义名时可能仍提示，可忽略）
    if not (env.llm_api_key or env.gemini_api_key
            or env.anthropic_api_key or env.openai_api_key):
        log.warning("缺少 LLM API key（LLM_API_KEY / GEMINI_API_KEY / ...），LLM 分析会失败。")

    if not env.github_token:
        log.warning("缺少 GITHUB_TOKEN，GitHub 抓取将走匿名（速率低、可能被限流）。")

    # 邮件 provider：env 优先，其次 yaml；都没有则按是否配了 host 猜
    host = env.smtp_host or cfg.mail.host
    provider = (env.mail_provider or cfg.mail.provider
                or ("smtp" if host else "resend")).lower()
    if provider == "smtp":
        if not (env.smtp_user and env.smtp_password):
            log.warning("缺少 SMTP_USER/SMTP_PASSWORD，邮件发送将被跳过。")
    elif not env.resend_api_key:
        log.warning("缺少 RESEND_API_KEY，邮件发送将被跳过。")

    if not env.email_to:
        log.warning("缺少 EMAIL_TO，邮件发送将被跳过。")
