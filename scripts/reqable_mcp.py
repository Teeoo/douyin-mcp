"""Minimal stdio MCP client for Reqable's mcp-server.exe.

Usage:
  python scripts/reqable_mcp.py tools
  python scripts/reqable_mcp.py call <tool> '<json-args>'
"""
import json
import os
import subprocess
import sys
import threading

TOKEN = os.environ.get(
    "REQABLE_TOKEN",
    "reKOdM9hQMmXpd9df7KGGIc3YCCCZE6SanCEWusse1fULZk3Jg1UJa4hRhAt1RuWtv",
)


class Client:
    def __init__(self):
        env = dict(os.environ)
        env["REQABLE_TOKEN"] = TOKEN
        self.p = subprocess.Popen(
            [r"C:\Program Files\Reqable\mcp-server.exe"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
        )
        self._id = 0
        self._responses = {}
        self._lock = threading.Lock()
        self._cv = threading.Condition(self._lock)
        threading.Thread(target=self._reader, daemon=True).start()

    def _reader(self):
        f = self.p.stdout
        while True:
            line = f.readline()
            if not line:
                break
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except Exception:
                sys.stderr.write(f"[non-json] {line[:200]}\n")
                continue
            with self._cv:
                self._responses[msg.get("id")] = msg
                self._cv.notify_all()

    def _send(self, payload):
        self.p.stdin.write((json.dumps(payload) + "\n").encode())
        self.p.stdin.flush()

    def request(self, method, params, timeout=60):
        self._id += 1
        rid = self._id
        self._send({"jsonrpc": "2.0", "id": rid, "method": method, "params": params})
        with self._cv:
            while rid not in self._responses:
                self._cv.wait(timeout)
            return self._responses.pop(rid)

    def notify(self, method, params=None):
        self._send({"jsonrpc": "2.0", "method": method, "params": params or {}})

    def initialize(self):
        r = self.request(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "pi-client", "version": "0.1"},
            },
        )
        self.notify("notifications/initialized")
        return r

    def list_tools(self):
        return self.request("tools/list", {})

    def call_tool(self, name, args):
        return self.request("tools/call", {"name": name, "arguments": args}, timeout=120)


def text_of(result):
    out = []
    for c in result.get("content", []):
        if c.get("type") == "text":
            out.append(c["text"])
        else:
            out.append(json.dumps(c)[:2000])
    if result.get("isError"):
        out.append("<<isError>>")
    return "\n".join(out)


def main():
    c = Client()
    c.initialize()
    mode = sys.argv[1] if len(sys.argv) > 1 else "tools"
    if mode == "tools":
        r = c.list_tools()
        for t in r["result"]["tools"]:
            print(f"== {t['name']}")
            print("   ", (t.get("description") or "").strip().replace("\n", " ")[:300])
            print("    schema:", json.dumps(t.get("inputSchema", {}))[:600])
    elif mode == "call":
        name = sys.argv[2]
        args = json.loads(sys.argv[3]) if len(sys.argv) > 3 else {}
        r = c.call_tool(name, args)
        print(text_of(r.get("result") or r.get("error") or r))


if __name__ == "__main__":
    main()