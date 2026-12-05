import os
import sys

os.environ["MEMORYMESH_OFFLINE"] = "1"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from memorymesh.demo import STEPS  # noqa: E402
from memorymesh.engine import CURRENT, HISTORICAL, REFINED, REJECTED, STALE, MemoryMesh  # noqa: E402
from memorymesh.query import answer  # noqa: E402


def run(mesh, upto=None):
    log = []
    for step in STEPS[:upto]:
        for f in step["facts"]:
            log.append([e["action"] for e in mesh.ingest(f, step["source"])])
    return log


def by(m, subject, obj=None):
    hits = [f for f in m.facts.values() if f.subject == subject and (obj is None or f.object == obj)]
    assert len(hits) == 1, (subject, obj, hits)
    return hits[0]


def test_every_step_takes_the_expected_action_rules_only():
    m = MemoryMesh(use_llm=False)
    # Lib Y's range requirement and Bob's "former" role are exactly where rules alone go wrong.
    assert run(m) == [["NEW"], ["NEW"], ["NEW", "STALE"], ["DUPLICATE"], ["NEW"], ["NEW"], ["REPLACE", "STALE"],
                      ["MODIFY"], ["REJECT"], ["COEXIST"], ["MODIFY"]]


def test_final_statuses_and_temporal_validity():
    m = MemoryMesh(use_llm=False)
    run(m)
    py310 = [f for f in m.facts.values() if f.subject == "Server A" and f.object == "3.10"]
    old = next(f for f in py310 if f.status == HISTORICAL)
    assert old.valid_to == "2026-06-01"                                          # 3.10 historically valid
    assert [f.status for f in py310 if f is not old] == [REJECTED]               # weak email rejected
    assert by(m, "Server A", "3.12").status == CURRENT                           # 3.12 currently valid
    lib_x = by(m, "Lib X")
    assert lib_x.status == STALE and old.id in lib_x.depends_on                  # Lib X cascaded
    assert by(m, "Server A", "3.11").status == CURRENT                           # staging coexists
    assert by(m, "Alice", "infra team lead").status == REFINED                   # Alice refined
    assert len(old.evidence) == 2 and old.confidence > 0.9                       # corroborated


def test_time_travel():
    m = MemoryMesh(use_llm=False)
    run(m)
    may = {(x.subject, x.context): x.object for x in m.facts_at("2026-05-01") if x.predicate == "python_version"}
    now = {(x.subject, x.context): x.object for x in m.facts_at() if x.predicate == "python_version"}
    assert may == {("Server A", "prod"): "3.10"}
    assert now == {("Server A", "prod"): "3.12", ("Server A", "staging"): "3.11"}


def test_memory_beats_naive_baseline():
    m = MemoryMesh(use_llm=False)
    run(m)
    res = answer(m, "What Python version does Server A run?")
    current_part = res["answer"].split("at risk")[0]
    assert "3.12" in current_part and "3.10" not in current_part
    assert "3.10" in res["baseline"]["answer"] and "3.12" in res["baseline"]["answer"]  # naive is confused
    assert {r["subject"] for r in res["risks"]} == {"Lib X", "Lib Y"}  # rules-only: Lib Y's range looks stale


def test_reversion_guard_blocks_stale_docs():
    m = MemoryMesh(use_llm=False)
    base = {"subject": "Server B", "predicate": "os", "context": "prod"}
    m.ingest({**base, "object": "20.04", "valid_from": "2026-01-01"}, "infra-wiki")
    m.ingest({**base, "object": "22.04", "valid_from": "2026-04-01"}, "changelog")
    ev = m.ingest({**base, "object": "20.04", "valid_from": "2026-05-01"}, "infra-wiki")  # stale page
    assert ev[0]["action"] == "REJECT" and "superseded" in ev[0]["reason"]


def test_rejected_claim_promoted_by_independent_corroboration():
    m = MemoryMesh(use_llm=False)
    base = {"subject": "Bob", "predicate": "office", "context": "general"}
    m.ingest({**base, "object": "london", "valid_from": "2026-01-01"}, "hr-system")
    assert m.ingest({**base, "object": "berlin", "valid_from": "2026-08-15"}, "slack")[0]["action"] == "REJECT"
    assert m.ingest({**base, "object": "berlin", "valid_from": "2026-08-20"}, "slack")[0]["action"] == "REJECT"  # same source: no stacking
    ev = m.ingest({**base, "object": "berlin", "valid_from": "2026-08-25"}, "user")
    assert ev[0]["action"] == "REPLACE" and "Promoted" in ev[0]["reason"]
    now = [f for f in m.facts_at() if f.subject == "Bob"]
    assert [f.object for f in now] == ["berlin"] and now[0].valid_from == "2026-08-15"


def test_benchmark_mesh_beats_baselines():
    from memorymesh.benchmark import run as bench
    agg = bench(seeds=10)["aggregate"]
    for metric in ("current_accuracy", "historical_accuracy", "contradiction_catch"):
        assert agg[metric]["mesh"] > max(agg[metric]["lww"], agg[metric]["maj"]) + 0.2
    assert agg["stale_miss_rate"]["mesh"] < 0.2


# ---- Claude adjudication (fake judges: no network, deterministic) ----

class FakeJudge:
    def __init__(self, relations=None, requirements=None):
        self.relations, self.requirements, self.calls = relations or {}, requirements or {}, []

    def relation(self, subject, predicate, context, current, current_stmt, new, new_stmt):
        self.calls.append(("relation", current, new))
        r = self.relations.get((current, new))
        return {"relation": r, "reasoning": f"fake: {r}"} if r else None

    def requirement(self, dependent, rs, rp, required, actual):
        self.calls.append(("requirement", required, actual))
        v = self.requirements.get((required, actual))
        return None if v is None else {"satisfied": v, "reasoning": f"fake: {v}"}


def mesh_with(judge):
    m = MemoryMesh(use_llm=False)
    m.judge_relation, m.judge_requirement = judge.relation, judge.requirement
    return m


def test_claude_catches_former_trap():
    m = mesh_with(FakeJudge({("payments team lead", "former payments team lead"): "CONTRADICTS"}))
    m.ingest({"subject": "Bob", "predicate": "role", "object": "payments team lead", "valid_from": "2026-04-10"}, "hr-system")
    ev = m.ingest({"subject": "Bob", "predicate": "role", "object": "former payments team lead",
                   "valid_from": "2026-06-20"}, "hr-system")
    assert ev[0]["action"] == "REPLACE"
    j = ev[0]["judge"]
    assert j["verdict"] == "CONTRADICTS" and j["rules_verdict"] == "MODIFY" and j["agrees"] is False


def test_claude_refines_and_same():
    m = mesh_with(FakeJudge({("3.12", "3.12.1"): "REFINES", ("ubuntu 22.04", "ubuntu 22.04 lts"): "SAME"}))
    m.ingest({"subject": "S", "predicate": "py", "object": "3.12", "valid_from": "2026-01-01"}, "changelog")
    ev = m.ingest({"subject": "S", "predicate": "py", "object": "3.12.1", "valid_from": "2026-02-01"}, "changelog")
    assert ev[0]["action"] == "MODIFY" and ev[0]["judge"]["rules_verdict"] == "CONFLICT"
    m.ingest({"subject": "T", "predicate": "os", "object": "ubuntu 22.04", "valid_from": "2026-01-01"}, "changelog")
    ev = m.ingest({"subject": "T", "predicate": "os", "object": "ubuntu 22.04 lts", "valid_from": "2026-02-01"}, "slack")
    assert ev[0]["action"] == "DUPLICATE" and len(by(m, "T").evidence) == 2


def test_clear_conflicts_never_call_claude():
    j = FakeJudge()
    m = mesh_with(j)
    m.ingest({"subject": "S", "predicate": "py", "object": "3.10", "valid_from": "2026-01-01"}, "changelog")
    ev = m.ingest({"subject": "S", "predicate": "py", "object": "3.12", "valid_from": "2026-06-01"}, "changelog")
    assert ev[0]["action"] == "REPLACE"
    assert [c for c in j.calls if c[0] == "relation"] == []


def test_claude_verifies_range_dependency():
    j = FakeJudge(requirements={("3.10 or later", "3.10"): True, ("3.10 or later", "3.12"): True, ("3.10", "3.12"): False})
    m = mesh_with(j)
    py = {"subject": "Server A", "predicate": "python_version", "context": "prod"}
    m.ingest({**py, "object": "3.10", "valid_from": "2026-01-10"}, "infra-wiki")
    m.ingest({"subject": "Lib X", "predicate": "v", "object": "1.4", "context": "prod", "valid_from": "2026-02-01",
              "requires": {**py, "object": "3.10"}}, "infra-wiki")
    created = m.ingest({"subject": "Lib Y", "predicate": "v", "object": "2.0", "context": "prod",
                        "valid_from": "2026-02-02", "requires": {**py, "object": "3.10 or later"}}, "infra-wiki")
    assert [e["action"] for e in created] == ["NEW", "VERIFIED"]
    ev = m.ingest({**py, "object": "3.12", "valid_from": "2026-06-01"}, "changelog")
    acts = {(e["action"], e["subject"]) for e in ev}
    assert ("STALE", "Lib X") in acts and ("VERIFIED", "Lib Y") in acts
    assert by(m, "Lib Y").status == CURRENT and by(m, "Lib X").status == STALE


def test_judge_failure_falls_back_to_rules():
    m = mesh_with(FakeJudge())  # returns None for everything
    m.ingest({"subject": "Bob", "predicate": "role", "object": "payments team lead", "valid_from": "2026-04-10"}, "hr-system")
    ev = m.ingest({"subject": "Bob", "predicate": "role", "object": "former payments team lead",
                   "valid_from": "2026-06-20"}, "hr-system")
    assert ev[0]["action"] == "MODIFY" and ev[0]["judge"] is None
