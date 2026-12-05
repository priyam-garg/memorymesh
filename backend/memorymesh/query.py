"""Context-aware, time-aware retrieval and answering, plus a naive append-only baseline for comparison."""
from __future__ import annotations

import re
from typing import List, Optional

from . import llm
from .engine import Fact, MemoryMesh, today

STOP = {"what", "which", "does", "do", "is", "the", "a", "an", "on", "of", "in", "to", "run", "runs", "use", "uses",
        "who", "are", "was", "were", "it", "and", "for", "now", "currently", "anything", "there", "how", "with"}

ANSWER_SCHEMA = {
    "type": "object",
    "properties": {"answer": {"type": "string"}, "cited": {"type": "array", "items": {"type": "string"}}},
    "required": ["answer", "cited"],
    "additionalProperties": False,
}


def _toks(s: str) -> set:
    return {t for t in re.findall(r"[a-z0-9.]+", s.lower().replace("_", " ")) if t not in STOP}


def _score(q: set, text: str) -> int:
    return len(q & _toks(text))


def _fact_line(f: Fact) -> str:
    srcs = ", ".join(sorted({e["source"] for e in f.evidence}))
    until = f.valid_to or "now"
    note = f" NOTE: {f.note}" if f.note else ""
    return (f"[{f.id}] {f.subject} · {f.predicate} = {f.object} · context={f.context} · valid {f.valid_from}→{until}"
            f" · status={f.status} · confidence={f.confidence:.2f} · sources={srcs}{note}")


RISK_WORDS = {"risk", "risks", "broken", "stale", "wrong", "invalid", "outdated", "break", "problem", "problems", "issue", "issues"}


def _relevance(q: set, f: Fact) -> int:
    # Subject matches dominate: "Server A" questions should not drag in "Lib X" facts that merely share a word.
    return 3 * len(q & _toks(f.subject)) + len(q & _toks(f"{f.predicate} {f.object} {f.context}"))


def answer(mesh: MemoryMesh, question: str, as_of: Optional[str] = None) -> dict:
    d = as_of or today()
    is_now = d >= today()
    q = _toks(question)
    risk_q = bool(q & RISK_WORDS)
    valid = mesh.facts_at(d)
    scored = sorted(((_relevance(q, f), f) for f in valid), key=lambda x: -x[0])
    best = scored[0][0] if scored else 0
    hits = [f for s, f in scored if best > 0 and s >= best * 0.6]
    if not hits and not risk_q:
        hits = [f for _, f in scored[:6]]
    # Risks only describe the present, and only matter if they touch what was asked about.
    risks = [f for f in mesh.risks() if is_now]
    if not risk_q:
        hit_ids = {f.id for f in hits}
        hit_subjects = {f.subject.lower() for f in hits}
        risks = [r for r in risks if r.id in hit_ids or r.subject.lower() in hit_subjects
                 or any(mesh.facts[dep].subject.lower() in hit_subjects for dep in r.depends_on if dep in mesh.facts)]

    llm_out = None
    if hits or risks:
        system = ("You answer questions from a curated memory graph. Use ONLY the facts given. Facts are already "
                  "filtered to those valid at the as-of date. Prefer higher-confidence facts; mention context "
                  "(prod/staging) when several apply; warn about STALE facts. Be concise (1-3 sentences). "
                  "Cite fact ids you used in `cited`.")
        user = (f"AS-OF DATE: {d}\n\nVALID FACTS:\n" + "\n".join(_fact_line(f) for f in hits[:12]) +
                ("\n\nSTALE / AT-RISK FACTS:\n" + "\n".join(_fact_line(f) for f in risks) if risks else "") +
                f"\n\nQUESTION: {question}")
        llm_out = llm.json_call(system, user, ANSWER_SCHEMA)

    if llm_out:
        text, cited = llm_out["answer"], [c for c in llm_out["cited"] if c in mesh.facts]
    else:
        top = hits[:4]
        text = "; ".join(f"{f.subject} {f.predicate.replace('_', ' ')} = {f.object}"
                         f"{'' if f.context == 'general' else f' ({f.context})'} [{f.id}]" for f in top)
        if risks:
            text += (" · " if text else "") + f"{len(risks)} memory item(s) at risk: " + \
                "; ".join(f"{f.subject} [{f.id}] — {f.note}" for f in risks)
        text = text or ("Nothing is flagged as stale or conflicting." if risk_q else "No matching memory.")
        cited = [f.id for f in top]

    cited_facts = [mesh.facts[c] for c in cited]
    return {
        "as_of": d,
        "answer": text,
        "cited": [f.to_dict() for f in cited_facts],
        "risks": [f.to_dict() for f in risks],
        "provenance": [{"fact": f.id, "sources": f.evidence} for f in cited_facts],
        "llm": llm_out is not None,
        "baseline": naive_answer(mesh, question),
    }


def naive_answer(mesh: MemoryMesh, question: str, k: int = 4) -> dict:
    """What a store→retrieve→generate memory does: top-k similar raw statements, no time, no trust, no conflicts."""
    q = _toks(question)
    ranked = sorted(mesh.raw_log, key=lambda r: -_score(q, r["text"]))
    top = [r for r in ranked if _score(q, r["text"]) > 0][:k]
    out = None
    if top:
        out = llm.json_call(
            "Answer the question using the retrieved memory snippets. Be concise (1-2 sentences).",
            "SNIPPETS:\n" + "\n".join(f"- {r['text']}" for r in top) + f"\n\nQUESTION: {question}",
            {"type": "object", "properties": {"answer": {"type": "string"}}, "required": ["answer"],
             "additionalProperties": False},
        )
    if out:
        text = out["answer"]
    elif top:
        text = "Retrieved: " + " | ".join(r["text"] for r in top)
    else:
        text = "No matching memory. An append-only store has no notion of stale or conflicting facts."
    return {"answer": text, "retrieved": top, "llm": out is not None}
