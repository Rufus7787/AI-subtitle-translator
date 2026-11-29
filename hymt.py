"""
hymt.py - Vertaalmotor voor Tencent Hy-MT2 (gespecialiseerd vertaalmodel).

Hy-MT2 werkt met eenvoudige, vaste opdrachtsjablonen in plaats van een
systeemprompt en JSON. We sturen een batch ondertitels gescheiden door
SEP, met de achtergrond uit de film bible erbij, en splitsen het antwoord
weer. Klopt het aantal stukken niet, dan vertalen we die batch regel voor
regel.
"""

import re

import llm

SEP = "<sep>"

# aanbevolen instellingen uit de modelkaart (Hy-MT2-7B)
SAMPLING = {"temperature": 0.7, "top_p": 0.6, "top_k": 20, "min_p": 0.0,
            "repeat_penalty": 1.05, "max_tokens": 4096}  # max_tokens: vangnet als het model niet stopt

MAX_CHARS_PER_LINE = 42


def background_from_bible(bible):
    """Alleen personages, aanspreekvormen en woordenlijst (geen plot)."""
    keep = []
    for section in re.split(r"(?m)^## ", bible or ""):
        head = section.split("\n", 1)[0].strip().lower()
        if head.startswith(("film", "personages", "aanspreekvormen", "woordenlijst")):
            keep.append("## " + section.strip())
    return "\n\n".join(keep)


def _segment(row):
    """Ondertitel -> één regel tekst voor het model."""
    return " ".join(row["zh"].split("\n"))


def _prompt(segments, background):
    parts = []
    if background:
        parts.append("Background information:\n" + background)
    n = len(segments)
    if n == 1:
        parts.append("Please translate the following text into Dutch, taking the provided "
                     "background information into consideration. Output only the translation, "
                     "without additional explanation.")
        parts.append(segments[0])
    else:
        parts.append(
            f"Please translate the following text into Dutch, taking the provided background "
            f"information into consideration. The text consists of {n} subtitle segments "
            f"separated by {SEP}. Keep exactly {n - 1} {SEP} delimiters in the same places; "
            f"do not omit, escape or translate them. Output only the translation, without "
            f"additional explanation.")
        parts.append(SEP.join(segments))
    return "\n\n".join(parts)


def break_lines(text, max_chars=MAX_CHARS_PER_LINE):
    """Zet een ondertitel op maximaal 2 regels, afgebroken op een spatie
    zo dicht mogelijk bij het midden."""
    text = " ".join(text.split())
    if len(text) <= max_chars:
        return text
    mid = len(text) // 2
    spaces = [i for i, c in enumerate(text) if c == " "]
    if not spaces:
        return text
    cut = min(spaces, key=lambda i: abs(i - mid))
    return text[:cut] + "\n" + text[cut + 1:]


def _finish(row, nl):
    nl = nl.strip().strip('"').strip()
    # 阿 + naam: "Ah Wu" / "A-May" -> "Wu" / "May" (alleen als het Chinees 阿 bevat)
    if "阿" in row["zh"]:
        nl = re.sub(r"\bA(?:h|-)\s?(?=[A-Z])", "", nl)
    # tweespraak: "- vraag - antwoord" weer op twee regels
    if row["zh"].lstrip().startswith("-"):
        parts = [p.strip() for p in re.split(r"(?:^|\s)-\s+", nl) if p.strip()]
        if len(parts) >= 2:
            return "\n".join("- " + p for p in parts[:2])
    return break_lines(nl)


def translate(batch, bible="", log=print):
    """Vertaal een lijst rijen. Geeft {id: nl}."""
    background = background_from_bible(bible)
    segments = [_segment(r) for r in batch]
    messages = [{"role": "user", "content": _prompt(segments, background)}]
    raw = llm.chat(messages, sampling=SAMPLING)
    pieces = [p.strip() for p in raw.split(SEP)]

    if len(pieces) == len(batch) and all(pieces):
        return {r["id"]: _finish(r, p) for r, p in zip(batch, pieces)}

    log(f"  {len(pieces)} stukken i.p.v. {len(batch)}: regel voor regel opnieuw")
    out = {}
    for r, seg in zip(batch, segments):
        raw = llm.chat([{"role": "user", "content": _prompt([seg], background)}], sampling=SAMPLING)
        out[r["id"]] = _finish(r, raw.replace(SEP, " "))
    return out
