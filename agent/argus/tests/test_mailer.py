"""Mailer：配置装配（yaml+env 合并）/ 模板渲染 / 发送前置校验与重试 单测。

渲染用项目真实模板 + scripts.sample_items 的示例内容；不触发真实发信。
"""
from __future__ import annotations

import smtplib
from datetime import date
from pathlib import Path

from scripts.sample_items import sample_items
from src.config import AppConfig, EnvConfig, MailConfig
from src.delivery.mailer import Mailer

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "templates"


def _cfg(env: EnvConfig | None = None, mail: MailConfig | None = None) -> AppConfig:
    return AppConfig(root=ROOT, env=env or EnvConfig(), mail=mail or MailConfig())


# ---- from_cfg 装配 ----

def test_from_cfg_defaults_to_resend():
    m = Mailer.from_cfg(_cfg(), TEMPLATES)
    assert m.provider == "resend"
    assert "resend.dev" in m.sender  # 无 EMAIL_FROM 时用 onboarding 默认发件人
    assert m.recipients == []


def test_from_cfg_infers_smtp_from_host():
    env = EnvConfig(smtp_host="smtp.gmail.com", smtp_port="587",
                    smtp_user="u@gmail.com", smtp_password="p",
                    email_to=["a@x.com"])
    m = Mailer.from_cfg(_cfg(env), TEMPLATES)
    assert m.provider == "smtp"
    assert m.sender == "u@gmail.com"  # smtp 默认发件人 = 登录账号
    assert m.smtp == {"host": "smtp.gmail.com", "port": 587, "user": "u@gmail.com", "password": "p"}
    assert m.recipients == ["a@x.com"]


def test_from_cfg_env_overrides_yaml():
    env = EnvConfig(mail_provider="resend", email_from="Me <me@x.com>",
                    resend_api_key="re_x", email_to=["a@x.com"])
    mail = MailConfig(provider="smtp", host="smtp.yaml.com")  # 应被 env 覆盖
    m = Mailer.from_cfg(_cfg(env, mail), TEMPLATES)
    assert m.provider == "resend"
    assert m.sender == "Me <me@x.com>"


def test_from_cfg_yaml_provider_when_env_absent():
    m = Mailer.from_cfg(_cfg(mail=MailConfig(provider="smtp", host="h", port=465)), TEMPLATES)
    assert m.provider == "smtp"
    assert m.smtp["port"] == 465


# ---- 渲染 ----

def test_render_real_template_with_sections():
    m = Mailer(provider="resend", sender="s@x", recipients=["a@x"], template_dir=TEMPLATES)
    items = sample_items()  # 覆盖 PROJECTS / PAPERS / BLOGS 三个板块
    html = m.render(date(2026, 8, 1), items)
    assert "2026-08-01" in html
    for a in items:
        assert a.analysis.title in html
    assert "考古" not in html  # 无考古条目 → 该板块不渲染


# ---- 发送前置校验（不出网）----

def test_send_skips_without_recipients():
    m = Mailer(provider="resend", sender="s", recipients=[], template_dir=TEMPLATES)
    assert m.send("subject", "<p>hi</p>") is False


def test_send_resend_skips_without_api_key():
    m = Mailer(provider="resend", sender="s", recipients=["a@x"], template_dir=TEMPLATES)
    assert m.send("subject", "<p>hi</p>") is False


def test_send_smtp_skips_with_incomplete_config():
    m = Mailer(provider="smtp", sender="s", recipients=["a@x"], template_dir=TEMPLATES,
               smtp={"host": "h", "port": 465, "user": "", "password": ""})
    assert m.send("subject", "<p>hi</p>") is False


# ---- 发送重试（不出网，monkeypatch 底层发送）----

def test_send_retries_transient_failure_then_succeeds(monkeypatch):
    m = Mailer(provider="resend", sender="s", recipients=["a@x"], template_dir=TEMPLATES,
               resend_api_key="re_x", send_retries=2, send_backoff=0)
    calls = {"n": 0}

    def flaky(subject, html):
        calls["n"] += 1
        if calls["n"] < 3:
            raise ConnectionError("transient")
        return True

    monkeypatch.setattr(m, "_send_resend", flaky)
    assert m.send("subject", "<p>hi</p>") is True
    assert calls["n"] == 3  # 失败 2 次后第 3 次成功


def test_send_gives_up_after_retries_exhausted(monkeypatch):
    m = Mailer(provider="resend", sender="s", recipients=["a@x"], template_dir=TEMPLATES,
               resend_api_key="re_x", send_retries=1, send_backoff=0)
    calls = {"n": 0}

    def always_fail(subject, html):
        calls["n"] += 1
        raise ConnectionError("down")

    monkeypatch.setattr(m, "_send_resend", always_fail)
    assert m.send("subject", "<p>hi</p>") is False
    assert calls["n"] == 2  # 总尝试 = send_retries + 1


def test_send_auth_error_is_not_retried(monkeypatch):
    m = Mailer(provider="smtp", sender="s", recipients=["a@x"], template_dir=TEMPLATES,
               smtp={"host": "h", "port": 465, "user": "u", "password": "p"},
               send_retries=2, send_backoff=0)
    calls = {"n": 0}

    def auth_fail(subject, html):
        calls["n"] += 1
        raise smtplib.SMTPAuthenticationError(535, b"bad credentials")

    monkeypatch.setattr(m, "_send_smtp", auth_fail)
    assert m.send("subject", "<p>hi</p>") is False
    assert calls["n"] == 1  # 确定性错误立即失败，不重试
