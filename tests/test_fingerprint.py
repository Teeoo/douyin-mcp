"""Locally generated fingerprint tokens: shape, payload, minting."""
import base64
import unittest
from pathlib import Path

from douyin_mcp import fingerprint
from douyin_mcp.api_session import ApiSession

REAL = "verify_mxydtz8u_jXw7lU0o_hZI6_4mSr_BLD2_8eRBKxD35ruA"
REAL_STAMP_MS = 1797924510894


class FakeResponse:
    def __init__(self, *, token: str = "", content: bytes = b"{}", status: int = 200):
        self.status_code = status
        self.content = content
        self.headers = {"x-ms-token": token} if token else {}


class FakeClient:
    def __init__(self, response):
        self.response = response
        self.calls: list[dict] = []

    async def post(self, url, headers=None, content=None):
        self.calls.append({"url": url, "headers": headers, "content": content})
        return self.response


def session(**values) -> ApiSession:
    params = {"device_platform": "webapp", "aid": "6383", "msToken": "old-ms",
              "verifyFp": "old-fp", "fp": "old-fp"}
    params.update(values)
    cookies = ({"name": "s_v_web_id", "value": "old-fp", "domain": ".douyin.com"},
               {"name": "sid_tt", "value": "x", "domain": ".douyin.com"})
    return ApiSession(tuple(params.items()), {"user-agent": "ua"}, cookies, "1", "sec")


class Base36Tests(unittest.TestCase):
    def test_matches_javascript_tostring(self):
        self.assertEqual(fingerprint.base36(REAL_STAMP_MS), "mxydtz8u")
        self.assertEqual(fingerprint.base36(0), "0")
        self.assertEqual(fingerprint.base36(35), "z")
        self.assertEqual(fingerprint.base36(36), "10")

    def test_decodes_back(self):
        text = fingerprint.base36(REAL_STAMP_MS)
        back = sum(fingerprint.BASE36_ALPHABET.index(letter) * 36 ** (len(text) - 1 - index)
                   for index, letter in enumerate(text))
        self.assertEqual(back, REAL_STAMP_MS)


class SVWebIdTests(unittest.TestCase):
    def test_shape_of_the_real_value(self):
        parts = REAL.split("_")
        self.assertEqual(parts[0], "verify")
        self.assertEqual(parts[1], "mxydtz8u")
        tail = "_".join(parts[2:])
        self.assertEqual(len(tail), 36)
        self.assertEqual([index for index, letter in enumerate(tail) if letter == "_"],
                         list(fingerprint.TAIL_SEPARATORS))
        self.assertEqual(tail[fingerprint.TAIL_VERSION_INDEX], "4")
        self.assertIn(tail[fingerprint.TAIL_VARIANT_INDEX], "89AB")

    def test_generated_value_has_the_same_shape(self):
        for _ in range(20):
            value = fingerprint.s_v_web_id()
            parts = value.split("_")
            stamp, tail = parts[1], "_".join(parts[2:])
            self.assertEqual(len(tail), 36)
            self.assertEqual(tail[fingerprint.TAIL_VERSION_INDEX], "4")
            self.assertIn(tail[fingerprint.TAIL_VARIANT_INDEX], "89AB")
            self.assertTrue(all(letter in fingerprint.TAIL_ALPHABET or letter == "_"
                                for letter in tail))
            self.assertTrue(stamp)
            self.assertTrue(all(letter in fingerprint.BASE36_ALPHABET for letter in stamp))

    def test_stamp_is_the_clock(self):
        value = fingerprint.s_v_web_id(REAL_STAMP_MS)
        self.assertTrue(value.startswith("verify_mxydtz8u_"))

    def test_values_do_not_repeat(self):
        values = {fingerprint.s_v_web_id() for _ in range(12)}
        self.assertEqual(len(values), 12)


class PayloadTests(unittest.TestCase):
    def test_bundled_payload_is_a_real_str_data_blob(self):
        chosen = fingerprint.load_mssdk_payload()
        self.assertIsNotNone(chosen)
        route, body = chosen
        self.assertEqual(route, "/web/r/token")
        self.assertGreater(len(body), 5000)
        self.assertIn(b"strData", body)

    def test_local_file_wins_over_the_bundle(self):
        import tempfile
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "mssdk-payload.json"
            fingerprint.save_mssdk_payload(b"hello-body", route="/web/common", path=path)
            original = fingerprint.payload_file
            fingerprint.payload_file = lambda: path
            try:
                chosen = fingerprint.load_mssdk_payload()
            finally:
                fingerprint.payload_file = original
            self.assertIsNotNone(chosen)
            self.assertEqual(chosen, ("/web/common", b"hello-body"))

    def test_mint_url_carries_the_current_token(self):
        url = fingerprint.mint_url("/web/r/token", current="abc")
        self.assertTrue(url.startswith("https://mssdk.bytedance.com/web/r/token?"))
        self.assertIn("ms_appid=6383", url)
        self.assertIn("msToken=abc", url)
        self.assertNotIn("msToken", fingerprint.mint_url("/web/r/token"))


class MintTests(unittest.IsolatedAsyncioTestCase):
    async def test_reads_the_header(self):
        client = FakeClient(FakeResponse(token="x" * 184))
        token = await fingerprint.mint_ms_token(payload=b"blob", route="/web/r/token",
                                                current="old", client=client)
        self.assertEqual(len(token), 184)
        self.assertEqual(client.calls[0]["content"], b"blob")
        self.assertIn("msToken=old", client.calls[0]["url"])
        self.assertEqual(client.calls[0]["headers"]["origin"], "https://www.douyin.com")

    async def test_missing_header_is_an_error_with_a_hint(self):
        client = FakeClient(FakeResponse(token="", content=b'{"resultCode":-2}'))
        with self.assertRaises(fingerprint.FingerprintError) as caught:
            await fingerprint.mint_ms_token(payload=b"blob", client=client)
        self.assertIn("-2", str(caught.exception))
        self.assertIn("payload", caught.exception.hint)

    async def test_without_a_payload(self):
        original_file, original_bundle = fingerprint.payload_file, \
            fingerprint.bundled_payload_file
        fingerprint.payload_file = lambda: Path("missing-mssdk-payload.json")
        fingerprint.bundled_payload_file = lambda: Path("missing-bundled.json")
        try:
            with self.assertRaises(fingerprint.FingerprintError):
                await fingerprint.mint_ms_token(client=FakeClient(FakeResponse(token="x" * 184)))
        finally:
            fingerprint.payload_file = original_file
            fingerprint.bundled_payload_file = original_bundle


class RefreshTests(unittest.IsolatedAsyncioTestCase):
    async def test_swaps_the_three_values_and_syncs_the_cookie(self):
        client = FakeClient(FakeResponse(token="m" * 184))
        fresh = await fingerprint.refresh_session(session(), client=client)
        params = dict(fresh.common_params)
        self.assertEqual(params["msToken"], "m" * 184)
        self.assertEqual(params["verifyFp"], params["fp"])
        self.assertNotEqual(params["verifyFp"], "old-fp")
        cookies = {cookie["name"]: cookie["value"] for cookie in fresh.cookies}
        self.assertEqual(cookies["s_v_web_id"], params["verifyFp"])
        self.assertEqual(cookies["sid_tt"], "x")
        self.assertEqual(dict(fresh.common_params)["device_platform"], "webapp")

    async def test_either_half_can_be_left_alone(self):
        client = FakeClient(FakeResponse(token="m" * 184))
        only_ms = await fingerprint.refresh_session(session(), mint_ms=True,
                                                    fresh_fp=False, client=client)
        self.assertEqual(dict(only_ms.common_params)["verifyFp"], "old-fp")
        self.assertEqual(dict(only_ms.common_params)["msToken"], "m" * 184)
        only_fp = await fingerprint.refresh_session(session(), mint_ms=False,
                                                    fresh_fp=True, client=client)
        self.assertEqual(dict(only_fp.common_params)["msToken"], "old-ms")
        self.assertNotEqual(dict(only_fp.common_params)["verifyFp"], "old-fp")

    def test_status_reports_the_bundled_payload(self):
        status = fingerprint.status()
        self.assertTrue(status["bundled_present"])
        self.assertEqual(status["source"], "bundled")
        self.assertEqual(status["payload_bytes"], 8919)


if __name__ == "__main__":
    unittest.main()