#!/usr/bin/env python3
"""Build brain/eval/e9_situations.json, the frozen situations E9 is scored on.

    .venv/bin/python scripts/build_e9_situations.py

Nothing in it is written for the test. Subjects are the fixed list below; the texts are
Wikipedia summaries (CC BY-SA 4.0); the code is docstring examples from the Python
standard library (PSF licence) that exit cleanly, plus one-edit slips made by a seeded
rule. The split is by position in the list and by module, fixed here before anything was
scored. Prints counts only, so building it reveals nothing about held-out.
"""
from __future__ import annotations

import ast
import doctest
import importlib
import json
import random
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
OUT = REPO / "brain" / "eval" / "e9_situations.json"

WARMUP = """Volcano, Jazz, Bicycle, Honey, Lighthouse, Chess, Glacier, Saffron, Printing press, Marathon,
Octopus, Ceramic, Submarine, Origami, Desert, Violin, Vaccine, Cathedral, Telescope, Tea""".replace("\n", " ").split(", ")

# The same kind of article the reading situations are about, so that guessing from the
# words his readings use most is a real competitor and not a floor.
SCIENCE = """Chemistry, Earth science, Quantum mechanics, Molecule, Atom, Cell (biology), Evolution, Virus,
Bacteria, Protein, DNA, Ecosystem, Climate, Engineering, Computer science, Algorithm, Logic, Number theory, Medicine,
Psychology, Anthropology, Economics, Political science, Literature, Poetry, Grammar, History, Archaeology, Painting,
Music theory, Relativity, Electromagnetism, Fluid dynamics, Oceanography, Meteorology, Pharmacology, Physiology,
Anatomy, Neuroscience, Mineral""".replace("\n", " ").split(", ")

SUBJECTS = """Allopurinol, Photosynthesis, Entropy, Thermodynamics, Sonnet, Inflation, Meiosis, Democracy,
Algebra, Syntax, Erosion, Aspirin, Plate tectonics, Osmosis, Phonology, Geometry, Mitochondrion, Quicksort,
Ethics, Glucose, Supernova, Haiku, Calculus, Insulin, Epistemology, Cryptography, Enzyme, Impressionism, Topology,
Hemoglobin, Compiler, Tectonics, Morphology (linguistics), Capitalism, Diabetes, Metaphor, Gravity, Penicillin,
Set theory, Fermentation, Semantics, Nebula, Feudalism, Probability, Antibody, Ecology, Rhetoric, Transistor,
Immunology, Catalysis, Fugue, Taxonomy, Neuron, Statistics, Hydrology, Metallurgy, Sociology, Lichen, Astronomy,
Epidemiology, Monsoon, Pragmatics, Isotope, Botany, Hash function, Anemia, Polymer, Cartography, Stoicism, Genetics,
Magnetism, Paleontology, Combinatorics, Ribosome, Oligopoly, Limerick (poetry), Migraine, Seismology, Optics,
Linguistics, Hypertension, Fresco, Combustion, Game theory, Zoology, Tuberculosis, Aesthetics, Semiconductor,
Mycology, Acoustics""".replace("\n", " ").split(", ")

MODULES = {"dev": ["heapq", "textwrap", "bisect", "statistics", "colorsys", "shlex"],
           "heldout": ["collections", "fractions", "random", "string", "difflib", "itertools", "functools",
                       "operator", "enum", "types", "copy", "json", "ipaddress", "pickletools", "decimal",
                       "contextlib", "dataclasses", "typing", "numbers", "datetime", "calendar", "re", "math",
                       "locale", "gettext", "html", "base64", "struct", "zlib", "random", "secrets", "uuid"]}
PER_SPLIT = {"dev": 12, "heldout": 30}
SLIPS = ("drop_statement", "misspell_name", "zero", "quote_number")


def intros(titles: list) -> dict:
    """{title: the first 600 characters of the article, as web_fetch reads them}, twenty
    to a request. A missing or disambiguation page is left out."""
    out: dict = {}
    for at in range(0, len(titles), 20):
        batch = titles[at:at + 20]
        url = "https://en.wikipedia.org/w/api.php?" + urllib.parse.urlencode({
            "action": "query", "format": "json", "prop": "extracts|pageprops", "ppprop": "disambiguation",
            "exintro": 1, "explaintext": 1, "exlimit": 20, "redirects": 1, "titles": "|".join(batch)})
        for _ in range(12):
            time.sleep(1.0)
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "e9-situations/1.0"})
                data = json.loads(urllib.request.urlopen(req, timeout=30).read())["query"]
                break
            except urllib.error.HTTPError as exc:
                time.sleep(min(60, int(exc.headers.get("Retry-After") or 10)))
        else:
            raise RuntimeError("Wikipedia kept refusing")
        moved = {r["from"]: r["to"] for part in ("normalized", "redirects") for r in data.get(part, [])}
        pages = {p["title"]: " ".join(str(p.get("extract") or "").split()) for p in data["pages"].values()
                 if "pageprops" not in p}
        for title in batch:
            end = title
            for _hop in range(3):
                end = moved.get(end, end)
            if pages.get(end):
                out[title] = pages[end][:600]
    return out


def topics() -> list:
    from brain.cognition.answer_topics import _confirmed, _opened_terms
    rows, texts = [], intros(SUBJECTS)
    for i, subject in enumerate(SUBJECTS):
        name = subject.split(" (")[0]
        row = {"question": f"What actually is {name}, beyond the mentions I keep seeing?",
               "answer": texts.get(subject, "").split(". ")[0][:280]}
        if _confirmed(row):
            rows.append((name, "dev" if i % 3 == 0 else "heldout", row, _opened_terms(row)[:3]))
    read = intros(sorted({t for _n, _s, _r, targets in rows for t in targets}))
    out = []
    for name, split, row, targets in rows:
        topic = next((t for t in targets if len(read.get(t, "")) > 150 and t.lower() != name.lower()), None)
        if topic:
            out.append({"id": name, "split": split, **row, "topic": topic, "text": read[topic]})
    return out


class _Slip(ast.NodeTransformer):
    def __init__(self, pick, make):
        self.pick, self.make, self.i = pick, make, -1

    def _hit(self, node):
        self.i += 1
        return self.make(node) if self.i == self.pick else node

    def visit_Constant(self, node):
        return self._hit(node) if self.make.__name__ != "misspell" and type(node.value) in (int, float) else node

    def visit_Name(self, node):
        return self._hit(node) if self.make.__name__ == "misspell" else node


def slip(kind: str, code: str, rng: random.Random) -> str:
    tree = ast.parse(code)
    if kind == "drop_statement":
        if len(tree.body) < 2:
            return ""
        del tree.body[rng.randrange(len(tree.body))]
        return ast.unparse(tree)

    def misspell(node):
        at = rng.randrange(len(node.id))
        return ast.Name(id=node.id[:at] + node.id[at] + node.id[at:], ctx=node.ctx)

    def zero(node):
        return ast.Constant(value=0)

    def quote_number(node):
        return ast.Constant(value=str(node.value))
    make = {"misspell_name": misspell, "zero": zero, "quote_number": quote_number}[kind]
    want = ast.Name if kind == "misspell_name" else ast.Constant
    spots = [n for n in ast.walk(tree) if isinstance(n, want)
             and (want is ast.Name or type(n.value) in (int, float))]
    if not spots:
        return ""
    return ast.unparse(_Slip(rng.randrange(len(spots)), make).visit(tree))


def programs(split: str, rng: random.Random) -> list:
    from brain.think.sandbox_runner import run_python
    found = []
    for name in dict.fromkeys(MODULES[split]):
        mod = importlib.import_module(name)
        for test in doctest.DocTestFinder(exclude_empty=True).find(mod, name):
            for skip in (0, len(test.examples) // 2):
                lines = [e.source.strip() for e in test.examples[skip:skip + 5] if not e.exc_msg]
                body = "\n".join(lines)
                if len(lines) >= 2 and "import" not in body:
                    found.append((f"{test.name}:{skip}", f"from {name} import *\n{body}"))
    rng.shuffle(found)
    out, taken = [], set()
    for pid, code in found:
        if pid.split(":")[0] in taken:
            continue
        # `import *` hides unbound names from any reader, so name what is used
        mod = importlib.import_module(pid.split(".")[0].split(":")[0])
        head, _, body = code.partition("\n")
        try:
            tree = ast.parse(body)
        except SyntaxError:
            continue
        used = sorted({n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and hasattr(mod, n.id)
                       and not hasattr(__builtins__, n.id)})
        if not used:
            continue
        clean = f"from {mod.__name__} import {', '.join(used)}\n{ast.unparse(tree)}"
        if run_python(clean)["returncode"] != 0:
            continue
        imp, _, body = clean.partition("\n")
        versions = [{"kind": "original", "code": clean}]
        for kind in SLIPS:
            broken = slip(kind, body, rng)
            if broken and broken != body:
                versions.append({"kind": kind, "code": f"{imp}\n{broken}"})
        for v in versions:
            v["exits"] = run_python(v["code"])["returncode"]
        taken.add(pid.split(":")[0])
        out.append({"id": pid, "split": split, "versions": versions})
        if len(out) >= PER_SPLIT[split]:
            break
    return out


def main() -> None:
    rng = random.Random(9)
    found = topics()
    scored = {r["topic"].lower() for r in found}
    background = {t: s for t, s in intros(WARMUP + SCIENCE).items() if t.split(" (")[0].lower() not in scored}
    data = {
        "source": "Wikipedia summaries, CC BY-SA 4.0; Python standard library docstring examples, PSF licence",
        "built": time.strftime("%Y-%m-%d"), "python": sys.version.split()[0],
        "warmup": [{"topic": t, "text": s} for t, s in background.items()],
        "topics": found,
        "programs": programs("dev", rng) + programs("heldout", rng),
    }
    OUT.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")
    for part in ("topics", "programs"):
        print(part, {s: sum(r["split"] == s for r in data[part]) for s in ("dev", "heldout")})
    print("warmup", len(data["warmup"]))


if __name__ == "__main__":
    main()
