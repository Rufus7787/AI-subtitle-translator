"""
checks.py - Plain-code checks (no AI) on the Dutch subtitles.
"""

import re

MAX_CHARS_PER_LINE = 42  # common subtitle standard
MAX_LINES = 2

# Dutch formal ("u") and informal ("je") forms of address
FORMAL = re.compile(r"\b(u|uw|alstublieft|mevrouw|meneer)\b", re.I)
INFORMAL = re.compile(r"\b(jij|jou|jouw|alsjeblieft)\b|\bje\b(?! (kan|kunt|weet|ziet|moet) nooit)", re.I)


def layout_problems(nl):
    """Too many lines or lines that are too long. Returns a list of problems."""
    lines = nl.split("\n")
    probs = []
    if len(lines) > MAX_LINES:
        probs.append(f"{len(lines)} lines")
    long = [l for l in lines if len(l) > MAX_CHARS_PER_LINE]
    if long:
        probs.append(f"line of {max(len(l) for l in long)} chars")
    return probs


def _seconds(ts):
    h, m, rest = ts.split(":")
    s, ms = rest.split(",")
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000


def formality_flags(rows, window=3, max_gap=10.0):
    """Flag possible switches between "je" and "u".

    - both "u" and "je" within one subtitle -> strong signal
    - "je" right before/after a line with "u" (within `window` lines and
      `max_gap` seconds, probably the same conversation) -> weaker signal
    Voice-over is skipped: there "je" is often meant generically.
    Returns {id: reason}.
    """
    flags = {}
    spoken = [r for r in rows if r.get("nl") and not r.get("voiceover")]
    for i, r in enumerate(spoken):
        f, inf = FORMAL.search(r["nl"]), INFORMAL.search(r["nl"])
        if f and inf:
            flags[r["id"]] = "formal (u/mevrouw) and informal (je) in one subtitle"
            continue
        if not inf:
            continue
        for j in range(max(0, i - window), min(len(spoken), i + window + 1)):
            o = spoken[j]
            if j == i or not FORMAL.search(o["nl"]):
                continue
            if abs(_seconds(o["start"]) - _seconds(r["start"])) <= max_gap:
                flags[r["id"]] = f"'je' close to 'u' (line {o['id']}): same person?"
                break
    return flags


# ---------------------------------------------------------------- spelling

_spell = None
# common words in Dutch subtitles that are not in the dictionary
ALLOW = {"hey", "hoi", "oké", "okay", "ok", "hè", "hé", "nou", "joh", "pff", "sorry",
         "date", "crush", "cool", "coole", "zielgenoot", "zielgenoten"}
WORD_RE = re.compile(r"[A-Za-zÀ-ÿ]+(?:-[A-Za-zÀ-ÿ]+)*")


def spelling_flags(rows, extra_words=()):
    """Flag words that are not in the Dutch dictionary.

    Capitalised words (names) are skipped, as are `extra_words` (e.g.
    names from the film bible). Returns {id: reason}.
    Requires: pip install pyspellchecker
    """
    global _spell
    if _spell is None:
        try:
            from spellchecker import SpellChecker
        except ImportError:
            print("  (spell check skipped: pip install pyspellchecker)")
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
            if re.fullmatch(r"(?:[A-Za-z]-)+[A-Za-z]", w):  # spelled out: M-I-N-G
                continue
            # capital letter in the middle of a sentence = probably a name -> skip
            before = text[:m.start()].rstrip(" -\"'")
            sentence_start = not before or before[-1] in ".!?\n…"
            if w[0].isupper() and not sentence_start:
                continue
            words.append(w)
        bad = sorted(_spell.unknown([w.lower() for w in words]))
        if bad:
            flags[r["id"]] = "unknown word: " + ", ".join(bad)
    return flags


# ---------------------------------------------------------------- names

NAME_RE = re.compile(r"[A-Z][a-zà-ÿ]+(?:\s+[A-Z][a-zà-ÿ]+)*")


def name_flags(rows, known_text=""):
    """Flag names in the Dutch text that are not in the English line.

    Catches made-up names ("Miyuki Yamamoto" where EN says "Yamaguchi Momoe").
    Words at the start of a sentence and names from the bible don't count.
    Returns {id: reason}.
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
                words = words[1:]  # first word of a sentence proves nothing
            for w in words:
                if w.lower() not in en and w.lower() not in known:
                    odd.append(w)
        if odd:
            flags[r["id"]] = "name not in English: " + ", ".join(odd)
    return flags


def run_all(rows, bible=""):
    """Run all code checks and store the results in the rows."""
    names = re.findall(r"[A-Za-z]+", bible)
    form, spell, nm = formality_flags(rows), spelling_flags(rows, names), name_flags(rows, bible)
    for r in rows:
        if r.get("nl"):
            r["formality"], r["spelling"], r["names"] = form.get(r["id"]), spell.get(r["id"]), nm.get(r["id"])
            r["layout"] = layout_problems(r["nl"])
    return {"je/u": len(form), "spelling": len(spell), "names": len(nm),
            "layout": sum(1 for r in rows if r.get("layout")),
            "doubt": sum(1 for r in rows if r.get("doubt"))}


def report(rows, spoiler_free=False):
    keys = ("doubt", "formality", "spelling", "names")
    flagged = [r for r in rows if r.get("nl") and (any(r.get(k) for k in keys) or r.get("layout"))]
    if not spoiler_free:
        for r in flagged:
            why = "; ".join([r[k] for k in keys if r.get(k)] + [", ".join(r.get("layout") or [])])
            print(f"\n   {r['id']:>4}  NL: {r['nl'].replace(chr(10), ' / ')}")
            print(f"         EN: {r.get('en') or '(none)'}")
            print(f"         ?   {why.strip('; ')}")
    return flagged
