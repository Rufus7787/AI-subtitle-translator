"""
llm.py - Shared code for talking to llama-server (or any OpenAI-compatible
server), plus the shared JSON schemas and file helpers.
"""

import json
import re
import urllib.request
from pathlib import Path

SERVER = "http://localhost:8080/v1/chat/completions"


def set_server(url):
    global SERVER
    SERVER = url


def chat(messages, temperature=0.4, schema=None, timeout=1800, think=False, sampling=None):
    """Send a chat to llama-server and return the text of the answer.

    With `schema` (a JSON schema) llama-server forces the answer to have
    exactly that JSON shape.

    `think` = False (no thinking), or a level: "low", "medium", "xhigh"
    (Qwen3.8; xhigh is the model's default but often too heavy). The schema
    is not enforced in that case (it clashes with the thinking block); use
    extract_json() to get the JSON out of the answer.
    """
    body = {
        "messages": messages,
        "temperature": temperature,
        "top_p": 0.9,
        "top_k": 40,
        "min_p": 0.05,
    }
    if sampling:  # a model's own settings (e.g. Hy-MT2) take precedence
        body.update(sampling)
    if think:
        # Qwen recommendation for thinking mode; low temperature causes repetition loops
        body.update(temperature=max(temperature, 0.6), top_p=0.95, top_k=20,
                    min_p=0.0, presence_penalty=1.0)
    kwargs = {"enable_thinking": bool(think)}
    if think:
        kwargs["reasoning_effort"] = think if isinstance(think, str) else "low"
    body["chat_template_kwargs"] = kwargs
    if schema and not think:
        body["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": "answer", "schema": schema},
        }
    body["stream"] = True  # streamed: Ctrl+C works and the server stops too
    req = urllib.request.Request(
        SERVER,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    content, reasoning = [], []
    finish, usage = None, {}
    shown = 0
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        for raw_line in resp:
            line = raw_line.decode("utf-8").strip()
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                break
            chunk = json.loads(payload)
            if chunk.get("usage"):
                usage = chunk["usage"]
            for ch in chunk.get("choices", []):
                delta = ch.get("delta", {})
                if delta.get("content"):
                    content.append(delta["content"])
                if delta.get("reasoning_content"):
                    reasoning.append(delta["reasoning_content"])
                if ch.get("finish_reason"):
                    finish = ch["finish_reason"]
            # safety net: repetition loop or endless thinking -> abort
            if think and reasoning and len(reasoning) % 50 == 0:
                text = "".join(reasoning)
                if looks_like_loop(text):
                    raise ValueError(f"repetition loop while thinking (after {len(text)} chars), aborted")
                if len(text) > MAX_THINK_CHARS:
                    raise ValueError(f"thought too long (>{MAX_THINK_CHARS} chars), aborted")
            # progress while thinking: one dot per ~500 characters
            if think:
                n = sum(map(len, reasoning)) // 500
                if n > shown:
                    print("." * (n - shown), end="", flush=True)
                    shown = n
    if think and shown:
        print()

    global LAST_RESPONSE
    LAST_RESPONSE = {
        "choices": [{"finish_reason": finish,
                     "message": {"content": "".join(content),
                                 "reasoning_content": "".join(reasoning)}}],
        "usage": usage,
    }
    return "".join(content)


LAST_RESPONSE = None
MAX_THINK_CHARS = 30000


def looks_like_loop(text, tail=150, window=4000, times=4):
    """True if the last bit of text repeats often in the recent part."""
    if len(text) < window // 2:
        return False
    last = text[-tail:]
    return text[-window:].count(last) >= times


def dump_last(path):
    """Write the last raw server response to a file and return a short diagnosis."""
    if LAST_RESPONSE is None:
        return "no response received"
    with open(path, "w", encoding="utf-8") as f:
        json.dump(LAST_RESPONSE, f, ensure_ascii=False, indent=2)
    choice = LAST_RESPONSE["choices"][0]
    msg = choice.get("message", {})
    usage = LAST_RESPONSE.get("usage", {})
    return (f"finish_reason={choice.get('finish_reason')}, "
            f"thinking={len(msg.get('reasoning_content') or '')} chars, "
            f"answer={len(msg.get('content') or '')} chars, "
            f"tokens={usage.get('total_tokens')}")


def extract_json(text):
    """Get the JSON object out of an answer (also when there is text around it)."""
    text = text.strip()
    if "</think>" in text:  # in case the server doesn't separate the thinking block
        text = text.split("</think>", 1)[1]
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("no JSON in the answer")
    return text[start:end + 1]


# Schema used by translate.py: list of {id, nl}
LINES_SCHEMA = {
    "type": "object",
    "properties": {
        "translations": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"id": {"type": "integer"}, "nl": {"type": "string"}},
                "required": ["id", "nl"],
            },
        }
    },
    "required": ["translations"],
}


def parse_lines(raw, expected_ids):
    """Check a {translations: [...]} answer. Returns {id: nl} or raises ValueError."""
    items = json.loads(raw)["translations"]
    got = [it["id"] for it in items]
    if got != list(expected_ids):
        raise ValueError(f"ids don't match ({len(got)} instead of {len(expected_ids)})")
    empty = [it["id"] for it in items if not it["nl"].strip()]
    if empty:
        raise ValueError(f"empty line for id {empty}")
    return {it["id"]: it["nl"].strip() for it in items}


# Schema for the review pass (polish.py): per line also doubt + reason
REVIEW_SCHEMA = {
    "type": "object",
    "properties": {
        "lines": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "nl": {"type": "string"},
                    "doubt": {"type": "boolean"},
                    "reason": {"type": "string"},
                },
                "required": ["id", "nl", "doubt", "reason"],
            },
        }
    },
    "required": ["lines"],
}


def parse_review(raw, expected_ids):
    """Returns {id: (nl, reason_or_None)} or raises ValueError."""
    items = json.loads(raw)["lines"]
    got = [it["id"] for it in items]
    if got != list(expected_ids):
        raise ValueError(f"ids don't match ({len(got)} instead of {len(expected_ids)})")
    out = {}
    for it in items:
        nl = it["nl"].strip()
        if not nl:
            raise ValueError(f"empty line for id {it['id']}")
        reason = (it.get("reason") or "").strip() or "unsure"
        out[it["id"]] = (nl, reason if it.get("doubt") else None)
    return out


# ---------------------------------------------------------------- files

# Field names used before the code base switched to English.
# Old files are converted when they are read, so nothing breaks.
OLD_KEYS = {
    "opmaak": "layout",
    "jeu": "formality",
    "naam": "names",
    "twijfel": "doubt",
    "gepolijst": "polished",
    "nl_ruw": "nl_raw",
}


def load_rows(path):
    """Read a .json file with subtitle rows (from align.py / translate.py)."""
    rows = json.loads(Path(path).read_text(encoding="utf-8"))
    for r in rows:
        for old, new in OLD_KEYS.items():
            if old in r:
                r.setdefault(new, r.pop(old))
    return rows


def save_rows(path, rows):
    Path(path).write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")


def find_bible(path):
    """Automatically find <film>.bible.md next to film.aligned(.nl).json."""
    path = Path(path)
    name = path.name
    for suffix in (".aligned.nl.json", ".aligned.json", ".nl.json", ".json"):
        if name.endswith(suffix):
            candidate = path.with_name(name[: -len(suffix)] + ".bible.md")
            return candidate if candidate.exists() else None
    return None


def bible_sections(bible, wanted):
    """Keep only the bible sections whose heading starts with one of `wanted`.

    Accepts both the English headings and the Dutch ones used by older
    bibles (Personages, Aanspreekvormen, Woordenlijst, Korte inhoud).
    """
    aliases = {
        "characters": ("characters", "personages"),
        "forms of address": ("forms of address", "aanspreekvormen"),
        "glossary": ("glossary", "woordenlijst"),
        "synopsis": ("synopsis", "korte inhoud"),
        "film": ("film",),
    }
    prefixes = tuple(p for w in wanted for p in aliases.get(w, (w,)))
    keep = []
    for section in re.split(r"(?m)^## ", bible or ""):
        head = section.split("\n", 1)[0].strip().lower()
        if head.startswith(prefixes):
            keep.append("## " + section.strip())
    return "\n\n".join(keep)
