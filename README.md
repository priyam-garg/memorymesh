# MemoryMesh: Conflict-Aware Long-Term AI Memory (SNH-AI-03)

Most AI memory systems store → retrieve → generate. When facts change, they keep both the old and new
versions and the model guesses which one is right. MemoryMesh **decides what to do** with every new
piece of information and **records why**.

| Decision | When | Example |
|---|---|---|
| **NEW** | Nothing comparable is known | "Server A runs Python 3.10" |
| **DUPLICATE** | Same claim, same context, same period | Slack repeats it, so confidence goes from 0.85 to 0.94 |
| **REPLACE** | A newer, credible claim contradicts the current one | Changelog: migrated to 3.12, so 3.10 becomes *historically valid* |
| **MODIFY** | A more specific version of the same claim | "infra lead" becomes "infra lead, EU region" |
| **COEXIST** | Different context, or an earlier period | Staging runs 3.11 while prod runs 3.12, both valid |
| **REJECT** | A newer claim from a source too weak to override | An email says "still 3.10" (trust 0.50) vs the changelog (0.95) |

When a memory is replaced, everything that **depends on** it is checked. Lib X v1.4 required
Python 3.10, so it is automatically flagged **STALE**.

## What it tracks
- **Temporal validity (bitemporal).** `valid_from`/`valid_to` record when a fact was true in the world.
  `recorded_at` records when we learned it. You can ask "What did Server A run in May?"
- **Provenance.** Every fact keeps the sources that support it, with their trust scores.
- **Confidence.** Combined across independent sources: `1 − ∏(1 − trust_i)`. It is halved when a fact is stale or rejected.
- **Contradictions.** Kept for audit as `contradicts` / `contested_by` links. Rejected claims are never used in answers.
- **Context.** prod and staging facts can both be true at once.
- **Dependencies.** Each fact can name what it `requires`, and a replacement updates everything that depends on it.

## Where Claude decides (and where rules don't)
Rules decide the clear cases instantly and for free. "3.10" vs "3.12" is obviously a conflict, so Claude
is never called. **Claude judges only when the wording is ambiguous**, which is exactly where string rules break:

| Case | Rules alone | Claude |
|---|---|---|
| "payments team lead" → "**former** payments team lead" | MODIFY ✗ | **CONTRADICTS** → REPLACE |
| "3.12" → "3.12.1" | conflict ✗ | **REFINES** → MODIFY |
| "ubuntu 22.04" vs "ubuntu 22.04 LTS" | refinement | **SAME** → corroborate |
| Lib Y "needs Python 3.10 **or later**", Server A moves to 3.12 | STALE ✗ | **SATISFIED** → VERIFIED |

Every Claude verdict appears in the decision feed and the Why chain with its reasoning, plus **what rules
alone would have said**. Verdicts are cached. Without credentials it falls back to the rules, and the
benchmark runs rules-only so it stays reproducible.

## Benchmark (open the **Benchmark** tab, or `http://localhost:5173/#bench`)
A seeded generator builds a ground-truth world (6 entities, 8 attributes that change over time, 5 dependent
facts). It emits about 49 statements per run, including about 10 deliberately false claims: stale echoes,
wrong values, and outdated documentation. It also includes changes reported only by low-trust sources and
late-arriving historical claims. Ground truth comes from the world model, never from the engine.
The baselines get the same structured triples (with context) but have no notion of time, trust or dependencies.

| Metric (mean of 30 runs) | MemoryMesh | Naive last-write-wins | Naive majority vote |
|---|---|---|---|
| Current-state accuracy ↑ | **90%** | 44% | 30% |
| Time-travel accuracy ↑ | **95%** | 49% | 52% |
| Contradiction catch rate ↑ | **89%** | 0% | 23% |
| Stale-fact miss rate ↓ | **4%** | 100% | 100% |
| False rejection rate ↓ | 9% | 0% | 75% |

Known weak spots (shown in the UI): a change reported only on Slack and never independently
corroborated (47% handled), and an outdated wiki page contradicting a change made by an equally
trusted source (61%). Run it yourself: `cd backend && ../.venv/bin/python -m memorymesh.benchmark`

**How the benchmark improved the engine:** the first run scored 85%. It exposed two failure modes,
which led to two general rules:
- **Reversion guard:** reverting to an already-superseded value needs a source at least as trusted as the one that made the change.
- **Evidence accumulation:** a rejected claim collects independent support and is promoted once it clears the bar.

## "Why?" (reasoning chain)
Every answer and every fact has a **Why?** button that shows the full chain: the lineage of
superseded values → each decision with its source and trust → the current state with its confidence formula
→ the downstream impact (for example, "Lib X is stale"). Deep link: `#why=F4`.

## Architecture
```
text ──► Claude extractor ──► structured fact ──► deterministic resolver ──► memory graph
         (canonicalises against                    (6-way decision +          (bitemporal,
          known entities)                           dependency cascade)        provenance)
question ──► time/context-aware retrieval ──► Claude answer with citations + risk warnings
```
The resolver uses rules on purpose: every decision can be reproduced and audited. Claude handles
the language at the edges. Without credentials, the scripted demo and graph answers still work.

## Run
```bash
./start.sh                       # backend :8000 + frontend :5173
# open http://localhost:5173
```
To enable Claude (free-text ingestion, natural-language answers), run `ant auth login`
or `export ANTHROPIC_API_KEY=...` before `./start.sh`.
Tests: `cd backend && ../.venv/bin/pytest -q tests`

## 3-minute demo script
1. **Next step** ×3: NEW, NEW (dependent), DUPLICATE. Point at the confidence rising.
2. **Next step** ×3: Alice, Bob, then the **migration**. REPLACE: 3.10 turns grey (historical) and Lib X turns amber (STALE). Lib Y "needs 3.10 or later", and Claude **verifies** it still works ("rules alone: STALE ✗").
2b. **Next step**: "Bob is now the *former* payments team lead." Rules would call it a refinement. Claude says CONTRADICTS, so it becomes REPLACE. Point at "rules alone would be wrong".
3. **Next step**: the weak email is REJECTED (red ×), with the reason in the feed.
4. **Next step** ×2: staging COEXISTS, and Alice's role is MODIFIED.
5. Ask **"What Python version does Server A run?"**. MemoryMesh says 3.12 and warns about Lib X. The naive memory returns 3.10 *and* 3.12.
6. Drag the **time-travel** slider to May. The graph rewinds and the same question answers 3.10.
7. Click **Why?** on the answer to show the full chain: infra-wiki → Slack corroboration → changelog REPLACE → Lib X STALE → email REJECT.
8. Switch to **Benchmark**: "90% vs 44% across 30 randomized runs". Then point at the "where it still fails" table, because honesty wins trust.
