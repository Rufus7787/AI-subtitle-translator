"""
translate.py - Translate aligned subtitles (from align.py) into Dutch with
a local model via llama-server.

Usage:
    python translate.py film.aligned.json
    python translate.py film.aligned.json --bible film.bible.md
    python translate.py film.aligned.json --limit 60          # test: first 60 lines
    python translate.py film.aligned.json --spoiler-free      # no text on screen, only progress

Output:
    film.aligned.nl.json   all rows with "nl" added (also used for review)
    film.aligned.nl.srt    Dutch subtitles with the timecodes of the source

The script saves after every batch. If you stop it (Ctrl+C), it continues
where it left off the next time.

No extra packages needed: standard library only.
"""

import argparse
import json
import sys
import time
from pathlib import Path

import hymt
import llm
from checks import MAX_LINES, layout_problems

SYSTEM_PROMPT = """You are a professional film subtitle translator. You translate Chinese subtitles into natural, idiomatic Dutch (Netherlands).

Sources per line:
- "zh": the Chinese subtitle. This is the PRIMARY source. It may contain OCR errors (e.g. letter O instead of zero, l instead of 1, wrong look-alike characters). Silently correct obvious errors.
- "en": an English subtitle for the same moment. Use it only as a helper to understand the meaning. It is itself a translation and is often shortened, sometimes missing or slightly misaligned.
- "voiceover": true means narration / inner monologue, not spoken dialogue.

Rules:
- Translate every line. Return exactly the same ids, in the same order. Never merge or split lines.
- Dutch subtitle style: at most 2 lines per subtitle and at most 42 characters per line. Use "\\n" for a line break. Shorten where needed; keep the meaning, drop filler.
- Choose "je" or "u" based on the relationship between speakers (e.g. strangers, elders, a partner's parents: usually "u"). Follow the film notes if they say anything about this.
- Keep names as given in the film notes. Do not translate names.
- Never write the Chinese nickname prefix 阿 as "Ah", "A-" or "A": 阿May -> "May", 阿武 -> the name from the film notes.
- A line starting with "- " is a two-speaker line: keep the "- " for each speaker, one speaker per line.
- Do not add explanations, notes or quotation marks that are not in the source.

Output only JSON matching the schema."""

# ---------------------------------------------------------------- prompt

def build_user_message(batch, before, after, bible):
    parts = []
    if bible:
        parts.append("FILM NOTES (background, names, forms of address):\n" + bible.strip())

    if before:
        parts.append("PREVIOUS LINES (already translated, for context only, do NOT translate again):\n"
                     + json.dumps([{"id": x["id"], "zh": x["zh"], "nl": x.get("nl", "")} for x in before],
                                  ensure_ascii=False, indent=1))

    parts.append("TRANSLATE THESE LINES:\n"
                 + json.dumps([{"id": x["id"], "zh": x["zh"], "en": x["en"], "voiceover": x.get("voiceover", False)}
                               for x in batch], ensure_ascii=False, indent=1))

    if after:
        parts.append("NEXT LINES (for context only, do NOT translate):\n"
                     + json.dumps([{"id": x["id"], "zh": x["zh"]} for x in after],
                                  ensure_ascii=False, indent=1))
    return "\n\n".join(parts)


# ---------------------------------------------------------------- srt

def to_srt(rows):
    out = []
    for n, r in enumerate(rows, 1):
        out.append(f"{n}\n{r['start']} --> {r['end']}\n{r.get('nl') or r['zh']}\n")
    return "\n".join(out)


def find_terms(bible_path, aligned_path):
    """Film-specific term list: <film>.terms.txt (older name: <film>.termen.txt)."""
    base = str(bible_path or aligned_path).replace(".bible.md", "").replace(".aligned.json", "")
    for suffix in (".terms.txt", ".termen.txt"):
        candidate = Path(base + suffix)
        if candidate.exists():
            return candidate
    return None


# ---------------------------------------------------------------- main

def main():
    p = argparse.ArgumentParser(description="Translate subtitles with a local model.")
    p.add_argument("aligned", type=Path, help="output of align.py (.json)")
    p.add_argument("--bible", type=Path, help="film bible (.md) with background and names")
    p.add_argument("--engine", choices=["qwen", "hymt"], default="qwen",
                   help="qwen (general model, JSON) or hymt (Tencent Hy-MT2 translation model)")
    p.add_argument("--batch", type=int, help="lines per request (default: qwen 30, hymt 20)")
    p.add_argument("--context", type=int, default=5, help="lines of context before/after (default 5)")
    p.add_argument("--temp", type=float, help="temperature (default: qwen 0.4, hymt 0.7)")
    p.add_argument("--limit", type=int, help="only translate the first N lines (for testing)")
    p.add_argument("--spoiler-free", action="store_true",
                   help="don't show any subtitle text, only progress")
    p.add_argument("--restart", action="store_true", help="start over (overwrite the old translation)")
    p.add_argument("--server", default=llm.SERVER, help=f"llama-server URL (default {llm.SERVER})")
    args = p.parse_args()
    llm.set_server(args.server)
    if args.batch is None:
        args.batch = 20 if args.engine == "hymt" else 30
    print(f"Engine: {args.engine}, {args.batch} lines per request")

    out_json = args.aligned.with_suffix(".nl.json")
    out_srt = args.aligned.with_suffix(".nl.srt")

    # continue where we left off?
    if out_json.exists() and not args.restart:
        rows = llm.load_rows(out_json)
        print(f"Continuing with {out_json.name} ({sum(1 for r in rows if r.get('nl'))} already translated)")
    else:
        rows = llm.load_rows(args.aligned)

    if not args.bible:
        args.bible = llm.find_bible(args.aligned)
    bible = args.bible.read_text(encoding="utf-8") if args.bible else ""
    if not bible:
        print("No film bible found (translating without background info)")
    if bible and not args.spoiler_free:
        print(f"Film bible loaded: {args.bible.name} ({len(bible)} chars)")
    elif bible:
        print(f"Film bible loaded: {args.bible.name} (contents hidden: spoiler-free)")

    general = hymt.load_terms(Path(__file__).parent / "terms" / "general.txt")
    terms = hymt.load_terms(find_terms(args.bible, args.aligned)) + general
    if terms:
        print(f"Terms: {len(terms) - len(general)} for this film, {len(general)} general")

    limit = min(args.limit or len(rows), len(rows))
    todo = [i for i in range(limit) if not rows[i].get("nl")]
    if not todo:
        print("Everything is already translated.")
    start_time = time.time()
    done = 0

    i = 0
    while i < len(todo):
        # batch = consecutive run of untranslated lines
        idx = [todo[i]]
        while len(idx) < args.batch and i + len(idx) < len(todo) and todo[i + len(idx)] == idx[-1] + 1:
            idx.append(todo[i + len(idx)])
        batch = [rows[k] for k in idx]
        before = rows[max(0, idx[0] - args.context): idx[0]]
        after = rows[idx[-1] + 1: idx[-1] + 1 + args.context]

        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": build_user_message(batch, before, after, bible)},
        ]

        result = None
        for attempt in range(1, 4):
            try:
                t0 = time.time()
                if args.engine == "hymt":
                    result = hymt.translate(batch, bible, terms, temperature=args.temp)
                else:
                    raw = llm.chat(messages, args.temp if args.temp is not None else 0.4,
                                   llm.LINES_SCHEMA)
                    result = llm.parse_lines(raw, [x["id"] for x in batch])
                break
            except OSError as e:
                sys.exit(f"\nCan't reach llama-server at {llm.SERVER}: {e}\n"
                         f"Is scripts\\start-server.bat running?")
            except (ValueError, KeyError, json.JSONDecodeError) as e:
                print(f"  attempt {attempt} failed: {e}")
        if result is None:
            print(f"  lines {batch[0]['id']}-{batch[-1]['id']} skipped after 3 attempts")
            i += len(idx)
            continue

        for r in batch:
            r["nl"] = result[r["id"]]
            r["layout"] = layout_problems(r["nl"])  # for the review view later
        done += len(batch)

        secs = time.time() - t0
        print(f"[{done}/{len(todo)}] lines {batch[0]['id']}-{batch[-1]['id']} in {secs:.0f}s")
        if not args.spoiler_free:
            for r in batch:
                flag = f"   <- {', '.join(r['layout'])}" if r["layout"] else ""
                print(f"   {r['id']:>4}  {r['nl'].replace(chr(10), ' / ')}{flag}")

        # save in between
        llm.save_rows(out_json, rows)
        i += len(idx)

    if args.engine == "hymt":
        if not args.spoiler_free:
            print("\nje/u repair:")
        n = hymt.fix_formality(rows[:limit], bible, terms, temperature=args.temp,
                               log=None if args.spoiler_free else print)
        if n:
            print(f"je/u: {n} lines translated again with 'u'")
            for r in rows[:limit]:
                r["layout"] = layout_problems(r["nl"]) if r.get("nl") else []
            llm.save_rows(out_json, rows)

    out_srt.write_text(to_srt(rows[:limit] if args.limit else rows), encoding="utf-8")
    probs = sum(1 for r in rows if r.get("layout"))
    total = time.time() - start_time
    print(f"\nDone in {total/60:.1f} min -> {out_srt.name}")
    if probs:
        print(f"  {probs} lines too long or more than {MAX_LINES} lines (marked in {out_json.name})")


if __name__ == "__main__":
    main()
