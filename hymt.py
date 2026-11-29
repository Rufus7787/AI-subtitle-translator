"""
hymt.py - Translation engine for Tencent Hy-MT2 (a dedicated translation model).

Hy-MT2 works with simple, fixed prompt templates instead of a system
prompt and JSON. We send a batch of subtitles separated by SEP, with the
background from the film bible, and split the answer again. If the number
of pieces doesn't match, we translate that batch line by line.
"""

import re

import llm

SEP = "<sep>"

# recommended settings from the model card (Hy-MT2-7B)
SAMPLING = {"temperature": 0.7, "top_p": 0.6, "top_k": 20, "min_p": 0.0,
            "repeat_penalty": 1.05, "max_tokens": 4096}  # max_tokens: safety net if the model doesn't stop

MAX_CHARS_PER_LINE = 42


def background_from_bible(bible):
    """Only film, characters, forms of address and glossary (no plot)."""
    return llm.bible_sections(bible, ("film", "characters", "forms of address", "glossary"))


def _segment(row):
    """Subtitle -> one line of text for the model."""
    return " ".join(row["zh"].split("\n"))


STYLE = ("The style must strictly conform to concise film subtitles: short, natural spoken "
         "Dutch, at most about 80 characters per segment. Shorten where needed, keep the meaning.")


def load_terms(path):
    """Term list: one 'Chinese = Dutch' per line. Lines starting with # are comments."""
    terms = []
    if path and path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                zh, nl = (x.strip() for x in line.split("=", 1))
                if zh and nl:
                    terms.append((zh, nl))
    return terms


def _prompt(segments, background, terms=()):
    parts = []
    if background:
        parts.append("Background information:\n" + background)
    text = "\n".join(segments)
    used = [(zh, nl) for zh, nl in terms if zh in text]  # only terms that occur in the text
    if used:
        parts.append("Reference the following translations:\n"
                     + "\n".join(f"{zh} translates to {nl}" for zh, nl in used))
    parts.append(STYLE)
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
    """Put a subtitle on at most 2 lines, broken at the space closest to
    the middle."""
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
    # 阿 + name: "Ah Wu" / "A-May" -> "Wu" / "May" (only if the Chinese contains 阿)
    if "阿" in row["zh"]:
        nl = re.sub(r"\bA(?:h|-)\s?(?=[A-Z])", "", nl)
    # two speakers: "- question - answer" back on two lines
    if row["zh"].lstrip().startswith("-"):
        parts = [p.strip() for p in re.split(r"(?:^|\s)-\s+", nl) if p.strip()]
        if len(parts) >= 2:
            return "\n".join("- " + p for p in parts[:2])
    return break_lines(nl)


def translate(batch, bible="", terms=(), log=print, temperature=None):
    """Translate a list of rows. Returns {id: nl}."""
    sampling = dict(SAMPLING, **({"temperature": temperature} if temperature is not None else {}))
    background = background_from_bible(bible)
    segments = [_segment(r) for r in batch]
    messages = [{"role": "user", "content": _prompt(segments, background, terms)}]
    raw = llm.chat(messages, sampling=sampling)
    pieces = [p.strip() for p in raw.split(SEP)]

    if len(pieces) == len(batch) and all(pieces):
        return {r["id"]: _finish(r, p) for r, p in zip(batch, pieces)}

    log(f"  {len(pieces)} pieces instead of {len(batch)}: retrying line by line")
    out = {}
    for r, seg in zip(batch, segments):
        raw = llm.chat([{"role": "user", "content": _prompt([seg], background, terms)}],
                       sampling=sampling)
        out[r["id"]] = _finish(r, raw.replace(SEP, " "))
    return out


FORMAL_TASK = ("Address the listener formally in Dutch: use \"u\", \"uw\" and \"alstublieft\", "
               "never \"je\", \"jij\", \"jouw\" or \"alsjeblieft\". Keep the meaning.")
FORMAL_HINT = re.compile(r"\b(u|uw|alstublieft|mevrouw|meneer)\b", re.I)


def fix_formality(rows, bible="", terms=(), window=3, log=print, temperature=None):
    """Translate lines with a je/u flag again with "u", if the line or a
    neighbouring line (same conversation) is formal. Returns the number of repaired lines."""
    from checks import formality_flags
    flags = formality_flags(rows)
    if not flags:
        return 0
    background = background_from_bible(bible)
    sampling = dict(SAMPLING, **({"temperature": temperature} if temperature is not None else {}))
    index = {r["id"]: i for i, r in enumerate(rows)}
    fixed = 0
    for rid in flags:
        i = index[rid]
        near = rows[max(0, i - window): i + window + 1]
        if not any(FORMAL_HINT.search(n.get("nl") or "") for n in near):
            continue
        r = rows[i]
        prompt = _prompt([_segment(r)], background, terms) + "\n\nAdditional requirement: " + FORMAL_TASK
        new = _finish(r, llm.chat([{"role": "user", "content": prompt}], sampling=sampling).replace(SEP, " "))
        if new and new != r["nl"]:
            r.setdefault("nl_raw", r["nl"])
            if log:
                log(f"   {rid:>4}  {r['nl'].replace(chr(10), ' / ')}\n     ->  {new.replace(chr(10), ' / ')}")
            r["nl"] = new
            fixed += 1
    return fixed
