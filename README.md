# 抖音 MCP

通过 MCP 提供抖音登录、视频搜索、用户资料、作品列表和评论等工具。项目使用 Python、FastMCP 与 Playwright，数据读取由 HTTP 请求和浏览器完成。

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
| 页面与诊断 | `read_current_page`、`list_recent_api_calls`、`get_latest_api_response`、`get_session_health`、`clear_api_cache` |

作品、收藏和喜欢列表目前仍通过浏览器读取。其他数据工具使用 HTTP 请求，所需会话信息由浏览器登录流程提供。页面与缓存工具用于检查当前浏览器状态及已有响应。

工具的可用性受账号权限、登录状态和服务端变化影响。HTTP 200 或本地测试通过均不能单独证明真实接口可用，空响应和业务错误也不能视为读取成功。视频详情曾返回空响应，关注列表的真实请求验收尚未完成，相关能力仍需在目标账号下确认。

## 配置

直接运行 Python 时，通过系统环境变量配置服务。程序不会自动加载 `.env`。`.env.example` 主要提供容器配置示例。

| 环境变量 | 默认值 | 说明 |
| --- | --- | --- |
| `MCP_TRANSPORT` | `streamable-http` | MCP 传输方式，可设置为 `stdio` 或 `sse` |
| `MCP_HOST` | `0.0.0.0` | HTTP 监听地址 |
| `MCP_PORT` | `8000` | HTTP 监听端口 |
| `DOUYIN_MCP_HOME` | `~/.douyin-mcp` | 浏览器资料和默认会话文件所在目录 |
| `DOUYIN_API_SESSION_FILE` | 数据目录下的 `api-session.json` | HTTP 会话文件路径 |
| `DOUYIN_HEADLESS` | `0` | `1` 使用无头浏览器，`0` 使用可见浏览器 |
| `DOUYIN_PROXY` | 空 | 可选代理地址 |
| `DOUYIN_STEALTH` | `1` | 是否启用浏览器兼容配置 |
| `DOUYIN_USER_AGENT` | 集中默认值 | 覆盖浏览器 User-Agent |
| `DOUYIN_SEC_CH_UA` | 集中默认值 | 覆盖浏览器客户端提示请求头 |

浏览器默认值统一维护在 `capture_defaults.py`，未显式覆盖时由浏览器与 HTTP 客户端共用。`_vendor/` 是当前运行依赖，包含通过 `py-mini-racer` 执行的 JavaScript，发布时需要一并保留。

代理配置会使浏览器忽略 HTTPS 证书错误，仅应在可信环境使用。

项目保留 `Dockerfile` 和 `docker-compose.yml` 供容器部署使用。容器默认无头运行，数据挂载到 `.docker-profile/`。本地开发和检查可以直接使用 Python，无需 Docker。

## 项目结构

```text
src/douyin_mcp/
├── server.py            MCP 工具入口与请求处理
├── browser.py           浏览器生命周期与响应缓存
├── login.py             二维码登录与登录状态检查
├── api_session.py       HTTP 会话持久化与加载
├── capture_defaults.py  统一默认配置
├── responses.py         响应字段筛选与分页元信息
├── _vendor/             内置运行依赖
└── __init__.py
scripts/                本地浏览器与登录检查脚本
tests/                  本地回归测试
```

## 开发检查

```powershell
./.venv/Scripts/python.exe -m compileall -q src scripts tests
./.venv/Scripts/python.exe -m unittest discover -s tests -v
```

现有本地回归测试包含替代网络和浏览器行为的测试，不会证明真实接口已经通过验收。真实账号测试应单独记录接口业务状态和实际返回数据，日志中不要输出 Cookie、令牌或完整会话内容。

## 数据与安全

浏览器资料目录和 `api-session.json` 含有敏感登录信息，不要上传到 Git 或共享给其他人。日志、截图、导出的响应和本地环境配置也应检查后再分享。

服务包含账号数据读取能力。远程访问应通过具备认证和 TLS 的反向代理，避免直接将 HTTP 端口暴露到公网。
