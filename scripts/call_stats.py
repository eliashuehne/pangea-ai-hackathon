#!/usr/bin/env python3
"""Server behaviour from a session transcript: calls, statuses, latency.

Latency is the time between the tool call and its result as the session
transcript records them; parallel calls start together, so treat it as an
upper bound per call. Run: python3 -I scripts/call_stats.py <transcript.jsonl>
"""
from __future__ import annotations

import datetime as dt
import json
import re
import statistics
import sys
from collections import Counter, defaultdict

TOOL_RE = re.compile(r"^mcp__(?:pangeai|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})__"
                     r"(find_place|save_shapes|check_city|read_sites|export_grid|"
                     r"export_features|find_scenes|list_layers)$")


def ts(s: str) -> dt.datetime:
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


def main() -> int:
    uses = {}
    lat = defaultdict(list)
    status = Counter()
    for line in open(sys.argv[1], encoding="utf-8"):
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        content = (obj.get("message") or {}).get("content")
        if not isinstance(content, list):
            continue
        for b in content:
            if not isinstance(b, dict):
                continue
            if b.get("type") == "tool_use" and TOOL_RE.match(b.get("name", "")):
                uses[b["id"]] = (TOOL_RE.match(b["name"]).group(1), obj.get("timestamp"))
            elif b.get("type") == "tool_result" and b.get("tool_use_id") in uses:
                tool, t0 = uses.pop(b["tool_use_id"])
                text = json.dumps(b.get("content"))
                if b.get("is_error"):
                    st = "error"
                elif '"pending": []' in text.replace('\\"', '"') or '\\"pending\\":[]' in text:
                    st = "finished"
                elif "call again" in text.lower():
                    st = "call_again"
                else:
                    st = "finished"
                status[(tool, st)] += 1
                if t0 and obj.get("timestamp"):
                    lat[tool].append((ts(obj["timestamp"]) - ts(t0)).total_seconds())
    print(f"{'tool':<16}{'finished':>9}{'again':>7}{'error':>7}{'median s':>10}{'max s':>8}")
    for tool in sorted({t for t, _ in status}):
        l = lat[tool]
        print(f"{tool:<16}{status[(tool, 'finished')]:>9}{status[(tool, 'call_again')]:>7}"
              f"{status[(tool, 'error')]:>7}{statistics.median(l):>10.1f}{max(l):>8.1f}")
    total = sum(status.values())
    again = sum(v for (t, s), v in status.items() if s == "call_again")
    print(f"total calls {total}, call again {again} ({again / total:.0%})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
