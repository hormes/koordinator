"""主流水线编排：抓取 → 去重 → Jina 提取 → LLM 分析 → 考古选文 → 归档 → 邮件 → 提交状态。

可重入语义：当日归档（artifacts/<today>/raw_data.json）存在且可加载时，视为内容已定稿，
直接从归档重建邮件发送即止（重试场景；不抓取、不调 Jina/LLM）；
写入中途崩溃留下的半成品归档不可加载，视为未定稿，自动落回完整流程；
改了代码逻辑要真重跑用 --force（无视当日归档与去重历史，全量重来）。

失败语义：单源/单条失败不中断流程，但汇总进 PipelineReport；
由 cli 依据 report 决定退出码（见 PipelineReport.failures）。
考古板块（archaeology）任何失败只降级跳过，不影响主流程、不计入退出码。
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import date, datetime, timezone

import httpx

from src.config import AppConfig
from src.delivery.mailer import Mailer
from src.fetchers.arxiv_fetcher import ArxivFetcher
from src.fetchers.github_fetcher import GitHubFetcher
from src.fetchers.rss_fetcher import RSSFetcher
from src.models import AnalysisResult, AnalyzedItem, ContentSource, DigestSection, RawItem, SourceType
from src.processors.archaeology import parse_published, select_picks
from src.processors.artifact_exporter import ArtifactExporter, load_archived_items
from src.processors.catalog import CatalogStore, open_catalog
from src.processors.deduplicator import Deduplicator
from src.processors.jina_extractor import extract_full_content
from src.processors.llm.base import LLMClient
from src.processors.llm.factory import build_llm_client
from src.processors.llm_analyzer import LLMAnalyzer

log = logging.getLogger("ai-infra-digest")


@dataclass
class RunOptions:
    no_llm: bool = False     # 跳过 LLM 打分/提炼，抓取内容直接透传归档（考古板块随之跳过）
    no_email: bool = False   # 主动放弃邮件（归档即视为交付完成）
    no_commit: bool = False  # 不写 data/ 下的状态文件（history/catalog），便于反复测试
    force: bool = False      # 无视当日已有归档与去重历史，全量重新执行（改了代码逻辑后重跑用）
    limit: int = 0           # 限制处理的新条目数（0=不限）
    window: int = 0          # 覆盖时间窗口小时数（0=用配置值）


@dataclass
class PipelineReport:
    """各阶段计数汇总，用于结束时打印摘要与决定退出码。"""

    fetcher_total: int = 0
    fetcher_failed: int = 0
    items_fetched: int = 0
    items_new: int = 0
    llm_total: int = 0
    llm_failed: int = 0
    kept: int = 0
    archaeology_picked: int = 0
    email_attempted: bool = False
    email_sent: bool = False
    errors: list[str] = field(default_factory=list)

    def failures(self) -> list[str]:
        """返回致命失败原因列表（非空 → 退出码应为非零）。"""
        out = list(self.errors)
        if self.fetcher_total and self.fetcher_failed == self.fetcher_total:
            out.append("所有抓取源均失败")
        if self.llm_total:
            if self.llm_failed == self.llm_total:
                out.append("LLM 分析全部失败")
            elif self.llm_failed / self.llm_total > 0.5:
                out.append(f"LLM 失败率过高 ({self.llm_failed}/{self.llm_total})")
        if self.email_attempted and not self.email_sent:
            out.append("邮件发送失败（内容已归档；重试运行会自动只补发邮件，跨日手动补发用 resend --date）")
        return out

    def summary(self) -> str:
        email = "sent" if self.email_sent else ("failed" if self.email_attempted else "skipped")
        return (f"summary: fetch={self.items_fetched} new={self.items_new} "
                f"llm_ok={self.llm_total - self.llm_failed} llm_fail={self.llm_failed} "
                f"kept={self.kept} arch={self.archaeology_picked} email={email}")


def passthrough_analyze(items: list[RawItem]) -> list[AnalyzedItem]:
    """--no-llm 模式：不打分/提炼，直接把抓取到的内容包装成可归档对象。

    takeaway 用原生摘要占位，category 统一 Other，relevance_score=0。
    """
    out: list[AnalyzedItem] = []
    for it in items:
        out.append(
            AnalyzedItem(
                item=it,
                relevance_score=0,
                analysis=AnalysisResult(
                    title=it.title,
                    category="Other",
                    one_sentence_takeaway=(it.native_summary or "")[:200],
                    key_innovations=[],
                    infra_impact="",
                ),
                section=it.section,
            )
        )
    return out


def archive_ready(cfg: AppConfig, day: str) -> bool:
    """当日归档是否可作补发源：raw_data.json 存在且能完整重建条目列表。

    存在 ≠ 定稿：导出中途崩溃会留下半成品文件（如写入一半被 kill）。
    不可加载时按未定稿处理，让重试/重跑落回完整流水线重新生成归档。
    """
    path = cfg.root / "artifacts" / day / "raw_data.json"
    if not path.exists():
        return False
    try:
        load_archived_items(cfg.root / "artifacts", day)
        return True
    except (OSError, ValueError) as e:
        log.warning("归档 %s 存在但不可加载（%s），按未定稿处理，本次完整重跑。", path, e)
        return False


def send_archived_digest(cfg: AppConfig, mailer: Mailer, day: str) -> bool:
    """从 artifacts/<day>/raw_data.json 重建当日简报并发送（主题带"补发"标记）。

    不抓取、不调 Jina/LLM、不写任何状态。归档缺失/损坏或发送失败返回 False。
    供 pipeline 快捷路径与 cli `resend` 子命令共用。
    """
    try:
        items = load_archived_items(cfg.root / "artifacts", day)
    except (OSError, ValueError) as e:
        log.error("补发 %s：归档 raw_data.json 不可用: %s", day, e)
        return False
    subject = f"AI Infra Digest · {day} · {len(items)} picks（补发）"
    ok = mailer.send(subject, mailer.render(date.fromisoformat(day), items))
    if ok:
        log.info("补发成功: %s（%d 条）", day, len(items))
    return ok


async def _pick_archaeology(
    http: httpx.AsyncClient,
    cfg: AppConfig,
    client: LLMClient,
    catalog: CatalogStore,
    today: list[AnalyzedItem],
) -> tuple[list[AnalyzedItem], list[str]]:
    """考古板块：采样候选 → LLM 选文 → Jina 提取 → 结构化卡片。

    返回 (考古条目, 已选 url 列表)。任何异常向上抛，由调用方降级。
    """
    acfg = cfg.archaeology
    candidates = catalog.sample(acfg.sample_size, acfg.repeat_cooldown_days)
    if not candidates:
        return [], []

    picks = await select_picks(client, cfg.prompts.get("archaeology_system", ""),
                               today, candidates, acfg.daily_count)
    out: list[AnalyzedItem] = []
    urls: list[str] = []
    for entry, reason in picks:
        raw = RawItem(
            source_type=SourceType.RSS,
            source_name=entry.get("source_name", ""),
            title=entry.get("title", ""),
            url=entry["url"],
            published_at=parse_published(entry),
            content_source=ContentSource.NATIVE,
        )
        await extract_full_content(http, raw, api_key=cfg.env.jina_api_key,
                                   retries=cfg.retry.attempts, backoff=cfg.retry.backoff)
        try:
            score, _r, analysis = await client.analyze(
                raw, cfg.prompts.get("analyze_system", ""), max_chars=cfg.analyzer.max_llm_chars
            )
            # 策展项不做 min_score 过滤；takeaway 换成"为什么今天值得读"的策展理由
            analysis.one_sentence_takeaway = reason or analysis.one_sentence_takeaway
        except Exception as e:  # noqa: BLE001 - 降级：用选文理由直接构造卡片
            log.warning("考古条目分析失败，降级为纯理由卡片 (%s...): %s", raw.title[:40], e)
            score = 0
            analysis = AnalysisResult(title=raw.title, category="Other",
                                      one_sentence_takeaway=reason)
        out.append(AnalyzedItem(item=raw, relevance_score=score, analysis=analysis,
                                section=DigestSection.ARCHAEOLOGY))
        urls.append(raw.url)
    return out, urls


async def run(cfg: AppConfig, opts: RunOptions) -> PipelineReport:
    report = PipelineReport()
    today = datetime.now(timezone.utc).date()
    window_hours = opts.window or cfg.window_hours

    mailer = Mailer.from_cfg(cfg, cfg.root / "templates") if not opts.no_email else None

    # 0. 可重入快捷路径：当日归档已定稿（存在且可加载）→ 只补发邮件即止。
    #    无状态 runner 下能看见归档 = 上次 run 已推送内容（if: always），
    #    重试只欠一封邮件；改了代码逻辑要真重跑用 --force。
    #    本地测试（--no-email）不走快捷路径，反复跑完整链路不受影响。
    #    半成品归档（导出中途崩溃）被 archive_ready 识别为未定稿，落回完整流程。
    if (not opts.force and mailer and mailer.recipients
            and archive_ready(cfg, today.isoformat())):
        log.info("当日归档已定稿（%s）：跳过抓取/分析，仅补发邮件。强制全量重跑用 --force。", today)
        report.email_attempted = True
        report.email_sent = send_archived_digest(cfg, mailer, today.isoformat())
        log.info(report.summary())
        return report

    log.info("时间窗口: 过去 %d 小时", window_hours)
    if opts.force:
        log.warning("--force：无视当日归档与去重历史，窗口内已处理过的条目会重新分析/推送。")

    rejected: list[RawItem] = []
    analyzed: list[AnalyzedItem] = []
    arch_urls: list[str] = []
    client: LLMClient | None = None

    catalog = open_catalog(cfg.root, cfg.rss)

    async with httpx.AsyncClient(follow_redirects=True) as http:
        # 1. 抓取（三源并行，隔离单源失败）
        log.info("[1/7] 抓取: GitHub / arXiv / RSS 并行开始")
        fetchers = [
            GitHubFetcher(http, cfg, window_hours),
            ArxivFetcher(http, cfg, window_hours),
            RSSFetcher(http, cfg, window_hours),
        ]
        report.fetcher_total = len(fetchers)
        results = await asyncio.gather(*(f.fetch() for f in fetchers), return_exceptions=True)
        raw: list[RawItem] = []
        for r in results:
            if isinstance(r, BaseException):
                log.warning("抓取源异常: %s", r)
                report.fetcher_failed += 1
                continue
            raw.extend(r)
        report.items_fetched = len(raw)
        log.info("抓取合计 %d 条", len(raw))

        # 1.5 考古目录被动积累（catalog: true 的源，全量条目按 feed 入库）
        passive_total = passive_added = 0
        for f in fetchers:
            for feed_url, entries in f.catalog_entries.items():
                passive_total += len(entries)
                passive_added += catalog.add(feed_url, entries)
        if passive_total:
            log.info("考古目录: 被动积累 %d 条，新增 %d 篇（总量 %d）", passive_total, passive_added, len(catalog))

        # 2. 去重（在花费 Jina/LLM 预算前；--force 时无视历史，仅同批内去重）
        log.info("[2/7] 去重: 过滤 %d 条（--force 时忽略历史）", len(raw))
        dedup = Deduplicator(cfg.root / "data" / "history.json")
        dedup.load()
        fresh = dedup.filter_new(raw, ignore_history=opts.force)
        if opts.limit and len(fresh) > opts.limit:
            log.info("--limit：新条目 %d -> 截取前 %d", len(fresh), opts.limit)
            fresh = fresh[: opts.limit]
        report.items_new = len(fresh)

        # 3+4. 新内容：Jina 全文提取 → LLM 分析（--no-llm 时透传）
        if fresh:
            sem = asyncio.Semaphore(cfg.concurrency.jina)
            arxiv_skip = sum(1 for i in fresh if i.source_type == SourceType.ARXIV)
            log.info("[3/7] 全文提取: %d 条开始（arXiv %d 条跳过，不调 Jina）", len(fresh), arxiv_skip)

            async def _extract(it: RawItem, idx: int, total: int) -> RawItem:
                # arXiv 条目跳过 Jina：abs 页提取结果 ≈ native_summary（官方摘要），
                # 纯浪费配额；打分直接用摘要（llm_text 自动降级）。
                if it.source_type == SourceType.ARXIV:
                    return it
                async with sem:
                    log.info("提取 [%d/%d]: %s", idx + 1, total, it.title[:60])
                    return await extract_full_content(
                        http, it, api_key=cfg.env.jina_api_key,
                        retries=cfg.retry.attempts, backoff=cfg.retry.backoff,
                    )

            enriched = list(await asyncio.gather(*(_extract(i, k, len(fresh)) for k, i in enumerate(fresh))))

            if opts.no_llm:
                log.info("--no-llm：跳过 LLM 打分/提炼，直接归档 %d 条抓取内容。", len(enriched))
                analyzed = passthrough_analyze(enriched)
            else:
                log.info("[4/7] LLM 分析: %d 条开始（并发 %d，min_score=%d）",
                         len(enriched), cfg.concurrency.llm, cfg.analyzer.min_score)
                client = build_llm_client(cfg)
                analyzer = LLMAnalyzer(
                    client,
                    cfg.prompts,
                    min_score=cfg.analyzer.min_score,
                    concurrency=cfg.concurrency.llm,
                    max_llm_chars=cfg.analyzer.max_llm_chars,
                )
                analyzed, rejected, failed = await analyzer.analyze_all(enriched)
                report.llm_total = len(enriched)
                report.llm_failed = len(failed)
        else:
            log.info("没有新条目。")
        report.kept = len(analyzed)

        # 4.5 考古回顾：即使当日无新内容也推荐（依赖 LLM，--no-llm 时跳过；失败只降级）
        if cfg.archaeology.enabled and not opts.no_llm and len(catalog):
            log.info("[4.5] 考古回顾: 采样候选 → 选文 → 提取 → 分析")
            try:
                if client is None:
                    client = build_llm_client(cfg)
                arch_items, arch_urls = await _pick_archaeology(http, cfg, client, catalog, analyzed)
                analyzed = analyzed + arch_items
                report.archaeology_picked = len(arch_items)
                log.info("考古回顾: 选出 %d 篇旧文", len(arch_items))
            except Exception as e:  # noqa: BLE001 - 考古失败不影响主流程
                log.warning("考古选文失败，本次跳过该板块: %s", e)

        # 5. 本地归档（纯文本：digest/raw_data/blogs md/papers md，不落 PDF）
        if analyzed:
            log.info("[5/7] 归档: %d 条写入 artifacts/%s", len(analyzed), today)
            ArtifactExporter(cfg.root / "artifacts").export(today, analyzed)
        else:
            log.info("没有条目通过筛选，跳过归档与邮件。")

    # 6. 邮件（同步 IO，放异步上下文之后；mailer 已在开头构造）
    if analyzed and not opts.no_email:
        if mailer.recipients:
            report.email_attempted = True
            log.info("[6/7] 邮件: 渲染模板并发送 %d 条", len(analyzed))
            subject = f"AI Infra Digest · {today.isoformat()} · {len(analyzed)} picks"
            report.email_sent = mailer.send(subject, mailer.render(today, analyzed))
        else:
            log.info("没有收件人（EMAIL_TO 未配置），跳过邮件发送。")
    elif analyzed:
        log.info("--no-email：跳过邮件发送。")

    # 7. 提交状态。归档即定稿：邮件失败不回滚内容状态，pushed/考古 recommended
    #    照常写入（避免重复分析与条目滑出抓取窗口造成永久漏发）；重试运行命中
    #    开头的快捷路径自动补发（docs/plan-0801-email-resend.md）。
    if opts.no_commit:
        log.info("--no-commit：不写 data/ 状态文件（history/catalog），可反复测试。")
    else:
        log.info("[7/7] 提交状态: 写 history.json 与 catalog")
        fresh_pushed = [a for a in analyzed if a.section != DigestSection.ARCHAEOLOGY]
        if fresh_pushed:
            dedup.commit_pushed(fresh_pushed)
        if rejected and not opts.no_llm:
            dedup.commit_rejected(rejected)
        dedup.save()

        if arch_urls:
            catalog.mark_recommended(arch_urls)
        catalog.save()

        if report.email_attempted and not report.email_sent:
            log.error("邮件发送失败：内容已归档（%s），重试运行会自动只补发邮件；"
                      "跨日手动补发用 `python main.py resend --date %s`。",
                      today.isoformat(), today.isoformat())

    if analyzed:
        log.info("完成。归档目录：%s", cfg.root / "artifacts" / today.isoformat())
    log.info(report.summary())
    return report
