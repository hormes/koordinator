#!/usr/bin/env python3
"""邮件测试脚本：单独验证模板渲染与 Resend 发送，无需跑抓取流程。

用法：
  python scripts/test_email.py                 # 仅渲染，写出预览 HTML（不联网、不发信）
  python scripts/test_email.py --send          # 真正发送（需配好 RESEND_API_KEY/EMAIL_FROM/EMAIL_TO）
  python scripts/test_email.py --from artifacts/2026-07-28/raw_data.json   # 用真实归档数据渲染

预览文件默认写到 artifacts/_email_preview.html，可直接用浏览器打开检查排版。
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime, timezone
from pathlib import Path

# 允许从仓库根直接运行
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.delivery.mailer import Mailer  # noqa: E402
from src.models import AnalyzedItem  # noqa: E402
from src.utils.config_loader import load_config  # noqa: E402


def _sample_items() -> list[AnalyzedItem]:
    """构造覆盖三个板块的假数据，用于纯渲染测试。"""
    now = datetime.now(timezone.utc)
    raw = [
        {
            "item": {
                "source_type": "github", "source_name": "vllm-project/vllm",
                "title": "vLLM v0.9.0", "url": "https://github.com/vllm-project/vllm/releases",
                "published_at": now.isoformat(), "native_summary": "示例 release 说明。",
                "content_source": "native",
            },
            "relevance_score": 9,
            "analysis": {
                "title": "vLLM v0.9.0 发布", "category": "推理引擎",
                "one_sentence_takeaway": "这是一条用于测试邮件排版的示例摘要。",
                "key_innovations": ["示例创新点 A", "示例创新点 B"],
                "infra_impact": "示例 Infra 影响说明。",
            },
            "section": "projects",
        },
        {
            "item": {
                "source_type": "arxiv", "source_name": "arXiv cs.DC",
                "title": "示例论文标题", "url": "https://arxiv.org/abs/2607.00000",
                "published_at": now.isoformat(), "native_summary": "示例论文摘要。",
                "content_source": "native", "arxiv_id": "2607.00000",
                "pdf_url": "https://arxiv.org/pdf/2607.00000",
            },
            "relevance_score": 8,
            "analysis": {
                "title": "示例论文标题", "category": "分布式训练",
                "one_sentence_takeaway": "论文板块的一句话示例。",
                "key_innovations": ["示例方法"], "infra_impact": "",
            },
            "section": "papers",
        },
        {
            "item": {
                "source_type": "rss", "source_name": "NVIDIA Tech",
                "title": "示例博客标题", "url": "https://developer.nvidia.com/blog/",
                "published_at": now.isoformat(), "native_summary": "示例博客摘要。",
                "content_source": "jina",
            },
            "relevance_score": 7,
            "analysis": {
                "title": "示例博客标题", "category": "工程实践",
                "one_sentence_takeaway": "博客板块的一句话示例。",
                "key_innovations": [], "infra_impact": "示例影响。",
            },
            "section": "blogs",
        },
    ]
    return [AnalyzedItem.model_validate(x) for x in raw]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--send", action="store_true", help="真正调用 Resend 发送（默认只渲染预览）")
    ap.add_argument("--from", dest="src", default="", help="用某个 raw_data.json 的真实数据渲染")
    ap.add_argument("--out", default="artifacts/_email_preview.html", help="预览 HTML 输出路径")
    args = ap.parse_args()

    cfg = load_config()
    env = cfg.env

    if args.src:
        data = json.loads(Path(args.src).read_text(encoding="utf-8"))
        items = [AnalyzedItem.model_validate(x) for x in data]
        print(f"载入真实数据 {len(items)} 条：{args.src}")
    else:
        items = _sample_items()
        print(f"使用内置示例数据 {len(items)} 条（覆盖 projects/papers/blogs 三板块）")

    mailer = Mailer.from_cfg(cfg, cfg.root / "templates")

    today = date.today()
    html = mailer.render(today, items)  # 渲染这一步不联网，先验证模板/数据没问题

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    print(f"✅ 渲染成功，预览已写入：{out}  （{len(html)} 字符）")

    if not args.send:
        print("（未加 --send，仅渲染。用浏览器打开上面的文件检查排版；确认无误后加 --send 真正发送。）")
        return 0

    # 真正发送前的前置检查，给出明确原因
    if mailer.provider == "resend" and not env.resend_api_key:
        print("❌ 缺 RESEND_API_KEY，无法发送。请在 .env 配置后重试。")
        return 1
    if not mailer.recipients:
        print("❌ 缺 EMAIL_TO（收件人），无法发送。")
        return 1

    subject = f"[TEST] AI Infra Digest · {today.isoformat()} · {len(items)} picks"
    ok = mailer.send(subject, html)
    print("✅ 发送成功" if ok else "❌ 发送失败（看上面的日志）")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
