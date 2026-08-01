"""全流程 Pydantic 数据模型 —— 各模块共享的领域契约。

依赖方向：fetchers / processors / delivery 均只依赖本模块，不互相依赖。
"""
from __future__ import annotations

from datetime import datetime
from enum import Enum

from pydantic import BaseModel, Field


class SourceType(str, Enum):
    GITHUB = "github"
    ARXIV = "arxiv"
    RSS = "rss"


class ContentSource(str, Enum):
    JINA = "jina"      # 通过 Jina Reader 拿到的全文
    NATIVE = "native"  # 降级使用的 RSS/arXiv 原生摘要


class DigestSection(str, Enum):
    PROJECTS = "projects"          # GitHub 开源项目与 Release
    PAPERS = "papers"              # arXiv 硬核论文
    BLOGS = "blogs"                # 巨头与社区工程博客
    ARCHAEOLOGY = "archaeology"    # 考古回顾：从 catalog 选出的经典旧文

    @property
    def display_title(self) -> str:
        """板块中文标题（邮件与归档共用的单一来源）。"""
        return _SECTION_TITLES[self]


_SECTION_TITLES = {
    DigestSection.PROJECTS: "开源项目与 Release 动态",
    DigestSection.PAPERS: "硬核 SysML 论文精选",
    DigestSection.BLOGS: "巨头与社区工程博客",
    DigestSection.ARCHAEOLOGY: "考古回顾 · 经典旧文",
}

# SourceType → DigestSection 的领域映射
_SECTION_BY_SOURCE = {
    SourceType.GITHUB: DigestSection.PROJECTS,
    SourceType.ARXIV: DigestSection.PAPERS,
    SourceType.RSS: DigestSection.BLOGS,
}


# ---- Stage 0：每个 Fetcher 产出 ----
class RawItem(BaseModel):
    source_type: SourceType
    source_name: str                       # "NVIDIA Tech" | "vllm-project/vllm" | "arXiv cs.DC"
    title: str
    url: str                               # 规范链接（去重主键）
    published_at: datetime                 # 归一化为 tz-aware UTC
    native_summary: str = ""               # RSS summary / arXiv abstract / GH release body（已清洗）

    # 由 jina_extractor 填充
    full_content: str = ""
    content_source: ContentSource = ContentSource.NATIVE

    # 源特有字段（不参与去重主键）
    pdf_url: str | None = None             # 仅 arXiv
    arxiv_id: str | None = None            # 无版本号，用于 arXiv 去重
    extra: dict = Field(default_factory=dict)  # GH stars / release tag / authors 等

    @property
    def section(self) -> DigestSection:
        """所属简报板块，由来源类型决定。"""
        return _SECTION_BY_SOURCE[self.source_type]

    def llm_text(self, limit: int = 8000) -> str:
        """交给 LLM 的正文，长度受限（limit 来自 analyzer 配置）。"""
        return (self.full_content or self.native_summary)[:limit]

    @property
    def dedup_key(self) -> str:
        """去重键：arXiv 用无版本号 id，其余用 URL。"""
        return f"arxiv:{self.arxiv_id}" if self.arxiv_id else self.url


# ---- LLM 分析返回（单次调用，打分+提炼合并；无 link，防幻觉）----
class AnalysisResult(BaseModel):
    title: str
    category: str  # 见 prompts.yaml 的枚举取值
    one_sentence_takeaway: str
    key_innovations: list[str] = Field(default_factory=list)
    infra_impact: str = ""


# ---- 最终流水线对象 ----
class AnalyzedItem(BaseModel):
    item: RawItem
    relevance_score: int
    analysis: AnalysisResult
    section: DigestSection

    @property
    def link(self) -> str:
        """链接始终取自抓取到的 RawItem，绝不由 LLM 生成。"""
        return self.item.url
