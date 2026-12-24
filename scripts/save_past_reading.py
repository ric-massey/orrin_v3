"""Keep the pages he read before a reset wipes them, so his next life re-reads them.

    python3 scripts/save_past_reading.py      # run with Orrin stopped, before reset_orrin.py

Adds each fetched page's opening text (once per URL) to brain/data/carried/
past_reading.jsonl, which reset keeps. At birth cognition/past_reading.py reads them
into the knowledge graph through the current parser. Answers, memories and opinions
are not carried.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from brain.cognition import past_reading  # noqa: E402
from brain.paths import PAST_READING_FILE  # noqa: E402

if __name__ == "__main__":
    added = past_reading.save()
    total = sum(1 for _ in PAST_READING_FILE.open(encoding="utf-8"))
    print(f"kept {added} new pages ({total} in all) in {PAST_READING_FILE}")
