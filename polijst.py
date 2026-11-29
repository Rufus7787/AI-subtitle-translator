"""
polijst.py - Tweede ronde: Qwen leest alleen de Nederlandse ondertitels en
verbetert grammatica, spelling en woordvolgorde. De betekenis blijft gelijk.

Gebruik:
    python polijst.py films\\chungking.aligned.nl.json
    python polijst.py films\\chungking.aligned.nl.json --bible films\\chungking.bible.md
    python polijst.py films\\chungking.aligned.nl.json --spoilervrij

De ruwe vertaling blijft bewaard in het veld "nl_ruw", zodat je in de
review kunt zien wat er veranderd is. Het .srt-bestand wordt bijgewerkt.
"""

import argparse
import json
import re
import sys
import time
from pathlib import Path

import llm
from vertaal import layout_problems, to_srt

POLISH_PROMPT = """You are a Dutch copy editor for film subtitles. You receive Dutch subtitle lines that were machine-translated from Chinese.

Fix ONLY:
- grammar, word order, spelling and typos (e.g. "verstore" -> "stoor")
- sentences that are not natural Dutch; rewrite them into natural spoken Dutch with the same meaning
- names: make them consistent with the film notes (if provided)

Do NOT:
- change the meaning, add information or remove information
- change "je"/"u" choices unless the film notes say otherwise
- merge or split lines; return exactly the same ids in the same order
- make lines longer than 42 characters per line or more than 2 lines ("\\n" = line break)

If a line is already correct, return it unchanged.
Output only JSON matching the schema."""


def strip_names_section(bible):
    """Voor polijsten zijn alleen namen en aanspreekvormen nodig, niet de plot."""
    keep = []
    for section in re.split(r"(?m)^## ", bible):
        head = section.split("\n", 1)[0].strip().lower()
        if head.startswith(("personages", "aanspreekvormen", "woordenlijst")):
            keep.append("## " + section.strip())
    return "\n\n".join(keep)


def main():
    p = argparse.ArgumentParser(description="Polijst Nederlandse ondertitels.")
    p.add_argument("nljson", type=Path, help="uitvoer van vertaal.py (.nl.json)")
    p.add_argument("--bible", type=Path, help="film bible (.md)")
    p.add_argument("--batch", type=int, default=40)
    p.add_argument("--temp", type=float, default=0.2)
    p.add_argument("--spoilervrij", action="store_true")
    p.add_argument("--opnieuw", action="store_true", help="ook al gepolijste regels opnieuw doen")
    p.add_argument("--server", default=llm.SERVER)
    args = p.parse_args()
    llm.set_server(args.server)

    rows = json.loads(args.nljson.read_text(encoding="utf-8"))
    notes = strip_names_section(args.bible.read_text(encoding="utf-8")) if args.bible else ""

    todo = [i for i, r in enumerate(rows)
            if r.get("nl") and (args.opnieuw or not r.get("gepolijst"))]
    if not todo:
        sys.exit("Niets te polijsten.")
    print(f"{len(todo)} regels polijsten...")

    changed_total = 0
    for start in range(0, len(todo), args.batch):
        idx = todo[start:start + args.batch]
        batch = [rows[k] for k in idx]
        user = ""
        if notes:
            user += "FILM NOTES:\n" + notes + "\n\n"
        user += "LINES:\n" + json.dumps([{"id": r["id"], "nl": r["nl"]} for r in batch],
                                        ensure_ascii=False, indent=1)
        msgs = [{"role": "system", "content": POLISH_PROMPT}, {"role": "user", "content": user}]

        result = None
        t0 = time.time()
        for attempt in range(1, 4):
            try:
                result = llm.parse_lines(llm.chat(msgs, args.temp, llm.LINES_SCHEMA),
                                         [r["id"] for r in batch])
                break
            except OSError as e:
                sys.exit(f"Kan llama-server niet bereiken: {e}")
            except (ValueError, KeyError, json.JSONDecodeError) as e:
                print(f"  poging {attempt} mislukt: {e}")
        if result is None:
            print(f"  regels {batch[0]['id']}-{batch[-1]['id']} overgeslagen")
            continue

        changes = []
        for r in batch:
            new = result[r["id"]]
            if new != r["nl"]:
                r.setdefault("nl_ruw", r["nl"])  # eerste versie bewaren
                changes.append((r["id"], r["nl"], new))
                r["nl"] = new
            r["gepolijst"] = True
            r["opmaak"] = layout_problems(r["nl"])
        changed_total += len(changes)

        print(f"[{min(start + args.batch, len(todo))}/{len(todo)}] "
              f"{len(changes)} van {len(batch)} aangepast in {time.time() - t0:.0f}s")
        if not args.spoilervrij:
            for rid, old, new in changes:
                print(f"   {rid:>4}  {old.replace(chr(10), ' / ')}")
                print(f"     ->  {new.replace(chr(10), ' / ')}")

        args.nljson.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")

    srt = args.nljson.with_suffix(".srt")
    srt.write_text(to_srt([r for r in rows if r.get("nl")]), encoding="utf-8")
    print(f"\nKlaar: {changed_total} regels aangepast -> {srt.name}")


if __name__ == "__main__":
    main()
