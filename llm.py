"""
llm.py - Gedeelde code om met llama-server te praten.
"""

import json
import urllib.request

SERVER = "http://localhost:8080/v1/chat/completions"


def set_server(url):
    global SERVER
    SERVER = url


def chat(messages, temperature=0.4, schema=None, timeout=1800, think=False, sampling=None):
    """Stuur een chat naar llama-server en geef de tekst van het antwoord terug.

    Met `schema` (een JSON-schema) dwingt llama-server af dat het antwoord
    precies die JSON-vorm heeft.

    `think` = False (niet nadenken), of een niveau: "low", "medium", "xhigh"
    (Qwen3.8; xhigh is de standaard van het model maar vaak te zwaar). Het schema wordt
    dan niet afgedwongen (dat botst met het denkblok); gebruik extract_json()
    om de JSON uit het antwoord te halen.
    """
    body = {
        "messages": messages,
        "temperature": temperature,
        "top_p": 0.9,
        "top_k": 40,
        "min_p": 0.05,
    }
    if sampling:  # eigen instellingen van een model (bijv. Hy-MT2) gaan voor
        body.update(sampling)
    if think:
        # Qwen-aanbeveling voor denk-modus; lage temperature geeft herhalingslussen
        body.update(temperature=max(temperature, 0.6), top_p=0.95, top_k=20,
                    min_p=0.0, presence_penalty=1.0)
    kwargs = {"enable_thinking": bool(think)}
    if think:
        kwargs["reasoning_effort"] = think if isinstance(think, str) else "low"
    body["chat_template_kwargs"] = kwargs
    if schema and not think:
        body["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": "antwoord", "schema": schema},
        }
    body["stream"] = True  # in stukjes: Ctrl+C werkt en de server stopt dan ook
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
            # vangnet: herhalingslus of eindeloos nadenken -> afbreken
            if think and reasoning and len(reasoning) % 50 == 0:
                text = "".join(reasoning)
                if looks_like_loop(text):
                    raise ValueError(f"herhalingslus in het denken (na {len(text)} tekens), afgebroken")
                if len(text) > MAX_THINK_CHARS:
                    raise ValueError(f"te lang nagedacht (>{MAX_THINK_CHARS} tekens), afgebroken")
            # voortgang tijdens het nadenken: elke ~500 tekens een puntje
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
    """True als het laatste stuk tekst zich vaak herhaalt in het recente deel."""
    if len(text) < window // 2:
        return False
    last = text[-tail:]
    return text[-window:].count(last) >= times


def dump_last(path):
    """Schrijf het laatste ruwe serverantwoord weg en geef een korte diagnose."""
    if LAST_RESPONSE is None:
        return "geen antwoord ontvangen"
    with open(path, "w", encoding="utf-8") as f:
        json.dump(LAST_RESPONSE, f, ensure_ascii=False, indent=2)
    choice = LAST_RESPONSE["choices"][0]
    msg = choice.get("message", {})
    usage = LAST_RESPONSE.get("usage", {})
    return (f"finish_reason={choice.get('finish_reason')}, "
            f"denktekst={len(msg.get('reasoning_content') or '')} tekens, "
            f"antwoord={len(msg.get('content') or '')} tekens, "
            f"tokens={usage.get('total_tokens')}")


def extract_json(text):
    """Haal het JSON-object uit een antwoord (ook als er tekst omheen staat)."""
    text = text.strip()
    if "</think>" in text:  # voor het geval de server het denkblok niet apart zet
        text = text.split("</think>", 1)[1]
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("geen JSON in het antwoord")
    return text[start:end + 1]


# Schema dat zowel vertaal.py als polijst.py gebruikt: lijst van {id, nl}
LINES_SCHEMA = {
    "type": "object",
    "properties": {
        "vertalingen": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"id": {"type": "integer"}, "nl": {"type": "string"}},
                "required": ["id", "nl"],
            },
        }
    },
    "required": ["vertalingen"],
}


def parse_lines(raw, expected_ids):
    """Controleer een {vertalingen: [...]} antwoord. Geeft {id: nl} of gooit ValueError."""
    items = json.loads(raw)["vertalingen"]
    got = [it["id"] for it in items]
    if got != list(expected_ids):
        raise ValueError(f"ids kloppen niet ({len(got)} i.p.v. {len(expected_ids)})")
    empty = [it["id"] for it in items if not it["nl"].strip()]
    if empty:
        raise ValueError(f"lege regel voor id {empty}")
    return {it["id"]: it["nl"].strip() for it in items}


# Schema voor de controleronde: per regel ook twijfel + reden
REVIEW_SCHEMA = {
    "type": "object",
    "properties": {
        "regels": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "nl": {"type": "string"},
                    "twijfel": {"type": "boolean"},
                    "reden": {"type": "string"},
                },
                "required": ["id", "nl", "twijfel", "reden"],
            },
        }
    },
    "required": ["regels"],
}


def parse_review(raw, expected_ids):
    """Geeft {id: (nl, reden_of_None)} of gooit ValueError."""
    items = json.loads(raw)["regels"]
    got = [it["id"] for it in items]
    if got != list(expected_ids):
        raise ValueError(f"ids kloppen niet ({len(got)} i.p.v. {len(expected_ids)})")
    out = {}
    for it in items:
        nl = it["nl"].strip()
        if not nl:
            raise ValueError(f"lege regel voor id {it['id']}")
        reden = (it.get("reden") or "").strip() or "onzeker"
        out[it["id"]] = (nl, reden if it.get("twijfel") else None)
    return out


def find_bible(path):
    """Zoek automatisch <film>.bible.md naast film.aligned(.nl).json."""
    from pathlib import Path
    path = Path(path)
    name = path.name
    for suffix in (".aligned.nl.json", ".aligned.json", ".nl.json", ".json"):
        if name.endswith(suffix):
            candidate = path.with_name(name[: -len(suffix)] + ".bible.md")
            return candidate if candidate.exists() else None
    return None
