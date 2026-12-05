"""Scripted scenario with deliberate conflicts. Each step carries pre-structured facts so the demo
runs identically with or without the LLM (no live-demo surprises)."""

PY = {"subject": "Server A", "predicate": "python_version"}

STEPS = [
    {"title": "Initial knowledge", "source": "infra-wiki", "expect": "NEW",
     "text": "Server A (prod) runs Python 3.10.",
     "facts": [{**PY, "object": "3.10", "context": "prod", "valid_from": "2026-01-10",
                "statement": "Server A (prod) runs Python 3.10."}]},
    {"title": "A dependent fact", "source": "infra-wiki", "expect": "NEW",
     "text": "Lib X v1.4 is deployed on Server A; it requires Python 3.10.",
     "facts": [{"subject": "Lib X", "predicate": "deployed_version", "object": "1.4", "context": "prod",
                "valid_from": "2026-02-02", "statement": "Lib X v1.4 is deployed on Server A (requires Python 3.10).",
                "requires": {**PY, "object": "3.10"}}]},
    {"title": "Same fact, second source", "source": "slack", "expect": "DUPLICATE",
     "text": "fyi server A is on python 3.10",
     "facts": [{**PY, "object": "3.10", "context": "prod", "valid_from": "2026-03-05",
                "statement": "fyi server A is on python 3.10"}]},
    {"title": "Alice joins", "source": "hr-system", "expect": "NEW",
     "text": "Alice is the infra team lead.",
     "facts": [{"subject": "Alice", "predicate": "role", "object": "infra team lead", "context": "general",
                "valid_from": "2026-04-01", "statement": "Alice is the infra team lead."}]},
    {"title": "Migration! (conflict)", "source": "changelog", "expect": "REPLACE + STALE cascade",
     "text": "Server A migrated to Python 3.12 on 2026-06-01.",
     "facts": [{**PY, "object": "3.12", "context": "prod", "valid_from": "2026-06-01",
                "statement": "Server A migrated to Python 3.12 on 2026-06-01."}]},
    {"title": "Weak contradicting claim", "source": "email", "expect": "REJECT",
     "text": "I think Server A is still on Python 3.10.",
     "facts": [{**PY, "object": "3.10", "context": "prod", "valid_from": "2026-07-20",
                "statement": "I think Server A is still on Python 3.10."}]},
    {"title": "Different context", "source": "infra-wiki", "expect": "COEXIST",
     "text": "Staging Server A runs Python 3.11.",
     "facts": [{**PY, "object": "3.11", "context": "staging", "valid_from": "2026-08-12",
                "statement": "Staging Server A runs Python 3.11."}]},
    {"title": "Refinement", "source": "hr-system", "expect": "MODIFY",
     "text": "Alice is the infra team lead for the EU region.",
     "facts": [{"subject": "Alice", "predicate": "role", "object": "infra team lead eu region", "context": "general",
                "valid_from": "2026-09-15", "statement": "Alice is the infra team lead for the EU region."}]},
]

SUGGESTED_QUESTIONS = [
    {"q": "What Python version does Server A run?", "as_of": None},
    {"q": "What Python version did Server A run?", "as_of": "2026-05-01"},
    {"q": "Is anything at risk or broken?", "as_of": None},
    {"q": "What is Alice's role?", "as_of": None},
]
