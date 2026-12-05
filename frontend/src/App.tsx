import { useCallback, useEffect, useMemo, useState } from 'react'
import GraphView from './GraphView'
import Benchmark from './Benchmark'
import Why from './Why'
import JudgeNote from './JudgeNote'
import {
  ACTION_COLOR, STATUS_COLOR, api,
  type AppState, type DemoInfo, type Fact, type MemEvent, type QueryResult,
} from './api'
import './App.css'

const DAY = 86400000
const toDay = (s: string) => Math.round(new Date(s + 'T00:00:00Z').getTime() / DAY)
const fromDay = (d: number) => new Date(d * DAY).toISOString().slice(0, 10)

export default function App() {
  const [state, setState] = useState<AppState | null>(null)
  const [demo, setDemo] = useState<DemoInfo | null>(null)
  const [llm, setLlm] = useState<{ enabled: boolean; model: string | null; reason: string | null } | null>(null)
  const [sources, setSources] = useState<Record<string, number>>({})
  const [suggested, setSuggested] = useState<{ q: string; as_of: string | null }[]>([])
  const [asOf, setAsOf] = useState<string | null>(null)
  const [highlight, setHighlight] = useState<Set<string>>(new Set())
  const [selected, setSelected] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [lastStep, setLastStep] = useState<{ title: string; expect: string } | null>(null)
  const [tab, setTabState] = useState<'demo' | 'bench'>(() => (window.location.hash === '#bench' ? 'bench' : 'demo'))
  const setTab = (t: 'demo' | 'bench') => { setTabState(t); window.history.replaceState(null, '', t === 'bench' ? '#bench' : '#') }
  const [whyIds, setWhyIds] = useState<string[] | null>(() => {
    const m = window.location.hash.match(/^#why=([\w,]+)$/)
    return m ? m[1].split(',') : null
  })

  useEffect(() => {
    api.status().then(s => { setLlm(s.llm); setDemo(s.demo); setSources(s.sources); setSuggested(s.suggested) }).catch(e => setError(String(e.message)))
    api.state().then(setState).catch(() => {})
  }, [])

  useEffect(() => {
    if (!state) return
    api.state(asOf).then(s => setState(prev => ({ ...(prev || s), graph: s.graph }))).catch(() => {})
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [asOf])

  const flash = (events: MemEvent[]) => {
    const ids = new Set<string>()
    events.forEach(e => { ids.add(e.fact_id); e.related.forEach(r => ids.add(r)) })
    setHighlight(ids)
    setTimeout(() => setHighlight(new Set()), 4000)
  }

  const run = useCallback(async <T,>(fn: () => Promise<T>) => {
    setBusy(true); setError(null)
    try { return await fn() } catch (e) { setError((e as Error).message) } finally { setBusy(false) }
  }, [])

  const nextStep = () => run(async () => {
    const r = await api.step()
    setState(r); setDemo(r.demo); setAsOf(null); flash(r.new_events)
    setLastStep(demo?.next ? { title: demo.next.title, expect: demo.next.expect } : null)
  })
  const runAll = () => run(async () => { const r = await api.runAll(); setState(r); setDemo(r.demo); setAsOf(null); setLastStep(null) })
  const reset = () => run(async () => { const r = await api.reset(); setState(r); setDemo(r.demo); setAsOf(null); setSelected(null); setLastStep(null) })

  const facts = useMemo(() => {
    const m = new Map<string, Fact>()
    state?.graph.nodes.forEach(n => { if (n.kind === 'fact') m.set(n.id, n as unknown as Fact) })
    return m
  }, [state])

  const counts = useMemo(() => {
    const c: Record<string, number> = {}
    facts.forEach(f => { c[f.status] = (c[f.status] || 0) + 1 })
    return c
  }, [facts])

  return (
    <div className="app">
      <header>
        <div className="brand">
          <div className="logo">◈</div>
          <div>
            <h1>MemoryMesh</h1>
            <p>Conflict-aware long-term memory: temporal validity · provenance · contradictions · dependencies</p>
          </div>
        </div>
        <nav className="tabs">
          <button className={tab === 'demo' ? 'active' : ''} onClick={() => setTab('demo')}>Live demo</button>
          <button className={tab === 'bench' ? 'active' : ''} onClick={() => setTab('bench')}>Benchmark</button>
        </nav>
        <div className="header-right">
          <span className={`pill ${llm?.enabled ? 'ok' : 'warn'}`} title={llm?.reason || ''}>
            {llm?.enabled ? `LLM · ${llm.model}` : 'LLM offline · rules engine only'}
          </span>
        </div>
      </header>

      {tab === 'bench' && <Benchmark />}
      {whyIds && <Why ids={whyIds} onClose={() => setWhyIds(null)} onSelect={id => { setWhyIds(null); setTab('demo'); setSelected(id) }} />}
      {tab === 'demo' && <>
      <section className="demo-bar">
        <div className="demo-progress">
          <span className="muted">Scenario</span>
          <div className="dots">
            {Array.from({ length: demo?.total || 0 }).map((_, i) => <span key={i} className={i < (demo?.step || 0) ? 'dot done' : 'dot'} />)}
          </div>
        </div>
        <div className="demo-next">
          {demo?.next ? (
            <>
              <span className="muted">Next · {demo.next.title}</span>
              <span className="quote">“{demo.next.text}”</span>
              <span className="src">{demo.next.source} · trust {(sources[demo.next.source] ?? 0.5).toFixed(2)}</span>
            </>
          ) : <span className="muted">Scenario complete. Try the questions below or add your own memories.</span>}
        </div>
        <div className="demo-buttons">
          <button className="primary" onClick={nextStep} disabled={busy || !demo?.next}>Next step ▸</button>
          <button onClick={runAll} disabled={busy || !demo?.next}>Run all</button>
          <button onClick={reset} disabled={busy}>Reset</button>
        </div>
      </section>

      {error && <div className="error" onClick={() => setError(null)}>{error}</div>}

      <main>
        <div className="left">
          <div className="card graph-card">
            <div className="card-head">
              <h2>Memory graph</h2>
              <div className="legend">
                {Object.entries(STATUS_COLOR).map(([k, v]) => (
                  <span key={k}><i style={{ background: v }} />{k.toLowerCase()} {counts[k] ? <b>{counts[k]}</b> : null}</span>
                ))}
              </div>
            </div>
            {state && <GraphView graph={state.graph} highlight={highlight} selected={selected} onSelect={setSelected} />}
            {state && <Timeline bounds={state.bounds} asOf={asOf} setAsOf={setAsOf} />}
            {lastStep && <div className="step-toast">Step “{lastStep.title}” · expected <b>{lastStep.expect}</b></div>}
            {selected && facts.get(selected) && <FactDrawer fact={facts.get(selected)!} all={facts} onClose={() => setSelected(null)} onSelect={setSelected} onWhy={id => setWhyIds([id])} />}
          </div>
          <QueryPanel suggested={suggested} asOf={asOf} setAsOf={setAsOf} onSelect={setSelected} onWhy={setWhyIds} />
        </div>
        <div className="right">
          <AddMemory sources={sources} llmOn={!!llm?.enabled} onDone={r => { setState(r); flash(r.new_events) }} run={run} busy={busy} />
          <div className="card feed">
            <div className="card-head"><h2>Decision feed</h2><span className="muted">{state?.events.length || 0} decisions</span></div>
            <div className="feed-list">
              {state?.events.length === 0 && <p className="muted pad">Every memory write shows up here with its decision and reason.</p>}
              {state?.events.map(e => <EventCard key={e.seq} e={e} onSelect={setSelected} fresh={highlight.has(e.fact_id)} />)}
            </div>
          </div>
        </div>
      </main>
      </>}
    </div>
  )
}

function Timeline({ bounds, asOf, setAsOf }: { bounds: { min: string; max: string }; asOf: string | null; setAsOf: (s: string | null) => void }) {
  const lo = toDay(bounds.min) - 10, hi = toDay(bounds.max)
  const val = asOf ? toDay(asOf) : hi
  return (
    <div className="timeline">
      <span className="muted">⏱ Time travel</span>
      <input type="range" min={lo} max={hi} value={val} onChange={e => {
        const d = Number(e.target.value); setAsOf(d >= hi ? null : fromDay(d))
      }} />
      <span className={`as-of ${asOf ? 'past' : ''}`}>{asOf ? `as of ${asOf}` : 'now'}</span>
      {asOf && <button className="small" onClick={() => setAsOf(null)}>Back to now</button>}
    </div>
  )
}

function EventCard({ e, onSelect, fresh }: { e: MemEvent; onSelect: (id: string) => void; fresh: boolean }) {
  return (
    <div className={`event ${fresh ? 'fresh' : ''}`} onClick={() => onSelect(e.fact_id)}>
      <div className="event-head">
        <span className="badge" style={{ background: ACTION_COLOR[e.action] }}>{e.action}</span>
        <span className="event-label">{e.fact_id} · {e.subject} · {e.label}</span>
        <span className="conf">{(e.confidence * 100).toFixed(0)}%</span>
      </div>
      <div className="event-stmt">“{e.statement}” <span className="src">— {e.source}</span></div>
      <div className="event-reason">{e.reason}</div>
      {e.judge && <JudgeNote judge={e.judge} />}
    </div>
  )
}

function FactDrawer({ fact, all, onClose, onSelect, onWhy }: { fact: Fact; all: Map<string, Fact>; onClose: () => void; onSelect: (id: string) => void; onWhy: (id: string) => void }) {
  const Ref = ({ id }: { id: string }) => <button className="chip" onClick={() => onSelect(id)}>{id} · {all.get(id)?.label}</button>
  return (
    <div className="drawer">
      <div className="drawer-head">
        <span className="badge" style={{ background: STATUS_COLOR[fact.status] }}>{fact.status}</span>
        <h3>{fact.id} · {fact.subject}</h3>
        <button className="small why-btn" onClick={() => onWhy(fact.id)}>Why?</button>
        <button className="small" onClick={onClose}>✕</button>
      </div>
      <div className="big">{fact.label}</div>
      <dl>
        <dt>Valid (world time)</dt><dd>{fact.valid_from} → {fact.valid_to || 'now'}</dd>
        <dt>Recorded (system time)</dt><dd>{fact.recorded_at}</dd>
        <dt>Context</dt><dd>{fact.context}</dd>
        <dt>Confidence</dt><dd><div className="bar"><div style={{ width: `${fact.confidence * 100}%`, background: STATUS_COLOR[fact.status] }} /></div>{(fact.confidence * 100).toFixed(0)}%</dd>
      </dl>
      {fact.note && <div className="note">{fact.note}</div>}
      {fact.depends_on.length > 0 && <div className="sect"><h4>Depends on</h4>{fact.depends_on.map(d => <Ref key={d} id={d} />)}</div>}
      {fact.links.length > 0 && <div className="sect"><h4>Relations</h4>{fact.links.map((l, i) => <div key={i} className="rel"><span className="muted">{l.type.replace('_', ' ')}</span> <Ref id={l.target} /></div>)}</div>}
      <div className="sect">
        <h4>Provenance ({fact.evidence.length} source{fact.evidence.length > 1 ? 's' : ''})</h4>
        {fact.evidence.map((e, i) => (
          <div key={i} className="evidence">
            <div><b>{e.source}</b> <span className="muted">trust {e.trust.toFixed(2)} · claims from {e.valid_from}</span></div>
            <div className="quote">“{e.statement}”</div>
          </div>
        ))}
      </div>
    </div>
  )
}

function QueryPanel({ suggested, asOf, setAsOf, onSelect, onWhy }: { suggested: { q: string; as_of: string | null }[]; asOf: string | null; setAsOf: (s: string | null) => void; onSelect: (id: string) => void; onWhy: (ids: string[]) => void }) {
  const [q, setQ] = useState('')
  const [res, setRes] = useState<QueryResult | null>(null)
  const [loading, setLoading] = useState(false)
  const ask = async (question: string, when: string | null) => {
    if (!question.trim()) return
    setQ(question); setLoading(true)
    try { setRes(await api.query(question, when)) } finally { setLoading(false) }
  }
  return (
    <div className="card query">
      <div className="card-head"><h2>Ask memory</h2><span className="muted">{asOf ? `answering as of ${asOf}` : 'answering as of now'}</span></div>
      <form onSubmit={e => { e.preventDefault(); ask(q, asOf) }} className="ask">
        <input value={q} onChange={e => setQ(e.target.value)} placeholder="e.g. What Python version does Server A run?" />
        <button className="primary" disabled={loading}>{loading ? '…' : 'Ask'}</button>
      </form>
      <div className="chips">
        {suggested.map(s => (
          <button key={s.q + s.as_of} className="chip" onClick={() => { setAsOf(s.as_of); ask(s.q, s.as_of) }}>
            {s.q}{s.as_of ? ` (as of ${s.as_of})` : ''}
          </button>
        ))}
      </div>
      {res && (
        <div className="compare">
          <div className="answer good">
            <h4>MemoryMesh <span className="muted">{res.llm ? 'LLM + graph' : 'graph'} · as of {res.as_of}</span>
              {(res.cited.length > 0 || res.risks.length > 0) && <button className="small why-btn" onClick={() => onWhy([...res.cited.map(f => f.id), ...res.risks.map(f => f.id)].filter((v, i, a) => a.indexOf(v) === i))}>Why?</button>}
            </h4>
            <p>{res.answer}</p>
            <div className="chips">{res.cited.map(f => <button key={f.id} className="chip" onClick={() => onSelect(f.id)} style={{ borderColor: STATUS_COLOR[f.status] }}>{f.id} · {f.label} · {(f.confidence * 100).toFixed(0)}%</button>)}</div>
            {res.risks.length > 0 && <div className="risk">⚠ {res.risks.map(r => `${r.id} ${r.subject}: ${r.note}`).join(' ')}</div>}
          </div>
          <div className="answer bad">
            <h4>Naive append-only memory <span className="muted">store → retrieve → generate</span></h4>
            <p>{res.baseline.answer}</p>
            <ul>{res.baseline.retrieved.map((r, i) => <li key={i}>“{r.text}” <span className="muted">({r.source})</span></li>)}</ul>
          </div>
        </div>
      )}
    </div>
  )
}

function AddMemory({ sources, llmOn, onDone, run, busy }: {
  sources: Record<string, number>; llmOn: boolean; busy: boolean
  onDone: (r: AppState & { new_events: MemEvent[] }) => void
  run: <T>(fn: () => Promise<T>) => Promise<T | undefined>
}) {
  const [text, setText] = useState('')
  const [source, setSource] = useState('slack')
  const [date, setDate] = useState('')
  return (
    <div className="card add">
      <div className="card-head"><h2>Add a memory</h2><span className="muted">{llmOn ? 'free text → facts via Claude' : 'needs LLM'}</span></div>
      <textarea value={text} onChange={e => setText(e.target.value)} rows={2} placeholder="e.g. Server A was rolled back to Python 3.11 last week" />
      <div className="row">
        <select value={source} onChange={e => setSource(e.target.value)}>
          {Object.entries(sources).map(([k, v]) => <option key={k} value={k}>{k} (trust {v.toFixed(2)})</option>)}
        </select>
        <input type="date" value={date} onChange={e => setDate(e.target.value)} title="Statement date (optional)" />
        <button className="primary" disabled={busy || !text.trim() || !llmOn}
          onClick={() => run(async () => { const r = await api.ingest(text, source, date); onDone(r); setText('') })}>Ingest</button>
      </div>
    </div>
  )
}
