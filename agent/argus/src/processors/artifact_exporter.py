"""本地知识库归档：digest.md、raw_data.json、博客全文 md、论文摘要 md。

不下载论文 PDF——arXiv 是永久档案，pdf_url 保留在 raw_data.json 与 papers md 中，
想读原文点链接即可（决策见 docs/plan-0801-artifacts-retention.md）。
"""
from __future__ import annotations

import json
import logging
from datetime import date
from pathlib import Path

from src.models import AnalyzedItem, ContentSource, DigestSection, SourceType
from src.utils.text import sanitize_filename, url_hash

log = logging.getLogger("ai-infra-digest")


def load_archived_items(artifacts_root: Path, day: str) -> list[AnalyzedItem]:
    """从 artifacts/<day>/raw_data.json 重建 AnalyzedItem 列表（供邮件补发）。

    文件缺失/损坏时抛出（OSError / ValueError），由调用方决定降级策略。
    """
    path = Path(artifacts_root) / day / "raw_data.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    return [AnalyzedItem.model_validate(e) for e in data]


class ArtifactExporter:
    def __init__(self, root: Path = Path("artifacts")):
        self.root = Path(root)

    def export(self, day: date, items: list[AnalyzedItem]) -> Path:
        day_dir = self.root / day.isoformat()
        blogs_dir = day_dir / "blogs"
        papers_dir = day_dir / "papers"
        for d in (day_dir, blogs_dir, papers_dir):
            d.mkdir(parents=True, exist_ok=True)

        # 1. 汇总 markdown
        (day_dir / "digest.md").write_text(self._render_digest(day, items), encoding="utf-8")

        # 2. 结构化 JSON（含 full_content 的权威快照，供 RAG/回归/重放）
        (day_dir / "raw_data.json").write_text(
            json.dumps([a.model_dump(mode="json") for a in items], ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        # 3. 每条内容一个人类可读 markdown：论文存摘要+分析，其余存全文
        for a in items:
            if a.item.source_type == SourceType.ARXIV:
                self._write_paper_md(papers_dir, a)
            else:
                self._write_blog_md(blogs_dir, a)

        log.info("归档完成: %s (%d 条)", day_dir, len(items))
        return day_dir

    def _write_blog_md(self, blogs_dir: Path, a: AnalyzedItem) -> None:
        """博客 markdown：Jina 成功即全文，失败则为原生摘要。"""
        body = a.item.full_content or a.item.native_summary
        if not body.strip():
            return
        kind = "Jina 全文" if a.item.content_source == ContentSource.JINA else "原生摘要（Jina 未取到全文）"
        # 文件名用抓取到的确定性标题（LLM 标题跨 run 不稳定，会产生重复归档）
        name = self._dedup_name(blogs_dir, a.item.title, a.item.url, "md")
        (blogs_dir / f"{name}.md").write_text(
            f"# {a.item.title}\n\n"
            f"- 来源: {a.item.source_name}\n"
            f"- 链接: <{a.item.url}>\n"
            f"- 内容类型: {kind}\n\n"
            f"---\n\n{body}",
            encoding="utf-8",
        )

    def _write_paper_md(self, papers_dir: Path, a: AnalyzedItem) -> None:
        """论文 markdown：摘要 + LLM 分析（不落 PDF，原文走 pdf_url）。"""
        it, an = a.item, a.analysis
        lines = [
            f"# {it.title}",
            "",
            f"- 来源: {it.source_name}",
            f"- 链接: <{it.url}>",
        ]
        if it.pdf_url:
            lines.append(f"- PDF: <{it.pdf_url}>")
        authors = it.extra.get("authors") or []
        if authors:
            lines.append(f"- 作者: {', '.join(str(x) for x in authors)}")
        lines += [
            f"- 分类: {an.category}  ·  score {a.relevance_score}/10",
            "",
            "## 摘要",
            "",
            it.native_summary or "（无）",
            "",
            "## LLM 分析",
            "",
            f"> {an.one_sentence_takeaway}",
        ]
        if an.key_innovations:
            lines += ["", "**关键创新**:"] + [f"- {k}" for k in an.key_innovations]
        if an.infra_impact:
            lines += ["", f"**Infra 影响**: {an.infra_impact}"]
        name = self._dedup_name(papers_dir, it.title, it.url, "md")
        (papers_dir / f"{name}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    def _dedup_name(self, dir_: Path, title: str, url: str, ext: str) -> str:
        """生成确定性文件名，并清理同 URL hash 的旧文件（重跑/改名产生的重复归档）。"""
        name = sanitize_filename(title, url)
        digest = url_hash(url)
        for old in dir_.glob(f"*-{digest}.{ext}"):
            if old.stem != name:
                old.unlink(missing_ok=True)
        return name

    def _render_digest(self, day: date, items: list[AnalyzedItem]) -> str:
        lines = [f"# AI Infra Digest · {day.isoformat()}", "", f"今日精选 {len(items)} 条。", ""]
        for section in DigestSection:
            group = [a for a in items if a.section == section]
            if not group:
                continue
            lines.append(f"## {section.display_title}")
            lines.append("")
            for a in group:
                an = a.analysis
                lines.append(f"### [{an.title}]({a.link})  ·  score {a.relevance_score}/10")
                lines.append(f"**分类**: {an.category}")
                lines.append("")
                lines.append(f"> {an.one_sentence_takeaway}")
                lines.append("")
                if an.key_innovations:
                    lines.append("**关键创新**:")
                    lines.extend(f"- {k}" for k in an.key_innovations)
                    lines.append("")
                if an.infra_impact:
                    lines.append(f"**Infra 影响**: {an.infra_impact}")
                    lines.append("")
        return "\n".join(lines)
