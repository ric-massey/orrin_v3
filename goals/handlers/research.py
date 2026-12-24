# goals/handlers/research.py
# Concrete handler for research/googling/reading/synthesis tasks; uses ctx hooks for web+llm

from __future__ import annotations
from brain.core.runtime_log import get_logger

import time
import json
import re
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ..model import Goal, Step, Status
from .base import BaseGoalHandler, HandlerContext, default_artifacts_dir, new_step as _new_step
_log = get_logger(__name__)

def UTCNOW() -> datetime:
    return datetime.now(timezone.utc)


# ---------- tiny utilities ----------

def _artifacts_dir(ctx: HandlerContext, goal: Goal) -> Path:
    base = Path(default_artifacts_dir(ctx)).resolve()
    d = base / goal.id
    d.mkdir(parents=True, exist_ok=True)
    return d


def _write_text(dirpath: Path, name: str, text: str) -> str:
    p = dirpath / name
    p.write_text(text, encoding="utf-8")
    return str(p)


def _write_json(dirpath: Path, name: str, obj: Any) -> str:
    p = dirpath / name
    # default=str: the summary meta embeds asdict(goal), whose datetimes/enums are
    # not JSON-native — without it every synthesize step died AFTER writing the
    # memo (latent until AR2 first routed real goals here).
    p.write_text(json.dumps(obj, indent=2, ensure_ascii=False, default=str),
                 encoding="utf-8")
    return str(p)


def _retry_after_s(exc: BaseException) -> float:
    """Seconds a rate-limited web hook asked for (utils/polite_http.WebRefused), else 0."""
    return float(getattr(exc, "retry_after_s", 0.0) or 0.0)


def _ensure_list(x: Any) -> List[Any]:
    if x is None:
        return []
    if isinstance(x, list):
        return x
    if isinstance(x, str):
        return [x]
    return list(x)


def _unique_preserve(seq: List[Any]) -> List[Any]:
    seen = set()
    out: List[Any] = []
    for s in seq:
        if s in seen:
            continue
        seen.add(s)
        out.append(s)
    return out


_TOPIC_STOP = frozenset({
    "that", "this", "with", "have", "what", "your", "about", "they", "them",
    "from", "would", "could", "there", "their", "thing", "understand",
    "research", "memo", "into", "know", "written", "turn",
    # R9-F5: goal-title scaffold. Every intrinsic research goal is titled
    # "Understand X more deeply", so "more"+"deeply" alone satisfied the
    # 2-shared-token threshold between ANY two goals — the quantum synthesis
    # cited the history memo. Overlap must come from subject tokens.
    "more", "deeply", "deeper", "deep", "learn", "learning", "explore",
    "exploring", "study", "topic", "overview",
})


def _topic_tokens(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]{4,}", str(text or "").lower())
            if w not in _TOPIC_STOP}


def _find_prior_memo(art_base: Path, goal: Goal, exclude_dir: Path) -> Optional[Path]:
    """A2.2 (RUN4_FIX_PLAN): the most topic-overlapping memo a PRIOR goal wrote,
    so a new synthesis can build on it — the cheapest genuine reuse arc. Scans
    recent .md artifacts across goal dirs; requires >=2 shared content words."""
    toks = _topic_tokens(goal.title or "")
    if not toks or not art_base.is_dir():
        return None
    try:
        memos = sorted((p for p in art_base.glob("*/*.md") if p.parent != exclude_dir),
                       key=lambda p: p.stat().st_mtime, reverse=True)[:40]
    except OSError:
        return None
    best: Optional[Path] = None
    best_ov = 0
    for p in memos:
        try:
            head = p.read_text(encoding="utf-8", errors="ignore")[:800]
        except OSError:
            continue
        ov = len(toks & _topic_tokens(p.name + " " + head))
        if ov > best_ov:
            best, best_ov = p, ov
    return best if best_ov >= 2 else None


def _find_prior_claims(art_base: Path, goal: Goal, exclude_dir: Path) -> Optional[Tuple[Path, Dict[str, Any]]]:
    """Slice 1C.4 / 1B.4 — STRUCTURED reuse: the prior goal's claims.json that this
    goal extends. A goal reuses when it builds on a prior goal's structured knowledge
    on the same subject — an entity/subject overlap between claims — not when two
    memos share content words (the old prose `_find_prior_memo`, kept as a weak
    fallback). Returns (claims_path, prior_claims_dict) or None.

    This is the trace a genuine line of inquiry leaves: a later claim extending an
    earlier one, cited by the prior goal's structured artifact (its dir == goal id),
    not by word overlap."""
    subject = set(_claim_subject_terms((goal.spec or {}).get("question") or goal.title or ""))
    if not subject or not art_base.is_dir():
        return None
    try:
        files = sorted((p for p in art_base.glob("*/claims.json") if p.parent != exclude_dir),
                       key=lambda p: p.stat().st_mtime, reverse=True)[:40]
    except OSError:
        return None
    for p in files:
        try:
            data = json.loads(p.read_text(encoding="utf-8", errors="ignore"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        # Re-derive the prior's subject from its question: claims files written
        # before Run 13 stored scaffold words (did/get/wrong) as subject_terms, which
        # made every file "share a subject" with every goal (Run 12 §3).
        prior_terms = set(_claim_subject_terms(str(data.get("question") or "")))
        # Extends the prior line of inquiry: shares a subject term (whole token).
        if subject & prior_terms:
            if data.get("relations") or data.get("prediction"):
                return (p, data)
    return None


def _load_latest_json(art_dir: Path, *, suffix: str) -> Optional[Any]:
    """Newest artifact of the EXPECTED stage, not "newest JSON in the dir".
    R9-F3: steps loaded whatever was written last — after a successful fetch
    wrote `*_docs.json`, any re-tick of fetch loaded the docs manifest (no
    `urls` key) and converted an already-successful step into "no URLs to
    fetch". The filenames already carry stage suffixes; match them."""
    files = sorted([p for p in art_dir.glob(f"*{suffix}.json")], key=lambda p: p.stat().st_mtime, reverse=True)
    if not files:
        return None
    try:
        return json.loads(files[0].read_text(encoding="utf-8"))
    except (OSError, ValueError):  # intentional: missing/malformed artifact → None
        return None


# ---------- handler ----------

class ResearchHandler(BaseGoalHandler):
    """
    Research pipeline with pluggable hooks:

    Context hooks (expected in `ctx` dict if you want the corresponding step to work):
      - web_search(query: str, k: int) -> list[{"title","url","snippet"}]
      - web_fetch(url: str, timeout: int|None=None) -> str                        # returns plaintext/HTML/markdown
      - llm(prompt: str, **kw) -> str                                            # generic completion
      - rerank(query: str, docs: list[dict]) -> list[int]                        # optional ranker, returns index order

    goal.spec keys (all optional unless noted):
      - queries: list[str] | str       # if missing, we will draft queries with llm or from title
      - urls: list[str]                # seed sources to fetch (skips search if provided)
      - per_query_k: int               # top-k results per query (default 5)
      - fetch_limit: int               # total docs to fetch across all queries/urls (default 10)
      - synth_kind: str                # "memo" (default), "bullets", or "report"
      - output_name: str               # default "research_memo.md"
      - include_citations: bool        # default True
      - style: str                     # optional style hint for writing
    """
    kind: str = "research"

    # ---------- Planning ----------

    def __init__(self) -> None:
        self._wait_until: Dict[str, float] = {}     # goal id → when to try the web again

    def plan(self, goal: Goal, ctx: HandlerContext) -> List[Step]:
        spec = goal.spec or {}
        steps: List[Step] = []

        have_queries = bool(spec.get("queries"))
        have_urls = bool(spec.get("urls"))

        prev: Optional[str] = None

        if not have_queries and not have_urls:
            s = _new_step(goal.id, "draft queries", {"op": "draft_queries"})
            steps.append(s); prev = s.id

        if not have_urls:
            s = _new_step(goal.id, "search", {"op": "search"})
            if prev: s.deps.append(prev)
            steps.append(s); prev = s.id

        s = _new_step(goal.id, "fetch sources", {"op": "fetch"})
        if prev: s.deps.append(prev)
        steps.append(s); prev = s.id

        s = _new_step(goal.id, "synthesize findings", {"op": "synthesize"})
        if prev: s.deps.append(prev)
        steps.append(s)

        return steps

    def is_blocked(self, goal: Goal, ctx: HandlerContext) -> Tuple[bool, Optional[str]]:
        # Research is mostly I/O and LLM bound; no global locks by default.
        left = self._wait_until.get(goal.id, 0.0) - time.time()
        if left > 0:
            return True, "waiting for a site that is refusing requests"
        self._wait_until.pop(goal.id, None)
        return False, None

    def _wait_for_site(self, step: Step, left: float) -> Step:
        """The site asked for fewer requests: put the step back, and use no attempt."""
        self._wait_until[step.goal_id] = time.time() + max(1.0, left)
        step.status = Status.READY
        step.started_at = None
        step.last_error = f"DEFERRED: site is refusing requests; retry in {int(left)}s"
        return step

    # ---------- Execution ----------

    def tick(self, goal: Goal, step: Step, ctx: HandlerContext) -> Optional[Step]:
        op = (step.action or {}).get("op", "")
        art_dir = _artifacts_dir(ctx, goal)
        started_now = False

        if step.started_at is None:
            step.started_at = UTCNOW()
            step.status = Status.RUNNING
            started_now = True

        try:
            if op == "draft_queries":
                queries = self._draft_queries(goal, ctx)
                _write_json(art_dir, f"{step.id}_queries.json", {"queries": queries, "ts": UTCNOW().isoformat()})
                return self._finish_ok(step, art_dir, f"queries={len(queries)}")

            if op == "search":
                queries = _ensure_list((goal.spec or {}).get("queries"))
                if not queries:
                    qpack = _load_latest_json(art_dir, suffix="_queries")
                    if isinstance(qpack, dict) and "queries" in qpack:
                        queries = _ensure_list(qpack["queries"])
                if not queries:
                    # naive fallback from title
                    base = (goal.title or "").strip()
                    if base:
                        queries = [base, f"{base} overview", f"{base} recent developments"]
                    else:
                        raise ValueError("no queries available for search step")

                per_k = int((goal.spec or {}).get("per_query_k", 5))
                search = ctx.get("web_search")
                if not callable(search):
                    raise RuntimeError("ctx.web_search hook not provided")

                results: List[Dict[str, Any]] = []
                unanswered: List[str] = []
                why = ""
                left = 0.0
                for q in queries:
                    try:
                        rows = _ensure_list(search(q, per_k))
                    except Exception as e:
                        unanswered.append(q)
                        left = max(left, _retry_after_s(e))
                        why = f"{type(e).__name__}: {e}"
                        continue
                    for r in rows:
                        r = dict(r or {})
                        r["query"] = q
                        results.append(r)

                # An empty artifact would finish this step and doom the fetch step.
                if unanswered and not results and left > 0:
                    return self._wait_for_site(step, left)
                if unanswered and not results:
                    raise RuntimeError(f"search got no answer for {len(unanswered)} of "
                                       f"{len(queries)} queries ({why})")

                # Dedup by URL while preserving order
                urls = _unique_preserve([r.get("url") for r in results if r.get("url")])
                payload = {"queries": queries, "urls": urls, "results": results,
                           "unanswered": unanswered, "ts": UTCNOW().isoformat()}
                _write_json(art_dir, f"{step.id}_search.json", payload)
                return self._finish_ok(step, art_dir, f"urls={len(urls)} results={len(results)}")

            if op == "fetch":
                # Assemble candidate URLs from spec or prior search artifact
                urls = _ensure_list((goal.spec or {}).get("urls"))
                if not urls:
                    sres = _load_latest_json(art_dir, suffix="_search")
                    if isinstance(sres, dict) and "urls" in sres:
                        urls = _ensure_list(sres["urls"])
                if not urls:
                    raise ValueError("no URLs to fetch")

                fetch_limit = int((goal.spec or {}).get("fetch_limit", 10))
                web_fetch = ctx.get("web_fetch")
                if not callable(web_fetch):
                    raise RuntimeError("ctx.web_fetch hook not provided")

                fetched: List[Dict[str, Any]] = []
                left = 0.0
                for i, url in enumerate(urls[:fetch_limit], start=1):
                    try:
                        text = web_fetch(url)
                        doc_name = f"doc_{i:02d}.txt"
                        path = _write_text(art_dir, doc_name, text or "")
                        fetched.append({"url": url, "path": path, "chars": len(text or "")})
                    except Exception as e:
                        left = max(left, _retry_after_s(e))
                        fetched.append({"url": url, "error": f"{type(e).__name__}: {e}"})

                if left > 0 and not any(d.get("chars") for d in fetched):
                    return self._wait_for_site(step, left)

                _write_json(art_dir, f"{step.id}_docs.json", {"docs": fetched, "ts": UTCNOW().isoformat()})
                return self._finish_ok(step, art_dir, f"fetched={sum(1 for d in fetched if 'path' in d)}")

            if op == "synthesize":
                llm = ctx.get("llm")
                include_citations = bool((goal.spec or {}).get("include_citations", True))
                synth_kind = (goal.spec or {}).get("synth_kind", "memo")
                output_name = (goal.spec or {}).get("output_name", "research_memo.md")
                style = (goal.spec or {}).get("style", "")

                # Load docs manifest
                docs_pack = _load_latest_json(art_dir, suffix="_docs")
                docs: List[Dict[str, Any]] = []
                if isinstance(docs_pack, dict) and "docs" in docs_pack:
                    docs = _ensure_list(docs_pack["docs"])
                if not docs:
                    # Try any doc_*.txt in the artifacts dir
                    for p in sorted(art_dir.glob("doc_*.txt")):
                        docs.append({"url": None, "path": str(p), "chars": p.stat().st_size})

                if not docs:
                    raise ValueError("no documents found for synthesis")

                # Build short notes (first N chars) to fit in prompt budgets; let caller control summarization normally
                snippets: List[Tuple[str, str]] = []
                for d in docs:
                    try:
                        p = Path(d["path"])
                        txt = p.read_text(encoding="utf-8", errors="ignore")
                        snippets.append((d.get("url") or p.name, txt[:6000]))  # keep modest to avoid huge prompts
                    except (OSError, KeyError):  # intentional: skip unreadable doc
                        continue

                # Slice 1C.4 / 1B.4 — STRUCTURED reuse first: build on a prior goal's
                # claims.json (extends its line of inquiry on the same subject), read
                # it into the sources, cite it, and credit reuse by the prior goal's
                # structured artifact (its dir == goal id) — not by prose word overlap.
                # The prose _find_prior_memo stays as a weak fallback.
                prior_memo: Optional[Path] = None
                prior_claims = _find_prior_claims(art_dir.parent, goal, art_dir)
                if prior_claims is not None:
                    claims_path_prior, prior_data = prior_claims
                    prior_goal_id = claims_path_prior.parent.name
                    rels = "; ".join(
                        f"{r.get('subject','')} {r.get('predicate','')} {r.get('object','')}"
                        for r in (prior_data.get("relations") or [])[:8] if isinstance(r, dict)
                    )
                    snippets.insert(0, (f"my prior claims [{prior_goal_id}]", rels[:4000]))
                    try:
                        from brain.agency.effect_ledger import mark_reused_path
                        mark_reused_path(claims_path_prior, citing_goal_id=goal.id)
                    except Exception as _e:
                        _log.warning("prior-claims reuse credit failed: %s", _e)
                    prior_memo = claims_path_prior   # for the "Builds on" footer + meta
                else:
                    # A2.2 (RUN4_FIX_PLAN): prose fallback — the most topic-overlapping
                    # prior memo, credited through the ledger's path→hash index.
                    prior_memo = _find_prior_memo(art_dir.parent, goal, art_dir)
                    if prior_memo is not None:
                        try:
                            prior_txt = prior_memo.read_text(encoding="utf-8", errors="ignore")
                            snippets.insert(0, (f"my prior memo: {prior_memo.name}", prior_txt[:4000]))
                        except OSError:
                            prior_memo = None
                    if prior_memo is not None:
                        try:
                            from brain.agency.effect_ledger import mark_reused_path
                            mark_reused_path(prior_memo, citing_goal_id=goal.id)
                        except Exception as _e:
                            _log.warning("prior-memo reuse credit failed: %s", _e)

                if callable(llm):
                    prompt = _make_synthesis_prompt(goal, synth_kind, include_citations, style, snippets)
                    memo = llm(prompt) or ""
                else:
                    # Minimal offline fallback: stitch together extracts
                    memo = _offline_fallback_memo(goal, synth_kind, include_citations, snippets)
                if prior_memo is not None:
                    memo += f"\n\n---\nBuilds on: {prior_memo}\n"

                out_path = _write_text(art_dir, output_name, memo)
                # AR1: the memo is the produced deliverable (fetched docs are
                # source material, not production) — register it on the step so
                # artifact_satisfied and the runner's effect chokepoint see it.
                step.artifacts.append(out_path)
                # Slice 1C.0: the STRUCTURED research product growth is scored on —
                # extracted symbolically from the same sources; the memo above is now
                # just its human-readable rendering. Stable name so the brain-side
                # close-out (Slice 1C.2) finds it beside the memo.
                try:
                    claims = _extract_claims(goal, snippets)
                    claims_path = _write_json(art_dir, "claims.json", claims)
                    step.artifacts.append(claims_path)
                except Exception as _ce:
                    _log.warning("claims.json extraction failed: %s", _ce)
                meta = {
                    "goal": asdict(goal),
                    "output": out_path,
                    "docs_used": [{"url": u, "path": p} for (u, _txt), p in zip(snippets, [d.get("path") for d in docs if d.get("path")])],
                    "ts": UTCNOW().isoformat(),
                }
                _write_json(art_dir, f"{step.id}_summary_meta.json", meta)
                # Also emit a tiny txt note
                return self._finish_ok(step, art_dir, f"wrote {Path(out_path).name}")

            # Unknown op
            raise ValueError(f"unknown op: {op!r}")

        except Exception as e:
            step.last_error = f"{type(e).__name__}: {e}"
            # R9-F4: never count past max_attempts (raced re-ticks each pushed a
            # private stale count — the Run 8 WAL shows 9/3).
            step.attempts = min(int(step.max_attempts or 1), int(step.attempts or 0) + 1)
            if started_now:
                step.started_at = None
                step.status = Status.READY
            if step.attempts >= step.max_attempts:
                step.status = Status.FAILED
                step.finished_at = UTCNOW()
            return step

    # ---------- helpers ----------

    def _finish_ok(self, step: Step, art_dir: Path, note: str) -> Step:
        step.status = Status.DONE
        step.finished_at = UTCNOW()
        _write_text(art_dir, f"{step.id}_ok.txt", note)
        step.last_error = None
        return step

    def _draft_queries(self, goal: Goal, ctx: HandlerContext) -> List[str]:
        base = (goal.title or "").strip()
        spec_q = _ensure_list((goal.spec or {}).get("queries"))
        if spec_q:
            return _unique_preserve(spec_q)
        llm = ctx.get("llm")
        if callable(llm) and base:
            prompt = (
                "You are a research query generator. Produce 6 diverse, concise web search queries that together cover the topic.\n"
                f"Topic: {base}\n"
                "Return ONLY a JSON array of strings."
            )
            try:
                raw = llm(prompt) or "[]"
                parsed = json.loads(raw) if raw.strip().startswith("[") else json.loads(raw.splitlines()[-1])
                return _unique_preserve([str(x).strip() for x in parsed if str(x).strip()])
            except Exception as _e:
                _log.warning("silent except: %s", _e)
        # Fallback naive queries
        if base:
            return _unique_preserve([
                base,
                f"{base} overview",
                f"{base} pros and cons",
                f"{base} latest research",
                f"{base} best practices",
                f"{base} pitfalls",
            ])
        return ["emerging research overview", "recent breakthroughs summary"]

def _make_synthesis_prompt(
    goal: Goal,
    kind: str,
    include_citations: bool,
    style: str,
    snippets: List[Tuple[str, str]],
) -> str:
    title = goal.title or "Research Task"
    instructions = {
        "memo": "Write a clear 1–2 page memo with sections: TL;DR, Why it matters, Key findings, Nuances/edge cases, Recommendations, Open questions.",
        "bullets": "Write concise bullet points grouped by theme. Start with a 5-bullet TL;DR.",
        "report": "Write a structured report with headings, an abstract, background, methods (high-level), findings, discussion, and conclusion.",
    }.get(kind, "Write a concise memo.")
    cite = "Include inline citations like [1], [2] that map to a Source list at the end." if include_citations else "Do not include citations."
    style_hint = f"Style hint: {style}\n" if style else ""

    # Build a compact sources block
    src_lines = []
    for i, (src, txt) in enumerate(snippets, start=1):
        src_lines.append(f"[{i}] SOURCE: {src}\n-----\n{txt}\n")

    prompt = (
        f"Task: {title}\n\n"
        f"{instructions}\n{cite}\n{style_hint}\n"
        "You are given excerpts from sources. Read and synthesize them faithfully. If sources disagree, note disagreements.\n"
        "Avoid speculation; highlight confidence and uncertainties.\n\n"
        "SOURCES:\n" + "\n\n".join(src_lines) + "\n"
        "Output strictly in Markdown."
    )
    return prompt


def _offline_fallback_memo(
    goal: Goal,
    kind: str,
    include_citations: bool,
    snippets: List[Tuple[str, str]],
) -> str:
    title = goal.title or "Research Memo"
    lines = [f"# {title}", ""]
    lines.append("*(Offline synthesis fallback: stitched key excerpts. Provide your own LLM for better results.)*")
    lines.append("")
    lines.append("## Key excerpts")
    for i, (src, txt) in enumerate(snippets, start=1):
        head = f"- **[{i}] {src}**"
        lines.append(head)
        lines.append("")
        lines.append("```")
        lines.append(txt[:1200])
        lines.append("```")
        lines.append("")
    if include_citations:
        lines.append("## Sources")
        for i, (src, _txt) in enumerate(snippets, start=1):
            lines.append(f"[{i}] {src}")
    return "\n".join(lines)


# ---------- Slice 1C.0: the structured research product (claims.json) ----------
#
# Growth's currency is STRUCTURED symbolic knowledge, not memo prose (RUN12 plan,
# governing decision 2026-07-21). Every completed research goal writes a claims.json
# beside the memo: extracted propositions (entities / relations / an optional
# telemetry-checkable prediction / sources), pulled symbolically from the SAME
# fetched documents — no sentence generation. The memo .md becomes a rendering layer
# on top of this; close-out and reuse (Slice 1C.2 / 1C.4) score the claims, not prose.

# The extraction itself lives in research_claims.py (module-size decomposition);
# re-imported so existing `from goals.handlers.research import _extract_claims`
# paths (tests, close-out) keep resolving.
from .research_claims import (  # noqa: E402
    _claim_subject_terms as _claim_subject_terms,
    _extract_claims as _extract_claims,
)


__all__ = ["ResearchHandler"]
