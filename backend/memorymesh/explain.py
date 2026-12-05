"""'Why?' — reconstruct the full reasoning chain behind a memory: sources → decisions → current state → impact."""
from __future__ import annotations

from typing import Dict, List

from .engine import MemoryMesh


def _lineage(mesh: MemoryMesh, fid: str) -> List[str]:
    """Oldest → newest chain of facts this one superseded or refined (plus anything that later superseded it)."""
    back, cur, seen = [], fid, set()
    while cur and cur not in seen:
        seen.add(cur)
        back.append(cur)
        f = mesh.facts[cur]
        prev = next((l["target"] for l in f.links if l["type"] in ("supersedes", "refines")), None)
        cur = prev if prev in mesh.facts else None
    chain = list(reversed(back))
    cur = fid
    while True:  # forward: was this fact itself superseded?
        nxt = next((g.id for g in mesh.facts.values() if g.id not in chain and any(
            l["type"] in ("supersedes", "refines") and l["target"] == cur for l in g.links)), None)
        if not nxt:
            break
        chain.append(nxt)
        cur = nxt
    return chain


def why(mesh: MemoryMesh, fid: str) -> dict:
    with mesh.lock:
        if fid not in mesh.facts:
            return {"error": f"unknown fact {fid}"}
        f = mesh.facts[fid]
        chain = _lineage(mesh, fid)
        ids = set(chain)
        steps = []
        for e in mesh.events:
            if e["fact_id"] in ids or ids & set(e["related"]):
                steps.append({
                    "seq": e["seq"], "action": e["action"], "fact_id": e["fact_id"], "label": e["label"],
                    "subject": e["subject"], "source": e["source"], "trust": mesh.trust(e["source"]),
                    "statement": e["statement"], "reason": e["reason"], "confidence": e["confidence"],
                    "on_path": e["fact_id"] in ids, "judge": e.get("judge"),
                })
        best: Dict[str, float] = {}
        for ev in f.evidence:
            best[ev["source"]] = max(best.get(ev["source"], 0.0), ev["trust"])
        terms = " · ".join(f"(1 − {t:.2f})" for t in best.values())
        penalty = " × 0.5 (stale/rejected)" if f.status in ("STALE", "REJECTED") else ""
        formula = f"1 − {terms}{penalty} = {f.confidence:.2f}" if len(best) > 1 or penalty else \
            f"single source {next(iter(best), '?')} → {f.confidence:.2f}"
        dependents = [{"id": d.id, "label": d.label(), "subject": d.subject, "status": d.status, "note": d.note}
                      for d in mesh.facts.values() if any(x in d.depends_on for x in ids) and d.id not in ids]
        return {
            "fact": f.to_dict(),
            "lineage": [{"id": i, "label": mesh.facts[i].label(), "status": mesh.facts[i].status,
                         "valid_from": mesh.facts[i].valid_from, "valid_to": mesh.facts[i].valid_to} for i in chain],
            "steps": steps,
            "sources": [{"source": s, "trust": t} for s, t in sorted(best.items(), key=lambda x: -x[1])],
            "formula": formula,
            "dependents": dependents,
        }
