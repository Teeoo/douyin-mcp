"""浏览器与 HTTP 客户端共用的默认配置。"""

CAPTURED_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/161.0.0.0 Safari/537.36"
)
CAPTURED_SEC_CH_UA = '"Chromium";v="161", "Not;A=Brand";v="24"'
CAPTURED_ACCEPT_LANGUAGE = "zh-CN,zh;q=0.9"

# 视频详情请求的参数顺序。动态值仍从当前登录会话读取。
CAPTURED_VIDEO_DETAIL_COMMON_PARAM_ORDER = (
    "device_platform", "aid", "channel", "pc_client_type",
    "pc_libra_divert", "update_version_code", "support_h265",
    "support_dash", "version_code", "version_name", "cookie_enabled",
    "screen_width", "screen_height", "browser_language",
    "browser_platform", "browser_name", "browser_version",
    "browser_online", "engine_name", "engine_version", "os_name",
    "os_version", "cpu_core_num", "device_memory", "platform",
    "downlink", "effective_type", "round_trip_time", "webid",
    "uifid", "msToken", "verifyFp", "fp",
)
CAPTURED_VIDEO_DETAIL_REFERER = "https://www.douyin.com/jingxuan"
CAPTURED_VIDEO_DETAIL_ORIGIN_TYPE = "discover_page"
CAPTURED_VIDEO_DETAIL_REQUEST_SOURCE = "600"

# 首页推荐请求的固定配置。动态值从当前登录会话读取。
CAPTURED_HOMEPAGE_FEED_REFERER = "https://www.douyin.com/jingxuan"
CAPTURED_HOMEPAGE_FEED_MODULE_ID = "3003101"
CAPTURED_HOMEPAGE_FEED_RAW_DATA = (
    '{"is_xigua_user":0,"danmaku_switch_status":0,"is_client":false}'
)
CAPTURED_HOMEPAGE_FEED_COMMON_ORDER = (
    "pc_client_type", "pc_libra_divert", "update_version_code",
    "support_h265", "support_dash", "version_code", "version_name",
    "cookie_enabled", "screen_width", "screen_height", "browser_language",
    "browser_platform", "browser_name", "browser_version", "browser_online",
    "engine_name", "engine_version", "os_name", "os_version", "cpu_core_num",
    "device_memory", "platform", "downlink", "effective_type",
    "round_trip_time", "webid", "uifid", "msToken", "verifyFp", "fp",
)

CAPTURED_COMMON_QUERY = {
    "device_platform": "webapp",
    "aid": "6383",
    "channel": "channel_pc_web",
    "update_version_code": "170400",
    "pc_client_type": "1",
    "pc_libra_divert": "Windows",
    "support_h265": "1",
    "support_dash": "1",
    "cpu_core_num": "20",
    "version_code": "170400",
    "version_name": "17.4.0",
    "cookie_enabled": "true",
    "screen_width": "1440",
    "screen_height": "960",
    "browser_language": "zh-CN",
    "browser_platform": "Win32",
    "browser_name": "Chrome",
    "browser_version": "161.0.0.0",
    "browser_online": "true",
    "engine_name": "Blink",
    "engine_version": "161.0.0.0",
    "os_name": "Windows",
    "os_version": "10",
    "device_memory": "32",
    "platform": "PC",
    "downlink": "10",
    "effective_type": "4g",
    "round_trip_time": "50",
}

CAPTURED_VIEWPORT = {
    "width": int(CAPTURED_COMMON_QUERY["screen_width"]),
    "height": int(CAPTURED_COMMON_QUERY["screen_height"]),
}
