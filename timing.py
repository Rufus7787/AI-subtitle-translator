"""
timing.py - Make sure Dutch subtitles stay on screen long enough to read.

The timecodes come from the Chinese subtitles. Chinese is compact, so those
are often shown briefly, while the Dutch text is longer. This script extends
each subtitle until it is readable (default 17 characters per second, the
common norm for adult viewers), but never past the start of the next one.

Usage:
    python timing.py films\\chungking.aligned.nl.json
    python timing.py films\\chungking.aligned.nl.json --cps 15     # calmer

Rewrites the .srt file and reports which subtitles are still too fast
(those need shorter text).
"""

import argparse
import json
from pathlib import Path

MIN_DURATION = 1.0   # seconds
MAX_DURATION = 7.0
GAP = 0.08           # space before the next subtitle (about 2 frames)


def to_sec(ts):
    h, m, rest = ts.split(":")
    s, ms = rest.split(",")
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000


def to_ts(sec):
    ms = round(sec * 1000)
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"


def chars(text):
    return len(text.replace("\n", ""))


def fix_timing(rows, cps=17.0):
    """Extend end times where needed. Returns a list of (id, cps) still too fast."""
    if rows and "start_orig" not in rows[0]:
        for r in rows:
            r["start_orig"], r["end_orig"] = r["start"], r["end"]
    still_fast = []
    for i, r in enumerate(rows):
        text = r.get("nl") or r["zh"]
        start = to_sec(r["start_orig"])
        end = to_sec(r["end_orig"])
        need = max(MIN_DURATION, chars(text) / cps)
        limit = to_sec(rows[i + 1]["start_orig"]) - GAP if i + 1 < len(rows) else start + MAX_DURATION
        new_end = min(max(end, start + need), limit, start + MAX_DURATION)
        new_end = max(new_end, end)  # never shorter than the original
        r["start"], r["end"] = to_ts(start), to_ts(new_end)
        speed = chars(text) / max(new_end - start, 0.01)
        if speed > cps:
            still_fast.append((r["id"], round(speed, 1)))
    return still_fast


def main():
    p = argparse.ArgumentParser(description="Give subtitles enough reading time.")
    p.add_argument("nljson", type=Path)
    p.add_argument("--cps", type=float, default=17.0, help="characters per second (default 17)")
    args = p.parse_args()

    from translate import to_srt
    rows = json.loads(args.nljson.read_text(encoding="utf-8"))
    fast = fix_timing(rows, args.cps)
    args.nljson.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    srt = args.nljson.with_suffix(".srt")
    srt.write_text(to_srt([r for r in rows if r.get("nl")]), encoding="utf-8")
    print(f"Timing adjusted -> {srt.name}")
    print(f"Still too fast (> {args.cps:g} chars/sec): {len(fast)} subtitles"
          + (" -> these need shorter text" if fast else ""))


if __name__ == "__main__":
    main()
