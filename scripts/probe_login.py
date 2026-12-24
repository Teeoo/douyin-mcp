"""Smoke-test QR extraction with an isolated DOUYIN_MCP_HOME."""
import asyncio
import json
import os
from pathlib import Path

os.environ.setdefault("DOUYIN_MCP_HOME", str(Path(__file__).resolve().parents[1] / ".login-test-profile"))
os.environ.setdefault("DOUYIN_HEADLESS", "0")
from fastmcp.utilities.types import Image
from douyin_mcp.browser import HOME, close
from douyin_mcp.login import close_login, get_qrcode, login_status
from douyin_mcp.server import mcp

async def main():
    try:
        result = await get_qrcode()
        print(json.dumps(result[0], ensure_ascii=True), flush=True)
        for item in result:
            if isinstance(item, Image):
                (HOME / "login-smoke.png").write_bytes(item.data)
                print("QR_IMAGE_BYTES", len(item.data), flush=True)
        tool = (await mcp.get_tools())["get_login_qrcode"]
        response = await tool.run({})
        print("MCP_CONTENT_TYPES", [block.type for block in response.content], flush=True)
        print(json.dumps(await login_status(), ensure_ascii=True), flush=True)
    finally:
        await close_login()
        await close()

asyncio.run(main())
