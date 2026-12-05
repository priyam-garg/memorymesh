"""Claude as judge for the cases token rules get wrong.

Rules decide the clear cases ("3.10" vs "3.12" is obviously a conflict). Claude is consulted only when the
values overlap in wording, where string rules break:
  "payments team lead"  vs "former payments team lead"  -> rules: refinement (wrong)  Claude: contradiction
  "3.12"                vs "3.12.1"                      -> rules: conflict  (wrong)   Claude: refinement
  "ubuntu 22.04"        vs "ubuntu 22.04 lts"            -> rules: refinement          Claude: same fact
and for dependency checks, where exact matching breaks:
  requires "3.10 or later", actual "3.12"                -> rules: stale     (wrong)   Claude: satisfied
Verdicts are cached, so the same question is never paid for twice.
"""
from __future__ import annotations

import re
from typing import Dict, Optional, Tuple

from . import llm

RELATIONS = ["SAME", "REFINES", "GENERALIZES", "CONTRADICTS"]

_REL_SCHEMA = {
    "type": "object",
    "properties": {"relation": {"type": "string", "enum": RELATIONS}, "reasoning": {"type": "string"}},
    "required": ["relation", "reasoning"],
    "additionalProperties": False,
}
_REQ_SCHEMA = {
    "type": "object",
    "properties": {"satisfied": {"type": "boolean"}, "reasoning": {"type": "string"}},
    "required": ["satisfied", "reasoning"],
    "additionalProperties": False,
}

_REL_SYSTEM = """You judge how a NEW claim relates to the CURRENT memory for the same entity attribute.
Answer with exactly one relation:
- SAME: the same fact in different words (e.g. "ubuntu 22.04" vs "Ubuntu 22.04 LTS").
- REFINES: the new value is a more specific version of the current one, and the current one stays true
  (e.g. "infra lead" -> "infra lead for the EU region", "3.12" -> "3.12.1").
- GENERALIZES: the new value is a less specific version that is still consistent with the current one.
- CONTRADICTS: both cannot be true at the same time, including negations and status changes
  (e.g. "team lead" -> "former team lead", "3.10" -> "3.12").
Give a one-sentence reason a non-expert can follow."""

_REQ_SYSTEM = """A dependent fact only holds while a prerequisite is satisfied. Decide whether the ACTUAL value
satisfies the REQUIRED value. Interpret version ranges and phrases like "or later", ">=", "3.x", "at least".
An exact pin (e.g. "requires 3.10") is NOT satisfied by a different version.
Give a one-sentence reason a non-expert can follow."""

_rel_cache: Dict[Tuple[str, ...], dict] = {}
_req_cache: Dict[Tuple[str, ...], dict] = {}


def _norm(s: str) -> str:
    return " ".join(str(s or "").lower().split())


def _tokens(s: str) -> set:
    return set(re.findall(r"[a-z0-9.]+", _norm(s).replace("_", " ")))


def is_ambiguous(a: str, b: str) -> bool:
    """Values differ but share wording, so a string rule could misread them."""
    na, nb = _norm(a), _norm(b)
    if na == nb:
        return False
    return bool(_tokens(a) & _tokens(b)) or na in nb or nb in na


def relation(subject: str, predicate: str, context: str, current: str, current_stmt: str,
             new: str, new_stmt: str) -> Optional[dict]:
    key = (_norm(subject), _norm(predicate), _norm(current), _norm(new))
    if key in _rel_cache:
        return _rel_cache[key]
    user = (f"ENTITY: {subject}\nATTRIBUTE: {predicate} (context: {context})\n"
            f"CURRENT: {current}   — from: \"{current_stmt}\"\nNEW: {new}   — from: \"{new_stmt}\"")
    out = llm.json_call(_REL_SYSTEM, user, _REL_SCHEMA)
    if out and out.get("relation") in RELATIONS:
        _rel_cache[key] = out
    return out


def requirement(dependent: str, req_subject: str, req_predicate: str, required: str, actual: str) -> Optional[dict]:
    key = (_norm(req_subject), _norm(req_predicate), _norm(required), _norm(actual))
    if key in _req_cache:
        return _req_cache[key]
    user = (f"DEPENDENT: {dependent}\nPREREQUISITE: {req_subject} · {req_predicate}\n"
            f"REQUIRED: {required}\nACTUAL: {actual}")
    out = llm.json_call(_REQ_SYSTEM, user, _REQ_SCHEMA)
    if out and isinstance(out.get("satisfied"), bool):
        _req_cache[key] = out
    return out
