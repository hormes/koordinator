"""强类型应用配置 —— sources.yaml + prompts.yaml + 环境变量的统一模型。

由 src/utils/config_loader.load_config() 组装并校验；加载失败即启动失败。
所有默认值只在此定义一处，杜绝散落在各调用点的不一致。
"""
from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field


class RetryConfig(BaseModel):
    attempts: int = 3            # 额外重试次数（总尝试 = attempts + 1）
    backoff: float = 1.5         # 指数退避底数
    llm_max_retries: int = 10    # 传给 openai/anthropic SDK 的内置重试
    backend_cooldown: float = 20.0  # LLM 后端池限流冷却秒数


class ConcurrencyConfig(BaseModel):
    jina: int = 8
    llm: int = 5
    llm_rpm: int = 0             # 每后端默认 RPM（0=不限速）


class LLMBackendConfig(BaseModel):
    provider: str = "gemini"
    model: str = ""
    base_url: str = ""
    api_key_env: str = ""        # 从哪个环境变量读 key
    rpm: int | None = None       # None → 用 concurrency.llm_rpm


class LLMConfig(BaseModel):
    provider: str = "gemini"
    model: str = ""
    base_url: str = ""
    backends: list[LLMBackendConfig] = Field(default_factory=list)


class MailConfig(BaseModel):
    provider: str = ""           # smtp | resend | ""（按 host 推断）
    host: str = ""
    port: int = 465


class AnalyzerConfig(BaseModel):
    min_score: int = 7           # 进入简报的最低相关性分
    max_llm_chars: int = 8000    # 送给 LLM 的正文长度上限


class ArchaeologyConfig(BaseModel):
    """「考古回顾」板块：从 catalog 随机采样候选，由 LLM 结合当日内容选出旧文推荐。"""

    enabled: bool = True
    daily_count: int = 2                 # 每天推荐条数
    sample_size: int = 100               # 随机抽给 LLM 的候选标题数
    repeat_cooldown_days: int = 14       # 同一篇的推荐冷却期（2 周内不重复）


class EnvConfig(BaseModel):
    """环境变量里的凭证与运行参数（.env / CI Secrets）。"""

    llm_provider: str = ""
    llm_api_key: str = ""
    llm_model: str = ""
    llm_base_url: str = ""
    anthropic_api_key: str = ""
    openai_api_key: str = ""
    gemini_api_key: str = ""
    github_token: str = ""
    jina_api_key: str = ""
    mail_provider: str = ""
    resend_api_key: str = ""
    smtp_host: str = ""
    smtp_port: str = ""
    smtp_user: str = ""
    smtp_password: str = ""
    email_from: str = ""
    email_to: list[str] = Field(default_factory=list)


class AppConfig(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    root: Path
    window_hours: int = 24

    # 源配置：结构松散（fetcher 各自解释），保留 dict
    arxiv: dict = Field(default_factory=dict)
    github: dict = Field(default_factory=dict)
    rss: list[dict] = Field(default_factory=list)

    retry: RetryConfig = Field(default_factory=RetryConfig)
    concurrency: ConcurrencyConfig = Field(default_factory=ConcurrencyConfig)
    llm: LLMConfig = Field(default_factory=LLMConfig)
    mail: MailConfig = Field(default_factory=MailConfig)
    analyzer: AnalyzerConfig = Field(default_factory=AnalyzerConfig)
    archaeology: ArchaeologyConfig = Field(default_factory=ArchaeologyConfig)
    env: EnvConfig = Field(default_factory=EnvConfig)

    prompts: dict = Field(default_factory=dict)
