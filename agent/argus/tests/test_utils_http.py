"""utils/http 重试逻辑 + utils/text 清洗 单测。

HTTP 层用 httpx.MockTransport（httpx 内置测试设施）构造响应序列，
不引入额外 mock 框架；睡眠通过替换 asyncio.sleep 记录而不真等。
"""
from __future__ import annotations

import asyncio
import ssl

import httpx
import pytest

from src.utils.http import _retry_after_seconds, get_with_retry
from src.utils.text import clean_summary

URL = "https://api.example.com/feed"


def _client_with(responses):
    """按调用次数依次返回 responses 里的响应（或抛出其中的异常）。"""
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        r = responses[min(calls["n"], len(responses) - 1)]
        calls["n"] += 1
        if isinstance(r, Exception):
            raise r
        return r

    return httpx.AsyncClient(transport=httpx.MockTransport(handler)), calls


@pytest.fixture()
def no_sleep(monkeypatch):
    """把 asyncio.sleep 换成记录器，重试测试不真等退避时间。"""
    slept: list[float] = []

    async def fake_sleep(delay):
        slept.append(delay)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    return slept


def test_retry_on_5xx_then_success(no_sleep):
    client, calls = _client_with(
        [httpx.Response(500), httpx.Response(502), httpx.Response(200, text="ok")]
    )
    resp = asyncio.run(get_with_retry(client, URL, retries=3))
    assert resp.status_code == 200
    assert calls["n"] == 3
    assert len(no_sleep) == 2  # 两次失败各退避一次


def test_respects_retry_after_header(no_sleep):
    client, calls = _client_with(
        [httpx.Response(429, headers={"Retry-After": "7"}), httpx.Response(200)]
    )
    resp = asyncio.run(get_with_retry(client, URL, retries=2))
    assert resp.status_code == 200
    assert calls["n"] == 2
    assert 7.0 <= no_sleep[0] <= 7.5  # Retry-After 秒数 + 抖动(<=0.5)


def test_retries_exhausted_returns_last_response(no_sleep):
    client, calls = _client_with([httpx.Response(503)])
    resp = asyncio.run(get_with_retry(client, URL, retries=2))
    assert resp.status_code == 503  # 重试耗尽后把最后一个响应交给上层
    assert calls["n"] == 3  # 总尝试 = retries + 1


def test_4xx_not_retried(no_sleep):
    client, calls = _client_with([httpx.Response(404)])
    resp = asyncio.run(get_with_retry(client, URL, retries=3))
    assert resp.status_code == 404
    assert calls["n"] == 1
    assert no_sleep == []


def test_transport_error_retried_then_raised(no_sleep):
    client, calls = _client_with([httpx.ConnectError("boom")])
    with pytest.raises(httpx.ConnectError):
        asyncio.run(get_with_retry(client, URL, retries=2))
    assert calls["n"] == 3


def test_cert_error_fails_fast(no_sleep):
    err = httpx.ConnectError("tls handshake failed")
    err.__cause__ = ssl.SSLCertVerificationError("certificate verify failed")
    client, calls = _client_with([err])
    with pytest.raises(httpx.ConnectError):
        asyncio.run(get_with_retry(client, URL, retries=3))
    assert calls["n"] == 1  # 证书错误不重试
    assert no_sleep == []


def test_retry_after_parsing():
    assert _retry_after_seconds(httpx.Response(429, headers={"Retry-After": "2.5"})) == 2.5
    assert _retry_after_seconds(httpx.Response(429)) is None
    # HTTP-date 形式暂不解析 → None，走指数退避
    assert _retry_after_seconds(
        httpx.Response(429, headers={"Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT"})
    ) is None


# ---- clean_summary ----

def test_clean_summary_strips_html_and_whitespace():
    raw = "<p>Hello  <b>world</b></p>\n\n  <a href='x'>link</a> "
    assert clean_summary(raw) == "Hello world link"


def test_clean_summary_empty_input():
    assert clean_summary(None) == ""
    assert clean_summary("") == ""
