"""Offline tests for the Douyin IM protobuf layer: codec, frames, envelopes, receipts.

The four fixtures are verbatim captures (Reqable, tab ``live``, December 2026):

``CAPTURED_SEND``
    ``POST https://imapi.douyin.com/v1/message/send`` request, 1419 bytes.
``CAPTURED_SEND_RECEIPT``
    its 129-byte response (``f6.f100.f1`` = the server-assigned message id).
``CAPTURED_INFO_RESPONSE``
    ``POST /v2/conversation/get_info_list`` response, 1058 bytes.
``CAPTURED_CONVERSATION_KEY``
    the 53-byte ``f610`` value inside that request -- ``f1`` is a repeated
    *message*, and flattening it makes the server answer with an empty ``f6``.
"""
from __future__ import annotations

import asyncio
import base64
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qsl

from douyin_mcp import im
from douyin_mcp.api_session import ApiSession

CAPTURED_SEND = base64.b64decode("""
CGQQnk4aBTAuMS44IgAoAzAAOhgwZDUwOTM1OmZlYXQvcGMtaW0tZ3JvdXBCjQOiBokDCiUwOjE6MTExMzE4MDM0MDc2MTg2OToyODI4NDIzNTQ0OTcyMTQ4EAEYk4SJjJ7mvsBmIj57ImF3ZVR5cGUiOjcwMCwidHlwZSI6MCwicmljaFRleHRJbmZvcyI6W10sInRleHQiOiLlmIDlmIDlmIAifSoVChFzOm1lbnRpb25lZF91c2VycxIAKjsKE3M6Y2xpZW50X21lc3NhZ2VfaWQSJDRiMjUyMjg0LWViNmQtNDY2Ni05YzdhLTkyNzA3OTAxZTgxMyodCgdzOnN0aW1lEhIxNzk4NTIwOTM3NzA4LjEzNjUwBzp5MWxhV3h3SU93UkpPd1Zta2FSZThSdGVNQmE2aEVXSVZuTEk3cko5SHlHVUxnaHFVZFNNR3ZGNjFTb0RlYU5BSzBYb3g3TE0wVWljUzUwOXJZMXpJNGxRNjBFRjVCdmhtSjRXWTVYN1dmMVFlMHgwTk1ZT3lXNXF6SUIkNGIyNTIyODQtZWI2ZC00NjY2LTljN2EtOTI3MDc5MDFlODEzSgEwWglkb3V5aW5fcGNyA05hTnrrAQoXaWRlbnRpdHlfc2VjdXJpdHlfdG9rZW4SzwF7InRva2VuIjoiQ2oxS2JaU1FqZWtNY19EdWlQTVVkaGx3cUFoTkpWRTNKV2ZpNExjbEFLMVNBMnZKRTlFVkJyTTQzcFVhbXktWFl0UnV4TDVFZ2JtMnpxNVRhTXRqR2tvS1BBQUFBQUFBQUFBQUFBQlJVR0N3T1lYdW5tMnI5UkgxY0JIT2ZRMEZjZkJPeV9FbzJ6U1pNN2hTbGEyelREUDBVUGRYNFJoUXN2TkdoMUJOUGhDNnhhVU9HUGF4MFd3Z0FpSUJBMHcyb09VIn16MgobaWRlbnRpdHlfc2VjdXJpdHlfZGV2aWNlX2lkEhM3NzIyMDI2OTM2NDMyNTU5NjUxehkKFWlkZW50aXR5X3NlY3VyaXR5X2FpZBIAehMKC3Nlc3Npb25fYWlkEgQ2MzgzehAKC3Nlc3Npb25fZGlkEgEwehUKCGFwcF9uYW1lEglkb3V5aW5fcGN6FQoPcHJpb3JpdHlfcmVnaW9uEgJjbnp9Cgp1c2VyX2FnZW50Em9Nb3ppbGxhLzUuMCAoV2luZG93cyBOVCAxMC4wOyBXaW42NDsgeDY0KSBBcHBsZVdlYktpdC81MzcuMzYgKEtIVE1MLCBsaWtlIEdlY2tvKSBDaHJvbWUvMTYxLjAuMC4wIFNhZmFyaS81MzcuMzZ6FgoOY29va2llX2VuYWJsZWQSBHRydWV6GQoQYnJvd3Nlcl9sYW5ndWFnZRIFemgtQ056GQoQYnJvd3Nlcl9wbGF0Zm9ybRIFV2luMzJ6FwoMYnJvd3Nlcl9uYW1lEgdNb3ppbGxhenoKD2Jyb3dzZXJfdmVyc2lvbhJnNS4wIChXaW5kb3dzIE5UIDEwLjA7IFdpbjY0OyB4NjQpIEFwcGxlV2ViS2l0LzUzNy4zNiAoS0hUTUwsIGxpa2UgR2Vja28pIENocm9tZS8xNjEuMC4wLjAgU2FmYXJpLzUzNy4zNnoWCg5icm93c2VyX29ubGluZRIEdHJ1ZXoUCgxzY3JlZW5fd2lkdGgSBDE0NDB6FAoNc2NyZWVuX2hlaWdodBIDOTYweioKB3JlZmVyZXISH2h0dHBzOi8vd3d3LmRvdXlpbi5jb20vamluZ3h1YW56HgoNdGltZXpvbmVfbmFtZRINQXNpYS9TaGFuZ2hhaXoNCghkZXZpY2VJZBIBMHoNCghpcy1yZXRyeRIBMJABAaoBCmRvdXlpbl93ZWKyAQd3ZWJfc2Rr
""")
CAPTURED_SEND_RECEIPT = base64.b64decode("""
CGQQnk4YACICT0soADI3ogY0CLuMp8yujNCZaxgAIiQ0YjI1MjI4NC1lYjZkLTQ2NjYtOWM3YS05MjcwNzkwMWU4MTMoADoiMjAyNjEyMjkxMzA4NTdGM0YwQ0I3RTI2QkVFNjgyOEZFQVCkvM6BrDRY/b3Ogaw0aPTGsOX6jYMF
""")
CAPTURED_INFO_RESPONSE = base64.b64decode("""
COIEEJlOGAAiAk9LKAAy1geSJtIHCs8HCiUwOjE6MTExMzE4MDM0MDc2MTg2OToyODI4NDIzNTQ0OTcyMTQ4EJOEiYye5r7AZhgBInkxbGFXeHdJT3dSSk93Vm1rYVJlOFJ0ZU1CYTZoRVdJVm5MSTdySjlIeUdVTGdocVVkU01HdkY2MVNvRGVhTkFLMFhveDdMTTBVaWNTNTA5clkxekk0bFE2MEVGNUJ2aG1KNFdZNVg3V2YxUWUweDBOTVlPeVc1cXpJMrQBClcIjeqg9ueN/QEqTE1TNHdMakFCQUFBQWpVYzZXa3g1blhRLVpORldaZmd0eFpFcWJqeUVlRDZyZnhzR1JJUjFKUDZWYzJlOUZPTUVmRmFqa25Cck1RWVMKVwj0xrDl+o2DBSpMTVM0d0xqQUJBQUFBTlN6RlJlZC1LX2N4bGVnSk9JSks3RC1rMGVpdWtOeDJteXBSWXhXeW83dmpUM0JnWGl2dHNBVEttS3NLRFp6NxAAOAJAAVACkgPNAwolMDoxOjExMTMxODAzNDA3NjE4Njk6MjgyODQyMzU0NDk3MjE0OBCThImMnua+wGYYASDqyfHIBioAMgA6AEAASgBaDwoHczpzX2FpZBIEMTEyOFopChVzOmNyZWF0ZV9jb252X3Zpc2libGUSEDExMTMxODAzNDA3NjE4NjlahAEKDGE6ZnJlcV9zY2VuZRJ0eyJzY2VuZSI6ImMyYyIsImMyY19tZXRhIjp7InN0YXR1cyI6NCwidXNlcklkIjoxMTEzMTgwMzQwNzYxODY5LCJzZXJPcENudCI6MCwibm90aWNlX2Zsb2F0IjpmYWxzZSwidGV4dF9tc2dfbnVtIjowfX1g9Maw5fqNgwVqTE1TNHdMakFCQUFBQU5TekZSZWQtS19jeGxlZ0pPSUpLN0QtazBlaXVrTngybXlwUll4V3lvN3ZqVDNCZ1hpdnRzQVRLbUtzS0RaejdwAHgAgAEAiAH0xrDl+o2DBZABkfeDtAbAAgHIAgDSAhUKDGE6ZnJlcV9zY2VuZRCYn86BrDTSAh4KFXM6Y3JlYXRlX2NvbnZfdmlzaWJsZRCYn86BrDTSAhAKB3M6c19haWQQmJ/Ogaw02AIB+AIAmgOPAQolMDoxOjExMTMxODAzNDA3NjE4Njk6MjgyODQyMzU0NDk3MjE0OBCThImMnua+wGYYASAAKJD/xfucpPwCMAA4AEAAShYKEWE6c2hvd19lbXB0eV9jb252EgExULCZhLQGWABgAGgAcAl4AIABAoICGgoRYTpzaG93X2VtcHR5X2NvbnYQpp/Ogaw0iAIBOiIyMDI2MTIyOTEzMDg1NEY2MjNEQ0FEMUUyMTg0NzhCNjQwUPSezoGsNFi8n86BrDRo9Maw5fqNgwU=
""")
CAPTURED_CONVERSATION_KEY = bytes.fromhex(
    "0a330a25303a313a313131333138303334303736313836393a32383238343233353434393732313438"
    "109384898c9ee6bec0661801"
)
#: The 64-byte ``f8.f301`` of a captured ``/v1/message/get_by_conversation``.
CAPTURED_MESSAGE_QUERY = bytes.fromhex(
    "0a25303a313a313131333138303334303736313836393a32383238343233353434393732313438"
    "1001189384898c9ee6bec066200128a0cdc6fb9ca4fc023032"
)
#: One stored message as the read-back reported it (the "hello" from 2026-12-22).
CAPTURED_MESSAGE_ENTRY = base64.b64decode("""
CiUwOjE6MTExMzE4MDM0MDc2MTg2OToyODI4NDIzNTQ0OTcyMTQ4EAEYpYyM3JXpi5VrIKDNxvucpPwCKJOEiYye5r7AZjAHOPTGsOX6jYMFQjp7ImF3ZVR5cGUiOjcwMCwidHlwZSI6MCwicmljaFRleHRJbmZvcyI6W10sInRleHQiOiJoZWxsbyJ9ShMKCnM6c2Fhc19zZGsSBWZhbHNlSi0KHHM6c2VydmVyX21lc3NhZ2VfY3JlYXRlX3RpbWUSDTE3OTc5MjY3MzY5MzRKDgoJYTpzeW5jMmR4EgExShMKDnM6c3luY18yX25ld2R4EgExShMKCGE6YWNjZXNzEgd3ZWJfc2RrShIKCnNvdXJjZV9haWQSBDExMjhKFQoKczpjaGF0X3RhZxIHcHJpdmF0ZUoPCgdzOnNfYWlkEgQ2MzgzSjsKE3M6Y2xpZW50X21lc3NhZ2VfaWQSJDIyNzUxY2ExLTdjY2EtNGM1MS05NmNlLTJlODM2MjRkNzZlZkoQCgthOm1zZ19zY2VuZRIBMUoMCgdzOnJlZmVyEgEzShMKBWE6Yml6Egpkb3V5aW5fd2ViShYKDXM6aXNfc3RyYW5nZXISBWZhbHNlSgoKBWE6cGx2EgEwShEKCXM6Yml6X2FpZBIEMTEyOEoWCg9hOnJlbGF0aW9uX3R5cGUSAzE6MUoUCgpjaGF0X3NjZW5lEgZub3JtYWxKCwoGczptb2RlEgEwShwKF2ltX2NhbGxiYWNrX3N0YXR1c19jb2RlEgEwULumo+apNFgAYABogMLLn6WC+5oXckxNUzR3TGpBQkFBQUFOU3pGUmVkLUtfY3hsZWdKT0lKSzdELWswZWl1a054Mm15cFJZeFd5bzd2alQzQmdYaXZ0c0FUS21Lc0tEWno3iAEK
""")

SELF_UID = "2828423544972148"
PEER_UID = "1113180340761869"
CONVERSATION_ID = 7386179580542992915
SHORT_ID = "0:1:%s:%s" % (PEER_UID, SELF_UID)
CAPTURED_CMID = "4b252284-eb6d-4666-9c7a-92707901e813"
CAPTURED_STIME = "1798520937708.1365"
CAPTURED_TOKEN = "1laWxwIOwRJOwVmkaRe8RteMBa6hEWIVnLI7rJ9HyGULghqUdSMGvF61SoDeaNAK0" \
                 "Xox7LM0UicS509rY1zI4lQ60EF5BvhmJ4WY5X7Wf1Qe0x0NMYOyW5qzI"


def captured_target() -> im.ImTarget:
    return im.ImTarget(SHORT_ID, SELF_UID, PEER_UID, CONVERSATION_ID, CAPTURED_TOKEN)


def captured_meta() -> dict[str, str]:
    """The ``f15`` metadata map of the captured send, in capture order."""
    meta: dict[str, str] = {}
    for entry in im.values_of(im.parse(CAPTURED_SEND), 15):
        inner = im.parse(entry)
        meta[im._text(im.first_of(inner, 1))] = im._text(im.first_of(inner, 2))
    return meta


def session(**overrides) -> ApiSession:
    values = {
        "common_params": (("aid", im.AID), ("device_platform", "web"), ("webid", "7722026936432559651"),
                          ("msToken", "mstoken"), ("verifyFp", "verify_fp"), ("fp", "fp_value"),
                          ("screen_width", "1440"), ("screen_height", "960"),
                          ("browser_language", "zh-CN"), ("browser_platform", "Win32"),
                          ("browser_name", "Chrome"), ("browser_version", "5.0")),
        "headers": {"user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                                  "(KHTML, like Gecko) Chrome/161.0.0.0 Safari/537.36",
                    "accept-language": "zh-CN,zh;q=0.9"},
        "cookies": ({"name": "sessionid", "value": "x", "domain": ".douyin.com", "path": "/"},),
        "account_user_id": SELF_UID,
    }
    values.update(overrides)
    return ApiSession(tuple(values["common_params"]), values["headers"], values["cookies"],
                      SELF_UID, "", 1_800_000_000.0)


class VarintTests(unittest.TestCase):
    def test_known_encodings(self) -> None:
        self.assertEqual(im.varint(0), b"\x00")
        self.assertEqual(im.varint(127), b"\x7f")
        self.assertEqual(im.varint(128), b"\x80\x01")
        self.assertEqual(im.varint(300), b"\xac\x02")
        self.assertEqual(im.varint(CONVERSATION_ID).hex(), "9384898c9ee6bec066")

    def test_round_trip(self) -> None:
        for value in (0, 1, 127, 128, 16383, 16384, 2 ** 35, CONVERSATION_ID, 2 ** 63 - 1):
            self.assertEqual(im.first_of(im.parse(im.field_varint(7, value)), 7), value)

    def test_negative_raises(self) -> None:
        with self.assertRaises(ValueError):
            im.varint(-1)


class ParseTests(unittest.TestCase):
    def test_wire_types(self) -> None:
        data = (im.field_varint(1, 5) + im.field_str(2, "hi") + im.field_bytes(3, b"\x01\x02")
                + im.tag(4, 1) + b"\x00" * 8 + im.tag(5, 5) + b"\x00" * 4)
        rows = im.parse(data)
        self.assertEqual([(number, wire) for number, wire, _ in rows],
                         [(1, 0), (2, 2), (3, 2), (4, 1), (5, 5)])
        self.assertEqual(rows[0][2], 5)
        self.assertEqual(rows[1][2], b"hi")
        self.assertEqual(len(rows[3][2]), 8)
        self.assertEqual(len(rows[4][2]), 4)

    def test_truncated_input_raises(self) -> None:
        with self.assertRaises(ValueError):
            im.parse(b"\x08\x80")

    def test_helpers(self) -> None:
        rows = im.parse(im.field_varint(1, 1) + im.field_varint(1, 2))
        self.assertEqual(im.values_of(rows, 1), [1, 2])
        self.assertEqual(im.first_of(rows, 1), 1)
        self.assertIsNone(im.first_of(rows, 9))
        self.assertEqual(im._text(None), "")
        self.assertEqual(im._text(b"ab"), "ab")
        self.assertEqual(im._text(12), "12")


class FrameTests(unittest.TestCase):
    def test_round_trip(self) -> None:
        payload = im.build_envelope(cmd=im.CMD_SEND_MESSAGE, body=b"\x12\x00", sequence_id=42,
                                    meta={"session_aid": im.AID})
        frame = im.parse_frame(im.encode_frame(seqid=7, logid=99, payload=payload,
                                               headers=(("traceparent", "t"),)))
        self.assertEqual((frame.seqid, frame.logid, frame.service, frame.method), (7, 99, 5, 1))
        self.assertEqual(frame.headers, [("traceparent", "t")])
        self.assertEqual((frame.payload_type, frame.payload_encoding), ("pb", ""))
        self.assertEqual(frame.payload, payload)

    def test_logid_defaults_to_clock(self) -> None:
        frame = im.parse_frame(im.encode_frame(seqid=1, payload=b""))
        self.assertGreater(frame.logid, 1_700_000_000_000)


class CapturePinTests(unittest.TestCase):
    """The encoder has to reproduce the wire format the server actually saw."""

    def test_send_envelope_reproduces_capture(self) -> None:
        fields = im.parse(CAPTURED_SEND)
        rebuilt = im.build_envelope(cmd=im.first_of(fields, 1), body=im.first_of(fields, 8),
                                    sequence_id=im.first_of(fields, 2), meta=captured_meta())
        self.assertEqual(len(CAPTURED_SEND), 1419)
        self.assertEqual(rebuilt, CAPTURED_SEND)

    def test_send_body_reproduces_capture(self) -> None:
        body = im.first_of(im.parse(CAPTURED_SEND), 8)
        rebuilt = im.build_send_body(captured_target(), text="嘀嘀嘀",
                                     client_message_id=CAPTURED_CMID, stime=CAPTURED_STIME)
        self.assertEqual(len(body), 397)
        self.assertEqual(rebuilt, body)

    def test_conversation_info_body_reproduces_capture(self) -> None:
        value = im.first_of(im.parse(im.build_conversation_info_body(
            [SHORT_ID], known_ids=(CONVERSATION_ID,))), im.CMD_GET_CONVERSATION_INFO)
        self.assertEqual(len(CAPTURED_CONVERSATION_KEY), 53)
        self.assertEqual(value, CAPTURED_CONVERSATION_KEY)

    def test_conversation_info_body_without_known_id(self) -> None:
        """The "only know the peer" path: same nesting, no conversation id."""
        value = im.first_of(im.parse(im.build_conversation_info_body([SHORT_ID])),
                            im.CMD_GET_CONVERSATION_INFO)
        items = im.parse(im.first_of(im.parse(value), 1))
        self.assertEqual([number for number, _wire, _value in items], [1, 3])
        self.assertEqual(im.first_of(items, 1), SHORT_ID.encode())
        self.assertEqual(im.first_of(items, 3), 1)

    def test_text_content_matches_capture(self) -> None:
        body = im.build_send_body(captured_target(), text="嘀嘀嘀", client_message_id=CAPTURED_CMID,
                                  stime=CAPTURED_STIME)
        inner = im.first_of(im.parse(body), 100)
        content = im.first_of(im.parse(inner), 4)
        self.assertEqual(content, '{"aweType":700,"type":0,"richTextInfos":[],"text":"嘀嘀嘀"}'.encode())

    def test_frontier_access_key_matches_capture(self) -> None:
        self.assertEqual(im.frontier_access_key(im.FRONTIER_APP_KEY, SELF_UID),
                         "733af3cc060426be2f2646072a8980b4")
        self.assertNotEqual(im.frontier_access_key(im.FRONTIER_APP_KEY, PEER_UID),
                            "733af3cc060426be2f2646072a8980b4")


class ReceiptTests(unittest.TestCase):
    def test_captured_http_receipt(self) -> None:
        self.assertEqual(len(CAPTURED_SEND_RECEIPT), 129)
        result = im.parse_send_receipt(CAPTURED_SEND_RECEIPT, transport="http",
                                       sequence_id=10014, short_id=SHORT_ID,
                                       conversation_id=str(CONVERSATION_ID))
        self.assertTrue(result.ok)
        self.assertEqual((result.status_code, result.status_message), (0, "OK"))
        self.assertEqual(result.message_id, "7724588579439625787")
        self.assertEqual(result.client_message_id, CAPTURED_CMID)
        self.assertTrue(result.delivered)
        self.assertIsNone(result.check)
        self.assertFalse(result.refused)              # OK *and* an id
        self.assertFalse(result.as_dict()["refused"])  # nothing to explain

    def test_refused_receipt_says_so(self) -> None:
        """The ``8610`` shape: top-level OK, no message id, decision in ``f6``."""
        body = im.field_bytes(6, im.field_bytes(100,
            im.field_varint(3, 3) + im.field_str(4, CAPTURED_CMID) + im.field_varint(5, 2)
            + im.field_str(6, '{"status_code":8610,"raw_check_code":2}')))
        envelope = (im.field_varint(1, 100) + im.field_varint(2, 10014)
                    + im.field_varint(3, 0) + im.field_str(4, "OK") + body)
        result = im.parse_send_receipt(envelope, transport="http", sequence_id=10014,
                                       short_id=SHORT_ID, conversation_id="1")
        self.assertTrue(result.ok)                    # the transport did answer
        self.assertFalse(result.delivered)           # but nothing landed
        self.assertTrue(result.refused)
        row = result.as_dict()
        self.assertTrue(row["refused"])
        self.assertIn("8610", row["hint"])
        self.assertIn("list_im_messages", row["hint"])

    def test_websocket_receipt_shape(self) -> None:
        # Responses carry the body in f6 (requests use f8), wrapping f100.
        body = im.field_bytes(6, im.field_bytes(100,
            im.field_varint(3, 3) + im.field_str(4, CAPTURED_CMID) + im.field_varint(5, 2)
            + im.field_str(6, '{"status_code":8611,"tips":""}')))
        envelope = (im.field_varint(1, 100) + im.field_varint(2, 7)
                    + im.field_varint(3, 0) + im.field_str(4, "OK") + body)
        result = im.parse_send_receipt(envelope, transport="ws", sequence_id=7,
                                       short_id=SHORT_ID, conversation_id="1")
        self.assertTrue(result.ok)
        self.assertEqual(result.message_id, "")
        self.assertIsNone(result.delivered)
        self.assertEqual(result.check["status_code"], 8611)
        self.assertIn("transport='http'", result.as_dict()["hint"])
        self.assertEqual(result.as_dict()["state"], 3)

    def test_failed_receipt(self) -> None:
        envelope = im.field_varint(1, 100) + im.field_varint(2, 7) + \
            im.field_varint(3, 3) + im.field_str(4, "CONVERSION_NOT_FOUND")
        result = im.parse_send_receipt(envelope, transport="http", sequence_id=7,
                                       short_id=SHORT_ID, conversation_id="1")
        self.assertFalse(result.ok)
        self.assertFalse(result.delivered)          # http: no message id means not delivered
        self.assertIn("hint", result.as_dict())


class ConversationTests(unittest.TestCase):
    def test_captured_conversations(self) -> None:
        self.assertEqual(len(CAPTURED_INFO_RESPONSE), 1058)
        rows = im.parse_conversations(CAPTURED_INFO_RESPONSE, SELF_UID)
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual((row.short_id, row.conversation_id, row.token),
                         (SHORT_ID, CONVERSATION_ID, CAPTURED_TOKEN))
        self.assertEqual(row.peer_uid, PEER_UID)
        self.assertTrue(row.peer_sec_uid.startswith("MS4wLjABAAAA"))
        self.assertEqual([item["user_id"] for item in row.participants], [PEER_UID, SELF_UID])

    def test_short_id_helpers(self) -> None:
        self.assertEqual(im.conversation_short_id(PEER_UID, SELF_UID), SHORT_ID)
        self.assertEqual(im._parse_short_id(SHORT_ID), (PEER_UID, SELF_UID))
        with self.assertRaises(im.ImError):
            im._parse_short_id("0:1:not-a-short-id")

    def test_parse_conversations_without_self(self) -> None:
        rows = im.parse_conversations(CAPTURED_INFO_RESPONSE)
        self.assertEqual(rows[0].peer_uid, "")


class MessageReadBackTests(unittest.TestCase):
    """``get_by_conversation`` (cmd 301) is how a send gets confirmed."""

    def test_query_body_reproduces_capture(self) -> None:
        value = im.first_of(im.parse(im.build_message_query_body(
            captured_target(), cursor_us=1672502400100000, count=50)),
            im.CMD_GET_BY_CONVERSATION)
        self.assertEqual(len(CAPTURED_MESSAGE_QUERY), 64)
        self.assertEqual(value, CAPTURED_MESSAGE_QUERY)

    def test_query_body_cursor_and_count(self) -> None:
        value = im.first_of(im.parse(im.build_message_query_body(
            captured_target(), cursor_us=7, count=13)), im.CMD_GET_BY_CONVERSATION)
        items = im.parse(value)
        self.assertEqual([number for number, _w, _v in items], [1, 2, 3, 4, 5, 6])
        self.assertEqual(im.first_of(items, 5), 7)
        self.assertEqual(im.first_of(items, 6), 13)

    def test_parse_captured_message(self) -> None:
        payload = im.field_bytes(1, CAPTURED_MESSAGE_ENTRY)
        data = im.field_bytes(6, im.field_bytes(im.CMD_GET_BY_CONVERSATION, payload))
        rows = im.parse_messages(data)
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row.message_id, "7722036503194568229")
        self.assertEqual(row.text, "hello")
        self.assertEqual(row.client_message_id, "22751ca1-7cca-4c51-96ce-2e83624d76ef")
        self.assertEqual(row.sender_uid, SELF_UID)
        self.assertEqual(row.created_ms, 1797926736934)
        self.assertEqual(row.metadata["s:is_stranger"], "false")
        self.assertTrue(row.outgoing)
        self.assertEqual(row.as_dict()["message_id"], "7722036503194568229")
        self.assertTrue(row.as_dict()["outgoing"])
        # once the account's own uid is known, the peer's side reads as incoming
        row.own_uid = SELF_UID
        self.assertTrue(row.outgoing)
        row.sender_uid = "1400150270419668"
        self.assertFalse(row.outgoing)
        self.assertFalse(row.as_dict()["outgoing"])

    def test_parse_messages_sorts_and_survives_empty(self) -> None:
        self.assertEqual(im.parse_messages(b""), [])
        self.assertEqual(im.parse_messages(im.field_varint(1, 1)), [])
        newer = im.field_bytes(9, im.field_str(1, "s:server_message_create_time")
                               + im.field_str(2, "99"))
        older = im.field_bytes(9, im.field_str(1, "s:server_message_create_time")
                               + im.field_str(2, "11"))
        payload = im.field_bytes(1, older) + im.field_bytes(1, newer)   # f1 is repeated
        data = im.field_bytes(6, im.field_bytes(im.CMD_GET_BY_CONVERSATION, payload))
        rows = im.parse_messages(data)
        self.assertEqual([row.created_ms for row in rows], [11, 99])


class UniqueIdTests(unittest.TestCase):
    """A 抖音号 is not a user_id -- resolve it through the search payload."""

    PAYLOAD = {"status_code": 0, "data": [{"type": 1, "info": {"user_list": [
        {"user": {"user_id": "1400150270419668",
                  "sec_uid": "MS4wLjABAAAA",
                  "unique_id": "88880921821", "nickname": "一天八顿饭"}},
        {"user": {"user_id": "4336080781054263", "sec_uid": "MS4wLjABBBBB",
                  "unique_id": "8888", "nickname": "8888"}}]}}]}

    def test_exact_match_wins(self):
        user = im.find_unique_id(self.PAYLOAD, "88880921821")
        self.assertIsNotNone(user)
        self.assertEqual(user.user_id, "1400150270419668")
        self.assertEqual(user.sec_uid, "MS4wLjABAAAA")
        self.assertEqual(user.unique_id, "88880921821")
        self.assertEqual(user.nickname, "一天八顿饭")

    def test_fuzzy_hits_are_ignored(self):
        self.assertIsNone(im.find_unique_id(self.PAYLOAD, "8888092182"))
        self.assertIsNone(im.find_unique_id({}, "88880921821"))

    def test_uid_field_is_accepted(self):
        user = im.find_unique_id({"u": {"uid": "7", "unique_id": "h"}}, "h")
        self.assertEqual(user.user_id, "7")

    def test_web_query_signs_every_param(self):
        session = SimpleNamespace(common_params={"aid": "6383", "device_platform": "webapp"},
                                  user_agent="Mozilla/5.0 Chrome/161.0.0.0")
        query = im.web_query(session, {"keyword": "88880921821",
                                       "search_channel": "aweme_general"})
        pairs = dict(part.split("=", 1) for part in query.split("&"))
        self.assertEqual(pairs["keyword"], "88880921821")
        self.assertEqual(pairs["aid"], "6383")
        # Length tracks the signed input: the imapi captures run 184/188, this
        # shorter web query produced 196, so pin the shape, not one number.
        self.assertTrue(150 <= len(pairs["a_bogus"]) <= 220, pairs["a_bogus"])


class TempHome:
    """Point ``im.HOME`` at a scratch dir.

    Without this the resolver reads the developer's real ``im-users.json``, and one
    seeded 抖音号 makes every "search runs, then retries" assertion see a cache hit
    and zero network calls.
    """

    def setUp(self):
        self._home = im.HOME
        self._dir = Path(tempfile.mkdtemp(prefix="im-users-"))
        im.HOME = self._dir
        self.addCleanup(shutil.rmtree, self._dir, True)
        self.addCleanup(setattr, im, "HOME", self._home)


class CacheTests(TempHome, unittest.TestCase):
    """Resolved handles are cached, because the search throttles repeated lookups."""

    def test_round_trip(self):
        self.assertIsNone(im.cached_user("88880921821"))
        im.remember_user("88880921821", im.ImUser(user_id="1400150270419668",
                                                  sec_uid="MS4wLjABAAAA",
                                                  unique_id="88880921821",
                                                  nickname="一天八顿饭"))
        user = im.cached_user("88880921821")
        self.assertEqual(user.user_id, "1400150270419668")
        self.assertEqual(user.nickname, "一天八顿饭")
        self.assertIn("1400150270419668", im.users_file().read_text(encoding="utf-8"))

    def test_keeps_other_entries_and_survives_garbage(self):
        im.remember_user("a", im.ImUser(user_id="1", unique_id="a"))
        im.remember_user("b", im.ImUser(user_id="2", unique_id="b"))
        self.assertEqual(im.cached_user("a").user_id, "1")
        im.users_file().write_text("not json", encoding="utf-8")
        self.assertIsNone(im.cached_user("a"))

    def test_expiry(self):
        im.remember_user("a", im.ImUser(user_id="1", unique_id="a"))
        self.assertIsNone(im.cached_user("a", max_age_ms=0))


class _FakeResponse:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code

    def json(self):
        return self._payload

    @property
    def text(self):
        return json.dumps(self._payload, ensure_ascii=False)


class SugTests(unittest.TestCase):
    """``search/sug`` is the typeahead the page fires while a 抖音号 is typed."""

    @staticmethod
    def _payload(short_id, unique_id, uid, sec="MS4wLjABAAAA", nick=" someone "):
        echoed = unique_id or short_id
        return {"status_code": 0, "sug_list": [{
            "pos": 1, "content": echoed.lower(),
            "extra_info": {"rich_sug_user_id": uid, "rich_sug_sec_uid": sec,
                           "rich_sug_short_id": echoed, "rich_sug_nickname": nick}}]}

    def test_uid_comes_straight_off_the_sug(self) -> None:
        rows = im.sug_users(self._payload("341453184", "", "71560664602"), "341453184")
        self.assertEqual([(row.user_id, row.sec_uid, row.nickname)
                          for row in rows],
                         [("71560664602", "MS4wLjABAAAA", " someone ")])

    def test_alphanumeric_handle_matches_unique_id(self) -> None:
        """``TT0629`` keeps its letters in the sug; the legacy number comes later."""
        payload = self._payload("190955866", "TT0629", "68356759836")
        self.assertEqual(im.sug_users(payload, "TT0629")[0].user_id, "68356759836")
        self.assertEqual(im.sug_users(payload, "tt0629")[0].user_id, "68356759836")
        self.assertEqual(im.sug_users(payload, "TT0629")[0].unique_id, "TT0629")
        self.assertEqual(im.sug_users(payload, "190955866"), [])

    def test_a_nearby_sug_entry_does_not_match(self) -> None:
        payload = self._payload("34145318", "", "1")
        payload["sug_list"].append({"content": "341453184", "extra_info": {
            "rich_sug_user_id": "2", "rich_sug_short_id": "34145318",
            "rich_sug_sec_uid": "MS4w"}})
        self.assertEqual(im.sug_users(payload, "341453184")[0].user_id, "2")
        self.assertEqual(im.sug_sec_uids(payload, "341453184"), ["MS4w"])

    def test_matches_handle_accepts_either_field(self) -> None:
        self.assertTrue(im.matches_handle({"short_id": "341453184", "unique_id": ""},
                                          "341453184"))
        self.assertTrue(im.matches_handle({"short_id": "190955866",
                                          "unique_id": "TT0629"}, "TT0629"))
        self.assertFalse(im.matches_handle({"short_id": "1", "unique_id": "2"}, "3"))


class ResolveRetriesTests(TempHome, unittest.IsolatedAsyncioTestCase):
    """The search is intermittently empty, so the resolver re-signs and retries."""

    @staticmethod
    def _client(responses):
        calls = []

        async def get(url, headers=None):
            calls.append(url)
            return responses[min(len(calls), len(responses)) - 1]

        return SimpleNamespace(get=get), calls

    async def test_second_attempt_wins(self):
        session = SimpleNamespace(common_params={"aid": "6383"},
                                 user_agent="Mozilla/5.0 Chrome/161.0.0.0")
        client, calls = self._client([
            _FakeResponse({"status_code": 0, "data": []}),
            _FakeResponse({"status_code": 0,
                           "data": [{"user_id": "1400150270419668",
                                     "unique_id": "88880921821"}]}),
        ])
        user = await im.resolve_user_by_unique_id(session, "88880921821",
                                                 attempts=2, delay=0, client=client)
        self.assertEqual(user.user_id, "1400150270419668")
        # both endpoints per attempt, so the hit lands on the third call
        self.assertEqual(len(calls), 3)
        self.assertNotEqual(calls[0], calls[1])       # freshly signed each time
        self.assertIn(im.ROUTE_SEARCH_STREAM, calls[1])

    async def test_gives_up_and_says_why(self):
        session = SimpleNamespace(common_params={"aid": "6383"},
                                 user_agent="Mozilla/5.0 Chrome/161.0.0.0")
        client, calls = self._client([_FakeResponse({"status_code": 0, "data": []})])
        with self.assertRaises(im.ImError) as caught:
            await im.resolve_user_by_unique_id(session, "88880921821",
                                              attempts=2, delay=0, client=client)
        self.assertEqual(caught.exception.kind, "user_not_found")
        self.assertIn("空结果", str(caught.exception))
        self.assertEqual(len(calls), 6)               # two attempts, three endpoints
        self.assertTrue(im.users_file().exists())  # the miss was recorded

    async def test_stream_endpoint_answers_first(self):
        """``stream/`` names the 抖音号 as ``user_info.short_id``."""
        session = SimpleNamespace(common_params={"aid": "6383"},
                                 user_agent="Mozilla/5.0 Chrome/161.0.0.0")
        payload = {"status_code": 0,
                   "data": [{"type": 4, "user_list": [{"user_info": {
                       "uid": "71560664602", "short_id": "341453184",
                       "nickname": "端阳节", "sec_uid": "MS4w"}}]}]}
        client, calls = self._client([_FakeResponse(payload)])
        user = await im.resolve_user_by_unique_id(
            session, "341453184", attempts=1, delay=0, client=client,
            routes=(im.ROUTE_SEARCH_STREAM,))
        self.assertEqual(user.user_id, "71560664602")
        self.assertEqual(user.nickname, "端阳节")
        self.assertEqual(im.cached_user("341453184").user_id, "71560664602")
        self.assertEqual(len(calls), 1)

    async def test_recent_miss_short_circuits_the_network(self):
        """An empty answer is throttling, so the next run waits before asking."""
        session = SimpleNamespace(common_params={"aid": "6383"},
                                 user_agent="Mozilla/5.0 Chrome/161.0.0.0")
        im.miss_user("36503413386", "空结果", ttl_ms=60_000)
        self.assertGreaterEqual(im.miss_age_ms("36503413386"), 0)
        client, calls = self._client([_FakeResponse({"status_code": 0, "data": []})])
        with self.assertRaises(im.ImError) as caught:
            await im.resolve_user_by_unique_id(session, "36503413386",
                                              attempts=2, delay=0, client=client)
        self.assertEqual(len(calls), 0)               # nothing was asked
        self.assertIn("窗口还没过", str(caught.exception))



class ResolveByHandleTests(TempHome, unittest.IsolatedAsyncioTestCase):
    """``unique_id`` goes through the search before the conversation lookup."""

    async def test_search_runs_first(self):
        calls = []
        session = SimpleNamespace(account_user_id=SELF_UID, common_params={},
                                  user_agent="Mozilla/5.0 Chrome/161.0.0.0")
        full = im.field_bytes(6, im.field_bytes(im.CMD_GET_CONVERSATION_INFO,
                                                CAPTURED_CONVERSATION_KEY))

        async def search(_session, unique_id, *, client=None):
            calls.append(("search", unique_id))
            return im.ImUser(user_id=PEER_UID, sec_uid="s", unique_id=unique_id)

        async def post(_session, *, route, body, client=None):
            calls.append((route, None))
            return full

        original = (im.resolve_user_by_unique_id, im._post_imapi)
        im.resolve_user_by_unique_id, im._post_imapi = search, post
        try:
            target = await im.resolve_conversation(session, unique_id="88880921821")
        finally:
            im.resolve_user_by_unique_id, im._post_imapi = original
        self.assertEqual(calls[0], ("search", "88880921821"))
        self.assertEqual(target.short_id, "0:1:%s:%s" % (PEER_UID, SELF_UID))


class ResolveTests(unittest.IsolatedAsyncioTestCase):
    """Asking for a conversation that does not exist yet creates it."""

    @staticmethod
    def _session():
        return SimpleNamespace(account_user_id=SELF_UID, common_params={},
                               user_agent="Mozilla/5.0 Chrome/161.0.0.0")

    async def _resolve(self, answers):
        """Run ``resolve_conversation`` against canned cmd 610 replies."""
        seen = []

        async def stub(_session, *, route, body, client=None):
            seen.append(route)
            return answers[min(len(seen), len(answers)) - 1]

        original, im._post_imapi = im._post_imapi, stub
        try:
            target = await im.resolve_conversation(self._session(), peer_uid=PEER_UID)
        finally:
            im._post_imapi = original
        return target, seen

    async def test_first_answer_creates_the_conversation(self):
        empty = im.field_bytes(6, im.field_bytes(im.CMD_GET_CONVERSATION_INFO, b""))
        full = im.field_bytes(6, im.field_bytes(im.CMD_GET_CONVERSATION_INFO,
                                                CAPTURED_CONVERSATION_KEY))
        target, seen = await self._resolve([empty, full])
        self.assertEqual(seen, ["/v2/conversation/get_info_list"] * 2)
        self.assertEqual(target.short_id, "0:1:%s:%s" % (PEER_UID, SELF_UID))
        self.assertTrue(target.conversation_id)

    async def test_single_sufficient_answer(self):
        full = im.field_bytes(6, im.field_bytes(im.CMD_GET_CONVERSATION_INFO,
                                                CAPTURED_CONVERSATION_KEY))
        target, seen = await self._resolve([full])
        self.assertEqual(seen, ["/v2/conversation/get_info_list"])
        self.assertTrue(target.conversation_id)

    async def test_gives_up_after_two_answers(self):
        empty = im.field_bytes(6, im.field_bytes(im.CMD_GET_CONVERSATION_INFO, b""))
        with self.assertRaises(im.ImError) as caught:
            await self._resolve([empty, empty])
        self.assertEqual(caught.exception.kind, "conversation_not_found")


class MetaTests(unittest.TestCase):
    def test_keys_and_values(self) -> None:
        meta = im.meta_from_session(session())
        self.assertEqual(list(meta), [
            "session_aid", "session_did", "app_name", "priority_region", "user_agent",
            "cookie_enabled", "browser_language", "browser_platform", "browser_name",
            "browser_version", "browser_online", "screen_width", "screen_height", "referer",
            "timezone_name", "deviceId", "is-retry", "identity_security_device_id",
            "identity_security_aid"])
        self.assertEqual(meta["session_aid"], im.AID)
        self.assertEqual(meta["identity_security_device_id"], "7722026936432559651")
        self.assertEqual(meta["identity_security_aid"], "")
        self.assertEqual(meta["browser_version"],
                         "5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                         "(KHTML, like Gecko) Chrome/161.0.0.0 Safari/537.36")

    def test_captured_order_is_preserved(self) -> None:
        """Same keys, same relative order; the capture just lists identity_* first."""
        def plain(keys):
            return [key for key in keys if not key.startswith("identity_security")]

        captured = plain(list(captured_meta()))
        built = plain(list(im.meta_from_session(session())))
        self.assertEqual(built, captured)
        self.assertEqual(len(built), 17)

    def test_extra_overrides(self) -> None:
        meta = im.meta_from_session(session(), extra={"identity_security_token": "***"})
        self.assertEqual(meta["identity_security_token"], "***")


class SequenceTests(unittest.TestCase):
    def test_monotonic_and_in_range(self) -> None:
        values = [im.next_sequence_id() for _ in range(5)]
        self.assertEqual(values, sorted(values))
        self.assertEqual(len(set(values)), 5)
        self.assertGreater(values[0], 10000)

    def test_explicit_sequence_id_wins(self) -> None:
        envelope = im.build_envelope(cmd=im.CMD_SEND_MESSAGE, body=b"", sequence_id=10014)
        self.assertEqual(im.first_of(im.parse(envelope), 2), 10014)


class HandleLookupTests(unittest.TestCase):
    """The cache is keyed by 抖音号; the browser route needs it back by user id."""

    def test_reverse_lookup_finds_the_handle(self) -> None:
        path = im.users_file()
        backup = path.read_text(encoding="utf-8") if path.exists() else ""
        try:
            path.write_text(json.dumps({"dy_bmb": {"user_id": "3038705233699806",
                                                   "sec_uid": "MS4w",
                                                   "unique_id": "dy_bmb",
                                                   "resolved_ms": 1}},
                                      ensure_ascii=False), encoding="utf-8")
            self.assertEqual(im.handle_for_user("3038705233699806"), "dy_bmb")
        finally:
            if backup:
                path.write_text(backup, encoding="utf-8")

    def test_unknown_and_empty_user_ids(self) -> None:
        self.assertEqual(im.handle_for_user("999999999999"), "")
        self.assertEqual(im.handle_for_user(""), "")

    def test_a_malformed_cache_reads_as_nothing(self) -> None:
        path = im.users_file()
        backup = path.read_text(encoding="utf-8") if path.exists() else ""
        try:
            path.write_text("{not json", encoding="utf-8")
            self.assertEqual(im.handle_for_user("3038705233699806"), "")
        finally:
            if backup:
                path.write_text(backup, encoding="utf-8")


class SendTests(unittest.IsolatedAsyncioTestCase):
    async def test_unknown_transport(self) -> None:
        with self.assertRaises(im.ImError) as caught:
            await im.send_message(session(), text="x", peer_uid=PEER_UID, transport="ftp")
        self.assertEqual(caught.exception.kind, "bad_transport")

    async def test_missing_target(self) -> None:
        with self.assertRaises(im.ImError) as caught:
            await im.resolve_conversation(session())
        self.assertEqual(caught.exception.kind, "bad_target")

    async def test_missing_self_uid(self) -> None:
        blank = session(account_user_id=None)
        blank = ApiSession(blank.common_params, blank.headers, blank.cookies, None, "", None)
        with self.assertRaises(im.ImError) as caught:
            await im.resolve_conversation(blank, peer_uid=PEER_UID)
        self.assertEqual(caught.exception.kind, "no_session")

    async def test_known_target_skips_lookup(self) -> None:
        target = await im.resolve_conversation(
            session(), peer_uid=PEER_UID, conversation_id=CONVERSATION_ID,
            conversation_token=CAPTURED_TOKEN)
        self.assertTrue(target.resolved)
        self.assertEqual((target.short_id, target.conversation_id), (SHORT_ID, CONVERSATION_ID))
        self.assertEqual(target.peer_uid, PEER_UID)

    async def test_http_query_is_signed(self) -> None:
        pairs = im.http_query(session(), b"\x08\x64").split("&")
        self.assertEqual([pair.split("=", 1)[0] for pair in pairs],
                         ["verifyFp", "fp", "msToken", "a_bogus"])
        self.assertGreater(len(pairs[-1].split("=", 1)[1]), 100)


class IdentityTokenTests(TempHome, unittest.IsolatedAsyncioTestCase):
    """The f15 identity token comes from passport, and its query shape unlocks it.

    Reqable record 999 is the browser's own ``get_identity_security_token`` call:
    signed with the plain session query the endpoint answers ``4031``, unsigned it
    answers ``22``, and only the capture's param set gets a token. Its response
    ``device_id`` is the value the capture's send then carries in ``f15``.
    """

    def test_query_carries_the_capture_param_set_in_order(self) -> None:
        query, trace = im.identity_query(session(), trace="004f9dec")
        pairs = dict(parse_qsl(query, keep_blank_values=True))
        self.assertEqual([key for key, _ in parse_qsl(query)], [
            "passport_jssdk_version", "passport_jssdk_type", "is_from_ttaccountsdk",
            "aid", "language", "scene", "auto_retry_req", "skip_verify",
            "identity_token_force_get_tag", "biz_trace_id", "id_token_version",
            "msToken", "a_bogus"])
        self.assertEqual(trace, "004f9dec")
        self.assertEqual(pairs["biz_trace_id"], "004f9dec")
        self.assertEqual(pairs["scene"], "web_im")
        self.assertEqual(pairs["id_token_version"], "1.2.10")
        self.assertEqual(pairs["passport_jssdk_version"], im.PASSPORT_JSSDK_VERSION)
        self.assertEqual(pairs["msToken"], "mstoken")
        self.assertEqual(pairs["aid"], im.AID)
        self.assertTrue(len(pairs["a_bogus"]) >= 150)

    def test_cache_round_trip_and_expiry(self) -> None:
        self.assertIsNone(im.cached_identity())
        identity = im.remember_identity("TOKEN", "DEVICE")
        self.assertEqual(im.cached_identity().token, "TOKEN")
        self.assertEqual(im.cached_identity().device_id, "DEVICE")
        self.assertEqual(im.cached_identity().fetched_ms, identity.fetched_ms)
        self.assertIsNone(im.cached_identity(max_age_ms=0))

    def test_send_meta_leads_with_the_identity_trio(self) -> None:
        meta = im.send_meta(session(), identity=im.ImIdentity("TOKEN", "DEVICE", 1))
        self.assertEqual(list(meta)[:3], ["identity_security_token",
                                          "identity_security_device_id",
                                          "identity_security_aid"])
        self.assertEqual(meta["identity_security_token"], '{"token":"TOKEN"}')
        self.assertEqual(meta["identity_security_device_id"], "DEVICE")
        # the capture's own order, with its token value swapped for ours
        self.assertEqual([key for key in meta if key != "identity_security_token"],
                         [key for key in captured_meta() if key != "identity_security_token"])

    def test_send_meta_falls_back_when_there_is_no_token(self) -> None:
        self.assertEqual(im.send_meta(session()), im.meta_from_session(session()))

    async def test_fetch_hits_the_passport_route_with_the_session_csrf(self) -> None:
        seen: dict = {}

        class FakeClient:
            async def get(self, url, headers=None):
                seen["url"], seen["headers"] = url, headers
                return SimpleNamespace(
                    status_code=200, content=b"{}",
                    json=lambda: {"message": "success", "data": {
                        "identity_security_token": "TOKEN", "device_id": "DEVICE"}})

        identity = await im.fetch_identity(
            session(cookies=({"name": "passport_csrf_token", "value": "CSRF",
                              "domain": ".douyin.com", "path": "/"},)),
            client=FakeClient())
        self.assertEqual((identity.token, identity.device_id), ("TOKEN", "DEVICE"))
        self.assertEqual(im.cached_identity().token, "TOKEN")
        self.assertTrue(seen["url"].startswith(im.WEB_BASE + im.IDENTITY_TOKEN_ROUTE + "?"))
        self.assertEqual(seen["headers"]["x-tt-passport-csrf-token"], "CSRF")
        self.assertEqual(seen["headers"]["x-tt-passport-trace-id"],
                         dict(parse_qsl(seen["url"].partition("?")[2]))["biz_trace_id"])

    async def test_a_refused_fetch_is_reported_not_raised(self) -> None:
        async def denied(*args, **kwargs):
            raise im.ImError("identity_denied", "风控拦了")

        original = im.identity_security_token
        im.identity_security_token = denied
        self.addCleanup(setattr, im, "identity_security_token", original)
        identity, note = await im.identity_for_send(session())
        self.assertIsNone(identity)
        self.assertEqual(note, "error:identity_denied")
        self.assertEqual(im.send_meta(session(), identity=identity),
                         im.meta_from_session(session()))


if __name__ == "__main__":
    unittest.main()

class BareTargetTests(unittest.IsolatedAsyncioTestCase):
    """A peer with no conversation yet: the short id alone is the target."""

    def session(self):
        return SimpleNamespace(account_user_id="2828423544972148",
                               common_params={}, user_agent="Mozilla")

    async def test_bare_target_omits_conversation_fields(self):
        target = await im.bare_target(self.session(), peer_uid="7483484089195086906")
        self.assertEqual(target.short_id, "0:1:7483484089195086906:2828423544972148")
        self.assertEqual(target.conversation_id, 0)
        self.assertEqual(target.conversation_token, "")
        self.assertFalse(target.resolved)
        inner = im.first_of(im.parse(im.build_send_body(target, text="hi")), 100, b"")
        fields = im.parse(inner)
        self.assertEqual([number for number, _, _ in fields if number in (3, 7)], [])
        self.assertEqual(im.first_of(fields, 1, b""),
                         b"0:1:7483484089195086906:2828423544972148")

    async def test_bare_target_needs_a_peer(self):
        with self.assertRaises(im.ImError) as caught:
            await im.bare_target(self.session())
        self.assertEqual(caught.exception.kind, "bad_target")

    async def test_refused_send_is_confirmed_by_readback(self):
        """``wait_seconds`` also settles whether a refused send landed."""
        target = im.ImTarget(short_id="0:1:7483484089195086906:2828423544972148",
                             self_uid=SELF_UID, peer_uid="7483484089195086906")
        seen = []

        async def resolve(session, **kwargs):
            return target

        async def post(session, *, route, body, client=None):
            seen.append(route)
            return b""

        async def messages(session, *, short_id="", limit=10, client=None, **kwargs):
            seen.append("readback")
            return [im.ImMessage(message_id="9", text="hi", content="",
                                 client_message_id="match", sender_uid=SELF_UID)]

        originals = (im.resolve_conversation, im._post_imapi, im.identity_for_send,
                     im.list_messages)
        im.resolve_conversation, im._post_imapi = resolve, post
        async def identity(session, client=None):
            return None, "none"
        im.identity_for_send = identity
        im.list_messages = messages
        try:
            row = await im.send_message(self.session(), text="hi", peer_uid="7483484089195086906",
                                        wait_seconds=3,
                                        client_message_id="match")
        finally:
            (im.resolve_conversation, im._post_imapi, im.identity_for_send,
             im.list_messages) = originals
        self.assertEqual(seen[0], "/v1/message/send")
        self.assertIn("readback", seen)
        self.assertTrue(row.confirmed)
        self.assertTrue(row.as_dict()["confirmed_by_readback"])

    async def test_send_falls_back_to_the_bare_target(self):
        sent = {}

        async def resolve(session, **kwargs):
            raise im.ImError("conversation_not_found", "nope")

        async def post(session, *, route, body, client=None):
            sent["route"], sent["body"] = route, body
            return b""

        async def identity(session, client=None):
            return None, "none"

        originals = (im.resolve_conversation, im._post_imapi, im.identity_for_send,
                     im.parse_send_receipt)
        im.resolve_conversation, im._post_imapi = resolve, post
        im.identity_for_send = identity
        im.parse_send_receipt = lambda data, **kwargs: SimpleNamespace(
            body_length=len(kwargs.get("body") or data or b""))
        try:
            await im.send_message(self.session(), text="hi", peer_uid="7483484089195086906",
                                  wait_seconds=0)
        finally:
            (im.resolve_conversation, im._post_imapi, im.identity_for_send,
             im.parse_send_receipt) = originals
        self.assertEqual(sent["route"], "/v1/message/send")
        inner = im.first_of(im.parse(
            im.first_of(im.parse(sent["body"]), 8, b"")), 100, b"")
        self.assertEqual([number for number, _, _ in im.parse(inner)
                          if number in (3, 7)], [])
