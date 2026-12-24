"""Response filtering and pagination metadata helpers."""
from __future__ import annotations

_ROOT_FIELDS = {
    "status_code", "status_msg", "message", "has_more", "cursor", "max_cursor", "min_cursor",
    "total", "count", "uid", "sec_uid", "user_collect_count", "user_watchlater_count",
    "user", "aweme_list", "aweme_detail", "aweme_details", "items", "list", "data",
    "comments", "followings", "follow_list", "follow_user_list", "user_list", "users", "followers", "series_infos", "mix_infos",
    "invalid_item_ids", "list_num", "offset", "log_pb", "extra", "reply_style",
    "user_commented", "show_management_entry_point", "favorite_count", "collect_count",
    "watch_later_count", "history_count", "user_id", "follow_status", "follower_count",
    "following_count", "aweme_count", "signature", "nickname", "unique_id", "short_id",
    "search_nil_info", "guide_search_words",
}
_ITEM_FIELDS = {
    "aweme_id", "aweme_info", "type", "id", "desc", "description", "create_time", "duration", "author",
    "author_user_id", "author_name", "author_info", "user", "uid", "sec_uid", "sec_user_id",
    "nickname", "unique_id", "short_id", "avatar_thumb", "statistics", "digg_count",
    "comment_count", "collect_count", "share_count", "play_count", "reply_count",
    "reply_comment_total", "comment_reply_total", "cid", "text", "text_extra", "reply_id",
    "reply_to_reply_id", "user_digged", "is_author_digged", "ip_label", "status",
    "cover", "cover_url", "origin_cover", "dynamic_cover", "share_url", "url", "uri",
    "url_list", "video", "play_addr", "bit_rate", "width", "height", "music", "images",
    "image_list", "is_top", "is_favorited", "is_private", "series_id", "mix_id", "item_id",
    "aweme_list", "aweme_detail", "aweme_details", "comments", "items", "followings",
    "follow_status", "follower_status", "follower_count", "following_count", "aweme_count",
    "signature", "gender", "city", "has_more", "cursor", "max_cursor", "min_cursor",
    "total", "count", "extra", "log_pb", "data", "label_text", "is_hot", "can_share",
    "word_list", "word", "hot_value", "position", "label", "sentence_id", "view_count",
    "search_nil_type", "search_nil_item", "is_load_more", "text_type",
}

def _compact_data(value, limit: int, depth: int = 0, field: str = ""):
    if isinstance(value, list):
        return [_compact_data(item, limit, depth + 1, field) for item in value[:limit]]
    if isinstance(value, dict):
        allowed = _ROOT_FIELDS if depth == 0 else _ITEM_FIELDS
        return {key: _compact_data(item, limit, depth + 1, key)
                for key, item in value.items() if key in allowed}
    if isinstance(value, str) and field in {"url", "url_list", "play_addr", "share_url"} and "://" in value:
        return value
    if isinstance(value, str) and len(value) > 2000:
        return value[:2000]
    return value

def _response_result(entry: dict | None, route: str, hint: str, item_limit: int = 20) -> dict:
    if not entry:
        return {"found": False, "route": route, "hint": hint}
    result = {"found": True, "status": entry["status"], "path": entry["path"],
              "query": entry.get("query", {}), "captured_at": entry["timestamp"],
              "item_limit": item_limit, "pagination_performed": False}
    if entry["truncated"]:
        result.update({"truncated": True, "top_level_keys": entry["top_level_keys"]})
    else:
        raw_data = entry["data"]
        result["data"] = _compact_data(raw_data, max(1, min(item_limit, 100)))
        if isinstance(raw_data, dict):
            result.update(_response_meta(raw_data, item_limit))
    return result

def _response_meta(payload: dict, item_limit: int) -> dict:
    meta: dict = {}
    status_code = payload.get("status_code")
    if status_code == 8:
        meta["auth_expired"] = True
        meta["hint"] = "登录状态可能已失效，请重新扫码登录并调用 check_login_status。"
    if "has_more" in payload:
        meta["has_more"] = bool(payload["has_more"])
    for cursor_key in ("cursor", "max_cursor", "offset"):
        if cursor_key in payload and payload[cursor_key] is not None:
            meta["next_cursor"] = payload[cursor_key]
            break
    for list_key in ("aweme_list", "aweme_details", "comments", "followings", "items", "data"):
        items = payload.get(list_key)
        if isinstance(items, list):
            meta["items_returned"] = min(len(items), max(1, min(item_limit, 100)))
            meta["items_total_in_page"] = len(items)
            break
    return meta

