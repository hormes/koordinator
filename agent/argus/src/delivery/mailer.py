"""Jinja2 模板渲染 + 邮件发送（支持 Resend / SMTP 两种后端）。"""
from __future__ import annotations

import logging
import smtplib
import time
from datetime import date
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from src.config import AppConfig
from src.models import AnalyzedItem, DigestSection

log = logging.getLogger("ai-infra-digest")


def _mask_email(addr: str) -> str:
    """日志脱敏：仅保留邮箱 local 部分前 4 字符，避免明文落日志。"""
    local, sep, domain = addr.partition("@")
    if not sep:
        return addr
    return f"{local[:4]}***@{domain}"


class Mailer:
    def __init__(
        self,
        provider: str,
        sender: str,
        recipients: list[str],
        template_dir: Path = Path("templates"),
        *,
        resend_api_key: str = "",
        smtp: dict | None = None,
        send_retries: int = 2,
        send_backoff: float = 5.0,
    ):
        self.provider = provider
        self.sender = sender
        self.recipients = recipients
        self.resend_api_key = resend_api_key
        self.smtp = smtp or {}
        self.send_retries = send_retries      # 额外重试次数（总尝试 = send_retries + 1）
        self.send_backoff = send_backoff      # 重试间隔基数秒（线性递增：5s、10s…）
        self.env = Environment(
            loader=FileSystemLoader(str(template_dir)),
            autoescape=select_autoescape(["html", "xml"]),
        )

    @classmethod
    def from_cfg(cls, cfg: AppConfig, template_dir: Path = Path("templates")) -> "Mailer":
        """合并 config/sources.yaml 的 mail 块 + env（env 同名项覆盖 yaml）。

        非隐私项（provider/host/port/from/to）放 yaml；凭证（SMTP_USER/
        SMTP_PASSWORD/RESEND_API_KEY）只从 env 读。
        """
        env = cfg.env

        # provider/host/port 属非隐私配置：yaml 提供，env 可覆盖
        host = env.smtp_host or cfg.mail.host
        provider = (
            env.mail_provider or cfg.mail.provider
            or ("smtp" if host else "resend")
        ).lower()
        port = int(env.smtp_port or cfg.mail.port)

        # 发件人/收件人属个人信息：仅从 env 读（EMAIL_FROM / EMAIL_TO）
        to = list(env.email_to)

        smtp = {
            "host": host,
            "port": port,
            "user": env.smtp_user,        # 凭证：仅 env
            "password": env.smtp_password,  # 凭证：仅 env
        }
        default_from = smtp["user"] if provider == "smtp" else "AI Infra Digest <onboarding@resend.dev>"
        sender = env.email_from or default_from

        return cls(
            provider=provider,
            sender=sender,
            recipients=to,
            template_dir=template_dir,
            resend_api_key=env.resend_api_key,  # 凭证：仅 env
            smtp=smtp,
        )

    def render(self, day: date, items: list[AnalyzedItem]) -> str:
        sections = []
        for sec in DigestSection:
            group = [a for a in items if a.section == sec]
            if group:
                sections.append({"title": sec.display_title, "entries": group})
        tmpl = self.env.get_template("email_template.html.j2")
        return tmpl.render(day=day.isoformat(), sections=sections, total=len(items))

    def send(self, subject: str, html: str) -> bool:
        """按 provider 发送邮件，瞬时故障自动重试。缺配置/收件人时跳过并返回 False。

        不复用 retry.attempts（那是给轻量 HTTP GET 的）：单次发信超时 30s，
        重试过多会拖长整个 run。SMTP 认证失败是确定性错误，立即失败不重试。
        """
        if not self.recipients:
            log.warning("没有收件人，跳过发信。")
            return False
        for attempt in range(self.send_retries + 1):
            try:
                if self.provider == "smtp":
                    return self._send_smtp(subject, html)
                return self._send_resend(subject, html)
            except smtplib.SMTPAuthenticationError as e:
                log.error("SMTP 认证失败（确定性错误，不重试，请检查 SMTP_USER/SMTP_PASSWORD）: %s", e)
                return False
            except Exception as e:  # noqa: BLE001
                if attempt >= self.send_retries:
                    log.error("邮件发送失败（已重试 %d 次放弃）: %s", attempt, e)
                    return False
                delay = self.send_backoff * (attempt + 1)
                log.warning("邮件发送失败，%.0fs 后重试(%d/%d): %s", delay, attempt + 1, self.send_retries, e)
                time.sleep(delay)
        return False

    def _send_resend(self, subject: str, html: str) -> bool:
        if not self.resend_api_key:
            log.warning("缺少 RESEND_API_KEY，跳过发信。")
            return False
        import resend

        resend.api_key = self.resend_api_key
        resend.Emails.send(
            {"from": self.sender, "to": self.recipients, "subject": subject, "html": html}
        )
        log.info("邮件已发送（Resend）给 %s", ", ".join(_mask_email(a) for a in self.recipients))
        return True

    def _send_smtp(self, subject: str, html: str) -> bool:
        import re
        import ssl
        from email.mime.multipart import MIMEMultipart
        from email.mime.text import MIMEText
        from email.utils import formatdate, make_msgid, parseaddr

        s = self.smtp
        if not (s.get("host") and s.get("user") and s.get("password")):
            log.warning("SMTP 配置不完整（需 SMTP_HOST/USER/PASSWORD），跳过发信。")
            return False

        sender = self.sender or s["user"]
        domain = s["user"].split("@")[-1] if "@" in s["user"] else "localhost"

        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = sender
        msg["To"] = ", ".join(self.recipients)
        # 补齐标准头，改善投递（缺 Date/Message-ID 会显著提高垃圾评分）
        msg["Date"] = formatdate(localtime=True)
        msg["Message-ID"] = make_msgid(domain=domain)
        reply_to = parseaddr(sender)[1] or s["user"]
        msg["Reply-To"] = reply_to

        # 纯文本兜底（只有 HTML、无 text/plain 也会被判垃圾）
        text = re.sub(r"<[^>]+>", "", html)
        text = re.sub(r"\n\s*\n+", "\n\n", text).strip() or "AI Infra Digest"
        msg.attach(MIMEText(text, "plain", "utf-8"))
        msg.attach(MIMEText(html, "html", "utf-8"))

        port = int(s["port"])
        ctx = ssl.create_default_context()
        if port == 587:  # STARTTLS
            with smtplib.SMTP(s["host"], port, timeout=30) as server:
                server.starttls(context=ctx)
                server.login(s["user"], s["password"])
                server.sendmail(s["user"], self.recipients, msg.as_string())
        else:  # 隐式 SSL（465）
            with smtplib.SMTP_SSL(s["host"], port, context=ctx, timeout=30) as server:
                server.login(s["user"], s["password"])
                server.sendmail(s["user"], self.recipients, msg.as_string())
        log.info("邮件已发送（SMTP %s:%d）给 %s", s["host"], port, ", ".join(_mask_email(a) for a in self.recipients))
        return True
