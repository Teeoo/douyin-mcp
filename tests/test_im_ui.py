# -*- coding: utf-8 -*-
"""The browser send route: its URL shapes, guards and result bookkeeping."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from douyin_mcp import im_ui


class SearchUrlTests(unittest.TestCase):
    def test_the_handle_goes_into_a_user_search(self):
        self.assertEqual(im_ui.search_url("dy_bmb"),
                         "https://www.douyin.com/search/dy_bmb?type=user")

    def test_profile_url_keeps_the_sec_uid_verbatim(self):
        self.assertEqual(im_ui.profile_url("MS4wLjABAAAA"),
                         "https://www.douyin.com/user/MS4wLjABAAAA")


class GuardTests(unittest.TestCase):
    def test_identity_names_the_handle(self):
        self.assertEqual(im_ui._identity("dy_bmb", "MS4w"), "抖音号：dy_bmb")

    def test_identity_takes_the_pair_or_the_handle_alone(self):
        # The unattended run broke here: open_person called _identity(handle) while
        # the parameter was required, and the guard only fires when the URL lacks
        # the sec_uid — so it stayed hidden until a target needed the fallback.
        self.assertEqual(im_ui._identity("dy_bmb"), "抖音号：dy_bmb")

    def test_no_call_site_drops_the_second_argument(self):
        source = (Path(__file__).resolve().parents[1] / "src" / "douyin_mcp" / "im_ui.py"
                  ).read_text(encoding="utf-8")
        for line in source.splitlines():
            for piece in line.split("_identity(")[1:]:
                closing = piece.split(")")[0]
                self.assertIn(",", closing, "_identity(%s) passes one argument" % closing)

    def test_the_result_link_is_hidden_behind_click_href(self):
        self.assertTrue(callable(im_ui._result_link))
        self.assertTrue(callable(im_ui.click_href))


class ResultTests(unittest.TestCase):
    def test_ok_means_typed_and_sent(self):
        row = im_ui.UiSendResult(handle="dy_bmb", sec_uid="MS4w", peer_user_id="1")
        self.assertFalse(row.ok)
        row.sent = True
        self.assertTrue(row.ok)
        row.landed = False
        self.assertTrue(row.ok, "a refused landing is still a send; landed carries it")

    def test_as_dict_carries_every_step(self):
        row = im_ui.UiSendResult(handle="dy_bmb", sec_uid="MS4w", peer_user_id="1",
                                 opened=True, guard=True, chat=True, composer=True,
                                 sent=True, landed=True, note="")
        flat = row.as_dict()
        for key in ("handle", "sec_uid", "peer_user_id", "opened", "guard", "chat",
                    "composer", "sent", "landed", "note", "ok"):
            self.assertIn(key, flat)
        self.assertTrue(flat["ok"])

    def test_unknown_landed_is_none_not_false(self):
        self.assertIsNone(im_ui.UiSendResult(handle="x", sec_uid="",
                                             peer_user_id="").landed)


class ErrorTests(unittest.TestCase):
    def test_step_and_hint_survive(self):
        error = im_ui.UiSendError("search", "no result row for dy_bmb")
        self.assertEqual(error.step, "search")
        self.assertIn("dy_bmb", error.hint)


class PanelTests(unittest.TestCase):
    """The IM panel route: the row anchor, and why the filter comes last."""

    def test_the_identity_script_reads_both_anchors(self):
        self.assertIn("virtualItem", im_ui.PANEL_IDENTITY_JS)
        self.assertIn("toParticipantSecUserId", im_ui.PANEL_IDENTITY_JS)
        self.assertIn("__reactFiber$", im_ui.PANEL_IDENTITY_JS)

    def test_the_row_selector_keeps_a_class_fallback(self):
        self.assertIn("data-e2e", im_ui.PANEL_ROW)
        self.assertIn("conversationConversationItemwrapper", im_ui.PANEL_ROW)

    def test_the_search_box_does_not_match_the_composer(self):
        # Matching contenteditables would fill the composer instead of filtering,
        # and the filtered pane never renders its conversation.
        self.assertNotIn("contenteditable", im_ui.PANEL_SEARCH)
        self.assertIn("搜索", im_ui.PANEL_SEARCH)

    def test_panel_is_preferred_when_the_cache_knows_enough(self):
        text = (Path(__file__).resolve().parents[1] / "src" / "douyin_mcp" / "im_ui.py"
                ).read_text(encoding="utf-8")
        self.assertIn("prefer_panel: bool = True", text)
        self.assertIn("send_via_panel(page, handle=unique_id", text)


    def test_ui_sends_are_serialised_against_each_other(self):
        # The context is a module global and _ui_send closes it, so overlapping
        # sends from a long-lived server would pull the rug out of each other.
        import asyncio as _asyncio
        self.assertIsInstance(im_ui._SEND_LOCK, _asyncio.Lock)
        self.assertTrue(callable(im_ui._ui_send))

    def test_send_via_panel_scans_before_it_filters(self):
        source = (Path(__file__).resolve().parents[1] / "src" / "douyin_mcp" / "im_ui.py"
                  ).read_text(encoding="utf-8")
        body = source.split("async def send_via_panel")[1].split("async def ui_send")[0]
        first_scan = body.index("panel_row(page")
        first_fill = body.index(".fill(nickname)")
        self.assertLess(first_scan, first_fill,
                        "the search box must stay the last resort")


class ModuleShapeTests(unittest.TestCase):
    def test_public_names_are_all_present(self):
        for name in im_ui.__all__:
            self.assertTrue(hasattr(im_ui, name), name)

    def test_ui_transport_is_offered_by_the_server(self):
        text = (Path(__file__).resolve().parents[1] / "src" / "douyin_mcp" / "server.py"
                ).read_text(encoding="utf-8")
        self.assertIn('transport: Literal["http", "ws", "ui"]', text)
        self.assertIn("browser_ui", text)

    def test_ui_is_the_default_transport(self):
        # The browser route is the only one that lands (16/16 twice, against 0/30
        # over http), so an unqualified send has to take it.
        text = (Path(__file__).resolve().parents[1] / "src" / "douyin_mcp" / "server.py"
                ).read_text(encoding="utf-8")
        self.assertIn('Literal["http", "ws", "ui"] = "ui"', text)

    def test_batch_tool_exists_and_takes_handles(self):
        from douyin_mcp import server
        tool = server.mcp._tool_manager._tools["send_im_batch"]
        properties = tool.parameters["properties"]
        self.assertIn("handles", properties)
        self.assertEqual(properties["handles"]["type"], "array")


if __name__ == "__main__":
    unittest.main()
