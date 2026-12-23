#!/usr/bin/env python3
"""Read Orrin's diary, made fresh from his records. Changes nothing; safe while he runs.

    python3 scripts/read_diary.py              # the last 6 hours
    python3 scripts/read_diary.py --hours 24
    python3 scripts/read_diary.py --all
    python3 scripts/read_diary.py --all --data path/to/a/captured/run/data

While he runs he also adds each finished hour to brain/data/diary.txt.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main() -> int:
    ap = argparse.ArgumentParser(description="Read Orrin's diary.")
    ap.add_argument("--hours", type=int, default=6)
    ap.add_argument("--all", action="store_true", help="the whole life")
    ap.add_argument("--data", type=Path, help="data folder of a captured run")
    args = ap.parse_args()
    from brain.cognition.diary import write_life
    from brain.paths import DATA_DIR
    data = args.data or DATA_DIR
    if not data.is_dir():
        print(f"No such folder: {data}", file=sys.stderr)
        return 1
    print(write_life(data, last_hours=None if args.all else args.hours))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
