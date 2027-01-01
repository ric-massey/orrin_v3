"""Undo the Run 14 damage to Orrin's core values (docs/BUGS.md §1, #7).

    python3 scripts/clean_core_values.py            # show what would change
    python3 scripts/clean_core_values.py --apply    # back up, then change it

Run it on the machine Orrin lives on, with Orrin stopped, before the next life:
reset_orrin.py keeps core_values, so the damage would otherwise be inherited.

- Appended clauses come off: "growth, without suppressing routine, …" → "growth".
- Values named after a cause-and-effect link go: "look outward-driven impasse signal rises".
- Seed values that lost their description get it back. Every other value is kept as is.
"""
import json
import re
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

_CLAUSES = re.compile(r", (?:without suppressing |specifically in moments of tension).*$", re.S)
_CAUSAL_LINK = re.compile(r"^\S.*-driven \S")


def clean_values(values: list, seeds: list) -> list:
    """The repaired list: order kept, duplicates merged into the first."""
    descriptions = {s["value"]: s["description"] for s in seeds}
    out, seen = [], set()
    for v in values:
        entry = dict(v) if isinstance(v, dict) else {"value": str(v), "description": ""}
        text = _CLAUSES.sub("", str(entry.get("value", ""))).strip()
        if not text or text in seen or _CAUSAL_LINK.match(text):
            continue
        seen.add(text)
        entry["value"] = text
        entry["description"] = entry.get("description") or descriptions.get(text, "")
        out.append(entry)
    return out


def main(apply: bool) -> int:
    from brain.paths import SELF_MODEL_FILE
    from brain.utils.self_model import _BOOTSTRAP_CORE_VALUES

    path = Path(SELF_MODEL_FILE)
    if not path.exists():
        print(f"Nothing to clean: {path} does not exist.")
        return 0
    if apply:
        from runtime import single_instance
        single_instance.acquire()  # exits if Orrin is running
    model = json.loads(path.read_text(encoding="utf-8"))
    before = model.get("core_values") or []
    after = clean_values(before, _BOOTSTRAP_CORE_VALUES)
    print(f"File: {path}\n\nNow:")
    for v in before:
        print("  -", str(v.get("value") if isinstance(v, dict) else v)[:110])
    print("\nCleaned:")
    for v in after:
        print("  -", v["value"])
    if after == before:
        print("\nAlready clean.")
        return 0
    if not apply:
        print("\nNothing written. Run again with --apply to save this.")
        return 0
    # Into brain/data/_archive: ignored by git (run_orrin.sh refuses a dirty tree) and
    # kept by reset_orrin.py.
    archive = path.parent / "_archive"
    archive.mkdir(parents=True, exist_ok=True)
    backup = archive / f"{path.name}.before-clean-{time.strftime('%Y%m%d-%H%M%S')}"
    shutil.copy2(path, backup)
    from brain.utils.json_utils import save_json
    model["core_values"] = after
    save_json(path, model)
    print(f"\nSaved. The old file is at {backup}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main("--apply" in sys.argv[1:]))
