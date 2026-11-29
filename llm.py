"""
llm.py - Gedeelde code om met llama-server te praten.
"""

import json
import urllib.request

SERVER = "http://localhost:8080/v1/chat/completions"


def set_server(url):
    global SERVER
    SERVER = url


def chat(messages, temperature=0.4, schema=None, timeout=900):
    """Stuur een chat naar llama-server en geef de tekst van het antwoord terug.

    Met `schema` (een JSON-schema) dwingt llama-server af dat het antwoord
    precies die JSON-vorm heeft.
    """
    body = {
        "messages": messages,
        "temperature": temperature,
        "top_p": 0.9,
        "top_k": 40,
        "min_p": 0.05,
    }
    if schema:
        body["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": "antwoord", "schema": schema},
        }
    req = urllib.request.Request(
        SERVER,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.load(resp)
    return data["choices"][0]["message"]["content"]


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
