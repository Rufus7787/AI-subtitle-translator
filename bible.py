"""
bible.py - Maak een "film bible": achtergrondinfo die Qwen bij het vertalen
meekrijgt (personages, namen, aanspreekvormen, toon, woordenlijst).

Gebruik:
    python bible.py "Chungking Express" --jaar 1994 -o films\\chungking.bible.md
    python bible.py "Chungking Express" --jaar 1994 -o films\\chungking.bible.md --spoilervrij

Bronnen:
    - Engelse Wikipedia (plot, cast)
    - Chinese Wikipedia (Chinese namen van personages), via de taallink
    - optioneel: --extra notities.txt met je eigen aanwijzingen
    - optioneel: --wiki-bestand tekst.txt als je de achtergrond zelf aanlevert

Spoilervrij: de bible bevat de plot en dus spoilers. Met --spoilervrij
wordt er niets van de inhoud getoond; het bestand wordt alleen opgeslagen.
"""

import argparse
import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

import llm

USER_AGENT = "AI-subtitle-translator/0.1 (https://github.com/Rufus7787/AI-subtitle-translator)"
MAX_WIKI_CHARS = 8000  # per artikel, zodat het in de context past


# ---------------------------------------------------------------- wikipedia

def wiki_api(lang, **params):
    params.update(format="json", formatversion="2")
    url = f"https://{lang}.wikipedia.org/w/api.php?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def find_article(title, year):
    """Zoek het Engelse Wikipedia-artikel over de film."""
    query = f"{title} {year} film" if year else f"{title} film"
    res = wiki_api("en", action="query", list="search", srsearch=query, srlimit=5)
    hits = res["query"]["search"]
    if not hits:
        raise LookupError(f"Geen Wikipedia-artikel gevonden voor '{query}'")
    return hits[0]["title"]


def get_extract(lang, title):
    res = wiki_api(lang, action="query", prop="extracts|langlinks", explaintext=1,
                   redirects=1, titles=title, lllang="zh")
    page = res["query"]["pages"][0]
    text = page.get("extract", "")
    zh_title = None
    for ll in page.get("langlinks", []):
        if ll.get("lang") == "zh":
            zh_title = ll.get("title")
    return text, zh_title


def fetch_background(title, year):
    en_title = find_article(title, year)
    print(f"  Wikipedia (en): {en_title}")
    en_text, zh_title = get_extract("en", en_title)
    parts = [f"=== English Wikipedia: {en_title} ===\n{en_text[:MAX_WIKI_CHARS]}"]
    if zh_title:
        print(f"  Wikipedia (zh): {zh_title}")
        zh_text, _ = get_extract("zh", zh_title)
        parts.append(f"=== Chinese Wikipedia: {zh_title} ===\n{zh_text[:MAX_WIKI_CHARS]}")
    return "\n\n".join(parts)


# ---------------------------------------------------------------- bible

BIBLE_PROMPT = """You prepare reference notes for a subtitle translator who will translate the Chinese subtitles of this film into Dutch. Write the notes in Dutch, in Markdown, using exactly these sections:

## Film
Title, year, director, original spoken language(s), genre and tone in 2-3 sentences.

## Personages
One bullet per character: the name to USE in Dutch subtitles, then the Chinese name(s) and nicknames as they may appear in Chinese subtitles, gender, and a short role description.
Name rules: Chinese subtitles often write nicknames as 阿 + name (阿武, 阿May). In Dutch, drop the 阿 and use the name as Western audiences know it (e.g. the English subtitle / English Wikipedia form). Badge numbers or nicknames that are used as names stay as they are.

## Aanspreekvormen
For the important relationships: whether characters address each other with "je" or "u" in Dutch, and how to translate family/kinship terms (e.g. 伯母/伯父 for a partner's parents → "mevrouw"/"meneer", not "tante"/"oom").

## Woordenlijst
Recurring terms, places, songs, slogans, brands, wordplay, with the Dutch rendering to use consistently.

## Korte inhoud
At most 8 sentences, only what helps understand who is who and the mood.

Be factual: only use what is in the sources. If something is unknown, leave it out."""


def make_bible(background, extra, temperature):
    user = "SOURCES:\n" + background
    if extra:
        user += "\n\nEXTRA INSTRUCTIONS FROM THE USER (follow these):\n" + extra
    return llm.chat(
        [{"role": "system", "content": BIBLE_PROMPT}, {"role": "user", "content": user}],
        temperature=temperature,
    ).strip()


def main():
    p = argparse.ArgumentParser(description="Maak een film bible voor de vertaler.")
    p.add_argument("titel", help='filmtitel, bijv. "Chungking Express"')
    p.add_argument("--jaar", help="jaartal, helpt de juiste film te vinden")
    p.add_argument("-o", "--output", type=Path, required=True, help="uitvoer .md")
    p.add_argument("--extra", type=Path, help="tekstbestand met eigen aanwijzingen")
    p.add_argument("--wiki-bestand", type=Path, help="achtergrondtekst zelf aanleveren i.p.v. Wikipedia")
    p.add_argument("--temp", type=float, default=0.3)
    p.add_argument("--spoilervrij", action="store_true", help="toon niets van de inhoud")
    p.add_argument("--server", default=llm.SERVER)
    args = p.parse_args()
    llm.set_server(args.server)

    print("Achtergrond ophalen...")
    if args.wiki_bestand:
        background = args.wiki_bestand.read_text(encoding="utf-8")
    else:
        try:
            background = fetch_background(args.titel, args.jaar)
        except Exception as e:
            sys.exit(f"Wikipedia ophalen mislukt: {e}\n"
                     f"Tip: sla de tekst zelf op en gebruik --wiki-bestand.")

    extra = args.extra.read_text(encoding="utf-8") if args.extra else ""

    print("Qwen schrijft de film bible (kan een minuut duren)...")
    try:
        bible = make_bible(background, extra, args.temp)
    except OSError as e:
        sys.exit(f"Kan llama-server niet bereiken: {e}\nDraait scripts\\start-server.bat?")

    args.output.write_text(bible + "\n", encoding="utf-8")

    if args.spoilervrij:
        print(f"\nKlaar: {args.output} ({len(bible)} tekens, inhoud verborgen)")
    else:
        print("\n" + bible)
        print(f"\nKlaar: {args.output}")
    print("Gebruik: python vertaal.py <film>.aligned.json --bible", args.output)


if __name__ == "__main__":
    main()
