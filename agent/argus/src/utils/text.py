"""文本处理工具。"""
from __future__ import annotations

import hashlib
import re

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_UNSAFE_RE = re.compile(r"[^\w\-.]+")
# 句末：CJK 句读直接算；英文 .!? 需后接空白或文末（避免把 URL/缩写里的点误判为句末）
_SENTENCE_END_RE = re.compile(r"[。！？；]|[.!?;](?=\s|$)")


def truncate_at_sentence(text: str, limit: int, slack: int = 100) -> str:
    """截断到句子边界，避免把句子拦腰砍断。

    策略：① 不超 limit 原样返回；② 在 [limit, limit+slack) 内向后找第一个句末补完整句；
    ③ 找不到则回退到 limit 前最后一个句末；④ 全文无句读时硬截到 limit。
    """
    if len(text) <= limit:
        return text
    window = text[: limit + slack]
    m = _SENTENCE_END_RE.search(window, limit)  # ② 向后补完整句
    if m:
        return window[: m.end()]
    last = None
    for m in _SENTENCE_END_RE.finditer(text, 0, limit):  # ③ 回退到前一句末
        last = m
    if last:
        return text[: last.end()]
    return text[:limit]  # ④ 无句读兜底


def clean_summary(raw_html: str | None) -> str:
    """去掉 RSS 摘要里的 HTML 标签和多余空白，得到纯文本摘要。"""
    if not raw_html:
        return ""
    text = _TAG_RE.sub("", raw_html)       # 去 HTML 标签
    text = _WS_RE.sub(" ", text).strip()   # 压缩空白
    return text


def url_hash(url: str) -> str:
    """URL 的 8 位短 hash，用作归档文件名后缀（同一 URL 跨 run 稳定）。"""
    return hashlib.sha1((url or "x").encode("utf-8")).hexdigest()[:8]


def sanitize_filename(title: str, url: str = "", max_len: int = 120) -> str:
    """把标题转成安全文件名（无扩展名）。

    - 非 [\\w\\-.] 字符替换为下划线，压缩连续下划线
    - 截断到 max_len
    - 追加基于 url（或 title）的短 hash 后缀以避免同名冲突
    - 空值兜底为 hash
    """
    base = _UNSAFE_RE.sub("_", (title or "").strip()).strip("._")
    base = re.sub(r"_{2,}", "_", base)[:max_len].strip("._")
    digest = url_hash(url or title)
    if not base:
        return digest
    return f"{base}-{digest}"
