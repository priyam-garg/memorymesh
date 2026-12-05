"""Free text -> structured facts. Claude canonicalises entities/predicates against what memory already knows."""
from __future__ import annotations

from typing import List

from . import llm
from .engine import MemoryMesh, today

SCHEMA = {
    "type": "object",
    "properties": {
        "facts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "subject": {"type": "string"},
                    "predicate": {"type": "string"},
                    "object": {"type": "string"},
                    "context": {"type": "string"},
                    "valid_from": {"type": "string"},
                    "statement": {"type": "string"},
                    "requires_subject": {"type": "string"},
                    "requires_predicate": {"type": "string"},
                    "requires_object": {"type": "string"},
                },
                "required": ["subject", "predicate", "object", "context", "valid_from", "statement",
                             "requires_subject", "requires_predicate", "requires_object"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["facts"],
    "additionalProperties": False,
}

SYSTEM = """You turn statements into atomic facts for a long-term memory graph.

Rules:
- One fact = (subject, predicate, object). predicate is snake_case, e.g. python_version, role, deployed_version.
- REUSE the exact subject and predicate spellings from KNOWN when the statement is about the same thing.
  "srv-A", "server a" and "Server A" are the same subject if KNOWN has "Server A".
- object is the value only ("3.12", not "Python 3.12").
- context: the environment/scope the fact applies to ("prod", "staging", "eu"), or the context used by the
  matching KNOWN fact, or "general" if none applies. Do not fold the context into the object.
- valid_from: ISO date (YYYY-MM-DD) when the fact became true if the text says or implies it; otherwise the
  statement date given to you.
- statement: a short, clean sentence for this single fact.
- requires_*: if the fact only holds while another fact is true (e.g. a library that needs a given runtime
  version), give that prerequisite; otherwise empty strings.
- Ignore opinions and chit-chat that contain no checkable fact. Return an empty list if nothing qualifies."""


def extract(mesh: MemoryMesh, text: str, statement_date: str = "") -> List[dict]:
    known = sorted({(f.subject, f.predicate, f.context) for f in mesh.facts.values()})
    known_txt = "\n".join(f"- {s} · {p} · context={c}" for s, p, c in known) or "(empty)"
    user = f"KNOWN:\n{known_txt}\n\nSTATEMENT DATE: {statement_date or today()}\n\nSTATEMENT:\n{text}"
    data = llm.json_call(SYSTEM, user, SCHEMA)
    if not data:
        return []
    facts = []
    for f in data.get("facts", []):
        facts.append({
            "subject": f["subject"], "predicate": f["predicate"], "object": f["object"],
            "context": f["context"] or "general", "valid_from": f["valid_from"] or statement_date or today(),
            "statement": f["statement"] or text,
            "requires": {"subject": f["requires_subject"], "predicate": f["requires_predicate"],
                         "object": f["requires_object"]} if f["requires_subject"] else None,
        })
    return facts
