# AI Subtitle Translator

Translate film subtitles with a **local** language model (llama.cpp / llama-server), giving the model context about the film so that names, tone and forms of address (Dutch *je*/*u*) come out right.

First target: translating a Chinese film into Dutch, with the **Chinese subtitles as the main source** and the **English subtitles as a helper and check**.

## Pipeline

| Step | Script | Status |
|------|--------|--------|
| 1. Pair Chinese and English SRT files by time | `align.py` | ✅ |
| 2. Make a "film bible" from Wikipedia (characters, names, je/u, glossary) | `bible.py` | ✅ |
| 3. Translate in batches with a sliding context window and JSON output via llama-server | `translate.py` | ✅ |
| 4. Polish pass: meaning, grammar and spelling, line length | `polish.py` | ✅ |
| 5. Review view: Chinese / English / Dutch side by side | – | ⏳ |

## Installation

```
pip install -r requirements.txt
```

## Usage

### Step 1: pair the subtitles

```
python align.py film.zh.srt film.en.srt -o film.aligned.json
```

For every Chinese subtitle, the English lines that overlap in time are looked up. Chinese files in GBK/GB18030 or Big5 are detected automatically.

Try it with the example files:

```
python align.py examples/film.zh.srt examples/film.en.srt
```

Output (shortened):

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

### Step 2: film bible

```
python bible.py "Chungking Express" --year 1994 -o films\chungking.bible.md --spoiler-free
```

Fetches the English and Chinese Wikipedia articles and has the model turn them into notes:
characters and their names in Dutch subtitles, je/u per relationship, glossary. With
`--spoiler-free` the contents (which include the plot) are not shown.

### Step 3: translate

First start the server with `scripts\start-server.bat` (put your paths in `scripts\config.bat`, see `config.example.bat`).

```
python translate.py film.aligned.json --limit 60        # test on the first 60 lines
python translate.py film.aligned.json --spoiler-free    # whole film, no text on screen
```

**Choosing an engine:** `--engine qwen` (default) or `--engine hymt` for
[Tencent Hy-MT2](https://huggingface.co/tencent/Hy-MT2-7B), a model built specifically
for translation. Start the server with `scripts\start-server.bat hymt`
(set `MODEL_HYMT` in `scripts\config.bat`).

**Term list (optional, hymt only):** `films\chungking.terms.txt` with one
`Chinese = Dutch` per line, for example `山口百惠 = Yamaguchi Momoe`. It is found automatically.
`terms/general.txt` is always included as well: pitfalls that occur in every Chinese film (失戀, 伯母, 拜拜…).

After translating with hymt, lines that switch to "je" next to
"mevrouw/meneer/u" are automatically translated again with "u".

With `--bible films\chungking.bible.md` the model gets the film bible (a `<film>.bible.md`
next to the input file is found automatically).
The script saves after every batch and continues where it left off after an interruption.
`--restart` starts a new translation.

### Step 4: polish

```
python polish.py films\chungking.aligned.nl.json --bible films\chungking.bible.md
```

Review pass: the model puts the Dutch next to the Chinese and English and fixes
meaning, language, names and length. The raw translation is kept (`nl_raw`).

With `--think` the model thinks first before correcting (slower).

Afterwards you get a list of lines to check yourself (next to the English):
- **doubt**: the model itself is not sure (with a reason)
- **spelling**: words that are not in the Dutch dictionary (`pyspellchecker`)
- **je/u**: a possible switch between "je" and "u" (checked in code, `checks.py`)
- **layout**: more than 2 lines or longer than 42 characters

### Reading speed: adjust timing

```
python timing.py films\chungking.aligned.nl.json
```

The timecodes come from the Chinese subtitles. Chinese is compact, so those are
often on screen only briefly. This extends each subtitle until it is readable
(17 characters per second), up to just before the next one. Anything still too
fast after that needs shorter text.

### Checks only (no AI)

```
python check.py films\chungking.aligned.nl.json
```

Spelling, je/u switches, names that are not in the English subtitle, and
line length. You get a list to review yourself next to the English.

## Roadmap

The goal is an app that works for any film, not just Chinese ones:

1. **General engine**: one source subtitle is enough (usually English), a second language is optional; input step for SRT/ASS/VTT and subtitles embedded in MKV files; cleanup of messy subtitles.
2. **Automatic film recognition**: file name → TMDb → Wikipedia → film bible.
3. **Quality**: test set built from manually corrected translations, to compare prompts and models.
4. **GUI**: local web interface with a side-by-side review view and a spoiler-free mode.
5. **Easy setup**: detect llama-server / Ollama / LM Studio, model advice based on your GPU, a single Windows download.
6. **Whisper**: transcribe the audio for films without any subtitles.

Dutch first; the language rules (je/u, line length) are meant to become a per-language profile.

## License

MIT
