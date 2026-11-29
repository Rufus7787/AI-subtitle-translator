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
