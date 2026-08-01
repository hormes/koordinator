"""GitHub 监控：重点 Repo 的 Release + Topic 下的活跃仓库。

PyGithub 为阻塞库，全部调用通过 asyncio.to_thread 执行。
"""
from __future__ import annotations

import asyncio
import logging
from datetime import timedelta, timezone

from github import Github
from github.GithubException import GithubException, RateLimitExceededException
from urllib3.util.retry import Retry

from src.fetchers.base import Fetcher, now_utc, within_window
from src.models import RawItem, SourceType
from src.utils.text import clean_summary

log = logging.getLogger("ai-infra-digest")


class GitHubFetcher(Fetcher):
    source_type = SourceType.GITHUB

    async def fetch(self) -> list[RawItem]:
        token = self.cfg.env.github_token
        gcfg = self.cfg.github
        items = await asyncio.to_thread(self._collect, token, gcfg)
        counts: dict[str, int] = {}
        for it in items:
            counts[it.source_name] = counts.get(it.source_name, 0) + 1
        detail = "、".join(f"{k} {v}" for k, v in sorted(counts.items(), key=lambda kv: -kv[1]))
        log.info("GitHub: 收集到 %d 条窗口内动态（%s）", len(items), detail)
        return items

    def _collect(self, token: str, gcfg: dict) -> list[RawItem]:
        out: list[RawItem] = []
        try:
            retry = Retry(
                total=self.cfg.retry.attempts,
                backoff_factor=self.cfg.retry.backoff,
                status_forcelist=[429, 500, 502, 503, 504],
            )
            g = Github(token, retry=retry) if token else Github(retry=retry)
        except Exception as e:  # noqa: BLE001
            log.warning("GitHub 客户端初始化失败: %s", e)
            return out

        out.extend(self._releases(g, gcfg.get("repos", [])))
        out.extend(self._topics(g, gcfg.get("topics", [])))
        return out

    def _releases(self, g, repos: list[str]) -> list[RawItem]:
        out: list[RawItem] = []
        for full_name in repos:
            try:
                repo = g.get_repo(full_name)
                for rel in repo.get_releases().get_page(0)[:5]:  # 仅查看最近若干个；get_page(0) 返回真 list，避开 PaginatedList 切片的 IndexError
                    pub = rel.published_at
                    if pub and pub.tzinfo is None:
                        pub = pub.replace(tzinfo=timezone.utc)
                    if not within_window(pub, self.window_hours):
                        continue
                    out.append(
                        RawItem(
                            source_type=SourceType.GITHUB,
                            source_name=full_name,
                            title=f"{full_name} {rel.tag_name}",
                            url=rel.html_url,
                            published_at=pub,
                            native_summary=clean_summary(rel.body or "")[:4000],
                            extra={"repo": full_name, "tag": rel.tag_name},
                        )
                    )
            except RateLimitExceededException:
                log.warning("GitHub 速率超限，提前返回已收集的 Release。")
                break
            except Exception as e:  # noqa: BLE001 - 含 PaginatedList 切片抛出的 IndexError；单 repo 失败不拖垮整源
                log.warning("读取 %s Release 失败: %s", full_name, repr(e))
        return out

    def _topics(self, g, topics: list[str]) -> list[RawItem]:
        out: list[RawItem] = []
        since = (now_utc() - timedelta(hours=self.window_hours)).date().isoformat()
        for topic in topics:
            try:
                query = f"topic:{topic} pushed:>={since}"
                for repo in g.search_repositories(query=query, sort="updated").get_page(0)[:10]:
                    pushed = repo.pushed_at
                    if pushed and pushed.tzinfo is None:
                        pushed = pushed.replace(tzinfo=timezone.utc)
                    if not within_window(pushed, self.window_hours):
                        continue
                    out.append(
                        RawItem(
                            source_type=SourceType.GITHUB,
                            source_name=f"topic:{topic}",
                            title=repo.full_name,
                            url=repo.html_url,
                            published_at=pushed,
                            native_summary=clean_summary(repo.description or ""),
                            extra={"stars": repo.stargazers_count, "topic": topic},
                        )
                    )
            except RateLimitExceededException:
                log.warning("GitHub 速率超限（topic 搜索），提前返回。")
                break
            except Exception as e:  # noqa: BLE001 - 含 PaginatedList 切片抛出的 IndexError；单 topic 失败不拖垮整源
                log.warning("搜索 topic %s 失败: %s", topic, repr(e))
        return out
