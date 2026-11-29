"""
align.py - Koppel Chinese en Engelse ondertitels op basis van tijdcodes.

Gebruik:
    python align.py film.zh.srt film.en.srt -o film.aligned.json

Voor elke Chinese ondertitel zoekt het script de Engelse ondertitel(s)
die in tijd overlappen. Het resultaat is een JSON-bestand dat de
vertaalstap straks als invoer gebruikt.

Vereist:  pip install srt
"""

import argparse
import json
import re
from datetime import timedelta
from pathlib import Path

import srt

# Chinese SRT's zijn vaak niet in UTF-8 opgeslagen maar in GBK/GB18030
# (vereenvoudigd) of Big5 (traditioneel). We proberen ze op volgorde.
ENCODINGS = ["utf-8-sig", "utf-16", "gb18030", "big5"]


TAG_RE = re.compile(r"<[^>]+>|\{\\[^}]*\}")  # <i>, <font ...>, {\\an2}


def clean(text: str) -> str:
    """Verwijder opmaak-tags en zet regels achter elkaar."""
    return " ".join(TAG_RE.sub("", text).split())


def is_italic(text: str) -> bool:
    """Cursief betekent in ondertitels meestal voice-over / gedachten."""
    return "<i>" in text.lower()


def read_srt(path: Path) -> list[srt.Subtitle]:
    raw = path.read_bytes()
    for enc in ENCODINGS:
        try:
            text = raw.decode(enc)
            subs = list(srt.parse(text))
            if subs:
                print(f"  {path.name}: {len(subs)} regels gelezen ({enc})")
                return subs
        except (UnicodeDecodeError, srt.SRTParseError):
            continue
    raise ValueError(f"Kon {path} niet lezen met encodings {ENCODINGS}")


def overlap(a: srt.Subtitle, b: srt.Subtitle) -> timedelta:
    """Hoeveel tijd twee ondertitels tegelijk op het scherm staan."""
    start = max(a.start, b.start)
    end = min(a.end, b.end)
    return max(end - start, timedelta(0))


def align(zh_subs, en_subs, min_overlap_ratio=0.3):
    """
    Koppel elke Chinese regel aan overlappende Engelse regels.

    Een Engelse regel telt mee als de overlap minstens `min_overlap_ratio`
    is van de duur van de kortste van de twee. Zo voorkom je dat een
    Engelse regel die net 0,1 s overlapt aan de verkeerde zin hangt.
    """
    result = []
    j = 0  # startpunt in de Engelse lijst (beide lijsten zijn gesorteerd)
    for zh in zh_subs:
        # sla Engelse regels over die al ruim voorbij zijn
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
            # voice-over als de Engelse regel(s) cursief zijn
            "voiceover": bool(matches) and all(is_italic(m.content) for m in matches),
        })
    return result


def main():
    p = argparse.ArgumentParser(description="Koppel Chinese en Engelse SRT op tijd.")
    p.add_argument("zh", type=Path, help="Chinese .srt (hoofdbron)")
    p.add_argument("en", type=Path, help="Engelse .srt (hulp/controle)")
    p.add_argument("-o", "--output", type=Path, help="uitvoer .json")
    args = p.parse_args()

    print("Inlezen...")
    zh_subs = sorted(read_srt(args.zh), key=lambda s: s.start)
    en_subs = sorted(read_srt(args.en), key=lambda s: s.start)

    aligned = align(zh_subs, en_subs)

    out = args.output or args.zh.with_suffix(".aligned.json")
    out.write_text(json.dumps(aligned, ensure_ascii=False, indent=2), encoding="utf-8")

    no_en = [a for a in aligned if not a["en"]]
    used_en = {i for a in aligned for i in a["en_ids"]}
    print(f"\nKlaar: {len(aligned)} regels -> {out}")
    print(f"  Chinese regels zonder Engelse match: {len(no_en)}")
    print(f"  Engelse regels nergens gebruikt:     {len(en_subs) - len(used_en)}")
    if no_en:
        print("  Eerste paar zonder match:")
        for a in no_en[:5]:
            print(f"    #{a['id']} {a['start']}  {a['zh']}")


if __name__ == "__main__":
    main()
