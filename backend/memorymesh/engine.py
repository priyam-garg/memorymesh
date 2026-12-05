"""MemoryMesh core: a bitemporal, provenance-aware, conflict-resolving memory graph.

Every incoming fact is classified into one of six actions:
  NEW        nothing comparable is known
  DUPLICATE  same claim, same context, same period -> corroborate (confidence up)
  REPLACE    newer, credible claim contradicts the current one -> supersede (old becomes historical)
  MODIFY     refinement of the current claim (more specific) -> refine, keep lineage
  COEXIST    same attribute but a different context (e.g. staging vs prod) or an earlier period
  REJECT     newer claim from a source too weak to override a stronger current memory

Supersession cascades through dependencies: anything that *required* the old value goes STALE.
The resolver is deterministic on purpose: every decision is reproducible and auditable.
The LLM sits at the edges (text -> facts, question -> answer).
"""
from __future__ import annotations

import itertools
import re
import threading
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from typing import Dict, List, Optional, Tuple

from . import adjudicator
from .adjudicator import is_ambiguous

# Provenance: how much we trust each kind of source (0..1).
SOURCE_TRUST: Dict[str, float] = {
    "changelog": 0.95,
    "hr-system": 0.90,
    "infra-wiki": 0.85,
    "user": 0.70,
    "slack": 0.60,
    "email": 0.50,
    "hearsay": 0.30,
}
DEFAULT_TRUST = 0.5
# A newer claim must be within this margin of the current memory's confidence to override it.
REJECT_MARGIN = 0.25

CURRENT, HISTORICAL, STALE, REJECTED, REFINED = "CURRENT", "HISTORICAL", "STALE", "REJECTED", "REFINED"


def norm(s: Optional[str]) -> str:
    return " ".join(str(s or "").lower().replace("_", " ").split())


def today() -> str:
    return date.today().isoformat()


@dataclass
class Fact:
    id: str
    subject: str
    predicate: str
    object: str
    context: str
    valid_from: str  # world time: when it became true
    valid_to: Optional[str]  # world time: when it stopped being true (None = still true)
    recorded_at: str  # system time: when we learned it
    status: str
    statement: str
    evidence: List[dict] = field(default_factory=list)
    requires: Optional[dict] = None
    depends_on: List[str] = field(default_factory=list)
    links: List[dict] = field(default_factory=list)
    note: str = ""
    confidence: float = 0.0

    def valid_at(self, d: str) -> bool:
        return self.valid_from <= d and (self.valid_to is None or d < self.valid_to)

    def label(self) -> str:
        ctx = "" if self.context == "general" else f" [{self.context}]"
        return f"{self.predicate.replace('_', ' ')} = {self.object}{ctx}"

    def to_dict(self) -> dict:
        d = asdict(self)
        d["label"] = self.label()
        return d


class MemoryMesh:
    def __init__(self, use_llm: bool = True) -> None:
        self.lock = threading.RLock()
        # Claude judges only ambiguous cases; None = rules only (offline, benchmark, tests).
        self.judge_relation = adjudicator.relation if use_llm else None
        self.judge_requirement = adjudicator.requirement if use_llm else None
        self.reset()

    # ------------------------------------------------------------------ state
    def reset(self) -> None:
        with self.lock:
            self.facts: Dict[str, Fact] = {}
            self.events: List[dict] = []
            self.raw_log: List[dict] = []  # what a naive append-only memory would store
            self._ids = itertools.count(1)
            self._seq = itertools.count(1)

    @staticmethod
    def trust(source: str) -> float:
        return SOURCE_TRUST.get(norm(source).replace(" ", "-"), DEFAULT_TRUST)

    def _confidence(self, f: Fact) -> float:
        c = support(f.evidence)
        if f.status in (STALE, REJECTED):
            c *= 0.5
        return round(c, 3)

    def _refresh(self, f: Fact) -> None:
        f.confidence = self._confidence(f)

    def _emit(self, out: List[dict], action: str, f: Fact, reason: str, related: Optional[List[str]] = None,
              source: Optional[str] = None, judge: Optional[dict] = None) -> None:
        ev = {
            "seq": next(self._seq),
            "ts": datetime.now().isoformat(timespec="seconds"),
            "action": action,
            "fact_id": f.id,
            "label": f.label(),
            "subject": f.subject,
            "statement": f.statement,
            "source": source or (f.evidence[-1]["source"] if f.evidence else ""),
            "confidence": f.confidence,
            "related": related or [],
            "reason": reason,
            "judge": judge,
        }
        self.events.append(ev)
        out.append(ev)

    # ---------------------------------------------------------------- ingest
    def ingest(self, item: dict, source: str) -> List[dict]:
        """Resolve one structured fact against memory. Returns the events it caused."""
        with self.lock:
            return self._ingest(item, source)

    def _ingest(self, item: dict, source: str) -> List[dict]:
        out: List[dict] = []
        trust = self.trust(source)
        subj, pred, obj = item["subject"].strip(), item["predicate"].strip(), str(item["object"]).strip()
        ctx = norm(item.get("context")) or "general"
        vf = item.get("valid_from") or today()
        statement = item.get("statement") or f"{subj} {pred} {obj}"
        evidence = {"source": source, "trust": trust, "statement": statement,
                    "recorded_at": today(), "valid_from": vf}
        self.raw_log.append({"source": source, "text": statement, "valid_from": vf})

        cands = [f for f in self.facts.values()
                 if norm(f.subject) == norm(subj) and norm(f.predicate) == norm(pred) and f.status != REJECTED]
        same_ctx = [f for f in cands if f.context == ctx]

        # 1) DUPLICATE: same value, same context, and it holds at the claimed time.
        for f in same_ctx:
            if norm(f.object) == norm(obj) and f.valid_at(vf) and f.status in (CURRENT, STALE, HISTORICAL):
                before = f.confidence
                f.evidence.append(evidence)
                self._refresh(f)
                period = "current" if f.status == CURRENT else "historical"
                self._emit(out, "DUPLICATE", f,
                           f"Same claim as {f.id} ({period}) from another source ({source}, trust {trust:.2f}). "
                           f"Corroboration raises confidence {before:.2f} → {f.confidence:.2f}. No new memory created.",
                           [f.id], source)
                return out

        live = [f for f in same_ctx if f.status in (CURRENT, STALE) and norm(f.object) != norm(obj)]
        old_live = max(live, key=lambda f: f.valid_from) if live else None

        # 2) AMBIGUOUS WORDING: values overlap ("lead" vs "former lead", "3.12" vs "3.12.1"). Token rules are
        #    unreliable here, so Claude judges the relation. Clear-cut pairs never reach the LLM.
        relation, judge = None, None
        if (old_live is not None and vf >= old_live.valid_from and self.judge_relation
                and is_ambiguous(obj, old_live.object)):
            v = self.judge_relation(subj, pred, ctx, old_live.object, old_live.statement, obj, statement)
            if v:
                relation = v["relation"]
                rules_verdict = "MODIFY" if _refines(obj, old_live.object) else "CONFLICT"
                judge = {"by": "claude", "verdict": relation, "reasoning": v["reasoning"],
                         "rules_verdict": rules_verdict,
                         "agrees": (rules_verdict == "MODIFY") == (relation == "REFINES")
                                   and relation in ("REFINES", "CONTRADICTS")}
        if relation in ("SAME", "GENERALIZES") and old_live is not None:
            before = old_live.confidence
            old_live.evidence.append(evidence)
            self._refresh(old_live)
            kind = "the same fact as" if relation == "SAME" else "a less specific but consistent version of"
            self._emit(out, "DUPLICATE", old_live,
                       f"Claude judged '{obj}' {kind} {old_live.id} ('{old_live.object}'). Treated as corroboration: "
                       f"confidence {before:.2f} → {old_live.confidence:.2f}. No new memory created.",
                       [old_live.id], source, judge=judge)
            return out

        # 3) EVIDENCE ACCUMULATION: the same claim was rejected before -> add this support and re-evaluate.
        pending = [f for f in self.facts.values() if f.status == REJECTED and f.context == ctx
                   and norm(f.subject) == norm(subj) and norm(f.predicate) == norm(pred) and norm(f.object) == norm(obj)]
        if pending and old_live is not None and vf >= old_live.valid_from:
            p = pending[-1]
            p.evidence.append(evidence)
            sup = support(p.evidence)
            bar, reversion = self._override_bar(old_live, obj, same_ctx)
            srcs = ", ".join(sorted({e["source"] for e in p.evidence}))
            if sup >= bar:
                p.status, p.note = CURRENT, ""
                p.valid_from = min(e["valid_from"] for e in p.evidence)
                p.statement = statement
                return self._replace(old_live, p, out, judge=judge,
                                     why=f"Previously rejected claim {p.id} is now backed by independent sources "
                                         f"({srcs}): combined support {sup:.2f} ≥ required {bar:.2f}. Promoted.")
            self._refresh(p)
            self._emit(out, "REJECT", p,
                       f"Adds support to rejected claim {p.id} (sources: {srcs}; combined {sup:.2f}), still below the "
                       f"{bar:.2f} needed to override {old_live.id} ({old_live.label()})"
                       f"{' — reverting to a superseded value needs a source as strong as the one that changed it' if reversion else ''}.",
                       [old_live.id], source, judge=judge)
            return out

        new = Fact(id=f"F{next(self._ids)}", subject=subj, predicate=pred, object=obj, context=ctx,
                   valid_from=vf, valid_to=None, recorded_at=today(), status=CURRENT,
                   statement=statement, evidence=[evidence], requires=_clean_requires(item.get("requires")))
        self._refresh(new)

        if old_live is not None:
            old = old_live
            if vf < old.valid_from:
                # Describes an earlier period: it's history, not a conflict with the present.
                new.status, new.valid_to = HISTORICAL, old.valid_from
                self._add(new)
                self._emit(out, "COEXIST", new,
                           f"Claim dates to {vf}, before current memory {old.id} ({old.label()}, from {old.valid_from}). "
                           f"Stored as historically valid for [{vf} → {old.valid_from}); the current memory is unchanged.",
                           [old.id])
                return out
            if relation == "REFINES" or (relation is None and _refines(obj, old.object)):
                return self._modify(old, new, out, judge=judge)
            bar, reversion = self._override_bar(old, obj, same_ctx)
            if trust < bar:
                new.status = REJECTED
                new.links.append({"type": "contradicts", "target": old.id})
                old.links.append({"type": "contested_by", "target": new.id})
                new.note = f"Rejected: contradicts {old.id} which is better supported."
                self._add(new)
                why = (f"It re-asserts '{obj}', a value already superseded; reverting needs a source at least as "
                       f"trusted as the one that made the change ({bar:.2f}). '{source}' has {trust:.2f}."
                       if reversion and trust >= old.confidence - REJECT_MARGIN else
                       f"Source '{source}' has trust {trust:.2f}, below the {bar:.2f} needed to override it.")
                self._emit(out, "REJECT", new,
                           f"Contradicts {old.id} ({old.label()}, confidence {old.confidence:.2f}). {why} "
                           f"Kept for audit, excluded from answers; independent corroboration can still promote it.",
                           [old.id], judge=judge)
                return out
            return self._replace(old, new, out, judge=judge)

        other_ctx = [f for f in cands if f.status == CURRENT]
        self._add(new)
        link = self._link_requires(new)
        if other_ctx:
            for f in other_ctx:
                new.links.append({"type": "coexists_with", "target": f.id})
            ctxs = ", ".join(sorted({f.context for f in other_ctx}))
            self._emit(out, "COEXIST", new,
                       f"Same attribute as {', '.join(f.id for f in other_ctx)} but a different context "
                       f"('{ctx}' vs '{ctxs}'). Both are valid at once, so no conflict.",
                       [f.id for f in other_ctx])
        else:
            dep = f" Depends on {', '.join(new.depends_on)}." if new.depends_on else ""
            self._emit(out, "NEW", new, f"No existing memory for '{subj} · {pred}'. Stored as current "
                                        f"(source {source}, trust {trust:.2f}).{dep}")
        self._emit_link(out, new, link)
        return out

    def _add(self, f: Fact) -> None:
        self._refresh(f)
        self.facts[f.id] = f

    def _override_bar(self, old: Fact, new_obj: str, key_facts: List[Fact]):
        """Evidence needed to override `old`. Reverting to an already-superseded value is held to a higher bar:
        at least the trust of the source that introduced the current value (guards against stale docs)."""
        bar = old.confidence - REJECT_MARGIN
        reversion = any(f.status == HISTORICAL and norm(f.object) == norm(new_obj) for f in key_facts)
        if reversion and old.evidence:
            bar = max(bar, old.evidence[0]["trust"])
        return round(bar, 3), reversion

    def _replace(self, old: Fact, new: Fact, out: List[dict], why: str = "", judge: Optional[dict] = None) -> List[dict]:
        old.valid_to = new.valid_from
        old.status = HISTORICAL
        old.note = f"Superseded by {new.id} on {new.valid_from}."
        self._refresh(old)
        new.links.append({"type": "supersedes", "target": old.id})
        self._add(new)
        link = self._link_requires(new)
        self._emit(out, "REPLACE", new, (why + " " if why else "") +
                   f"Newer claim ({new.valid_from}) contradicts {old.id} ({old.label()}). Source '{new.evidence[0]['source']}' "
                   f"is credible (trust {new.evidence[0]['trust']:.2f}), so {old.id} is now historically valid "
                   f"[{old.valid_from} → {new.valid_from}) and {new.id} is current.",
                   [old.id], judge=judge)
        self._emit_link(out, new, link)
        self._cascade(old, new, out)
        return out

    def _modify(self, old: Fact, new: Fact, out: List[dict], judge: Optional[dict] = None) -> List[dict]:
        old.valid_to = new.valid_from
        old.status = REFINED
        old.note = f"Refined by {new.id}: same claim, more specific."
        self._refresh(old)
        new.links.append({"type": "refines", "target": old.id})
        new.evidence = old.evidence + new.evidence  # lineage keeps the earlier support
        new.depends_on = list(old.depends_on)
        self._add(new)
        for d in self.facts.values():  # dependents follow the refinement
            if old.id in d.depends_on and new.id not in d.depends_on:
                d.depends_on.append(new.id)
        self._emit(out, "MODIFY", new,
                   f"'{new.object}' refines {old.id} ('{old.object}'): same claim, more specific. "
                   f"Lineage and evidence carried over; confidence {new.confidence:.2f}.",
                   [old.id], judge=judge)
        return out

    def _requirement_met(self, dependent: Fact, req: dict, actual: Fact) -> Tuple[bool, Optional[dict]]:
        """Exact match passes. Otherwise ask Claude (ranges like '3.10 or later'); rules alone say not met."""
        if norm(req["object"]) == norm(actual.object):
            return True, None
        if self.judge_requirement:
            v = self.judge_requirement(f"{dependent.subject} {dependent.predicate.replace('_', ' ')} {dependent.object}",
                                       req["subject"], req["predicate"], req["object"], actual.object)
            if v:
                return v["satisfied"], {"by": "claude", "verdict": "SATISFIED" if v["satisfied"] else "NOT SATISFIED",
                                        "reasoning": v["reasoning"], "rules_verdict": "STALE",
                                        "agrees": not v["satisfied"]}
        return False, None

    def _link_requires(self, f: Fact) -> Optional[tuple]:
        """Attach f to the fact it requires. Returns an event to emit (after the caller's own event), if any."""
        req = f.requires
        if not req:
            return None
        matches = [g for g in self.facts.values() if g.id != f.id and g.status == CURRENT
                   and norm(g.subject) == norm(req["subject"]) and norm(g.predicate) == norm(req["predicate"])]
        same = [g for g in matches if g.context == f.context] or matches
        if not same:
            return None
        g = same[0]
        f.depends_on.append(g.id)
        if not req.get("object"):
            return None
        met, judge = self._requirement_met(f, req, g)
        if met:
            if judge:
                return ("VERIFIED", f"Requires {req['predicate'].replace('_', ' ')} {req['object']}; {g.id} says "
                                    f"{g.object}. Claude judged the requirement satisfied (rules alone would flag it STALE).",
                        [g.id], judge)
            return None
        f.status = STALE
        f.note = f"Requires {req['predicate']} = {req['object']}, but {g.id} says {g.object}."
        self._refresh(f)
        return ("STALE", f.note, [g.id], judge)

    def _emit_link(self, out: List[dict], f: Fact, link: Optional[tuple]) -> None:
        if link:
            action, reason, related, judge = link
            self._emit(out, action, f, reason, related, judge=judge)

    def _cascade(self, old: Fact, new: Optional[Fact], out: List[dict]) -> None:
        for d in list(self.facts.values()):
            if old.id not in d.depends_on or d.status != CURRENT:
                continue
            req = d.requires or {}
            judge = None
            if new is not None and req.get("object"):
                met, judge = self._requirement_met(d, req, new)
                if met:
                    d.depends_on.append(new.id)  # still satisfied by the new value
                    if judge:
                        self._emit(out, "VERIFIED", d,
                                   f"Dependency check: {d.subject} requires {req['predicate'].replace('_', ' ')} "
                                   f"{req['object']}; {new.id} now says {new.object}. Claude judged it still satisfied, "
                                   f"so {d.id} stays valid. Rules alone would have flagged it STALE.",
                                   [old.id, new.id], judge=judge)
                    continue
            d.status = STALE
            cause = (f"{old.id} ({old.label()}) was superseded by {new.id} ({new.label()}) on {new.valid_from}"
                     if new else f"upstream {old.id} became stale")
            want = f" but it requires {req.get('predicate', '').replace('_', ' ')} = {req['object']}" if req.get("object") else ""
            d.note = f"Possibly invalid: {cause}{want}."
            self._refresh(d)
            if new:
                d.links.append({"type": "invalidated_by", "target": new.id})
            self._emit(out, "STALE", d, f"Dependency cascade: {d.note} Flagged for review.",
                       [old.id] + ([new.id] if new else []), judge=judge)
            self._cascade(d, None, out)

    # ----------------------------------------------------------------- reads
    def facts_at(self, as_of: Optional[str] = None, include_rejected: bool = False) -> List[Fact]:
        d = as_of or today()
        with self.lock:
            res = []
            for f in self.facts.values():
                if f.status == REJECTED:
                    if include_rejected:
                        res.append(f)
                    continue
                if f.valid_at(d):
                    res.append(f)
            return res

    def risks(self) -> List[Fact]:
        with self.lock:
            return [f for f in self.facts.values() if f.status == STALE]

    def graph(self, as_of: Optional[str] = None) -> dict:
        d = as_of or today()
        with self.lock:
            nodes, links, entities = [], [], {}
            for f in self.facts.values():
                ent = f"E:{norm(f.subject)}"
                entities.setdefault(ent, f.subject)
                fd = f.to_dict()
                fd.update({"id": f.id, "kind": "fact", "active": f.status != REJECTED and f.valid_at(d)})
                nodes.append(fd)
                links.append({"source": ent, "target": f.id, "type": "has"})
                for l in f.links:
                    if l["target"] in self.facts and l["type"] in ("supersedes", "refines", "contradicts", "coexists_with"):
                        links.append({"source": f.id, "target": l["target"], "type": l["type"]})
                for dep in f.depends_on:
                    if dep in self.facts:
                        links.append({"source": f.id, "target": dep, "type": "depends_on"})
            for ent, name in entities.items():
                nodes.append({"id": ent, "kind": "entity", "label": name, "active": True})
            return {"nodes": nodes, "links": links, "as_of": d}

    def timeline_bounds(self) -> dict:
        with self.lock:
            dates = [f.valid_from for f in self.facts.values()]
            return {"min": min(dates) if dates else today(), "max": today()}


def support(evidence: List[dict]) -> float:
    """Noisy-OR over *independent* sources: 1 - prod(1 - trust). Repeats from one source count once."""
    best: Dict[str, float] = {}
    for e in evidence:
        best[e["source"]] = max(best.get(e["source"], 0.0), e["trust"])
    p = 1.0
    for t in best.values():
        p *= 1.0 - t
    return 1.0 - p


def _tokens(s: str) -> set:
    return set(re.findall(r"[a-z0-9.]+", norm(s)))


def _refines(new_obj: str, old_obj: str) -> bool:
    """New value refines old if it keeps every token of the old value and adds more."""
    a, b = _tokens(old_obj), _tokens(new_obj)
    return bool(a) and a < b


def _clean_requires(r) -> Optional[dict]:
    if not r or not r.get("subject") or not r.get("predicate"):
        return None
    return {"subject": r["subject"], "predicate": r["predicate"], "object": r.get("object") or None}
