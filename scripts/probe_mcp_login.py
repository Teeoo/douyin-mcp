"""Exercise QR login through a separate MCP stdio server with a new profile."""
import asyncio
import base64
import json
import os
from pathlib import Path
import sys
from time import monotonic
from uuid import uuid4

from fastmcp import Client


def metadata(result):
    if result.data is not None:
        data = result.data
        if isinstance(data, list):
            return data[0] if data else {}
        return data
    for block in result.content:
        if block.type == 'text':
            try:
                data = json.loads(block.text)
                return data[0] if isinstance(data, list) and data else data
            except (ValueError, TypeError):
                pass
    return {}


async def main():
    root = Path(__file__).resolve().parents[1]
    home = root / '.login-test-profile' / ('mcp-' + uuid4().hex)
    home.mkdir(parents=True, exist_ok=False)
    env = dict(os.environ)
    env.update(DOUYIN_MCP_HOME=str(home), DOUYIN_HEADLESS='1',
               DOUYIN_PROXY='', DOUYIN_CONTAINER='0', MCP_TRANSPORT='stdio',
               PYTHONPATH=str(root / 'src'), PYTHONUNBUFFERED='1')
    config = {'mcpServers': {'douyin-test': {
        'command': sys.executable, 'args': ['-m', 'douyin_mcp.server'],
        'cwd': str(root), 'env': env}}}
    print('FRESH_PROFILE', str(home), flush=True)
    async with Client(config, timeout=150) as client:
        print('MCP_CONNECTED', len(await client.list_tools()), flush=True)
        result = await client.call_tool('get_login_qrcode', {})
        state = metadata(result)
        print('QR_RESULT', json.dumps(state, ensure_ascii=True), flush=True)
        for block in result.content:
            if block.type == 'image':
                path = home / ('qrcode.png' if state.get('status') == 'waiting_for_scan' else 'login-page.png')
                path.write_bytes(base64.b64decode(block.data))
                print('MCP_IMAGE', str(path), flush=True)
        if result.is_error or not isinstance(state, dict) or state.get('status') != 'waiting_for_scan':
            print('LOGIN_BLOCKED', flush=True)
            return
        deadline = monotonic() + 600
        while monotonic() < deadline:
            result = await client.call_tool('wait_for_login', {'timeout_seconds': 30})
            state = metadata(result)
            print('LOGIN_STATE', json.dumps(state, ensure_ascii=True), flush=True)
            if result.is_error or state.get('status') == 'expired':
                return
            if state.get('logged_in') is True:
                confirmed = await client.call_tool('check_login_status', {})
                print('FINAL_STATUS', json.dumps(metadata(confirmed), ensure_ascii=True), flush=True)
                print('MCP_LOGIN_FLOW_COMPLETED', flush=True)
                return
        print('TEST_TIMEOUT', flush=True)


if __name__ == '__main__':
    asyncio.run(main())
