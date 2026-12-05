"""Synthetic benchmark: MemoryMesh vs naive append-only memory on a stream of conflicting statements.

A ground-truth WORLD (values over time, per entity/attribute/context) generates a statement stream with:
  - primary observations of each value (credible source)
  - corroborations (mixed sources)
  - stale echoes: low-trust sources repeating an old value after it changed         (false claims)
  - random wrong values from hearsay                                               (false claims)
  - late historical claims: true statements about an earlier period, arriving late (true claims)
  - HARD: stale documentation, a *credible* source repeating an old value          (false, hard)
  - HARD: under-reported change, a real change seen only on low-trust Slack         (true, hard)
  - dependent facts that require a specific upstream value

Ground truth comes from WORLD alone, never from the engine. Baselines get the same structured triples
(they are even given context), but no notion of time, trust or dependencies:
  - last-write-wins (LWW): answer = most recently ingested value for the key
  - majority vote:         answer = most frequently stated value for the key
"""
from __future__ import annotations

import random
import re
from collections import Counter, defaultdict
from datetime import date, timedelta
from typing import Dict, List, Optional, Tuple

from .engine import CURRENT, REJECTED, STALE, MemoryMesh, norm

NOW = "2026-12-01"

# (subject, predicate, context, [(value, valid_from), ...], kind)
WORLD = [
    ("Server A", "python_version", "prod", [("3.10", "2026-01-10"), ("3.12", "2026-06-01")], "infra"),
    ("Server A", "python_version", "staging", [("3.11", "2026-03-01")], "infra"),
    ("Server B", "os_version", "prod", [("ubuntu 20.04", "2026-01-05"), ("ubuntu 22.04", "2026-04-10"),
                                        ("ubuntu 24.04", "2026-10-02")], "infra"),
    ("Payments API", "owner_team", "general", [("payments core", "2026-01-15"), ("fintech platform", "2026-07-01")], "org"),
    ("Postgres DB", "major_version", "prod", [("14", "2026-01-20"), ("16", "2026-05-15")], "infra"),
    ("Postgres DB", "region", "prod", [("us-east-1", "2026-01-20")], "infra"),
    ("Alice", "role", "general", [("infra team lead", "2026-02-01"), ("infra team lead eu region", "2026-09-01")], "people"),
    ("Bob", "office", "general", [("london", "2026-01-01"), ("berlin", "2026-08-15")], "people"),
]
WRONG = {"python_version": ["3.9", "3.8"], "os_version": ["debian 12", "centos 7"], "owner_team": ["growth"],
         "major_version": ["13", "15"], "region": ["eu-west-1"], "role": ["sre"], "office": ["paris", "remote"]}

# (subject, predicate, value, context, valid_from, requires=(subject, predicate, value))
DEPENDENTS = [
    ("Lib X", "deployed_version", "1.4", "prod", "2026-02-02", ("Server A", "python_version", "3.10")),
    ("Service Y", "deployed_version", "2.3", "prod", "2026-05-01", ("Server B", "os_version", "ubuntu 22.04")),
    ("Report Job", "schedule", "nightly", "prod", "2026-02-10", ("Postgres DB", "major_version", "14")),
    ("Billing Cron", "schedule", "hourly", "prod", "2026-03-01", ("Postgres DB", "region", "us-east-1")),
    ("Pager Rotation", "escalation", "alice", "general", "2026-03-01", ("Alice", "role", "infra team lead")),
]

PRIMARY = {"infra": ["changelog", "infra-wiki"], "org": ["changelog"], "people": ["hr-system"]}
CORROB = ["slack", "infra-wiki", "user", "slack"]
NOISE = ["email", "hearsay"]

P_STALE_ECHO, P_WRONG, P_LATE_HIST, P_STALE_DOC, P_UNDER_REPORTED = 0.8, 0.35, 0.5, 0.15, 0.15

Key = Tuple[str, str, str]


def _d(s: str) -> date:
    return date.fromisoformat(s)


def _between(rng: random.Random, a: str, b: str) -> str:
    da, db = _d(a), _d(b)
    span = max((db - da).days - 1, 0)
    return (da + timedelta(days=rng.randint(0, span))).isoformat()


def _intervals(values: List[Tuple[str, str]]) -> List[Tuple[str, str, str]]:
    return [(v, s, values[i + 1][1] if i + 1 < len(values) else NOW) for i, (v, s) in enumerate(values)]


def _text(subj: str, pred: str, ctx: str, val: str) -> str:
    c = "" if ctx == "general" else f" ({ctx})"
    return f"{subj}{c} {pred.replace('_', ' ')} is {val}."


def truth_at(key: Key, d: str) -> Optional[str]:
    for subj, pred, ctx, values, _ in WORLD:
        if (subj, pred, ctx) == key:
            cur = None
            for v, s in values:
                if s <= d:
                    cur = v
            return cur
    return None


def _holds(required: str, actual: Optional[str]) -> bool:
    if actual is None:
        return False
    a, b = set(re.findall(r"[a-z0-9.]+", norm(required))), set(re.findall(r"[a-z0-9.]+", norm(actual)))
    return a <= b  # a refinement ("infra team lead eu region") still satisfies "infra team lead"


def generate(seed: int) -> List[dict]:
    rng = random.Random(seed)
    out: List[dict] = []

    def add(subj, pred, ctx, val, source, valid_from, truth, tag, arrive=None, requires=None):
        out.append({"subject": subj, "predicate": pred, "context": ctx, "object": val, "source": source,
                     "valid_from": valid_from, "arrive": arrive or valid_from, "truth": truth, "tag": tag,
                     "statement": _text(subj, pred, ctx, val), "requires": requires})

    for subj, pred, ctx, values, kind in WORLD:
        ivs = _intervals(values)
        for i, (v, s, e) in enumerate(ivs):
            under = i > 0 and rng.random() < P_UNDER_REPORTED
            add(subj, pred, ctx, v, "slack" if under else rng.choice(PRIMARY[kind]), s, True,
                "hard: under-reported change" if under else ("initial" if i == 0 else "update"))
            for _ in range(rng.randint(0, 2)):
                add(subj, pred, ctx, v, rng.choice(CORROB), _between(rng, s, e), True, "corroboration")
            if i > 0:
                old = ivs[i - 1][0]
                if rng.random() < P_STALE_ECHO:
                    add(subj, pred, ctx, old, rng.choice(NOISE), _between(rng, s, e), False, "stale echo")
                if rng.random() < P_STALE_DOC:
                    add(subj, pred, ctx, old, "infra-wiki", _between(rng, s, e), False, "hard: stale documentation")
                if rng.random() < P_LATE_HIST:
                    ps, pe = ivs[i - 1][1], ivs[i - 1][2]
                    add(subj, pred, ctx, old, rng.choice(CORROB), _between(rng, ps, pe), True,
                        "late historical claim", arrive=_between(rng, s, e))
        if rng.random() < P_WRONG:
            add(subj, pred, ctx, rng.choice(WRONG[pred]), rng.choice(NOISE), _between(rng, values[0][1], NOW),
                False, "wrong value")

    for subj, pred, val, ctx, vf, (rs, rp, rv) in DEPENDENTS:
        add(subj, pred, ctx, val, "infra-wiki", vf, True, "dependent",
            requires={"subject": rs, "predicate": rp, "object": rv})

    out.sort(key=lambda x: (x["arrive"], x["valid_from"]))
    for i, st in enumerate(out):
        st["n"] = i + 1
    return out


class Naive:
    """Append-only structured store, keyed by (subject, predicate, context). No time, trust or dependencies."""

    def __init__(self) -> None:
        self.log: Dict[Key, List[str]] = defaultdict(list)

    def add(self, st: dict) -> None:
        self.log[(st["subject"], st["predicate"], st["context"])].append(st["object"])

    def lww(self, key: Key) -> Optional[str]:
        vals = self.log.get(key)
        return vals[-1] if vals else None

    def majority(self, key: Key) -> Optional[str]:
        vals = self.log.get(key)
        if not vals:
            return None
        counts = Counter(vals)
        top = max(counts.values())
        return next(v for v in reversed(vals) if counts[v] == top)  # ties -> most recent


def mesh_value(mesh: MemoryMesh, key: Key, d: str) -> Optional[str]:
    facts = [f for f in mesh.facts_at(d) if (f.subject, f.predicate, f.context) == key]
    if not facts:
        return None
    return max(facts, key=lambda f: (f.confidence, f.valid_from)).object


def _eq(a: Optional[str], b: Optional[str]) -> bool:
    return a is not None and b is not None and norm(a) == norm(b)


def run_once(seed: int) -> dict:
    stream = generate(seed)
    mesh, naive = MemoryMesh(use_llm=False), Naive()
    rows = []
    for st in stream:
        key = (st["subject"], st["predicate"], st["context"])
        events = mesh.ingest({k: st[k] for k in ("subject", "predicate", "object", "context", "valid_from",
                                                 "statement", "requires")}, st["source"])
        naive.add(st)
        action = events[0]["action"] if events else "?"
        # "Adopted" = memory now believes the claim for the date it talks about (naive has no time axis).
        adopted_mesh = _eq(mesh_value(mesh, key, st["valid_from"]), st["object"])
        rows.append({**st, "requires": None, "action": action, "fact_id": events[0]["fact_id"] if events else None,
                     "cascade": [e["fact_id"] for e in events[1:] if e["action"] == "STALE"],
                     "adopted_mesh": adopted_mesh,
                     "adopted_lww": _eq(naive.lww(key), st["object"]),
                     "adopted_maj": _eq(naive.majority(key), st["object"])})

    # 1) Current-state accuracy (one question per WORLD key, as of NOW)
    cur = []
    for subj, pred, ctx, _, _ in WORLD:
        key = (subj, pred, ctx)
        t = truth_at(key, NOW)
        cur.append({"key": f"{subj} · {pred} [{ctx}]", "truth": t, "mesh": mesh_value(mesh, key, NOW),
                    "lww": naive.lww(key), "maj": naive.majority(key)})

    # 2) Historical (time-travel) accuracy: midpoint of every truth interval. Naive has no time axis.
    hist = []
    for subj, pred, ctx, values, _ in WORLD:
        key = (subj, pred, ctx)
        for v, s, e in _intervals(values):
            mid = (_d(s) + (_d(e) - _d(s)) / 2).isoformat()
            hist.append({"key": f"{subj} · {pred} [{ctx}]", "as_of": mid, "truth": v,
                         "mesh": mesh_value(mesh, key, mid), "lww": naive.lww(key), "maj": naive.majority(key)})

    # 3) Stale-fact detection: dependents whose requirement no longer holds now
    stale_truth = {s for s, _, _, _, _, (rs, rp, rv) in DEPENDENTS
                   if not _holds(rv, truth_at((rs, rp, "prod" if rs != "Alice" else "general"), NOW))}
    flagged = {f.subject for f in mesh.facts.values() if f.status == STALE}
    deps = {d[0] for d in DEPENDENTS}

    false_claims = [r for r in rows if not r["truth"]]
    true_changes = [r for r in rows if r["truth"] and r["tag"] in ("update", "hard: under-reported change")]

    def acc(items, who):
        return sum(_eq(i[who], i["truth"]) for i in items) / len(items)

    def caught(who):
        return sum(not r[f"adopted_{who}"] for r in false_claims) / len(false_claims) if false_claims else 1.0

    def false_rej(who):  # real changes the system refused to adopt
        return sum(not r[f"adopted_{who}"] for r in true_changes) / len(true_changes) if true_changes else 0.0

    return {
        "seed": seed,
        "n_statements": len(stream),
        "n_false": len(false_claims),
        "metrics": {
            "current_accuracy": {w: acc(cur, w) for w in ("mesh", "lww", "maj")},
            "historical_accuracy": {w: acc(hist, w) for w in ("mesh", "lww", "maj")},
            "stale_miss_rate": {"mesh": len(stale_truth - flagged) / len(stale_truth), "lww": 1.0, "maj": 1.0},
            "stale_false_alarms": {"mesh": len((flagged & deps) - stale_truth), "lww": 0, "maj": 0},
            "contradiction_catch": {w: caught(w) for w in ("mesh", "lww", "maj")},
            "false_rejection": {w: false_rej(w) for w in ("mesh", "lww", "maj")},
        },
        "actions": dict(Counter(r["action"] for r in rows)),
        "rows": rows,
        "current": cur,
        "historical": hist,
        "stale": {"truth": sorted(stale_truth), "flagged": sorted(flagged & deps)},
    }


def run(seeds: int = 30, sample_seed: int = 7) -> dict:
    runs = [run_once(s) for s in range(1, seeds + 1)]
    names = runs[0]["metrics"].keys()
    agg = {m: {w: round(sum(r["metrics"][m][w] for r in runs) / len(runs), 4) for w in ("mesh", "lww", "maj")}
           for m in names}
    sample = run_once(sample_seed)
    failures = [r for r in sample["rows"] if r["truth"] != r["adopted_mesh"] and r["tag"] != "dependent"]
    by_tag: Dict[str, List[int]] = defaultdict(lambda: [0, 0])
    for r in (row for run_ in runs for row in run_["rows"]):
        if r["tag"] != "dependent":
            by_tag[r["tag"]][0] += int(r["truth"] == r["adopted_mesh"])
            by_tag[r["tag"]][1] += 1
    return {
        "seeds": seeds,
        "avg_statements": round(sum(r["n_statements"] for r in runs) / len(runs), 1),
        "avg_false_claims": round(sum(r["n_false"] for r in runs) / len(runs), 1),
        "entities": len({w[0] for w in WORLD} | {d[0] for d in DEPENDENTS}),
        "aggregate": agg,
        "by_tag": {t: {"correct": c, "total": n, "rate": round(c / n, 4)} for t, (c, n) in sorted(by_tag.items())},
        "per_seed_current": [{"seed": r["seed"], **r["metrics"]["current_accuracy"]} for r in runs],
        "sample": {**{k: sample[k] for k in ("seed", "rows", "current", "historical", "stale", "actions", "metrics")},
                   "failures": failures},
    }


if __name__ == "__main__":
    res = run()
    print(f"{res['seeds']} seeds · ~{res['avg_statements']} statements/run · ~{res['avg_false_claims']} false claims/run")
    for m, v in res["aggregate"].items():
        print(f"{m:22} mesh {v['mesh']:.3f}   lww {v['lww']:.3f}   majority {v['maj']:.3f}")
    print("sample actions:", res["sample"]["actions"])
    for t, v in res["by_tag"].items():
        print(f"  {t:30} {v['correct']:4}/{v['total']:<4} {v['rate']:.2f}")
    for f in res["sample"]["failures"]:
        print("FAIL", f["n"], f["tag"], f["source"], f["statement"], "->", f["action"])
