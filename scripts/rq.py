"""Reqable capture helper: search records, dump details.

Usage:
  python scripts/rq.py search <pattern> [--out NAME]
  python scripts/rq.py get <id> [--out NAME]
  python scripts/rq.py hosts [--out NAME]
"""
import json
import os
import sys
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from reqable_mcp import Client, text_of  # noqa: E402

OUT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".tmp")
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")


def main():
    op = sys.argv[1]
    c = Client()
    c.initialize()
    if op == "search":
        pattern = sys.argv[2]
        r = c.call_tool("capture_record_filter", {
            "tabId": "live",
            "filters": [{"type": "keyword", "pattern": pattern, "regex": False}],
        })
        data = json.loads(text_of(r.get("result") or r.get("error") or r))
        ids = data if isinstance(data, list) else (data.get("records") or data.get("ids") or data)
        print(json.dumps(ids, ensure_ascii=False))
    elif op == "get":
        rid = int(sys.argv[2])
        r = c.call_tool("capture_record_get_by_id", {"tabId": "live", "id": rid})
        data = json.loads(text_of(r.get("result") or r.get("error") or r))
        print(json.dumps(data, ensure_ascii=False, indent=1))
    elif op == "record":
        # summarize a record: method url + a_bogus length
        rid = int(sys.argv[2])
        r = c.call_tool("capture_record_get_by_id", {"tabId": "live", "id": rid})
        data = json.loads(text_of(r.get("result") or r.get("error") or r))
        dump_record(data)
    elif op == "dump":
        # dump many ids given on stdin as json list
        ids = json.loads(sys.stdin.read())
        out = []
        for rid in ids:
            r = c.call_tool("capture_record_get_by_id", {"tabId": "live", "id": int(rid)})
            data = json.loads(text_of(r.get("result") or r.get("error") or r))
            out.append(data)
        print(json.dumps(out, ensure_ascii=False, indent=1))
    return c


def dump_record(data, depth=0):
    url = data.get("url") or ""
    method = data.get("method") or data.get("request", {}).get("method", "")
    q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    ab = q.get("a_bogus", [""])[0]
    line = f"[{data.get('id')}] {method} {url[:120]}"
    if ab:
        line += f"\n     a_bogus len={len(ab)} {ab[:60]}..."
    print(line)
    body = data.get("body") or data.get("requestBody") or ""
    if body:
        s = json.dumps(body, ensure_ascii=False) if not isinstance(body, str) else body
        print("     body:", s[:300])


if __name__ == "__main__":
    main()