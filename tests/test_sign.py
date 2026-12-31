"""Tests for the two a_bogus backends and the ``DOUYIN_SIGN_BACKEND`` switch."""

import os
import re
import unittest
from unittest.mock import patch

from douyin_mcp.douyin_sign import sign as sign_module
from douyin_mcp.douyin_sign.prod_sign import PATCHES, SIGN_PROG, build_src

QUERY = ("device_platform=webapp&aid=6383&channel=channel_pc_web&keyword=cat&cursor=0"
         "&count=10&pc_client_type=1&search_channel=aweme_general")
USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/161.0.0.0 Safari/537.36")
#: The real browser emits 184 or 188 characters; anything else means drift.
EXPECTED_LENGTHS = {184, 188}


class SignBackendTests(unittest.TestCase):
    def setUp(self):
        self._backend = os.environ.get(sign_module._BACKEND_ENV)

    def tearDown(self):
        if self._backend is None:
            os.environ.pop(sign_module._BACKEND_ENV, None)
        else:
            os.environ[sign_module._BACKEND_ENV] = self._backend

    def _with_backend(self, backend):
        os.environ[sign_module._BACKEND_ENV] = backend

    def test_bundled_is_the_pristine_cdn_file(self):
        from douyin_mcp.douyin_sign import prod_sign
        pristine = prod_sign._load("bdms_1.0.1.19_fix.js")
        self.assertNotIn("window.__jscope", pristine)
        self.assertNotIn("window.__Y", pristine)
        source = build_src()
        self.assertEqual(source.count("window.__jscope=window.__jscope"), 1)
        self.assertEqual(source.count("window.__Y=Y"), 1)
        # The patches only add host hooks; nothing else in the algorithm moves.
        self.assertEqual(
            len(source) - len(pristine),
            sum(len(new) - len(old) for old, new in PATCHES),
        )

    def test_signing_entry_point_is_program_103(self):
        from douyin_mcp.douyin_sign import prod_sign
        self.assertEqual(prod_sign.SIGN_PROG, 103)
        self.assertTrue(callable(prod_sign.ProdSigner.get_instance().sign))

    def test_production_backend_emits_real_family(self):
        self._with_backend("prod")
        value = sign_module.get_a_bogus(QUERY, "", USER_AGENT)
        self.assertIn(len(value), EXPECTED_LENGTHS)
        self.assertRegex(value, r"^[A-Za-z0-9+/=_-]+$")
        self.assertEqual(sign_module.signer_status()["signer"], "prod")

    def test_port_backend_emits_same_family(self):
        self._with_backend("port")
        value = sign_module.get_a_bogus(QUERY, "", USER_AGENT)
        self.assertIn(len(value), EXPECTED_LENGTHS)
        self.assertRegex(value, r"^[A-Za-z0-9+/=_-]+$")
        self.assertEqual(sign_module.signer_status()["signer"], "port")

    def test_both_backends_agree_on_structure(self):
        allowed = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/=-_")
        for backend in ("prod", "port"):
            self._with_backend(backend)
            values = [sign_module.get_a_bogus(QUERY, "", USER_AGENT) for _ in range(8)]
            for value in values:
                self.assertIn(len(value), EXPECTED_LENGTHS)
                self.assertTrue(set(value) <= allowed, value)
                # "=" is padding, so it is short and only ever trailing.
                self.assertLessEqual(value.count("="), 2)
                self.assertNotIn("=", value[:-1])
            self.assertNotEqual(len(set(values)), 1)

    def test_auto_falls_back_to_the_port_when_the_vm_fails(self):
        self._with_backend("auto")
        with patch.object(sign_module, "get_prod_a_bogus", side_effect=RuntimeError("boom")):
            value = sign_module.get_a_bogus(QUERY, "", USER_AGENT)
        self.assertIn(len(value), EXPECTED_LENGTHS)
        status = sign_module.signer_status()
        self.assertEqual(status["signer"], "port")
        self.assertEqual(status["fallbacks"], 1)
        self.assertIn("boom", status["last_error"])

    def test_prod_backend_raises_instead_of_falling_back(self):
        self._with_backend("prod")
        with patch.object(sign_module, "get_prod_a_bogus", side_effect=RuntimeError("boom")):
            with self.assertRaises(sign_module.SignError):
                sign_module.get_a_bogus(QUERY, "", USER_AGENT)

    def test_unknown_backend_value_falls_back_to_auto(self):
        self._with_backend("nonsense")
        self.assertEqual(sign_module._backend(), "auto")

    def test_production_backend_survives_a_protobuf_body(self):
        """A protobuf post body is full of raw 0x0A/0x0D/0x00 bytes.

        They used to land inside a single-quoted JS literal and make the whole
        eval fail to parse, silently dropping every imapi request to the port.
        """
        from douyin_mcp.douyin_sign import prod_sign
        body = bytes(range(256)).decode("latin-1")
        self.assertIn("\n", body)
        self.assertIn("\r", body)
        self._with_backend("prod")
        value = prod_sign.ProdSigner.get_instance().sign(QUERY, body, USER_AGENT)
        self.assertIn(len(value), EXPECTED_LENGTHS)
        self.assertRegex(value, r"^[A-Za-z0-9+/=_-]+$")

    def test_signature_length_is_not_pinned_to_one_value(self):
        # The length varies intrinsically; two samples must not be identical either.
        self._with_backend("prod")
        first = sign_module.get_a_bogus(QUERY, "", USER_AGENT)
        second = sign_module.get_a_bogus(QUERY, "", USER_AGENT)
        self.assertNotEqual(first, second)
        self.assertRegex(first, re.compile(r"^[A-Za-z0-9+/=_-]+$"))


if __name__ == "__main__":
    unittest.main()