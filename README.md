# AI Subtitle Translator

Vertaal filmondertitels met een **lokaal** taalmodel (llama.cpp / llama-server), met context over de film zodat namen, toon en aanspreekvormen (je/u) kloppen.

Eerste doel: een Chinese film vertalen naar het Nederlands, met de **Chinese ondertitels als hoofdbron** en de **Engelse ondertitels als hulp en controle**.

## Pipeline (gepland)

| Stap | Script | Status |
|------|--------|--------|
| 1. Chinese en Engelse SRT op tijd koppelen | `align.py` | ✅ |
| 2. "Film bible" maken uit Wikipedia (personages, namen, je/u, woordenlijst) | `bible.py` | ✅ |
| 3. Vertalen in batches met glijdend contextvenster en JSON-output via llama-server | `vertaal.py` | ✅ |
| 4. Polijstronde: grammatica en spelling, regellengte | `polijst.py` | ✅ |
| 5. Review-weergave: Chinees / Engels / Nederlands naast elkaar | – | ⏳ |

## Installatie

```
pip install -r requirements.txt
```

## Gebruik

### Stap 1: ondertitels koppelen

```
python align.py film.zh.srt film.en.srt -o film.aligned.json
```

Voor elke Chinese ondertitel worden de Engelse regels gezocht die in tijd overlappen. Chinese bestanden in GBK/GB18030 of Big5 worden automatisch herkend.

Probeer het met de voorbeeldbestanden:

```
python align.py examples/film.zh.srt examples/film.en.srt
```

Uitvoer (ingekort):

```json
{
  "id": 1,
  "start": "00:00:01,000",
  "end": "00:00:03,000",
  "zh": "师父，您回来了。",
  "en": "Master, you're back.",
  "en_ids": [1]
}
```

### Stap 2: film bible

```
python bible.py "Chungking Express" --jaar 1994 -o films\chungking.bible.md --spoilervrij
```

Haalt de Engelse en Chinese Wikipedia op en laat het model er notities van maken:
personages en hun Nederlandse namen, je/u per relatie, woordenlijst. Met
`--spoilervrij` wordt de inhoud (met plot) niet getoond.

### Stap 3: vertalen

Start eerst de server met `scripts\start-server.bat` (pas de paden bovenin aan).

```
python vertaal.py film.aligned.json --alleen 60      # test op de eerste 60 regels
python vertaal.py film.aligned.json --spoilervrij    # hele film, zonder tekst in beeld
```

**Motor kiezen:** `--engine qwen` (standaard) of `--engine hymt` voor
[Tencent Hy-MT2](https://huggingface.co/tencent/Hy-MT2-7B), een model dat speciaal
voor vertalen is gemaakt. Start dan de server met `scripts\start-server.bat hymt`
(zet `MODEL_HYMT` in `scripts\config.bat`).

**Termenlijst (optioneel, alleen hymt):** `films\chungking.termen.txt` met per regel
`Chinees = Nederlands`, bijvoorbeeld `山口百惠 = Yamaguchi Momoe`. Wordt automatisch gevonden. Daarnaast gaat altijd `termen/algemeen.txt` mee:
valkuilen die in elke Chinese film voorkomen (失戀, 伯母, 拜拜…).

Na het vertalen met hymt worden regels met een je/u-wissel naast
"mevrouw/meneer/u" automatisch opnieuw vertaald met "u".

Met `--bible films\chungking.bible.md` krijgt het model de film bible mee.
Het script slaat na elke batch op en gaat na een onderbreking verder waar het was.
`--opnieuw` begint een nieuwe vertaling.

### Stap 4: polijsten

```
python polijst.py films\chungking.aligned.nl.json --bible films\chungking.bible.md
```

Controleronde: het model legt Nederlands naast Chinees en Engels en verbetert
betekenis, taal, namen en lengte. De ruwe vertaling blijft bewaard (`nl_ruw`).

Met `--denk` denkt het model eerst na voordat het corrigeert (trager).

Daarna volgt een lijst met regels om zelf na te kijken (naast het Engels):
- **twijfel**: het model is zelf niet zeker (met reden)
- **spelling**: woorden die niet in het Nederlandse woordenboek staan (`pyspellchecker`)
- **je/u**: mogelijke wisseling tussen "je" en "u" (controle in code, `checks.py`)
- **opmaak**: meer dan 2 regels of langer dan 42 tekens

### Alleen controleren (zonder AI)

```
python controleer.py films\chungking.aligned.nl.json
```

Spelling, je/u-wissels, namen die niet in de Engelse ondertitel staan en
regellengte. Je krijgt een lijst om zelf naast het Engels na te kijken.

## Licentie

MIT
