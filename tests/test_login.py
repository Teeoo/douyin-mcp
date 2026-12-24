import asyncio
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from douyin_mcp import login


class LoginTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.state = (login._page, login._user, login._poll_status, login._created_at, login._verified_at)
        login._page = None
        login._user = None
        login._poll_status = None
        login._created_at = None
        login._verified_at = 0

    async def asyncTearDown(self):
        login._page, login._user, login._poll_status, login._created_at, login._verified_at = self.state

    async def test_waiting_does_not_navigate(self):
        page = MagicMock()
        page.is_closed.return_value = False
        page.locator.return_value.inner_text = AsyncMock(return_value="抖音扫码登录")
        page.locator.return_value.is_visible = AsyncMock(return_value=True)
        login._page = page
        result = await login.login_status()
        self.assertEqual(result["status"], "waiting_for_scan")
        page.goto.assert_not_called()

    async def test_expiry(self):
        page = MagicMock()
        page.is_closed.return_value = False
        page.locator.return_value.inner_text = AsyncMock(return_value="二维码已过期，点击刷新")
        login._page = page
        self.assertEqual((await login.login_status())["status"], "expired")

    async def test_unavailable_qr_returns_page_diagnostic(self):
        page = MagicMock()
        page.is_closed.return_value = False
        page.url = "https://www.douyin.com/"
        page.locator.return_value.wait_for = AsyncMock(side_effect=login.PlaywrightTimeoutError("test"))
        page.get_by_text.return_value.all = AsyncMock(return_value=[])
        page.title = AsyncMock(return_value="验证码中间页")
        page.screenshot = AsyncMock(return_value=b"page-png")
        login._page = page
        result = await login.get_qrcode()
        self.assertEqual(result[0]["status"], "qr_unavailable")
        self.assertEqual(result[0]["page_title"], "验证码中间页")
        self.assertEqual(result[0]["image_kind"], "page_diagnostic")
        self.assertTrue(result[0]["verification_required"])
        self.assertEqual(result[1].data, b"page-png")

    async def test_poll_status_does_not_prove_login(self):
        response = MagicMock()
        response.url = "https://www.douyin.com/passport/web/check_qrconnect/?token=secret"
        response.json = AsyncMock(return_value={"data": {"error_code": 0, "status": "new", "token": "secret"}})
        await login._read_login_response(response)
        self.assertEqual(login._poll_status, "new")
        self.assertIsNone(login._user)

    async def test_scanned_poll_waits_for_confirmation_without_navigation(self):
        page = MagicMock()
        page.is_closed.return_value = False
        login._page = page
        login._poll_status = "scanned"
        result = await login.login_status()
        self.assertEqual(result["status"], "waiting_for_confirmation")
        self.assertFalse(result["logged_in"])
        page.goto.assert_not_called()

    async def test_poll_error_cannot_confirm_login(self):
        response = MagicMock()
        response.url = "https://www.douyin.com/passport/web/check_qrconnect/"
        response.json = AsyncMock(return_value={"data": {"error_code": 1, "status": "confirmed"}})
        await login._read_login_response(response)
        self.assertIsNone(login._poll_status)

    async def test_confirmed_verifies_profile_while_qr_is_still_visible(self):
        page = MagicMock()
        page.is_closed.return_value = False
        login._page = page
        login._poll_status = "confirmed"
        response = MagicMock()
        response.url = "https://www.douyin.com/aweme/v1/web/user/profile/self/"
        response.json = AsyncMock(return_value={"status_code": 0, "user": {"uid": "123"}})
        probe = MagicMock()
        probe.goto = AsyncMock()
        probe.close = AsyncMock()
        pending = MagicMock()
        pending.value = asyncio.get_running_loop().create_future()
        pending.value.set_result(response)
        probe.expect_response.return_value.__aenter__ = AsyncMock(return_value=pending)
        probe.expect_response.return_value.__aexit__ = AsyncMock(return_value=False)
        ctx = MagicMock()
        ctx.new_page = AsyncMock(return_value=probe)
        with patch.object(login, "context", AsyncMock(return_value=ctx)):
            result = await login.login_status()
        self.assertTrue(result["logged_in"])
        page.goto.assert_not_called()
        probe.close.assert_awaited_once()

    async def test_profile_proves_login(self):
        response = MagicMock()
        response.url = "https://www.douyin.com/aweme/v1/web/user/profile/self/"
        response.json = AsyncMock(return_value={"status_code": 0, "user": {
            "uid": "123", "nickname": "test", "session_token": "secret"}})
        await login._read_login_response(response)
        status = await login.login_status()
        self.assertTrue(status["logged_in"])
        self.assertNotIn("session_token", status["user"])

    async def test_other_origin_cannot_set_user(self):
        response = MagicMock()
        response.url = "https://example.com/aweme/v1/web/user/profile/self/"
        response.json = AsyncMock(return_value={"status_code": 0, "user": {"uid": "123"}})
        await login._read_login_response(response)
        self.assertIsNone(login._user)

    async def test_failed_profile_does_not_prove_login(self):
        response = MagicMock()
        response.url = "https://www.douyin.com/aweme/v1/web/user/profile/self/"
        response.json = AsyncMock(return_value={"status_code": 8, "user": {"uid": "123"}})
        await login._read_login_response(response)
        self.assertIsNone(login._user)

    async def test_wait_returns_on_expiry(self):
        with patch.object(login, "login_status", AsyncMock(return_value={"status": "expired", "logged_in": False})):
            self.assertEqual((await login.wait_for_login(1))["status"], "expired")

    async def test_wait_has_deadline(self):
        async def slow_status():
            await asyncio.sleep(3)
        with patch.object(login, "login_status", slow_status):
            result = await login.wait_for_login(1)
            self.assertTrue(result["timed_out"])

    async def test_wait_rejects_invalid_timeout(self):
        with self.assertRaises(ValueError):
            await login.wait_for_login(0)

    async def test_mcp_returns_native_image_content(self):
        from fastmcp.utilities.types import Image
        from douyin_mcp.server import mcp
        image = Image(data=b"test-image", format="png")
        with patch("douyin_mcp.server.get_qrcode", AsyncMock(return_value=[
            {"status": "waiting_for_scan"}, image
        ])):
            tools = await mcp.get_tools()
            for name in ("get_login_qrcode", "prepare_login"):
                result = await tools[name].run({})
                self.assertEqual([block.type for block in result.content], ["text", "image"])


if __name__ == "__main__":
    unittest.main()
