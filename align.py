"""
align.py - Pair Chinese and English subtitles based on their timecodes.

Usage:
    python align.py film.zh.srt film.en.srt -o film.aligned.json

For every Chinese subtitle the script finds the English subtitle(s) that
overlap in time. The result is a JSON file that the translation step
uses as input.

Requires:  pip install srt
"""

import argparse
import json
import re
from datetime import timedelta
from pathlib import Path

import srt

# Chinese SRTs are often not saved as UTF-8 but as GBK/GB18030
# (simplified) or Big5 (traditional). We try them in order.
ENCODINGS = ["utf-8-sig", "utf-16", "gb18030", "big5"]


TAG_RE = re.compile(r"<[^>]+>|\{\\[^}]*\}")  # <i>, <font ...>, {\\an2}


def clean(text: str) -> str:
    """Remove formatting tags and join the lines."""
    return " ".join(TAG_RE.sub("", text).split())


def is_italic(text: str) -> bool:
    """In subtitles, italics usually mean voice-over / thoughts."""
    return "<i>" in text.lower()


def read_srt(path: Path) -> list[srt.Subtitle]:
    raw = path.read_bytes()
    for enc in ENCODINGS:
        try:
            text = raw.decode(enc)
            subs = list(srt.parse(text))
            if subs:
                print(f"  {path.name}: {len(subs)} lines read ({enc})")
                return subs
        except (UnicodeDecodeError, srt.SRTParseError):
            continue
    raise ValueError(f"Could not read {path} with encodings {ENCODINGS}")


def overlap(a: srt.Subtitle, b: srt.Subtitle) -> timedelta:
    """How long two subtitles are on screen at the same time."""
    start = max(a.start, b.start)
    end = min(a.end, b.end)
    return max(end - start, timedelta(0))


def align(zh_subs, en_subs, min_overlap_ratio=0.3):
    """
    Pair every Chinese line with overlapping English lines.

    An English line counts if the overlap is at least `min_overlap_ratio`
    of the duration of the shorter of the two. This prevents an English
    line that overlaps by just 0.1 s from being attached to the wrong sentence.
    """
    result = []
    j = 0  # starting point in the English list (both lists are sorted)
    for zh in zh_subs:
        # skip English lines that are already well past
        while j < len(en_subs) and en_subs[j].end < zh.start:
            j += 1

        matches = []
        k = j
        while k < len(en_subs) and en_subs[k].start < zh.end:
            en = en_subs[k]
            ov = overlap(zh, en)
            shortest = min(zh.end - zh.start, en.end - en.start)
            if shortest.total_seconds() > 0 and ov / shortest >= min_overlap_ratio:
                matches.append(en)
            k += 1

        result.append({
            "id": zh.index,
            "start": srt.timedelta_to_srt_timestamp(zh.start),
            "end": srt.timedelta_to_srt_timestamp(zh.end),
            "zh": zh.content.strip(),
            "en": " ".join(clean(m.content) for m in matches),
            "en_ids": [m.index for m in matches],
            # voice-over if the English line(s) are in italics
            "voiceover": bool(matches) and all(is_italic(m.content) for m in matches),
        })
    return result


def main():
    p = argparse.ArgumentParser(description="Pair Chinese and English SRT files by time.")
    p.add_argument("zh", type=Path, help="Chinese .srt (main source)")
    p.add_argument("en", type=Path, help="English .srt (helper/check)")
    p.add_argument("-o", "--output", type=Path, help="output .json")
    args = p.parse_args()

    print("Reading...")
    zh_subs = sorted(read_srt(args.zh), key=lambda s: s.start)
    en_subs = sorted(read_srt(args.en), key=lambda s: s.start)

    aligned = align(zh_subs, en_subs)

    out = args.output or args.zh.with_suffix(".aligned.json")
    out.write_text(json.dumps(aligned, ensure_ascii=False, indent=2), encoding="utf-8")

    no_en = [a for a in aligned if not a["en"]]
    used_en = {i for a in aligned for i in a["en_ids"]}
    print(f"\nDone: {len(aligned)} lines -> {out}")
    print(f"  Chinese lines without English match: {len(no_en)}")
    print(f"  English lines not used anywhere:     {len(en_subs) - len(used_en)}")
    if no_en:
        print("  First few without a match:")
        for a in no_en[:5]:
            print(f"    #{a['id']} {a['start']}  {a['zh']}")


if __name__ == "__main__":
    main()
