import asyncio
import os
import tempfile
from pathlib import Path
import unittest
from urllib.parse import parse_qs, urlsplit
from time import time
from unittest.mock import AsyncMock, MagicMock, patch

from douyin_mcp import browser, login, server
from douyin_mcp.capture_defaults import CAPTURED_COMMON_QUERY, CAPTURED_USER_AGENT


def entry(path='/aweme/v1/web/comment/list/', **kwargs):
    return {'path': 'https://www.douyin.com' + path, 'timestamp': time(),
            'query': {}, 'status': 200, 'truncated': False, 'data': {}, **kwargs}


class DataTests(unittest.IsolatedAsyncioTestCase):
    async def test_verified_login_exports_reusable_http_session_without_signature_values(self):
        from douyin_mcp import api_session
        with tempfile.TemporaryDirectory() as root:
            target = Path(root) / "api-session.json"
            query = "&".join(f"{key}={value}" for key, value in
                list(CAPTURED_COMMON_QUERY.items()) + [
                    ("webid", "webid-sample"), ("msToken", "ms-token-sample"),
                    ("verifyFp", "verify-sample"), ("fp", "verify-sample"),
                    ("a_bogus", "do-not-save"), ("timestamp", "do-not-save"),
                    ("x-secsdk-web-signature", "do-not-save"),
                ])
            request = MagicMock()
            request.url = "https://www.douyin.com/aweme/v1/web/user/profile/self/?" + query
            request.all_headers = AsyncMock(return_value={
                "user-agent": CAPTURED_USER_AGENT,
                "accept-language": "zh-CN,zh;q=0.9",
                "cookie": "sessionid=not-saved-as-header",
                "authorization": "not-saved",
            })
            response = MagicMock()
            response.request = request
            page = MagicMock()
            page.context.cookies = AsyncMock(return_value=[
                {"name": "sessionid", "value": "session-sample", "domain": ".douyin.com", "path": "/"},
                {"name": "foreign", "value": "ignored", "domain": ".example.com", "path": "/"},
            ])
            payload = {"status_code": 0, "user": {"uid": "123", "sec_uid": "sec-123"}}
            with patch.object(api_session, "session_file", return_value=target):
                await api_session.save_session_from_profile_response(page, response, payload)
                saved = api_session.load_api_session()
            self.assertEqual(saved.account_user_id, "123")
            self.assertEqual(saved.account_sec_user_id, "sec-123")
            self.assertEqual(saved.user_agent, CAPTURED_USER_AGENT)
            self.assertEqual([cookie["name"] for cookie in saved.cookies], ["sessionid"])
            self.assertEqual(dict(saved.common_params)["webid"], "webid-sample")
            self.assertEqual(dict(saved.common_params)["msToken"], "ms-token-sample")
            self.assertNotIn("a_bogus", dict(saved.common_params))
            self.assertNotIn("timestamp", dict(saved.common_params))
            self.assertNotIn("x-secsdk-web-signature", dict(saved.common_params))
            self.assertNotIn("cookie", saved.headers)

    async def test_profile_http_request_matches_captured_business_parameters(self):
        import httpx
        from douyin_mcp import api_session
        captured_params = list(CAPTURED_COMMON_QUERY.items()) + [
            ("webid", "1234567890123456789"), ("uifid", "capture-uifid"),
            ("msToken", "capture-token"), ("verifyFp", "verify_capture"), ("fp", "verify_capture"),
        ]
        session = api_session.ApiSession(
            tuple(captured_params),
            {"user-agent": CAPTURED_USER_AGENT, "accept-language": "zh-CN,zh;q=0.9"},
            ({"name": "sessionid", "value": "test-session", "domain": ".douyin.com", "path": "/"},),
        )
        seen = {}

        async def handler(request):
            seen["request"] = request
            return httpx.Response(200, json={"status_code": 0, "user": {"sec_uid": "sec-test"}})

        def signer(query, user_agent=""):
            seen["unsigned_query"] = query
            seen["user_agent"] = user_agent
            return "test-signature"

        with patch.object(server, "load_api_session", return_value=session), patch.object(
            server, "get_a_bogus", side_effect=signer
        ):
            entry = await server._direct_api_get(
                "/aweme/v1/web/user/profile/other/",
                {"source": "channel_pc_web", "sec_user_id": "sec-test",
                 "personal_center_strategy": "1", "profile_other_record_enable": "1",
                 "land_to": "1"},
                "https://www.douyin.com/user/sec-test", httpx.MockTransport(handler),
            )

        request = seen["request"]
        query = parse_qs(urlsplit(str(request.url)).query)
        query_keys = [pair.split("=", 1)[0] for pair in urlsplit(str(request.url)).query.split("&")]
        self.assertEqual(query_keys[:4], ["device_platform", "aid", "channel", "source"])
        self.assertEqual(request.method, "GET")
        self.assertEqual(urlsplit(str(request.url)).path, "/aweme/v1/web/user/profile/other/")
        self.assertEqual(query["sec_user_id"], ["sec-test"])
        self.assertEqual(query["source"], ["channel_pc_web"])
        self.assertEqual(query["personal_center_strategy"], ["1"])
        self.assertEqual(query["profile_other_record_enable"], ["1"])
        self.assertEqual(query["land_to"], ["1"])
        self.assertEqual(query["device_platform"], ["webapp"])
        self.assertEqual(query["aid"], ["6383"])
        self.assertEqual(query["channel"], ["channel_pc_web"])
        self.assertEqual(query["webid"], ["1234567890123456789"])
        self.assertEqual(query["msToken"], ["capture-token"])
        self.assertEqual(query["a_bogus"], ["test-signature"])
        self.assertEqual(seen["user_agent"], CAPTURED_USER_AGENT)
        self.assertEqual(request.headers["cookie"], "sessionid=test-session")
        self.assertEqual(entry["data"]["user"]["sec_uid"], "sec-test")

    async def test_watch_later_http_request_uses_captured_route_parameters(self):
        import httpx
        from douyin_mcp import api_session
        params = tuple(list(CAPTURED_COMMON_QUERY.items()) + [
            ("webid", "1234567890123456789"), ("msToken", "capture-token"),
        ])
        session = api_session.ApiSession(params, {"user-agent": CAPTURED_USER_AGENT},
            ({"name": "sessionid", "value": "test-session", "domain": ".douyin.com"},))
        captured = {}
        async def handler(request):
            captured["request"] = request
            return httpx.Response(200, json={"status_code": 0, "items": [], "has_more": False, "offset": 0})
        with patch.object(server, "load_api_session", return_value=session), patch.object(
            server, "get_a_bogus", return_value="test-signature"
        ):
            entry = await server._direct_api_get("/aweme/v1/web/watchlater/list/",
                {"offset": "0", "list_type": "0", "operate_type": "0"},
                "https://www.douyin.com/user/self?showTab=watch_later", httpx.MockTransport(handler))
        query = parse_qs(urlsplit(str(captured["request"].url)).query)
        self.assertEqual(entry["data"]["status_code"], 0)
        self.assertEqual(entry["query"], {"offset": "0", "list_type": "0", "operate_type": "0"})
        self.assertEqual(query["list_type"], ["0"])
        self.assertEqual(query["operate_type"], ["0"])
        self.assertEqual(query["offset"], ["0"])
        self.assertIn("/aweme/v1/web/watchlater/list/", entry["path"])

    async def test_watch_history_http_request_uses_captured_cursor_and_count(self):
        import httpx
        from douyin_mcp import api_session
        session = api_session.ApiSession(tuple(list(CAPTURED_COMMON_QUERY.items()) + [
            ("webid", "1234567890123456789"), ("msToken", "capture-token"),
        ]), {"user-agent": CAPTURED_USER_AGENT},
            ({"name": "sessionid", "value": "test-session", "domain": ".douyin.com"},))
        captured = {}
        async def handler(request):
            captured["request"] = request
            return httpx.Response(200, json={"status_code": 0, "has_more": False, "max_cursor": 0})
        with patch.object(server, "load_api_session", return_value=session), patch.object(
            server, "get_a_bogus", return_value="test-signature"
        ):
            entry = await server._direct_api_get("/aweme/v1/web/history/read/",
                {"max_cursor": "0", "count": "20"},
                "https://www.douyin.com/user/self?showTab=record", httpx.MockTransport(handler))
        query = parse_qs(urlsplit(str(captured["request"].url)).query)
        self.assertEqual(query["max_cursor"], ["0"])
        self.assertEqual(query["count"], ["20"])
        self.assertEqual(entry["data"]["status_code"], 0)
        self.assertEqual(entry["path"], "https://www.douyin.com/aweme/v1/web/history/read/")

    async def test_following_http_request_uses_verified_account_ids_and_capture_options(self):
        import httpx
        from douyin_mcp import api_session
        user_id = "2828423544972148"
        sec_user_id = "MS4wLjABAAAANSzFRed-K_cxlegJOIJK7D-k0eiukNx2mypRYxWyo7vjT3BgXivtsATKmKsKDZz7"
        session = api_session.ApiSession(tuple(list(CAPTURED_COMMON_QUERY.items()) + [
            ("webid", "1234567890123456789"), ("msToken", "capture-token"),
        ]), {"user-agent": CAPTURED_USER_AGENT}, (), user_id, sec_user_id)
        captured = {}
        async def handler(request):
            captured["request"] = request
            return httpx.Response(200, json={"status_code": 0, "followings": [], "has_more": False})
        route_params = {"user_id": session.account_user_id, "sec_user_id": session.account_sec_user_id,
            "offset": "0", "min_time": "0", "max_time": "0", "count": "20",
            "source_type": "4", "gps_access": "0", "address_book_access": "0", "is_top": "1"}
        with patch.object(server, "load_api_session", return_value=session), patch.object(
            server, "get_a_bogus", return_value="test-signature"
        ):
            entry = await server._direct_api_get("/aweme/v1/web/user/following/list/", route_params,
                "https://www.douyin.com/follow", httpx.MockTransport(handler))
        query = parse_qs(urlsplit(str(captured["request"].url)).query)
        for key, expected in route_params.items():
            self.assertEqual(query[key], [expected])
        self.assertEqual(entry["data"]["status_code"], 0)

    async def test_comment_page_merge_deduplicates_by_comment_id_and_keeps_cursor_metadata(self):
        first = entry(query={'aweme_id': '9', 'cursor': '0'}, data={
            'comments': [{'cid': 'a', 'text': 'first'}, {'cid': 'b', 'text': 'second'}],
            'cursor': 2, 'has_more': 1, 'total': 3})
        second = entry(query={'aweme_id': '9', 'cursor': '2'}, data={
            'comments': [{'cid': 'b', 'text': 'duplicate'}, {'cid': 'c', 'text': 'third'}],
            'cursor': 4, 'has_more': 0, 'total': 3})
        result = server._merge_comment_entries([first, second], 10)
        self.assertEqual([x['cid'] for x in result['data']['comments']], ['a', 'b', 'c'])
        self.assertEqual(result['data']['cursor'], 4)
        self.assertEqual(result['data']['has_more'], 0)
        self.assertEqual(result['items_returned'], 3)
        self.assertTrue(result['pagination_performed'])
        self.assertEqual(result['pages_fetched'], 2)

    async def test_comment_page_collection_requests_cursor_pages_directly(self):
        first = entry(query={'aweme_id': '9', 'cursor': '0'}, data={
            'comments': [{'cid': 'a', 'text': 'first'}], 'cursor': 1, 'has_more': 1})
        second = entry(query={'aweme_id': '9', 'cursor': '1'}, data={
            'comments': [{'cid': 'b', 'text': 'second'}], 'cursor': 2, 'has_more': 0})
        page = MagicMock()
        with patch.object(server, '_direct_comment_page', AsyncMock(side_effect=[first, second])) as request:
            pages = await server._collect_comment_pages(page, '/aweme/v1/web/comment/list/',
                                                        {'aweme_id': '9'}, 20)
        self.assertEqual(pages, [first, second])
        self.assertEqual(request.await_count, 2)
        self.assertEqual(request.await_args_list[0].args[2],
                         {'aweme_id': '9', 'cursor': '0', 'count': 10})
        self.assertEqual(request.await_args_list[1].args[2],
                         {'aweme_id': '9', 'cursor': '1', 'count': 10})

    async def test_direct_comment_request_uses_same_origin_fetch_and_saved_credentials(self):
        page = MagicMock()
        page.evaluate = AsyncMock(return_value={'status': 200, 'data': {
            'status_code': 0, 'comments': [{'cid': 'a'}], 'cursor': 1, 'has_more': 0}})
        result = await server._direct_comment_page(
            page, '/aweme/v1/web/comment/list/',
            {'aweme_id': '9', 'cursor': '0', 'count': 10})
        self.assertEqual(result['data']['comments'][0]['cid'], 'a')
        script = page.evaluate.await_args.args[0]
        self.assertIn("credentials: 'include'", script)
        self.assertIn('fetch(url', script)

    async def test_browser_creates_full_profile_directory_before_launch(self):
        previous_context, previous_playwright = browser._context, browser._playwright
        with tempfile.TemporaryDirectory() as root:
            home = Path(root) / 'data'
            profile = home / 'browser-profile'
            context = MagicMock()
            context.route = AsyncMock()
            context.on = MagicMock()
            context.set_default_timeout = MagicMock()
            playwright = MagicMock()
            playwright.chromium.launch_persistent_context = AsyncMock(return_value=context)
            browser._context = None
            browser._playwright = playwright
            try:
                with patch.object(browser, 'HOME', home), patch.object(browser, 'PROFILE', profile), patch.dict(
                    os.environ, {'DOUYIN_STEALTH': '0', 'DOUYIN_CONTAINER': '0', 'DOUYIN_PROXY': ''}
                ):
                    self.assertIs(await browser.context(), context)
                    self.assertTrue(profile.is_dir())
                    self.assertEqual(playwright.chromium.launch_persistent_context.await_args.args[0], str(profile))
            finally:
                browser._context, browser._playwright = previous_context, previous_playwright

    async def test_browser_modes_only_change_headless_option(self):
        with patch.object(browser, "_is_root", lambda: False):
            with patch.dict(os.environ, {"DOUYIN_HEADLESS": "0", "DOUYIN_CONTAINER": "0", "DOUYIN_PROXY": ""}):
                visible = browser.launch_options()
            with patch.dict(os.environ, {"DOUYIN_HEADLESS": "1", "DOUYIN_CONTAINER": "0", "DOUYIN_PROXY": ""}):
                headless = browser.launch_options()
        self.assertFalse(visible.pop("headless"))
        self.assertTrue(headless.pop("headless"))
        self.assertEqual(visible, headless)
        self.assertEqual(headless["channel"], "chromium")
        self.assertEqual(headless["args"], [])
        self.assertEqual(headless["user_agent"], browser.CAPTURED_USER_AGENT)
        self.assertNotIn("ignore_default_args", headless)
        self.assertNotIn("ignore_https_errors", headless)

    async def test_headless_is_configured_or_inferred_from_the_display(self):
        with patch.object(browser.os, "name", "posix"):
            with patch.dict(os.environ, {"DISPLAY": "", "WAYLAND_DISPLAY": ""}):
                with patch.dict(os.environ, {"DOUYIN_HEADLESS": ""}):
                    self.assertTrue(browser.wants_headless())
                with patch.dict(os.environ, {"DISPLAY": ":0"}):
                    with patch.dict(os.environ, {"DOUYIN_HEADLESS": ""}):
                        self.assertFalse(browser.wants_headless())
                with patch.dict(os.environ, {"DOUYIN_HEADLESS": "1"}):
                    self.assertTrue(browser.wants_headless())
                with patch.dict(os.environ, {"DISPLAY": ":0", "DOUYIN_HEADLESS": "0"}):
                    self.assertFalse(browser.wants_headless())
            with patch.object(browser.os, "name", "nt"):
                with patch.dict(os.environ, {"DOUYIN_HEADLESS": ""}):
                    self.assertFalse(browser.wants_headless())

    async def test_root_gets_the_container_flags_even_unconfigured(self):
        with patch.object(browser, "_is_root", lambda: True):
            with patch.object(browser.os, "name", "posix"):
                with patch.dict(os.environ, {"DOUYIN_CONTAINER": "0", "DOUYIN_PROXY": ""}):
                    options = browser.launch_options()
        self.assertEqual(options["args"], ["--no-sandbox", "--disable-dev-shm-usage"])

    async def test_launch_summary_reports_the_container_relevant_settings(self):
        with patch.dict(os.environ, {"DOUYIN_HEADLESS": "1", "DOUYIN_CONTAINER": "1",
                                     "DOUYIN_STEALTH": "1", "DOUYIN_PROXY": "",
                                     "DOUYIN_USER_AGENT": ""}):
            summary = browser.launch_summary()
        for key in ("headless", "container", "root", "display", "args", "stealth",
                    "proxy", "user_agent", "viewport", "home", "profile",
                    "profile_exists"):
            self.assertIn(key, summary)
        self.assertTrue(summary["headless"])
        self.assertTrue(summary["container"])
        self.assertEqual(summary["user_agent"], "captured")
        self.assertEqual(summary["viewport"]["width"], browser.CAPTURED_VIEWPORT["width"])

    async def test_container_launch_flags_and_proxy_are_separate(self):
        with patch.dict(os.environ, {"DOUYIN_HEADLESS": "1", "DOUYIN_CONTAINER": "1", "DOUYIN_PROXY": "http://127.0.0.1:9000"}):
            options = browser.launch_options()
        self.assertEqual(options["args"], ["--no-sandbox", "--disable-dev-shm-usage"])
        self.assertEqual(options["proxy"], {"server": "http://127.0.0.1:9000"})

    async def test_captured_request_headers_are_configured(self):
        with patch.dict(os.environ, {"DOUYIN_STEALTH": "1", "DOUYIN_HEADLESS": "1", "DOUYIN_CONTAINER": "0", "DOUYIN_PROXY": "", "DOUYIN_SEC_CH_UA": ""}):
            options = browser.launch_options()
        headers = options["extra_http_headers"]
        self.assertNotIn("Accept", headers)
        self.assertEqual(headers["Accept-Language"], "zh-CN,zh;q=0.9")
        self.assertEqual(headers["sec-ch-ua"], browser.CAPTURED_SEC_CH_UA)
        self.assertEqual(headers["sec-ch-ua-mobile"], "?0")
        self.assertEqual(headers["sec-ch-ua-platform"], '"Windows"')
        self.assertEqual(headers["sec-ch-ua"], browser.CAPTURED_SEC_CH_UA)

    async def test_captured_accept_is_applied_only_to_douyin_api_requests(self):
        from urllib.parse import urlsplit
        class Request:
            def __init__(self, url):
                self.url = url
            async def all_headers(self):
                return {"accept": "text/html"}
        class Route:
            def __init__(self, url):
                self.request = Request(url)
                self.headers = None
                self.continued = False
            async def continue_(self, headers=None):
                self.headers = headers
                self.continued = True
        context = MagicMock()
        context.route = AsyncMock()
        await browser._apply_captured_api_headers(context)
        handler = context.route.call_args.args[1]
        api = Route("https://www.douyin.com/passport/web/get_qrcode/")
        doc = Route("https://www.douyin.com/jingxuan")
        await handler(api)
        await handler(doc)
        self.assertEqual(api.headers["accept"], "application/json, text/javascript")
        self.assertIsNone(doc.headers)

    async def test_lifespan_closes_resources_on_error_without_startup_browser(self):
        with patch.object(server, "close_login", AsyncMock()) as login_close, patch.object(
            server, "close", AsyncMock()
        ) as browser_close, patch.object(server, "page_at", AsyncMock()) as navigate:
            with self.assertRaises(RuntimeError):
                async with server.browser_lifespan(None):
                    raise RuntimeError("test shutdown")
            login_close.assert_awaited_once()
            browser_close.assert_awaited_once()
            navigate.assert_not_awaited()

    async def test_json_size_uses_utf8_bytes(self):
        response = MagicMock()
        response.url = "https://www.douyin.com/aweme/v1/web/aweme/post/"
        response.all_headers = AsyncMock(return_value={"content-type": "application/json"})
        response.json = AsyncMock(return_value={"text": "你好你好你好你好你好"})
        old = list(browser._responses)
        browser._responses.clear()
        try:
            with patch.object(browser, "MAX_CAPTURED_JSON_BYTES", 30):
                await browser._save_response(response)
            self.assertTrue(browser._responses[-1]["truncated"])
            self.assertIsNone(browser._responses[-1]["data"])
        finally:
            browser._responses[:] = old

    async def test_exact_path_prevents_reply_matching_comment_list(self):
        with patch.object(server, 'recent_responses', return_value=[
            entry('/aweme/v1/web/comment/list/reply/')
        ]):
            self.assertIsNone(server._latest_response('/aweme/v1/web/comment/list/'))

    async def test_freshness_and_business_ids_are_checked(self):
        old = entry(timestamp=1, query={'aweme_id': '1'})
        other = entry(query={'aweme_id': '2'})
        with patch.object(server, 'recent_responses', return_value=[old, other]):
            self.assertIsNone(server._latest_response('/aweme/v1/web/comment/list/', {'aweme_id': '1'}, after=2))

    async def test_navigation_never_falls_back_to_old_cache(self):
        with patch.object(server, 'page_at', AsyncMock()), patch.object(
            server, '_wait_response', AsyncMock(return_value=None)
        ), patch.object(server, 'recent_responses', return_value=[entry(timestamp=1)]):
            _, result = await server._open_for_response('https://www.douyin.com/', '/aweme/v1/web/comment/list/')
        self.assertIsNone(result)

    async def test_media_urls_preserve_query_and_length(self):
        url = 'https://example.com/video?token=' + 'x' * 2500
        result = server._compact_data({'aweme_detail': {'video': {'play_addr': {'url_list': [url]}}}}, 20)
        self.assertEqual(result['aweme_detail']['video']['play_addr']['url_list'], [url])

    async def test_data_page_never_reuses_login_page(self):
        old = browser._page
        browser._page = None
        ctx = MagicMock()
        login_page = MagicMock()
        data_page = MagicMock()
        data_page.is_closed.return_value = False
        ctx.pages = [login_page]
        ctx.new_page = AsyncMock(return_value=data_page)
        try:
            with patch.object(browser, 'context', AsyncMock(return_value=ctx)), patch.object(browser, '_watch_page'):
                self.assertIs(await browser.current_page(), data_page)
                self.assertIs(await browser.current_page(), data_page)
            ctx.new_page.assert_awaited_once()
        finally:
            browser._page = old

    async def test_passport_responses_are_excluded_from_generic_cache(self):
        response = MagicMock()
        response.url = 'https://www.douyin.com/passport/web/check_qrconnect/'
        response.all_headers = AsyncMock()
        await browser._save_response(response)
        response.all_headers.assert_not_awaited()

    async def test_concurrent_navigation_is_serialized(self):
        active = 0
        peak = 0
        @server._serialized
        async def action():
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            await asyncio.sleep(0.01)
            active -= 1
        await asyncio.gather(action(), action(), action())
        self.assertEqual(peak, 1)

    async def test_failed_profile_invalidates_previous_login(self):
        old = login._user
        verified = login._verified_at
        login._user = {'uid': '123'}
        response = MagicMock()
        response.url = 'https://www.douyin.com/aweme/v1/web/user/profile/self/'
        response.json = AsyncMock(return_value={'status_code': 8})
        try:
            await login._read_login_response(response)
            self.assertIsNone(login._user)
        finally:
            login._user = old
            login._verified_at = verified

    async def test_closed_login_page_cannot_update_new_login(self):
        response = MagicMock()
        response.url = 'https://www.douyin.com/passport/web/check_qrconnect/'
        response.json = AsyncMock(return_value={'data': {'error_code': 0, 'status': 'confirmed'}})
        old = login._poll_status
        try:
            login._poll_status = None
            await login._read_login_response(response, MagicMock())
            self.assertIsNone(login._poll_status)
        finally:
            login._poll_status = old

    async def test_tool_schemas_survive_serialization_wrapper(self):
        tools = await server.mcp.get_tools()
        self.assertIn('keyword', tools['search_videos'].parameters['properties'])
        self.assertIn('offset', tools['search_videos'].parameters['properties'])
        self.assertIn('count', tools['get_homepage'].parameters['properties'])
        self.assertIn('list_my_likes', tools)

    async def test_video_id_from_url_accepts_bare_numeric_id(self):
        self.assertEqual(await server._video_id_from_url("7721332437402747131"), "7721332437402747131")

    async def test_direct_api_get_unsigned_omits_abogus_and_preserves_order(self):
        import httpx
        from douyin_mcp import api_session
        params = tuple(list(CAPTURED_COMMON_QUERY.items()) + [
            ("webid", "1234567890123456789"), ("msToken", "capture-token"),
        ])
        session = api_session.ApiSession(params, {"user-agent": CAPTURED_USER_AGENT},
            ({"name": "sessionid", "value": "test-session", "domain": ".douyin.com"},))
        seen = {}
        async def handler(request):
            seen["url"] = str(request.url)
            seen["headers"] = request.headers
            return httpx.Response(200, json={"status_code": 0, "aweme_list": []})
        with patch.object(server, "load_api_session", return_value=session), patch.object(
            server, "get_a_bogus", side_effect=AssertionError("should not sign")
        ):
            await server._direct_api_get(
                "/aweme/v1/web/history/read/",
                {"max_cursor": "0", "count": "20"},
                "https://www.douyin.com/user/self?showTab=record",
                httpx.MockTransport(handler), sign=False, route_first=True,
            )
        keys = [pair.split("=", 1)[0] for pair in urlsplit(seen["url"]).query.split("&")]
        self.assertEqual(keys[:3], ["max_cursor", "count", "device_platform"])
        self.assertNotIn("a_bogus", keys)
        self.assertEqual(seen["headers"]["sec-fetch-site"], "same-origin")

    async def test_search_videos_uses_http_and_flags_verify_check(self):
        mock_entry = entry('/aweme/v1/web/general/search/single/', data={
            'status_code': 0, 'data': [], 'cursor': 0, 'has_more': 0,
            'search_nil_info': {'search_nil_type': 'verify_check', 'text_type': 9},
        })
        with patch.object(server, "_direct_api_get", AsyncMock(return_value=mock_entry)) as req:
            result = await server.search_videos.fn("python", offset=0, count=10)
        self.assertEqual(result["source"], "http_api")
        self.assertTrue(result["verification_required"])
        self.assertTrue(req.await_args.kwargs.get("sign", True))
        self.assertEqual(req.await_args.args[0], "/aweme/v1/web/general/search/single/")

    async def test_get_homepage_uses_http_module_feed(self):
        from douyin_mcp import api_session
        params = tuple(list(CAPTURED_COMMON_QUERY.items()) + [
            ("webid", "1234567890123456789"), ("msToken", "capture-token"),
        ])
        session = api_session.ApiSession(params, {"user-agent": CAPTURED_USER_AGENT},
            ({"name": "sessionid", "value": "test-session", "domain": ".douyin.com"},))
        mock_entry = entry('/aweme/v2/web/module/feed/', data={
            'status_code': 0, 'aweme_list': [{'aweme_id': '123', 'desc': 'hi'}], 'has_more': 1,
        })
        with patch.object(server, "load_api_session", return_value=session), patch.object(
            server, "_direct_api_post_form", AsyncMock(return_value=mock_entry)
        ) as req:
            result = await server.get_homepage.fn(count=5, refresh_index=2)
        self.assertEqual(result["source"], "http_api")
        self.assertEqual(req.await_args.args[0], "/aweme/v2/web/module/feed/")
        self.assertTrue(req.await_args.kwargs.get("sign", True))
        q = dict(req.await_args.kwargs["query_params"])
        self.assertEqual(q["count"], "5")
        self.assertEqual(q["refresh_index"], "2")
        self.assertNotIn("install_time", q)

    async def test_get_video_detail_calls_multi_detail_signed(self):
        mock_entry = entry('/aweme/v1/web/multi/aweme/detail/', data={
            'status_code': 0, 'aweme_details': [{'aweme_id': '7721332437402747131', 'desc': 'ok'}],
        })
        with patch.object(server, "_direct_api_post_form", AsyncMock(return_value=mock_entry)) as req:
            result = await server.get_video_detail.fn("7721332437402747131")
        self.assertEqual(result["source"], "http_api")
        self.assertTrue(req.await_args.kwargs.get("sign", True))
        self.assertEqual(result["api"]["data"]["aweme_detail"]["aweme_id"], "7721332437402747131")

    async def test_session_health_reports_missing_and_stale_without_secrets(self):
        import json
        from douyin_mcp import api_session
        with tempfile.TemporaryDirectory() as root:
            missing = Path(root) / "absent.json"
            with patch.object(api_session, "session_file", return_value=missing):
                health = api_session.session_health()
            self.assertFalse(health["exists"])
            self.assertFalse(health["valid"])

            target = Path(root) / "api-session.json"
            target.write_text(json.dumps({
                "version": 1,
                "saved_at": time() - 3600,
                "common_params": list(CAPTURED_COMMON_QUERY.items()) + [
                    ("webid", "123456"), ("msToken", "secret-token"),
                ],
                "headers": {"user-agent": CAPTURED_USER_AGENT},
                "cookies": [{"name": "sessionid", "value": "secret-cookie", "domain": ".douyin.com"}],
                "account_user_id": "123",
                "account_sec_user_id": "sec-123",
            }), encoding="utf-8")
            with patch.object(api_session, "session_file", return_value=target), patch.dict(
                os.environ, {"DOUYIN_SESSION_MAX_AGE_SECONDS": "60"}
            ):
                health = api_session.session_health()
            self.assertTrue(health["exists"])
            self.assertTrue(health["valid"])
            self.assertTrue(health["stale"])
            self.assertNotIn("secret-token", json.dumps(health))
            self.assertNotIn("secret-cookie", json.dumps(health))

    async def test_parse_api_response_classifies_errors(self):
        import httpx
        with self.assertRaises(server.DouyinApiError) as ctx401:
            server._parse_api_response("/aweme/v1/web/user/profile/self/", httpx.Response(401))
        self.assertEqual(ctx401.exception.kind, "auth_expired")

        with self.assertRaises(server.DouyinApiError) as ctx403:
            server._parse_api_response(
                "/aweme/v1/web/aweme/post/",
                httpx.Response(403, text="Blocked by ArgusSecurityPlugin Signature Not Found"),
            )
        self.assertEqual(ctx403.exception.kind, "http_forbidden")
        self.assertIn("ArgusSecurityPlugin", ctx403.exception.hint)

        with self.assertRaises(server.DouyinApiError) as ctx_empty:
            server._parse_api_response(
                "/aweme/v1/web/user/profile/other/",
                httpx.Response(200, content=b"", headers={"content-type": "application/json"}),
            )
        self.assertEqual(ctx_empty.exception.kind, "empty_response")

    async def test_send_with_retry_retries_503_but_not_403(self):
        import httpx
        attempts = {"503": 0, "403": 0}
        async def handler_503(request):
            attempts["503"] += 1
            if attempts["503"] == 1:
                return httpx.Response(503)
            return httpx.Response(200, json={"status_code": 0})
        async def handler_403(request):
            attempts["403"] += 1
            return httpx.Response(403, text="denied")

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler_503)) as client:
            resp = await server._send_with_retry(client, "GET", "https://www.douyin.com/x", "/x", headers={})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(attempts["503"], 2)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler_403)) as client:
            resp = await server._send_with_retry(client, "GET", "https://www.douyin.com/x", "/x", headers={})
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(attempts["403"], 1)

    async def test_get_hot_search_uses_captured_params_and_formats_items(self):
        mock_entry = entry('/aweme/v1/web/hot/search/list/', data={
            'status_code': 0,
            'data': {'word_list': [
                {'position': 1, 'word': '热搜一', 'hot_value': 12345, 'label': 3},
                {'position': 2, 'word': '热搜二', 'hot_value': 6789, 'label': 0},
            ]},
        })
        with patch.object(server, "_direct_api_get", AsyncMock(return_value=mock_entry)) as req:
            result = await server.get_hot_search.fn(limit=1)
        self.assertTrue(result["found"])
        self.assertEqual(result["items_returned"], 1)
        self.assertEqual(result["items"][0]["word"], "热搜一")
        self.assertTrue(req.await_args.kwargs.get("sign", True))
        self.assertEqual(req.await_args.args[1], {
            "detail_list": "1", "source": "6", "main_billboard_count": "5",
        })

    async def test_response_meta_flags_auth_expired_and_pagination(self):
        meta = server._response_meta({"status_code": 8, "has_more": 1, "max_cursor": 99, "aweme_list": [{}, {}]}, 10)
        self.assertTrue(meta["auth_expired"])
        self.assertTrue(meta["has_more"])
        self.assertEqual(meta["next_cursor"], 99)
        self.assertEqual(meta["items_returned"], 2)


if __name__ == '__main__':
    unittest.main()

