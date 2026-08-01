"""考古选文：从 catalog 候选中由 LLM 结合当日简报选出旧文推荐。

纯选文逻辑（组 prompt / 调 LLM / 校验 url），不做 IO 编排——Jina 提取与
AnalyzedItem 组装在 pipeline 中完成，便于单测 mock LLMClient。
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from src.models import AnalyzedItem
from src.processors.llm.base import LLMClient
from src.processors.llm.schemas import ARCHAEOLOGY_SCHEMA
from src.utils.text import truncate_at_sentence

log = logging.getLogger("ai-infra-digest")

# 每条候选在 prompt 里展示的摘要长度（句子边界截断；100 条候选 ≈ 25KB，控制 token 成本）
_PROMPT_SUMMARY_CHARS = 200


def build_user_prompt(today: list[AnalyzedItem], candidates: list[dict], count: int) -> str:
    """组装选文的 user 消息：当日简报摘要（可为空）+ 候选旧文列表。"""
    lines = [f"Select EXACTLY {count} posts.", "", "== TODAY'S DIGEST =="]
    if today:
        for a in today:
            lines.append(f"- [{a.analysis.category}] {a.analysis.title}: {a.analysis.one_sentence_takeaway}")
    else:
        lines.append("(empty — no fresh items today)")

    lines += ["", "== CANDIDATES =="]
    for i, e in enumerate(candidates, 1):
        pub = (e.get("published_at") or "")[:10]
        lines.append(f"{i}. [{e.get('source_name', '')}] {e.get('title', '')} ({pub}) {e.get('url', '')}")
        summary = truncate_at_sentence(e.get("summary") or "", _PROMPT_SUMMARY_CHARS, slack=60)
        if summary:
            lines.append(f"   {summary}")
    return "\n".join(lines)


async def select_picks(
    client: LLMClient,
    system_prompt: str,
    today: list[AnalyzedItem],
    candidates: list[dict],
    count: int,
) -> list[tuple[dict, str]]:
    """调 LLM 选文，返回 [(候选条目, 推荐理由)]。

    防幻觉：url 必须能在候选集中精确匹配，否则丢弃该条；结果截断到 count。
    """
    if not candidates or count <= 0:
        return []
    user = build_user_prompt(today, candidates, count)
    data = await client.complete_json(system_prompt, user, ARCHAEOLOGY_SCHEMA, "archive_picks")

    by_url = {e["url"]: e for e in candidates}
    picks: list[tuple[dict, str]] = []
    seen: set[str] = set()
    for p in data.get("picks", []):
        url = str(p.get("url", "")).strip()
        entry = by_url.get(url)
        if entry is None:
            log.warning("考古选文：LLM 返回的 url 不在候选集，丢弃: %s", url[:80])
            continue
        if url in seen:
            continue
        seen.add(url)
        picks.append((entry, str(p.get("reason", ""))))
        if len(picks) >= count:
            break
    return picks


def parse_published(entry: dict) -> datetime:
    """候选条目的发表时间；缺失/非法时兜底为当前时间。"""
    try:
        dt = datetime.fromisoformat(entry.get("published_at") or "")
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except (ValueError, TypeError):
        return datetime.now(timezone.utc)
