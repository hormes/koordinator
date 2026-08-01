"""命令行入口：run / test-email / test-llm 三个子命令。

无子命令时默认等价于 run（兼容 GitHub Actions 里的 `python main.py`）。
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from datetime import datetime, timezone

from src.config import AppConfig
from src.pipeline import RunOptions, run
from src.utils.config_loader import load_config, warn_missing

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("ai-infra-digest")

_COMMANDS = {"run", "test-email", "test-llm", "backfill-catalog", "resend"}


def send_test_email(cfg: AppConfig, to: list[str] | None = None) -> int:
    """仅测试邮件：不抓取、不调 LLM，用示例内容渲染并发送。"""
    from scripts.sample_items import sample_items
    from src.delivery.mailer import Mailer

    if to:  # --to 覆盖收件人（env 优先于 yaml）
        cfg = cfg.model_copy(deep=True)
        cfg.env.email_to = to

    mailer = Mailer.from_cfg(cfg, cfg.root / "templates")
    if not mailer.recipients:
        log.error("没有收件人。请在 config/sources.yaml 的 mail.to 或 .env 的 EMAIL_TO 配置，或用 --to 指定。")
        return 1

    today = datetime.now(timezone.utc).date()
    html = mailer.render(today, sample_items())
    log.info("发送测试邮件：provider=%s from=%s to=%s",
             mailer.provider, mailer.sender, ", ".join(mailer.recipients))
    ok = mailer.send(f"[测试] AI Infra Digest · {today.isoformat()}", html)
    log.info("测试邮件%s。", "已发送 ✅" if ok else "发送失败 ❌（见上方错误）")
    return 0 if ok else 1


async def test_llm(cfg: AppConfig) -> int:
    """仅测试 LLM：不抓取，用一条示例内容跑打分 + 结构化提炼，打印结果。"""
    from src.models import ContentSource, RawItem, SourceType
    from src.processors.llm.factory import build_llm_client

    log.info("LLM provider=%s model=%s",
             cfg.env.llm_provider or cfg.llm.provider, cfg.env.llm_model or cfg.llm.model or "(默认)")

    sample = RawItem(
        source_type=SourceType.ARXIV,
        source_name="test",
        title="vLLM: Efficient Memory Management for LLM Serving with PagedAttention",
        url="https://arxiv.org/abs/2309.06180",
        published_at=datetime.now(timezone.utc),
        native_summary=(
            "We propose PagedAttention, a KV-cache memory management technique for LLM serving "
            "inspired by virtual memory and paging in operating systems. It reduces memory "
            "fragmentation and enables higher batching, improving serving throughput 2-4x over "
            "prior systems like FasterTransformer and Orca at the same latency."
        ),
        content_source=ContentSource.NATIVE,
    )

    client = build_llm_client(cfg)
    try:
        score, reason, an = await client.analyze(
            sample, cfg.prompts.get("analyze_system", ""), max_chars=cfg.analyzer.max_llm_chars
        )
        log.info("① 相关性打分: %d/10  理由: %s", score, reason)
        log.info("② 结构化提炼:")
        log.info("   category: %s", an.category)
        log.info("   takeaway: %s", an.one_sentence_takeaway)
        log.info("   key_innovations: %s", an.key_innovations)
        log.info("   infra_impact: %s", an.infra_impact)
        log.info("LLM 特性验证成功 ✅（单次调用完成打分+提炼）")
        return 0
    except Exception as e:  # noqa: BLE001
        log.error("LLM 调用失败 ❌: %s", e)
        return 1


def resend_command(cfg: AppConfig, day: str = "") -> int:
    """仅补发邮件：不抓取、不调 Jina/LLM、不写任何状态，从归档 raw_data.json 重建后发送。

    缺省补发今天；--date 指定任意日期（只要 artifacts 下有该日归档）。
    """
    from datetime import datetime, timezone

    from src.delivery.mailer import Mailer
    from src.pipeline import send_archived_digest

    mailer = Mailer.from_cfg(cfg, cfg.root / "templates")
    if not mailer.recipients:
        log.error("没有收件人（EMAIL_TO 未配置），无法补发。")
        return 1

    day = day or datetime.now(timezone.utc).date().isoformat()
    return 0 if send_archived_digest(cfg, mailer, day) else 1


async def backfill_catalog(cfg: AppConfig, gc: bool = False) -> int:
    """一键补全考古目录：拉取所有 catalog: true 源的全量 feed 条目写入 data/catalog/。

    不碰 Jina/LLM/邮件/history.json。gc=True 时额外清理已不在配置中的订阅文件。
    已知局限：Substack 系 feed 只暴露最近 ~20 篇，补全深度受 feed 内容限制；
    全量 feed 站点（Hugo/Jekyll）可一次性拿到全部历史。
    """
    import httpx

    from src.fetchers.rss_fetcher import RSSFetcher
    from src.processors.catalog import open_catalog

    flagged = [f for f in cfg.rss if f.get("catalog")]
    if not flagged:
        log.error("没有任何 rss 源带 catalog: true 标记，无事可做。")
        return 1

    catalog = open_catalog(cfg.root, cfg.rss)
    before = len(catalog)

    # 只拉带标记的源；窗口参数无关紧要（目录积累读 catalog_entries，不受窗口限制）
    sub_cfg = cfg.model_copy(update={"rss": flagged})
    async with httpx.AsyncClient(follow_redirects=True) as http:
        fetcher = RSSFetcher(http, sub_cfg, window_hours=1)
        await fetcher.fetch()

    added = 0
    for feed_url, entries in fetcher.catalog_entries.items():
        n = catalog.add(feed_url, entries)
        added += n
        name = entries[0].source_name if entries else feed_url
        log.info("  %-40s feed 条目 %d，新增 %d", name, len(entries), n)

    if gc:
        active = {u for f in flagged for u in (f.get("urls") or [f.get("url")]) if u}
        removed = catalog.gc(active)
        for r in removed:
            log.info("  GC 清理订阅: %s", r)
        if not removed:
            log.info("  GC: 没有需要清理的订阅。")

    catalog.save()
    log.info("补全完成：新增 %d 篇（%d -> %d），共扫描 %d 个源。",
             added, before, len(catalog), len(flagged))
    return 0


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="AI Infra Digest 每日情报 Agent")
    sub = p.add_subparsers(dest="command")

    pr = sub.add_parser("run", help="跑完整流水线（默认子命令；当日归档已存在时自动只补发邮件）")
    pr.add_argument("--no-llm", action="store_true",
                    help="跳过 LLM 打分/提炼，抓取内容直接归档（本地测试建议同时加 --no-email --no-commit）")
    pr.add_argument("--no-email", action="store_true", help="跳过邮件发送（归档即视为交付完成）")
    pr.add_argument("--no-commit", action="store_true",
                    help="不写 data/history.json（不污染去重历史，便于反复测试）")
    pr.add_argument("--force", action="store_true",
                    help="强制全量重跑：无视当日已有归档与去重历史（改了代码逻辑后重跑用）")
    pr.add_argument("--limit", type=int, default=0, help="限制处理的新条目数量（0=不限，便于快速测试）")
    pr.add_argument("--window", type=int, default=0,
                    help="时间窗口小时数，覆盖 sources.yaml（0=用配置值；测试可设 720=30天）")

    pe = sub.add_parser("test-email", help="仅测试邮件：用示例内容渲染并发送")
    pe.add_argument("--to", default="", help="测试邮件收件人（逗号分隔），覆盖 EMAIL_TO")

    sub.add_parser("test-llm", help="仅测试 LLM：用示例内容跑打分+结构化提炼并打印")

    ps = sub.add_parser("resend",
                        help="仅补发邮件：从归档 raw_data.json 重建后发送，不抓取、不调 Jina/LLM（缺省补发今天）")
    ps.add_argument("--date", default="",
                    help="补发指定日期（YYYY-MM-DD，只要 artifacts 下有该日归档即可；缺省今天）")

    pb = sub.add_parser("backfill-catalog",
                        help="一键补全考古目录：拉取所有 catalog: true 源的全量 feed 写入 data/catalog/"
                             "（Substack 系 feed 仅暴露最近 ~20 篇，补全深度受限）")
    pb.add_argument("--gc", action="store_true",
                    help="清理已不在配置中的订阅文件（退订/取消 catalog 标记的源；默认不清理）")
    return p


def run_command(opts: RunOptions) -> int:
    cfg = load_config()
    if not opts.no_llm:
        warn_missing(cfg)
    report = asyncio.run(run(cfg, opts))
    failures = report.failures()
    if failures:
        for f in failures:
            log.error("失败判据命中: %s", f)
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    # 无子命令时默认 run（兼容 `python main.py` 与 `python main.py --no-llm`）
    if not argv or argv[0] not in _COMMANDS and argv[0] not in ("-h", "--help"):
        argv.insert(0, "run")

    args = _build_parser().parse_args(argv)

    if args.command == "test-email":
        to = [e.strip() for e in args.to.split(",") if e.strip()]
        return send_test_email(load_config(), to or None)
    if args.command == "test-llm":
        return asyncio.run(test_llm(load_config()))
    if args.command == "resend":
        return resend_command(load_config(), day=args.date)
    if args.command == "backfill-catalog":
        return asyncio.run(backfill_catalog(load_config(), gc=args.gc))
    return run_command(RunOptions(
        no_llm=args.no_llm, no_email=args.no_email, no_commit=args.no_commit,
        force=args.force, limit=args.limit, window=args.window,
    ))
