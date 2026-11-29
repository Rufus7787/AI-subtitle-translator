"""
vertaal.py - Vertaal gekoppelde ondertitels (uit align.py) naar het Nederlands
met een lokaal model via llama-server.

Gebruik:
    python vertaal.py film.aligned.json
    python vertaal.py film.aligned.json --bible film.bible.md
    python vertaal.py film.aligned.json --alleen 60          # test: eerste 60 regels
    python vertaal.py film.aligned.json --spoilervrij         # toon geen tekst, alleen voortgang

Resultaat:
    film.aligned.nl.json   alle regels met "nl" erbij (ook voor de review)
    film.aligned.nl.srt    Nederlandse ondertitels met de Chinese tijdcodes

Het script slaat na elke batch op. Breek je het af (Ctrl+C), dan gaat het
bij de volgende keer verder waar het gebleven was.

Geen extra packages nodig: alleen de standaardbibliotheek.
"""

import argparse
import json
import sys
import time
from pathlib import Path

import hymt
import llm

MAX_CHARS_PER_LINE = 42  # gangbare norm voor ondertitels
MAX_LINES = 2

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


# ---------------------------------------------------------------- controle

def layout_problems(nl):
    lines = nl.split("\n")
    probs = []
    if len(lines) > MAX_LINES:
        probs.append(f"{len(lines)} regels")
    long = [l for l in lines if len(l) > MAX_CHARS_PER_LINE]
    if long:
        probs.append(f"regel van {max(len(l) for l in long)} tekens")
    return probs


# ---------------------------------------------------------------- srt

def to_srt(rows):
    out = []
    for n, r in enumerate(rows, 1):
        out.append(f"{n}\n{r['start']} --> {r['end']}\n{r.get('nl') or r['zh']}\n")
    return "\n".join(out)


# ---------------------------------------------------------------- main

def main():
    p = argparse.ArgumentParser(description="Vertaal ondertitels met een lokaal model.")
    p.add_argument("aligned", type=Path, help="uitvoer van align.py (.json)")
    p.add_argument("--bible", type=Path, help="film bible (.md) met achtergrond en namen")
    p.add_argument("--engine", choices=["qwen", "hymt"], default="qwen",
                   help="qwen (algemeen model, JSON) of hymt (Tencent Hy-MT2 vertaalmodel)")
    p.add_argument("--batch", type=int, help="regels per verzoek (standaard: qwen 30, hymt 20)")
    p.add_argument("--context", type=int, default=5, help="regels context ervoor/erna (standaard 5)")
    p.add_argument("--temp", type=float, help="temperature (standaard: qwen 0.4, hymt 0.7)")
    p.add_argument("--alleen", type=int, help="vertaal alleen de eerste N regels (om te testen)")
    p.add_argument("--spoilervrij", action="store_true",
                   help="toon geen ondertiteltekst in het venster, alleen voortgang")
    p.add_argument("--opnieuw", action="store_true", help="begin opnieuw (oude vertaling overschrijven)")
    p.add_argument("--server", default=llm.SERVER, help=f"llama-server URL (standaard {llm.SERVER})")
    args = p.parse_args()
    llm.set_server(args.server)
    if args.batch is None:
        args.batch = 20 if args.engine == "hymt" else 30
    print(f"Motor: {args.engine}, {args.batch} regels per verzoek")

    out_json = args.aligned.with_suffix(".nl.json")
    out_srt = args.aligned.with_suffix(".nl.srt")

    # verder gaan waar we gebleven waren?
    if out_json.exists() and not args.opnieuw:
        rows = json.loads(out_json.read_text(encoding="utf-8"))
        print(f"Verder met {out_json.name} ({sum(1 for r in rows if r.get('nl'))} al vertaald)")
    else:
        rows = json.loads(args.aligned.read_text(encoding="utf-8"))

    if not args.bible:
        args.bible = llm.find_bible(args.aligned)
    bible = args.bible.read_text(encoding="utf-8") if args.bible else ""
    if not bible:
        print("Geen film bible gevonden (vertaalt zonder achtergrondinfo)")
    if bible and not args.spoilervrij:
        print(f"Film bible geladen: {args.bible.name} ({len(bible)} tekens)")
    elif bible:
        print(f"Film bible geladen: {args.bible.name} (inhoud verborgen: spoilervrij)")

    terms_path = Path(str(args.bible or args.aligned).replace(".bible.md", "").replace(".aligned.json", "") + ".termen.txt") \
        if (args.bible or args.aligned) else None
    general = hymt.load_terms(Path(__file__).parent / "termen" / "algemeen.txt")
    terms = hymt.load_terms(terms_path) + general
    if terms:
        print(f"Termen: {len(terms) - len(general)} voor deze film, {len(general)} algemeen")

    limit = min(args.alleen or len(rows), len(rows))
    todo = [i for i in range(limit) if not rows[i].get("nl")]
    if not todo:
        print("Alles is al vertaald.")
    start_time = time.time()
    done = 0

    i = 0
    while i < len(todo):
        # batch = aaneengesloten stuk nog-niet-vertaalde regels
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
                sys.exit(f"\nKan llama-server niet bereiken op {llm.SERVER}: {e}\n"
                         f"Draait scripts\\start-server.bat?")
            except (ValueError, KeyError, json.JSONDecodeError) as e:
                print(f"  poging {attempt} mislukt: {e}")
        if result is None:
            print(f"  regels {batch[0]['id']}-{batch[-1]['id']} overgeslagen na 3 pogingen")
            i += len(idx)
            continue

        for r in batch:
            r["nl"] = result[r["id"]]
            probs = layout_problems(r["nl"])
            r["opmaak"] = probs  # voor de review-weergave later
        done += len(batch)

        secs = time.time() - t0
        print(f"[{done}/{len(todo)}] regels {batch[0]['id']}-{batch[-1]['id']} in {secs:.0f}s")
        if not args.spoilervrij:
            for r in batch:
                flag = f"   <- {', '.join(r['opmaak'])}" if r["opmaak"] else ""
                print(f"   {r['id']:>4}  {r['nl'].replace(chr(10), ' / ')}{flag}")

        # tussentijds opslaan
        out_json.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
        i += len(idx)

    if args.engine == "hymt":
        if not args.spoilervrij:
            print("\nje/u-reparatie:")
        n = hymt.fix_formality(rows[:limit], bible, terms, temperature=args.temp,
                               log=None if args.spoilervrij else print)
        if n:
            print(f"je/u: {n} regels opnieuw vertaald met 'u'")
            for r in rows[:limit]:
                r["opmaak"] = layout_problems(r["nl"]) if r.get("nl") else []
            out_json.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")

    out_srt.write_text(to_srt(rows[:limit] if args.alleen else rows), encoding="utf-8")
    probs = sum(1 for r in rows if r.get("opmaak"))
    total = time.time() - start_time
    print(f"\nKlaar in {total/60:.1f} min -> {out_srt.name}")
    if probs:
        print(f"  {probs} regels te lang of meer dan {MAX_LINES} regels (staan gemarkeerd in {out_json.name})")


if __name__ == "__main__":
    main()
