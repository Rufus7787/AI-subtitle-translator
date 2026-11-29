"""
check.py - Only the code checks (no AI needed): spelling, je/u, names that
are not in the English line, and line length. Shows the lines you should
review yourself next to the English.

Usage:
    python check.py films\\chungking.aligned.nl.json
"""

import argparse
from pathlib import Path

import checks
import llm


def main():
    p = argparse.ArgumentParser(description="Run the code checks on a translation.")
    p.add_argument("nljson", type=Path, help="output of translate.py (.nl.json)")
    p.add_argument("--bible", type=Path, help="film bible (.md)")
    p.add_argument("--spoiler-free", action="store_true",
                   help="don't show any subtitle text, only the counts")
    args = p.parse_args()

    rows = llm.load_rows(args.nljson)
    bible_path = args.bible or llm.find_bible(args.nljson)
    bible = bible_path.read_text(encoding="utf-8") if bible_path else ""

    counts = checks.run_all(rows, bible)
    llm.save_rows(args.nljson, rows)
    flagged = checks.report(rows, args.spoiler_free)
    print(f"\nTo review: {len(flagged)} of {sum(1 for r in rows if r.get('nl'))} lines  "
          + ", ".join(f"{k} {v}" for k, v in counts.items()))


if __name__ == "__main__":
    main()
