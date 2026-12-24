"""Open the MCP's persistent Chromium profile in a visible window."""
from __future__ import annotations

import argparse
import asyncio
import os
from pathlib import Path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Open a visible Playwright Chromium window for Douyin.")
    parser.add_argument(
        "--home",
        type=Path,
        default=Path(os.getenv("DOUYIN_MCP_HOME", Path.home() / ".douyin-mcp")),
        help="MCP data directory. Chromium profile is stored in <home>/browser-profile.",
    )
    parser.add_argument(
        "--url",
        default="https://www.douyin.com/jingxuan",
        help="Page to open in the visible browser.",
    )
    return parser.parse_args()


async def main() -> None:
    args = parse_args()
    home = args.home.expanduser().resolve()
    os.environ["DOUYIN_MCP_HOME"] = str(home)
    os.environ["DOUYIN_HEADLESS"] = "0"

    root = Path(__file__).resolve().parents[1]
    local_browsers = root / ".local-browsers"
    if local_browsers.is_dir():
        os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(local_browsers))

    import sys

    sys.path.insert(0, str(root / "src"))
    from douyin_mcp.browser import close, context

    browser_context = await context()
    closed = asyncio.Event()
    browser_context.on("close", lambda: closed.set())
    try:
        page = await browser_context.new_page()
        await page.goto(args.url, wait_until="domcontentloaded", timeout=60000)
        print(f"Browser profile: {home / 'browser-profile'}", flush=True)
        print("Close all browser windows or press Ctrl+C in this terminal to exit.", flush=True)
        # asyncio.Event has no Playwright action timeout. Register before navigation
        # so closing during startup is also observed. Other tabs can remain open.
        await closed.wait()
    finally:
        await close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
