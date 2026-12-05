"""MemoryMesh HTTP API. Run: uvicorn api:app --reload --port 8000 (from backend/)."""
from __future__ import annotations

from typing import List, Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from memorymesh import benchmark, demo, explain, extractor, llm
from memorymesh.engine import SOURCE_TRUST, MemoryMesh
from memorymesh.query import answer

app = FastAPI(title="MemoryMesh")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

mesh = MemoryMesh()
demo_state = {"step": 0}


class IngestText(BaseModel):
    text: str
    source: str = "user"
    statement_date: str = ""


class IngestFact(BaseModel):
    subject: str
    predicate: str
    object: str
    context: str = "general"
    valid_from: Optional[str] = None
    statement: Optional[str] = None
    requires: Optional[dict] = None
    source: str = "user"


class Query(BaseModel):
    question: str
    as_of: Optional[str] = None


def _state() -> dict:
    return {"graph": mesh.graph(), "events": mesh.events[::-1], "bounds": mesh.timeline_bounds()}


@app.get("/api/status")
def status():
    return {"llm": llm.status(), "sources": SOURCE_TRUST, "demo": _demo_info(),
            "suggested": demo.SUGGESTED_QUESTIONS, "facts": len(mesh.facts)}


@app.get("/api/state")
def state(as_of: Optional[str] = None):
    s = _state()
    s["graph"] = mesh.graph(as_of)
    return s


@app.post("/api/ingest")
def ingest_text(body: IngestText):
    facts = extractor.extract(mesh, body.text, body.statement_date)
    if not facts:
        st = llm.status()
        msg = "No checkable facts found in that text." if st["enabled"] else \
            f"LLM unavailable ({st['reason']}), so free text can't be parsed. Use the structured form."
        raise HTTPException(422, msg)
    events: List[dict] = []
    for f in facts:
        events += mesh.ingest(f, body.source)
    return {"extracted": facts, "new_events": events, **_state()}


@app.post("/api/ingest/fact")
def ingest_fact(body: IngestFact):
    events = mesh.ingest(body.model_dump(exclude={"source"}), body.source)
    return {"new_events": events, **_state()}


@app.post("/api/query")
def query(body: Query):
    return answer(mesh, body.question, body.as_of or None)


@app.get("/api/why")
def why(ids: str):
    out = [explain.why(mesh, i.strip()) for i in ids.split(",") if i.strip()]
    return {"chains": [c for c in out if "error" not in c]}


_bench_cache: dict = {}


@app.get("/api/benchmark")
def run_benchmark(seeds: int = 30):
    seeds = max(1, min(seeds, 200))
    if seeds not in _bench_cache:
        _bench_cache[seeds] = benchmark.run(seeds=seeds)
    return _bench_cache[seeds]


def _demo_info() -> dict:
    i = demo_state["step"]
    nxt = demo.STEPS[i] if i < len(demo.STEPS) else None
    return {"step": i, "total": len(demo.STEPS),
            "next": {k: nxt[k] for k in ("title", "text", "source", "expect")} if nxt else None}


@app.post("/api/demo/reset")
def demo_reset():
    mesh.reset()
    demo_state["step"] = 0
    return {"demo": _demo_info(), **_state()}


@app.post("/api/demo/step")
def demo_step():
    i = demo_state["step"]
    if i >= len(demo.STEPS):
        raise HTTPException(400, "Demo finished. Reset to replay.")
    step = demo.STEPS[i]
    events: List[dict] = []
    for f in step["facts"]:
        events += mesh.ingest(f, step["source"])
    demo_state["step"] += 1
    return {"step": {k: step[k] for k in ("title", "text", "source", "expect")},
            "new_events": events, "demo": _demo_info(), **_state()}


@app.post("/api/demo/run_all")
def demo_run_all():
    while demo_state["step"] < len(demo.STEPS):
        demo_step()
    return {"demo": _demo_info(), **_state()}
