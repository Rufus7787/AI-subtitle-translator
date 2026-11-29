"""
polish.py - Second pass (review): Qwen puts the Dutch translation next to
the Chinese and English, fixes meaning errors and then grammar, spelling,
names and line length.

Usage:
    python polish.py films\\chungking.aligned.nl.json
    python polish.py films\\chungking.aligned.nl.json --bible films\\chungking.bible.md
    python polish.py films\\chungking.aligned.nl.json --spoiler-free

The raw translation is kept in the field "nl_raw", so the review can show
what changed. The .srt file is updated.
"""

import argparse
import json
import re
import sys
import time
from pathlib import Path

import checks
import llm
from translate import to_srt

POLISH_PROMPT = """You are the final editor of Dutch film subtitles that were machine-translated from Chinese. For every line you get the Chinese original ("zh", may contain OCR errors), an English subtitle ("en", a shortened helper translation, sometimes missing), and the current Dutch translation ("nl").

Check every line in this order and fix what is wrong:
1. MEANING: does "nl" say what "zh" says? Machine translations often get idioms wrong (e.g. 失戀 = heartbroken / dumped, NOT "in love"). When unsure, the English line usually shows the intended meaning.
2. DUTCH: grammar, word order, missing subject, spelling, non-existent words (e.g. "inzagelt"), wrong article (het vocht). It must sound like natural spoken Dutch.
3. NAMES: as in the film notes. Never keep the prefix "Ah", "A-" or "A" from 阿 (阿May -> "May").
4. LENGTH: at most 2 lines and at most 42 characters per line ("\\n" = line break). If a line is marked "too_long", shorten it.

Keep "je"/"u" choices unless clearly wrong for the relationship; one person addressing the same person must stay consistent. Do not add information. Return exactly the same ids in the same order; return a line unchanged only if it is really correct.

For every line also set "doubt":
- true if, after your correction, you are still not sure the Dutch is right: the meaning differs from the English line, an idiom or wordplay you could not render well, unclear OCR, or unsure who is speaking to whom (je/u).
- "reason": a short English reason (max 10 words) when doubt is true, otherwise "".
Be honest: it is better to flag a line than to hide a doubt.
Output only JSON matching the schema."""


def main():
    p = argparse.ArgumentParser(description="Polish Dutch subtitles.")
    p.add_argument("nljson", type=Path, help="output of translate.py (.nl.json)")
    p.add_argument("--bible", type=Path, help="film bible (.md)")
    p.add_argument("--batch", type=int, help="lines per request (default 30, with --think 8)")
    p.add_argument("--temp", type=float, default=0.3)
    p.add_argument("--think", nargs="?", const="low", choices=["low", "medium", "xhigh"],
                   help="let Qwen think first: low (default), medium or xhigh")
    p.add_argument("--spoiler-free", action="store_true",
                   help="don't show any subtitle text, only progress")
    p.add_argument("--redo", action="store_true", help="also polish lines that were already polished")
    p.add_argument("--server", default=llm.SERVER)
    args = p.parse_args()
    llm.set_server(args.server)
    if args.batch is None:
        args.batch = 8 if args.think else 30
    if args.think:
        print(f"Thinking: {args.think}, {args.batch} lines at a time")

    rows = llm.load_rows(args.nljson)
    if not args.bible:
        args.bible = llm.find_bible(args.nljson)
    # for polishing only names and forms of address are needed, not the plot
    notes = (llm.bible_sections(args.bible.read_text(encoding="utf-8"),
                                ("characters", "forms of address", "glossary"))
             if args.bible else "")
    print(f"Film bible: {args.bible.name}" if args.bible else "No film bible found")

    todo = [i for i, r in enumerate(rows)
            if r.get("nl") and (args.redo or not r.get("polished"))]
    if not todo:
        sys.exit("Nothing to polish.")
    print(f"Polishing {len(todo)} lines...")

    changed_total = 0
    for start in range(0, len(todo), args.batch):
        idx = todo[start:start + args.batch]
        batch = [rows[k] for k in idx]
        user = ""
        if notes:
            user += "FILM NOTES:\n" + notes + "\n\n"
        lines = []
        for r in batch:
            item = {"id": r["id"], "zh": r["zh"], "en": r.get("en", ""), "nl": r["nl"]}
            if r.get("voiceover"):
                item["voiceover"] = True
            if r.get("layout"):
                item["too_long"] = True
            lines.append(item)
        user += "LINES:\n" + json.dumps(lines, ensure_ascii=False, indent=1)
        system = POLISH_PROMPT
        if args.think:
            system += ('\n\nThink step by step about each line first. Then answer with only a JSON object: '
                       '{"lines": [{"id": 1, "nl": "...", "doubt": false, "reason": ""}, ...]}')
        msgs = [{"role": "system", "content": system}, {"role": "user", "content": user}]

        result = None
        t0 = time.time()
        for attempt in range(1, 4):
            try:
                raw = llm.chat(msgs, args.temp, llm.REVIEW_SCHEMA, think=args.think)
                if args.think:
                    raw = llm.extract_json(raw)
                result = llm.parse_review(raw, [r["id"] for r in batch])
                break
            except OSError as e:
                sys.exit(f"Can't reach llama-server: {e}")
            except (ValueError, KeyError, json.JSONDecodeError) as e:
                debug = args.nljson.with_name("debug_last_response.json")
                print(f"  attempt {attempt} failed: {e}  [{llm.dump_last(debug)}]")
        if result is None:
            print(f"  lines {batch[0]['id']}-{batch[-1]['id']} skipped")
            continue

        changes = []
        for r in batch:
            new, doubt = result[r["id"]]
            r["doubt"] = doubt
            # hard check: never more than MAX_LINES lines per subtitle
            if len(new.split("\n")) > checks.MAX_LINES:
                r["doubt"] = (doubt + "; " if doubt else "") + "review made >2 lines, rejected"
                new = r["nl"]
            if new != r["nl"]:
                r.setdefault("nl_raw", r["nl"])  # keep the first version
                changes.append((r["id"], r["nl"], new))
                r["nl"] = new
            r["polished"] = True
            r["layout"] = checks.layout_problems(r["nl"])
        changed_total += len(changes)

        print(f"[{min(start + args.batch, len(todo))}/{len(todo)}] "
              f"{len(changes)} of {len(batch)} changed in {time.time() - t0:.0f}s")
        if not args.spoiler_free:
            for rid, old, new in changes:
                print(f"   {rid:>4}  {old.replace(chr(10), ' / ')}")
                print(f"     ->  {new.replace(chr(10), ' / ')}")

        llm.save_rows(args.nljson, rows)

    # je/u and spelling check over the whole film (in code, no AI)
    form = checks.formality_flags(rows)
    names = re.findall(r"[A-Za-z]+", notes) if notes else []
    spell = checks.spelling_flags(rows, names)
    for r in rows:
        r["formality"] = form.get(r["id"])
        r["spelling"] = spell.get(r["id"])
    llm.save_rows(args.nljson, rows)

    flagged = checks.report(rows, args.spoiler_free)
    print(f"\nTo review: {len(flagged)} lines "
          f"(doubt {sum(1 for r in rows if r.get('doubt'))}, "
          f"je/u {len(form)}, spelling {len(spell)}, "
          f"layout {sum(1 for r in rows if r.get('layout'))})")

    srt = args.nljson.with_suffix(".srt")
    srt.write_text(to_srt([r for r in rows if r.get("nl")]), encoding="utf-8")
    print(f"\nDone: {changed_total} lines changed -> {srt.name}")


if __name__ == "__main__":
    main()
