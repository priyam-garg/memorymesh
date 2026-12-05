export type Status = 'CURRENT' | 'HISTORICAL' | 'STALE' | 'REJECTED' | 'REFINED'

export interface Evidence { source: string; trust: number; statement: string; recorded_at: string; valid_from: string }

export interface Fact {
  id: string; subject: string; predicate: string; object: string; context: string
  valid_from: string; valid_to: string | null; recorded_at: string; status: Status
  statement: string; evidence: Evidence[]; requires: { subject: string; predicate: string; object: string | null } | null
  depends_on: string[]; links: { type: string; target: string }[]; note: string; confidence: number; label: string
}

export interface GNode extends Partial<Fact> { id: string; kind: 'fact' | 'entity'; label: string; active: boolean; x?: number; y?: number }
export interface GLink { source: string | GNode; target: string | GNode; type: string }
export interface Graph { nodes: GNode[]; links: GLink[]; as_of: string }

export interface MemEvent {
  seq: number; ts: string; action: string; fact_id: string; label: string; subject: string
  statement: string; source: string; confidence: number; related: string[]; reason: string
  judge?: Judge | null
}

export interface Judge { by: 'claude'; verdict: string; reasoning: string; rules_verdict: string; agrees: boolean }

export interface DemoInfo { step: number; total: number; next: { title: string; text: string; source: string; expect: string } | null }

export interface AppState { graph: Graph; events: MemEvent[]; bounds: { min: string; max: string } }

export interface QueryResult {
  as_of: string; answer: string; cited: Fact[]; risks: Fact[]; llm: boolean
  provenance: { fact: string; sources: Evidence[] }[]
  baseline: { answer: string; retrieved: { source: string; text: string }[]; llm: boolean }
}

async function req<T>(path: string, body?: unknown): Promise<T> {
  const r = await fetch(path, body === undefined ? undefined : {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
  })
  if (!r.ok) {
    const e = await r.json().catch(() => ({}))
    throw new Error(e.detail || `${r.status} ${r.statusText}`)
  }
  return r.json()
}

export const api = {
  status: () => req<{ llm: { enabled: boolean; model: string | null; reason: string | null }; sources: Record<string, number>; demo: DemoInfo; suggested: { q: string; as_of: string | null }[] }>('/api/status'),
  state: (asOf?: string | null) => req<AppState>(`/api/state${asOf ? `?as_of=${asOf}` : ''}`),
  step: () => req<AppState & { new_events: MemEvent[]; demo: DemoInfo }>('/api/demo/step', {}),
  runAll: () => req<AppState & { demo: DemoInfo }>('/api/demo/run_all', {}),
  reset: () => req<AppState & { demo: DemoInfo }>('/api/demo/reset', {}),
  ingest: (text: string, source: string, statement_date: string) =>
    req<AppState & { new_events: MemEvent[] }>('/api/ingest', { text, source, statement_date }),
  query: (question: string, as_of: string | null) => req<QueryResult>('/api/query', { question, as_of }),
}

export const STATUS_COLOR: Record<string, string> = {
  CURRENT: '#22c55e', HISTORICAL: '#64748b', STALE: '#f59e0b', REJECTED: '#ef4444', REFINED: '#a78bfa',
}

export const ACTION_COLOR: Record<string, string> = {
  NEW: '#38bdf8', DUPLICATE: '#2dd4bf', REPLACE: '#fb923c', MODIFY: '#a78bfa',
  COEXIST: '#22d3ee', REJECT: '#ef4444', STALE: '#f59e0b', VERIFIED: '#4ade80',
}

export const LINK_COLOR: Record<string, string> = {
  has: 'rgba(148,163,184,0.35)', supersedes: '#fb923c', refines: '#a78bfa', contradicts: '#ef4444',
  coexists_with: '#22d3ee', depends_on: '#f59e0b',
}
