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


def test_every_step_takes_the_expected_action():
    m = MemoryMesh()
    actions = run(m)
    assert actions == [["NEW"], ["NEW"], ["DUPLICATE"], ["NEW"], ["REPLACE", "STALE"], ["REJECT"], ["COEXIST"], ["MODIFY"]]


def test_final_statuses_and_temporal_validity():
    m = MemoryMesh()
    run(m)
    f = m.facts
    assert f["F1"].status == HISTORICAL and f["F1"].valid_to == "2026-06-01"   # 3.10 historically valid
    assert f["F4"].status == CURRENT and f["F4"].object == "3.12"              # 3.12 currently valid
    assert f["F2"].status == STALE and "F1" in f["F2"].depends_on              # Lib X cascaded
    assert f["F5"].status == REJECTED                                          # weak email rejected
    assert f["F6"].status == CURRENT and f["F6"].context == "staging"          # coexists
    assert f["F3"].status == REFINED and f["F7"].status == CURRENT             # Alice refined
    assert len(f["F1"].evidence) == 2 and f["F1"].confidence > 0.9             # corroborated


def test_time_travel():
    m = MemoryMesh()
    run(m)
    may = {(x.subject, x.context): x.object for x in m.facts_at("2026-05-01") if x.predicate == "python_version"}
    now = {(x.subject, x.context): x.object for x in m.facts_at() if x.predicate == "python_version"}
    assert may == {("Server A", "prod"): "3.10"}
    assert now == {("Server A", "prod"): "3.12", ("Server A", "staging"): "3.11"}


def test_memory_beats_naive_baseline():
    m = MemoryMesh()
    run(m)
    res = answer(m, "What Python version does Server A run?")
    current_part = res["answer"].split("at risk")[0]
    assert "3.12" in current_part and "3.10" not in current_part
    assert "3.10" in res["baseline"]["answer"] and "3.12" in res["baseline"]["answer"]  # naive is confused
    assert [r["id"] for r in res["risks"]] == ["F2"]


def test_reversion_guard_blocks_stale_docs():
    m = MemoryMesh()
    base = {"subject": "Server B", "predicate": "os", "context": "prod"}
    m.ingest({**base, "object": "20.04", "valid_from": "2026-01-01"}, "infra-wiki")
    m.ingest({**base, "object": "22.04", "valid_from": "2026-04-01"}, "changelog")
    ev = m.ingest({**base, "object": "20.04", "valid_from": "2026-05-01"}, "infra-wiki")  # stale page
    assert ev[0]["action"] == "REJECT" and "superseded" in ev[0]["reason"]


def test_rejected_claim_promoted_by_independent_corroboration():
    m = MemoryMesh()
    base = {"subject": "Bob", "predicate": "office", "context": "general"}
    m.ingest({**base, "object": "london", "valid_from": "2026-01-01"}, "hr-system")
    assert m.ingest({**base, "object": "berlin", "valid_from": "2026-08-15"}, "slack")[0]["action"] == "REJECT"
    assert m.ingest({**base, "object": "berlin", "valid_from": "2026-08-20"}, "slack")[0]["action"] == "REJECT"  # same source: no stacking
    ev = m.ingest({**base, "object": "berlin", "valid_from": "2026-08-25"}, "user")
    assert ev[0]["action"] == "REPLACE" and "Promoted" in ev[0]["reason"]
    now = [f for f in m.facts_at() if f.subject == "Bob"]
    assert [f.object for f in now] == ["berlin"] and now[0].valid_from == "2026-08-15"


def test_benchmark_mesh_beats_baselines():
    from memorymesh.benchmark import run
    agg = run(seeds=10)["aggregate"]
    for metric in ("current_accuracy", "historical_accuracy", "contradiction_catch"):
        assert agg[metric]["mesh"] > max(agg[metric]["lww"], agg[metric]["maj"]) + 0.2
    assert agg["stale_miss_rate"]["mesh"] < 0.2
