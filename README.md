# 抖音 MCP

> **免责声明**：本项目仅供学习交流，严禁用于商业用途，请于下载后 24 小时内删除。

通过 MCP 提供抖音登录、视频搜索、用户资料、作品列表、评论和私信等工具。项目使用 Python、FastMCP 与 Playwright，数据读取由 HTTP 请求和浏览器完成。

## 环境要求

- Python 3.10 或更高版本
- Playwright Chromium
- 支持 MCP 的客户端

## 安装与启动

在项目根目录执行以下命令。Windows 使用 `py` 创建虚拟环境，macOS 和 Linux 可使用 `python3`。

```powershell
py -m venv .venv
./.venv/Scripts/python.exe -m pip install -e .
./.venv/Scripts/python.exe -m playwright install chromium
./.venv/Scripts/python.exe -m douyin_mcp.server
```

macOS 和 Linux 的虚拟环境解释器路径为 `./.venv/bin/python`。安装后也可通过虚拟环境中的 `douyin-mcp` 命令启动。

默认使用 Streamable HTTP，监听 `0.0.0.0:8000`，MCP 地址为 `http://127.0.0.1:8000/mcp`。本地使用时建议限制监听地址。

```powershell
$env:MCP_HOST = "127.0.0.1"
$env:MCP_PORT = "8000"
./.venv/Scripts/python.exe -m douyin_mcp.server
```

需要 stdio 时，在 MCP 客户端中配置虚拟环境内 Python 解释器的绝对路径，参数为 `-m douyin_mcp.server`，并设置环境变量 `MCP_TRANSPORT=stdio`。

## 登录

1. 调用 `get_login_qrcode` 获取二维码图片。
2. 使用手机抖音扫码并确认登录。
3. 调用 `wait_for_login` 或 `check_login_status` 检查登录结果。
4. 二维码过期时，使用 `get_login_qrcode(refresh=true)` 重新获取。

`prepare_login` 保留为兼容入口。浏览器按需启动，登录状态保存在本地。无头模式也通过 MCP 返回二维码图片。

页面诊断截图不代表成功获取二维码。遇到验证或登录过期时，应先在浏览器中完成处理，再重新检查登录状态。

## 工具

| 分类 | 工具 |
| --- | --- |
| 登录 | `get_login_qrcode`、`prepare_login`、`wait_for_login`、`check_login_status` |
| 视频与发现 | `search_videos`、`get_video_detail`、`get_homepage`、`get_hot_search` |
| 用户资料 | `get_user_profile`、`get_my_profile` |
| 作品与收藏 | `list_my_works`、`list_user_videos`、`list_my_favorites`、`list_my_likes` |
| 账号记录 | `list_watch_history`、`list_watch_later`、`list_following` |
| 评论 | `get_video_comments`、`get_comment_replies` |
| 私信 | `get_im_conversation`、`send_im_message`、`send_im_batch`、`list_im_messages` |
| 页面与诊断 | `read_current_page`、`list_recent_api_calls`、`get_latest_api_response`、`get_session_health`、`clear_api_cache` |

作品、收藏和喜欢列表通过浏览器读取，其他数据工具使用 HTTP 请求，所需会话信息由浏览器登录流程提供。页面与缓存工具用于检查当前浏览器状态及已有响应。

工具的可用性受账号权限、登录状态和服务端变化影响。HTTP 200 或本地测试通过均不能单独证明真实接口可用，空响应和业务错误也不能视为读取成功。

## 配置

直接运行 Python 时，通过系统环境变量配置服务。程序不会自动加载 `.env`。`.env.example` 主要提供容器配置示例。

| 环境变量 | 默认值 | 说明 |
| --- | --- | --- |
| `MCP_TRANSPORT` | `streamable-http` | MCP 传输方式，可设置为 `stdio` 或 `sse` |
| `MCP_HOST` | `0.0.0.0` | HTTP 监听地址 |
| `MCP_PORT` | `8000` | HTTP 监听端口 |
| `DOUYIN_MCP_HOME` | `~/.douyin-mcp` | 浏览器资料和默认会话文件所在目录 |
| `DOUYIN_API_SESSION_FILE` | 数据目录下的 `api-session.json` | HTTP 会话文件路径 |
| `DOUYIN_HEADLESS` | 自动 | `1` 无头、`0` 可见；不设时看有没有显示设备（Linux 上无 `DISPLAY` 即无头），镜像里已设 `1` |
| `DOUYIN_CONTAINER` | `0` | `1` 时加 `--no-sandbox --disable-dev-shm-usage`；以 root 运行且是 POSIX 时自动加，不依赖这个开关 |
| `DOUYIN_PROXY` | 空 | 可选代理地址，会使浏览器忽略 HTTPS 证书错误 |
| `DOUYIN_STEALTH` | `1` | 是否启用浏览器兼容配置 |
| `DOUYIN_USER_AGENT` | 集中默认值 | 覆盖浏览器 User-Agent |
| `DOUYIN_SEC_CH_UA` | 集中默认值 | 覆盖浏览器客户端提示请求头 |
| `DOUYIN_SIGN_BACKEND` | `auto` | `a_bogus` 签名后端，取值 `auto`、`prod`、`port` |
| `DOUYIN_MSSDK_PAYLOAD_FILE` | 数据目录下的 `mssdk-payload.json` | 铸 `msToken` 用的 mssdk `strData`；缺省时用随包的 `mssdk_payload.json` |
| `DOUYIN_IM_SEQ_BASE` | 空 | 覆盖 envelope 的 `f2` 计数起点 |

浏览器默认值统一维护在 `capture_defaults.py`，未显式覆盖时由浏览器与 HTTP 客户端共用。`douyin_sign/` 是随包的运行依赖，包含通过 `py-mini-racer` 执行的 JavaScript，发布时需要一并保留。

### `a_bogus` 签名

`a_bogus` 由 `douyin_sign/` 中的两个后端生成，输出同属 V 1.0.1.19-fix.01 家族，长度在 184–200 之间浮动，同一组入参连续签两次也会给出不同值。

- `prod`（默认）：`bdms_1.0.1.19_fix.js` 是抖音线上实际下发的字节码包（147530 字节，sha256 `a0e46f84476d63a1fa57bdcb47223e0e545c6ce0c3dacdd2818180dfa087909e`），在 `py-mini-racer` 中配合 `prod_env.js` 的宿主桩运行，加载时打两处只读探针补丁，调用其内部的签名程序（program 103）。单次约 130 毫秒。
- `port`：等价的 ByteAcClient 移植实现，单次约 5 毫秒。
- `auto`：优先 `prod`，VM 启动失败时回退到 `port`。

`signer_status()` 返回上一次签名实际由哪个后端产出、回退次数和最后一次错误。它是懒初始化的，签名前调用四项皆空。

### `fp` / `verifyFp` / `msToken`

每个签名请求都带这三个值，都由 `fingerprint.py` 本地产生，不依赖浏览器。

`fp` 与 `verifyFp` 是同一个值，即 `s_v_web_id` cookie。页面由 verify-center SDK 生成，形状为 `"verify_" + Date.now().toString(36) + "_" + 36 位`，尾部是 UUID-v4 形状：下划线在第 8/13/18/23 位，第 14 位固定 `4`，第 19 位取 `(rand & 3) | 8`。时间戳段是小写 base36，所以 `s_v_web_id()` 纯本地可造。

`msToken` 由 `mssdk.bytedance.com` 签发，每次 `/web/r/token` 或 `/web/common` 调用轮换一次，新值在响应头 `x-ms-token`。POST 需要 mssdk 自己的 `strData` blob（约 8.9 KB），空体或空 `strData` 都不返回该头，因此随包带了一份捕获的 payload（`mssdk_payload.json`），重放它即可换新 token。

```python
from douyin_mcp import fingerprint, im
from douyin_mcp.api_session import load_api_session

session = await fingerprint.refresh_session(load_api_session())  # 换 msToken + s_v_web_id
row = await im.send_message(session, text="…", peer_uid="…")
```

`refresh_session(mint_ms=…, fresh_fp=…)` 可以只换一边；`fp` 跟着 `s_v_web_id` 走，cookie 同步更新。`fingerprint.status()` 报告 payload 来自随包还是本地文件；payload 过期时用 `save_mssdk_payload(body, route=…)` 存一条新捕获的，或用 `DOUYIN_MSSDK_PAYLOAD_FILE` 指过去。`webid` 与 `uifid` 仍是随会话捕获的浏览器值。

## 私信

`send_im_message` 发单人，`send_im_batch` 发一批（每个目标独立跑一条链，`rounds` 只重跑未落地的，`gap` 建议 ≥ 6 秒）。通道由 `transport` 选择，默认 `ui`。

| | `transport="ui"`（默认） | `transport="http"` | `transport="ws"` |
| --- | --- | --- | --- |
| 端点 | `www.douyin.com` 页面 | `POST imapi.douyin.com/v1/message/send` | `wss://frontier-im.douyin.com/ws/v2` |
| 认证 | 页面自带的登录态与签名 | cookie + `a_bogus` | cookie，`access_key = md5(fpid + appKey + device_id + salt)` |
| 需要签名 | 否 | 是 | 否 |
| 回执 | 会话里的 own 气泡（`landed`） | `f6.f100.f1` 带回服务端消息 id | `state`、`check.status_code`，无消息 id |
| `f15` identity token | — | 带（取不到时留空） | 同一条 envelope |
| 单条耗时 | 约 20–40 s | <1 s | <1 s |

http 与 ws 的正文是同一个 `im_proto.Request` protobuf（`im.py`，字段号与顺序按抓包固定，`tests/test_im.py` 有逐字节复现用例），`ui` 那条不用 protobuf。http 通道目前普遍被风控拒收（`check.status_code=8610`），且与请求形状无关，因此默认走 `ui`。

目标给不出抖音号时（只有 `peer_user_id`），先从 `im-users.json` 反查抖音号（`im.handle_for_user`），反查不到退回 `http`；实际走的通道读返回值里的 `transport`。

ws 连接参数：子协议 `pbbp2`、`Origin: https://www.douyin.com`、`service=5`/`method=1`、payload 内 `cmd=100`；回执靠 payload 内的 `sequence_id` 关联，不是 Frame 头的 seqid；心跳是文本 `hi`（约 15 秒）。`bd-ticket-guard-*`、`x-tt-session-dtrait` 与 `X-MS-STUB` 都不是必需的。

### 目标与回执字段

会话目标给数字 `user_id`（`peer_user_id`）或抖音号（`peer_unique_id`）。短 id 由 `0:1:<对方>:<自己>` 拼出，`conversation_id` 与会话 token 向 `/v2/conversation/get_info_list`（cmd 610）换取，`get_im_conversation` 可先确认目标。抖音号解 user_id 走 `/aweme/v1/web/search/sug/`，其次 `stream/`、`single/`；抖音号出现在 `short_id` 或 `unique_id` 之一，`matches_handle()` 两个都认。搜索接口会被限流，`resolve_user_by_unique_id` 最多 6 次、退避 `3s·n`，命中的写入 `im-users.json`。

`conversation_token` 是短时效 nonce，每条发送重新取一份；`conversation_id` 可以缓存。发给没聊过的陌生人时会话尚不存在，cmd 610 查不到 `conversation_id`，此时 `im.bare_target()` 用裸短 id 直接发，服务端在首次发送时建会话。把抖音号当 user_id 填进 `peer_user_id` 是最容易踩的坑：短 id 服务端照样认，还会建一个临时会话，但正文不会落地。

读取回执时三个字段要一起看：`ok` 只表示传输层答了 OK，`delivered`（带回服务端消息 id）才是落地，`ok=true` 且 `delivered=false` 时 `refused=true` 并给出 hint。`state=3` 是失败而不是受理。`check.raw_check_code` 的取值来自站内枚举：`-1` 空消息、`0` 对方可见、`1` 仅自己可见、`2` 服务端错误、`3` imcloud 错误、`4` 客户端错误。`decision_conf` 非空表示需要二次验证；`status_code` 7914 且 `extra.identity_token_check_status === "fail"` 表示 identity token 检查没过。`list_im_messages`（cmd 301）每条带 `outgoing`，`sender_uid` 等于自己 uid 才是 `true`。

`send_message(…, wait_seconds=n)` 在 http 分支被拒收时，会拿这条的 `client_message_id` 去 cmd 301 轮询 n 秒，结果写进 `confirmed_by_readback`（`wait_seconds=0` 关闭）。

`f15` 里的 `identity_security_token` 来自 `GET www.douyin.com/passport/safe/get_identity_security_token/`（`scene=web_im`，本地签 `a_bogus`），缓存 20 分钟于 `identity-token.json`。该接口必须带 `passport_jssdk_*`、`id_token_version`、`biz_trace_id` 那组参数，否则回 `4031` 或 `22`。返回的 `device_id` 即 `f15.identity_security_device_id`。

### UI 通道（`im_ui.py`）

链路分四段，每段各有一道判据：

1. **认领** —— `https://www.douyin.com/search/<抖音号>?type=user`，在 `a[href*='/user/']` 里取 href 带期望 `sec_uid` 的那一条。结果卡片的文字常缩在折叠容器里，且邻行可能是近似抖音号，所以按 href 认领而不按可见文字。
2. **守卫** —— 落到的页面要么 URL 带该 `sec_uid`，要么正文有「抖音号：<handle>」；两者都不满足报 `guard`，不发送。
3. **私信** —— 个人页上可能有两个「私信」，取可见的那个；点完通常新开标签。
4. **落地** —— Enter 后在目标标签上轮询正文（最多 12 次 × 0.9 s），own 气泡出现且输入框清空即 `landed=true`。

`ui_send` 的顺序是：先扫消息列表现有的会话行（`panel_row`）→ 命中就点行上的「发消息」发出（`note="panel"`）→ 未命中或报错走全局搜索 → 搜索页不渲染则用缓存的 `sec_uid` 打开个人页。`prefer_panel=False` 可关闭面板优先。

会话行是纯 `div`，身份在 React props 里：`virtualItem.id` 是短会话 id `0:1:<自己>:<对方>`，`conversation.toParticipantSecUserId` 是对方的 sec_uid，两者都能精确核对，因此不怕昵称重名。行上的「发消息」按钮才是入口，点行体只会让右侧面板持续加载。面板搜索框放在最后才用：填昵称会把面板切进过滤态，会话面板不再渲染输入框，因此只在虚拟列表里找不到行时才填。

搜索页在连续跳转时会渲染不全，`open_person` 带 4 次 × 1.5 s 重试。虚拟列表里的行可能收起（`is_visible()` 为假、`scroll_into_view` 超时），所以行点击走 `click_any`：普通点击 → `force` → JS `node.click()`。`ui_send` 由模块级 `asyncio.Lock` 串行化，浏览器上下文是模块全局且每次发完关闭，长驻服务里并发调用会互相干扰。

## 容器

`Dockerfile` 与 `docker-compose.yml` 用于容器部署。镜像内 `DOUYIN_HEADLESS=1`、`DOUYIN_CONTAINER=1`、`TZ=Asia/Shanghai`、`PLAYWRIGHT_BROWSERS_PATH=/ms-playwright`，compose 侧另有 `shm_size: 1gb` 与 `init: true`。`playwright install --with-deps chromium` 会一并装上 CJK 字体，容器内截图不会出现缺字。

`/data` 是数据卷，浏览器资料、`im-users.json`、`api-session.json` 都在其中；不挂卷则每次重启都要重新扫码。compose 把 `./src` 挂成 `/app/src`，代码来自宿主而依赖来自镜像，因此改动依赖后必须重新 `build`。`scripts/check_runtime_imports.py` 扫描 `src/` 下所有第三方 import 并逐个导入，已接在 Dockerfile 的 `pip install --no-deps .` 之前，缺包时构建阶段即失败。

`py-mini-racer` 只提供 `manylinux1_x86_64` 轮子，arm64 上会退回源码编译 V8，因此构建 arm64 镜像时需要 `--platform linux/amd64`。

`browser.launch_summary()` 报告 headless、container、root、display、启动参数、代理与 profile 位置及是否存在，排查容器时先看它。

## 项目结构

```text
src/douyin_mcp/
├── server.py            MCP 工具入口与请求处理
├── browser.py           浏览器生命周期与响应缓存
├── login.py             二维码登录与登录状态检查
├── api_session.py       HTTP 会话持久化与加载
├── im.py                抖音 IM：im_proto 编解码、会话解析与两条发送通道
├── im_ui.py             UI 通道：认领 → 守卫 → 私信 → 落地判据
├── fingerprint.py       本地生成 s_v_web_id / fp / verifyFp，并向 mssdk 铸 msToken
├── mssdk_payload.json   随包的 mssdk strData（铸 msToken 用）
├── capture_defaults.py  统一默认配置
├── responses.py         响应字段筛选与分页元信息
├── douyin_sign/         随包运行依赖：a_bogus 两个后端与线上字节码包
└── __init__.py
scripts/                 本地检查脚本（含 check_runtime_imports.py）
tests/                   本地回归测试
```

## 开发检查

```powershell
./.venv/Scripts/python.exe -m compileall -q src scripts tests
./.venv/Scripts/python.exe scripts/check_runtime_imports.py
./.venv/Scripts/python.exe -m unittest discover -s tests -v
```

本地回归测试替代网络和浏览器行为，不证明真实接口已经通过验收。真实账号测试应单独记录接口业务状态和实际返回数据，日志中不要输出 Cookie、令牌或完整会话内容。

## 数据与安全

浏览器资料目录和 `api-session.json` 含有敏感登录信息，不要上传到 Git 或共享给其他人。日志、截图、导出的响应和本地环境配置也应检查后再分享。

服务包含账号数据读取能力。远程访问应通过具备认证和 TLS 的反向代理，避免直接将 HTTP 端口暴露到公网。

## 许可

见 [LICENSE](LICENSE)。仅供学习交流，严禁用于商业用途；随包分发的 `bdms_1.0.1.19_fix.js`、`mssdk_payload.json` 与六个第三方包各自保留其原有权属。