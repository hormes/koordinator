"""ArtifactExporter 单测：归档文件名确定性、同 hash 清理、论文摘要 md 生成。"""
from __future__ import annotations

from datetime import date, datetime, timezone

from src.models import AnalysisResult, AnalyzedItem, RawItem, SourceType
from src.processors.artifact_exporter import ArtifactExporter
from src.utils.text import url_hash

NOW = datetime.now(timezone.utc)
URL = "https://blog.example.com/post-1"
DAY = date(2026, 8, 1)


def _analyzed(llm_title: str) -> AnalyzedItem:
    it = RawItem(source_type=SourceType.RSS, source_name="Blog", title="Stable Fetch Title",
                 url=URL, published_at=NOW, native_summary="body text")
    return AnalyzedItem(item=it, relevance_score=8, section=it.section,
                        analysis=AnalysisResult(title=llm_title, category="Other",
                                                one_sentence_takeaway="x"))


def _paper() -> AnalyzedItem:
    it = RawItem(source_type=SourceType.ARXIV, source_name="arXiv cs.DC",
                 title="Great Paper", url="https://arxiv.org/abs/2401.00001",
                 published_at=NOW, native_summary="the abstract text",
                 pdf_url="https://arxiv.org/pdf/2401.00001", arxiv_id="2401.00001",
                 extra={"authors": ["Alice", "Bob"]})
    return AnalyzedItem(item=it, relevance_score=9, section=it.section,
                        analysis=AnalysisResult(title="Great Paper", category="Distributed Training",
                                                one_sentence_takeaway="key insight",
                                                key_innovations=["innovation A"],
                                                infra_impact="big impact"))


def test_blog_filename_uses_fetch_title_not_llm_title(tmp_path):
    ArtifactExporter(tmp_path).export(DAY, [_analyzed("LLM Generated Fancy Title")])
    files = list((tmp_path / "2026-08-01" / "blogs").glob("*.md"))
    assert len(files) == 1
    assert files[0].name.startswith("Stable_Fetch_Title")
    assert files[0].stem.endswith("-" + url_hash(URL))


def test_rerun_cleans_stale_same_hash_files(tmp_path):
    blogs = tmp_path / "2026-08-01" / "blogs"
    blogs.mkdir(parents=True)
    # 模拟旧版本用 LLM 标题写出的重复归档（同 URL hash、不同名字）
    stale = blogs / f"Old_LLM_Title-{url_hash(URL)}.md"
    stale.write_text("stale", encoding="utf-8")
    other = blogs / "Unrelated_Post-deadbeef.md"
    other.write_text("keep", encoding="utf-8")

    ArtifactExporter(tmp_path).export(DAY, [_analyzed("Whatever")])

    names = sorted(p.name for p in blogs.glob("*.md"))
    assert stale.name not in names            # 同 hash 旧文件被清理
    assert "Unrelated_Post-deadbeef.md" in names  # 无关文件不受影响
    assert any(n.startswith("Stable_Fetch_Title") for n in names)


def test_rerun_is_idempotent(tmp_path):
    ArtifactExporter(tmp_path).export(DAY, [_analyzed("Title Run 1")])
    ArtifactExporter(tmp_path).export(DAY, [_analyzed("Title Run 2")])  # LLM 标题变了，抓取标题没变
    files = list((tmp_path / "2026-08-01" / "blogs").glob("*.md"))
    assert len(files) == 1


def test_paper_exports_summary_md_and_no_pdf(tmp_path):
    ArtifactExporter(tmp_path).export(DAY, [_paper()])
    papers = tmp_path / "2026-08-01" / "papers"
    mds = list(papers.glob("*.md"))
    assert len(mds) == 1 and mds[0].name.startswith("Great_Paper")
    assert list(papers.glob("*.pdf")) == []   # 不再落 PDF

    body = mds[0].read_text(encoding="utf-8")
    assert "https://arxiv.org/pdf/2401.00001" in body   # pdf_url 保留为链接
    assert "Alice, Bob" in body
    assert "the abstract text" in body
    assert "key insight" in body and "innovation A" in body and "big impact" in body
    assert "score 9/10" in body

    # 论文不应出现在 blogs 目录
    assert list((tmp_path / "2026-08-01" / "blogs").glob("*.md")) == []
