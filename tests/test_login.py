"""
登录态检测模块单元测试。
"""

import asyncio

import pytest

from ctrip_crawler.login import (
    LoginState,
    _is_auth_cookie,
    _looks_like_menu_entry,
    check_cookies,
    ensure_login,
    summarize,
)


class _FakeContext:
    def __init__(self, cookies: list[dict]):
        self._cookies = cookies
        self.calls = 0

    async def cookies(self) -> list[dict]:
        self.calls += 1
        return list(self._cookies)


class _FakePage:
    def __init__(self, cookies: list[dict], url: str = "https://passport.ctrip.com/user/login"):
        self.context = _FakeContext(cookies)
        self.url = url


class TestIsAuthCookie:
    def test_accepts_ctrip_auth_cookie(self):
        assert _is_auth_cookie({"name": "cticket", "value": "abc", "domain": ".ctrip.com"}) is True
        assert _is_auth_cookie({"name": "DUID", "value": "xyz", "domain": "you.ctrip.com"}) is True
        assert _is_auth_cookie({"name": "loginfo", "value": "1", "domain": "trip.com"}) is True

    @pytest.mark.parametrize(
        "cookie",
        [
            {"name": "cticket", "value": "abc", "domain": "evilctrip.com"},
            {"name": "cticket", "value": "abc", "domain": "eviltrip.com"},
            {"name": "_bfa", "value": "123", "domain": ".ctrip.com"},
            {"name": "cticket", "value": "", "domain": ".ctrip.com"},
            {"name": "cticket", "value": "deleted", "domain": ".ctrip.com"},
            {"name": "cticket", "value": '""', "domain": ".ctrip.com"},
        ],
    )
    def test_rejects_non_auth_or_spoofed_cookies(self, cookie):
        assert _is_auth_cookie(cookie) is False


class TestLooksLikeMenuEntry:
    def test_filters_generic_menu_items(self):
        assert _looks_like_menu_entry("我的订单") is True
        assert _looks_like_menu_entry("联系客服") is True
        assert _looks_like_menu_entry("登录") is True

    def test_allows_real_nicknames(self):
        assert _looks_like_menu_entry("旅行者小王") is False


class TestEnsureLoginCookieFastPath:
    def test_check_cookies_detects_signed_in_session(self):
        ctx = _FakeContext([{"name": "cticket", "value": "tok", "domain": ".ctrip.com"}])
        state = asyncio.run(check_cookies(ctx))
        assert state.is_logged_in is True
        assert "cticket" in state.detail

    def test_ensure_login_checks_cookies_only_once_when_signed_out(self):
        page = _FakePage([])
        state = asyncio.run(ensure_login(page, require_login=False, wait_timeout=0))
        assert state.is_logged_in is False
        assert page.context.calls == 1

    def test_ensure_login_raises_when_required_and_signed_out(self):
        page = _FakePage([])
        with pytest.raises(RuntimeError, match="required"):
            asyncio.run(ensure_login(page, require_login=True, wait_timeout=0))


class TestSummarize:
    def test_logged_in_and_out(self):
        assert summarize(LoginState(True, "alice")) == "Logged in (alice)"
        assert summarize(LoginState(True)) == "Logged in (existing session)"
        assert summarize(LoginState(False)) == "Not logged in (anonymous mode)"
