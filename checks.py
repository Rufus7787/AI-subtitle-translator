"""
checks.py - Controles in gewone code (zonder AI) op de Nederlandse ondertitels.
"""

import re

FORMAL = re.compile(r"\b(u|uw|alstublieft|mevrouw|meneer)\b", re.I)
INFORMAL = re.compile(r"\b(jij|jou|jouw|alsjeblieft)\b|\bje\b(?! (kan|kunt|weet|ziet|moet) nooit)", re.I)


def _seconds(ts):
    h, m, rest = ts.split(":")
    s, ms = rest.split(",")
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000


def jeu_flags(rows, window=3, max_gap=10.0):
    """Markeer mogelijke je/u-wissels.

    - binnen één ondertitel zowel "u" als "je"  -> sterk signaal
    - "je" vlak na/voor een regel met "u" (binnen `window` regels en
      `max_gap` seconden, zelfde gesprek waarschijnlijk) -> zwakker signaal
    Voice-over wordt overgeslagen: daar is "je" vaak algemeen bedoeld.
    Geeft {id: reden}.
    """
    flags = {}
    spoken = [r for r in rows if r.get("nl") and not r.get("voiceover")]
    for i, r in enumerate(spoken):
        f, inf = FORMAL.search(r["nl"]), INFORMAL.search(r["nl"])
        if f and inf:
            flags[r["id"]] = "formeel (u/mevrouw) én informeel (je) in één ondertitel"
            continue
        if not inf:
            continue
        for j in range(max(0, i - window), min(len(spoken), i + window + 1)):
            o = spoken[j]
            if j == i or not FORMAL.search(o["nl"]):
                continue
            if abs(_seconds(o["start"]) - _seconds(r["start"])) <= max_gap:
                flags[r["id"]] = f"'je' vlak bij 'u' (regel {o['id']}): zelfde persoon?"
                break
    return flags


# ---------------------------------------------------------------- spelling

_spell = None
# gangbare woorden in ondertitels die niet in het woordenboek staan
ALLOW = {"hey", "hoi", "oké", "okay", "ok", "hè", "hé", "nou", "joh", "pff", "sorry",
         "date", "crush", "cool", "coole", "zielgenoot", "zielgenoten"}
WORD_RE = re.compile(r"[A-Za-zÀ-ÿ]+(?:-[A-Za-zÀ-ÿ]+)*")


def spelling_flags(rows, extra_words=()):
    """Markeer woorden die niet in het Nederlandse woordenboek staan.

    Woorden met een hoofdletter (namen) worden overgeslagen, net als
    `extra_words` (bijv. namen uit de film bible). Geeft {id: reden}.
    Vereist: pip install pyspellchecker
    """
    global _spell
    if _spell is None:
        try:
            from spellchecker import SpellChecker
        except ImportError:
            print("  (spellingscontrole overgeslagen: pip install pyspellchecker)")
            return {}
        _spell = SpellChecker(language="nl")
    known = {w.lower() for w in extra_words}
    flags = {}
    for r in rows:
        if not r.get("nl"):
            continue
        text = r["nl"]
        words = []
        for m in WORD_RE.finditer(text):
            w = m.group()
            if len(w) <= 2 or w.lower() in known or w.lower() in ALLOW:
                continue
            if re.fullmatch(r"(?:[A-Za-z]-)+[A-Za-z]", w):  # gespeld: M-I-N-G
                continue
            # hoofdletter midden in een zin = waarschijnlijk een naam -> overslaan
            before = text[:m.start()].rstrip(" -\"'")
            sentence_start = not before or before[-1] in ".!?\n…"
            if w[0].isupper() and not sentence_start:
                continue
            words.append(w)
        bad = sorted(_spell.unknown([w.lower() for w in words]))
        if bad:
            flags[r["id"]] = "onbekend woord: " + ", ".join(bad)
    return flags


# ---------------------------------------------------------------- namen

NAME_RE = re.compile(r"[A-Z][a-zà-ÿ]+(?:\s+[A-Z][a-zà-ÿ]+)*")


def name_flags(rows, known_text=""):
    """Markeer namen in het Nederlands die niet in de Engelse regel staan.

    Vangt verzonnen namen ("Miyuki Yamamoto" waar EN "Yamaguchi Momoe" zegt).
    Woorden aan het begin van een zin en namen uit de bible tellen niet mee.
    Geeft {id: reden}.
    """
    known = set(re.findall(r"[A-Za-z]+", known_text.lower()))
    flags = {}
    for r in rows:
        nl, en = r.get("nl") or "", (r.get("en") or "").lower()
        if not nl or not en:
            continue
        odd = []
        for m in NAME_RE.finditer(nl):
            before = nl[:m.start()].rstrip(" -\"'“‘")
            words = m.group().split()
            if not before or before[-1] in ".!?\n…:":
                words = words[1:]  # eerste woord van een zin is geen bewijs
            for w in words:
                if w.lower() not in en and w.lower() not in known:
                    odd.append(w)
        if odd:
            flags[r["id"]] = "naam niet in Engels: " + ", ".join(odd)
    return flags


def run_all(rows, bible=""):
    """Voer alle codecontroles uit en zet de resultaten in de rijen."""
    from vertaal import layout_problems
    names = re.findall(r"[A-Za-z]+", bible)
    jeu, spell, nm = jeu_flags(rows), spelling_flags(rows, names), name_flags(rows, bible)
    for r in rows:
        if r.get("nl"):
            r["jeu"], r["spelling"], r["naam"] = jeu.get(r["id"]), spell.get(r["id"]), nm.get(r["id"])
            r["opmaak"] = layout_problems(r["nl"])
    return {"je/u": len(jeu), "spelling": len(spell), "naam": len(nm),
            "opmaak": sum(1 for r in rows if r.get("opmaak")),
            "twijfel": sum(1 for r in rows if r.get("twijfel"))}


def report(rows, spoilervrij=False):
    keys = ("twijfel", "jeu", "spelling", "naam")
    flagged = [r for r in rows if r.get("nl") and (any(r.get(k) for k in keys) or r.get("opmaak"))]
    if not spoilervrij:
        for r in flagged:
            why = "; ".join([r[k] for k in keys if r.get(k)] + [", ".join(r.get("opmaak") or [])])
            print(f"\n   {r['id']:>4}  NL: {r['nl'].replace(chr(10), ' / ')}")
            print(f"         EN: {r.get('en') or '(geen)'}")
            print(f"         ?   {why.strip('; ')}")
    return flagged
