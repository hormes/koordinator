"""--test-email 用的示例内容夹具（覆盖三个板块），供 cli 与手工测试脚本复用。"""
from __future__ import annotations

from datetime import datetime, timezone

from src.models import (
    AnalysisResult,
    AnalyzedItem,
    ContentSource,
    DigestSection,
    RawItem,
    SourceType,
)


def sample_items() -> list[AnalyzedItem]:
    """构造几条示例内容，用于验证邮件渲染与投递。"""
    now = datetime.now(timezone.utc)

    def mk(st, sec, url, title, cat):
        return AnalyzedItem(
            item=RawItem(
                source_type=st, source_name="测试源", title=title, url=url,
                published_at=now, native_summary="示例摘要", content_source=ContentSource.NATIVE,
            ),
            relevance_score=9,
            analysis=AnalysisResult(
                title=title, category=cat,
                one_sentence_takeaway="这是一封 AI Infra Digest 邮件发送测试。",
                key_innovations=["测试要点 A", "测试要点 B"],
                infra_impact="用于验证邮件模板渲染与投递链路。",
            ),
            section=sec,
        )

    return [
        mk(SourceType.GITHUB, DigestSection.PROJECTS, "https://github.com/vllm-project/vllm", "vLLM（测试项目）", "Inference/Serving"),
        mk(SourceType.ARXIV, DigestSection.PAPERS, "https://arxiv.org/abs/0000.00000", "测试论文", "Distributed Training"),
        mk(SourceType.RSS, DigestSection.BLOGS, "https://example.com/post", "测试博客", "K8s Scheduling"),
    ]
