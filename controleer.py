"""
controleer.py - Alleen de codecontroles (geen AI nodig): spelling, je/u,
namen die niet in het Engels staan, en regellengte. Toont de regels die je
zelf naast het Engels moet bekijken.

Gebruik:
    python controleer.py films\\chungking.aligned.nl.json
"""

import argparse
import json
from pathlib import Path

import checks
import llm


def main():
    p = argparse.ArgumentParser(description="Codecontroles op een vertaling.")
    p.add_argument("nljson", type=Path)
    p.add_argument("--bible", type=Path)
    p.add_argument("--spoilervrij", action="store_true")
    args = p.parse_args()

    rows = json.loads(args.nljson.read_text(encoding="utf-8"))
    bible_path = args.bible or llm.find_bible(args.nljson)
    bible = bible_path.read_text(encoding="utf-8") if bible_path else ""

    counts = checks.run_all(rows, bible)
    args.nljson.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    flagged = checks.report(rows, args.spoilervrij)
    print(f"\nTe controleren: {len(flagged)} van {sum(1 for r in rows if r.get('nl'))} regels  "
          + ", ".join(f"{k} {v}" for k, v in counts.items()))


if __name__ == "__main__":
    main()
