"""
polijst.py - Tweede ronde (controle): Qwen legt de Nederlandse vertaling naast
het Chinees en Engels, verbetert betekenisfouten en daarna grammatica,
spelling, namen en regellengte.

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
from checks import jeu_flags, spelling_flags
from vertaal import MAX_LINES, layout_problems, to_srt

POLISH_PROMPT = """You are the final editor of Dutch film subtitles that were machine-translated from Chinese. For every line you get the Chinese original ("zh", may contain OCR errors), an English subtitle ("en", a shortened helper translation, sometimes missing), and the current Dutch translation ("nl").

Check every line in this order and fix what is wrong:
1. MEANING: does "nl" say what "zh" says? Machine translations often get idioms wrong (e.g. 失戀 = heartbroken / dumped, NOT "in love"). When unsure, the English line usually shows the intended meaning.
2. DUTCH: grammar, word order, missing subject, spelling, non-existent words (e.g. "inzagelt"), wrong article (het vocht). It must sound like natural spoken Dutch.
3. NAMES: as in the film notes. Never keep the prefix "Ah", "A-" or "A" from 阿 (阿May -> "May").
4. LENGTH: at most 2 lines and at most 42 characters per line ("\\n" = line break). If a line is marked "too_long", shorten it.

Keep "je"/"u" choices unless clearly wrong for the relationship; one person addressing the same person must stay consistent. Do not add information. Return exactly the same ids in the same order; return a line unchanged only if it is really correct.

For every line also set "twijfel":
- true if, after your correction, you are still not sure the Dutch is right: the meaning differs from the English line, an idiom or wordplay you could not render well, unclear OCR, or unsure who is speaking to whom (je/u).
- "reden": a short Dutch reason (max 10 words) when twijfel is true, otherwise "".
Be honest: it is better to flag a line than to hide a doubt.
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
    p.add_argument("--batch", type=int, help="regels per verzoek (standaard 30, met --denk 8)")
    p.add_argument("--temp", type=float, default=0.3)
    p.add_argument("--denk", nargs="?", const="low", choices=["low", "medium", "xhigh"],
                   help="laat Qwen eerst nadenken: low (standaard), medium of xhigh")
    p.add_argument("--spoilervrij", action="store_true")
    p.add_argument("--opnieuw", action="store_true", help="ook al gepolijste regels opnieuw doen")
    p.add_argument("--server", default=llm.SERVER)
    args = p.parse_args()
    llm.set_server(args.server)
    if args.batch is None:
        args.batch = 8 if args.denk else 30
    if args.denk:
        print(f"Nadenken: {args.denk}, {args.batch} regels per keer")

    rows = json.loads(args.nljson.read_text(encoding="utf-8"))
    if not args.bible:
        args.bible = llm.find_bible(args.nljson)
    notes = strip_names_section(args.bible.read_text(encoding="utf-8")) if args.bible else ""
    print(f"Film bible: {args.bible.name}" if args.bible else "Geen film bible gevonden")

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
        lines = []
        for r in batch:
            item = {"id": r["id"], "zh": r["zh"], "en": r.get("en", ""), "nl": r["nl"]}
            if r.get("voiceover"):
                item["voiceover"] = True
            if r.get("opmaak"):
                item["too_long"] = True
            lines.append(item)
        user += "LINES:\n" + json.dumps(lines, ensure_ascii=False, indent=1)
        system = POLISH_PROMPT
        if args.denk:
            system += ('\n\nThink step by step about each line first. Then answer with only a JSON object: '
                       '{"regels": [{"id": 1, "nl": "...", "twijfel": false, "reden": ""}, ...]}')
        msgs = [{"role": "system", "content": system}, {"role": "user", "content": user}]

        result = None
        t0 = time.time()
        for attempt in range(1, 4):
            try:
                raw = llm.chat(msgs, args.temp, llm.REVIEW_SCHEMA, think=args.denk)
                if args.denk:
                    raw = llm.extract_json(raw)
                result = llm.parse_review(raw, [r["id"] for r in batch])
                break
            except OSError as e:
                sys.exit(f"Kan llama-server niet bereiken: {e}")
            except (ValueError, KeyError, json.JSONDecodeError) as e:
                debug = args.nljson.with_name("debug_laatste_antwoord.json")
                print(f"  poging {attempt} mislukt: {e}  [{llm.dump_last(debug)}]")
        if result is None:
            print(f"  regels {batch[0]['id']}-{batch[-1]['id']} overgeslagen")
            continue

        changes = []
        for r in batch:
            new, doubt = result[r["id"]]
            r["twijfel"] = doubt
            # harde controle: nooit meer dan MAX_LINES regels per ondertitel
            if len(new.split("\n")) > MAX_LINES:
                r["twijfel"] = (doubt + "; " if doubt else "") + "controle maakte >2 regels, geweigerd"
                new = r["nl"]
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

    # je/u-controle over de hele film (in code, geen AI)
    jeu = jeu_flags(rows)
    names = re.findall(r"[A-Za-z]+", notes) if notes else []
    spell = spelling_flags(rows, names)
    for r in rows:
        r["jeu"] = jeu.get(r["id"])
        r["spelling"] = spell.get(r["id"])
    args.nljson.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")

    flagged = [r for r in rows if r.get("nl") and
               (r.get("twijfel") or r.get("jeu") or r.get("spelling") or r.get("opmaak"))]
    print(f"\nTe controleren: {len(flagged)} regels "
          f"(twijfel {sum(1 for r in rows if r.get('twijfel'))}, "
          f"je/u {len(jeu)}, spelling {len(spell)}, "
          f"opmaak {sum(1 for r in rows if r.get('opmaak'))})")
    if not args.spoilervrij:
        for r in flagged:
            why = "; ".join(x for x in [r.get("twijfel"), r.get("jeu"), r.get("spelling"),
                                        ", ".join(r.get("opmaak") or [])] if x)
            print(f"\n   {r['id']:>4}  NL: {r['nl'].replace(chr(10), ' / ')}")
            print(f"         EN: {r.get('en') or '(geen)'}")
            print(f"         ?   {why}")

    srt = args.nljson.with_suffix(".srt")
    srt.write_text(to_srt([r for r in rows if r.get("nl")]), encoding="utf-8")
    print(f"\nKlaar: {changed_total} regels aangepast -> {srt.name}")


if __name__ == "__main__":
    main()
