import { useEffect, useState } from 'react'
import { ACTION_COLOR } from './api'

type Sys = 'mesh' | 'lww' | 'maj'
type Trio = Record<Sys, number>
interface Row {
  n: number; subject: string; predicate: string; context: string; object: string; source: string
  valid_from: string; arrive: string; truth: boolean; tag: string; statement: string; action: string
  adopted_mesh: boolean; cascade: string[]
}
interface Bench {
  seeds: number; avg_statements: number; avg_false_claims: number; entities: number
  aggregate: Record<string, Trio>
  by_tag: Record<string, { correct: number; total: number; rate: number }>
  sample: { seed: number; rows: Row[]; failures: Row[]; actions: Record<string, number>; stale: { truth: string[]; flagged: string[] } }
}

const SYSTEMS: { key: Sys; name: string; color: string }[] = [
  { key: 'mesh', name: 'MemoryMesh', color: 'var(--s1)' },
  { key: 'lww', name: 'Naive · last-write-wins', color: 'var(--s2)' },
  { key: 'maj', name: 'Naive · majority vote', color: 'var(--s3)' },
]

const METRICS: { key: string; title: string; better: 'higher' | 'lower'; help: string }[] = [
  { key: 'current_accuracy', title: 'Current-state accuracy', better: 'higher', help: 'Is the answer to "what is X now?" correct? One question per entity attribute.' },
  { key: 'historical_accuracy', title: 'Time-travel accuracy', better: 'higher', help: '"What was X on date D?" asked at the midpoint of every true interval. Naive stores have no time axis.' },
  { key: 'contradiction_catch', title: 'Contradiction catch rate', better: 'higher', help: 'Share of false claims (stale echoes, wrong values, stale docs) that memory did NOT adopt.' },
  { key: 'stale_miss_rate', title: 'Stale-fact miss rate', better: 'lower', help: 'Share of dependent facts whose prerequisite changed but were not flagged STALE.' },
  { key: 'false_rejection', title: 'False rejection rate', better: 'lower', help: 'Share of real changes the system refused to adopt (the cost of being skeptical).' },
]

const pct = (v: number) => `${(v * 100).toFixed(0)}%`

export default function Benchmark() {
  const [data, setData] = useState<Bench | null>(null)
  const [seeds, setSeeds] = useState(30)
  const [loading, setLoading] = useState(false)
  const [tip, setTip] = useState<{ x: number; y: number; text: string } | null>(null)
  const [showTable, setShowTable] = useState(false)

  const load = async (n: number) => {
    setLoading(true)
    try { setData(await (await fetch(`/api/benchmark?seeds=${n}`)).json()) } finally { setLoading(false) }
  }
  useEffect(() => { load(30) }, [])

  if (!data) return <div className="card pad">{loading ? 'Running benchmark…' : 'No data'}</div>
  const a = data.aggregate
  const cur = a.current_accuracy

  return (
    <div className="bench viz-root" onMouseLeave={() => setTip(null)}>
      <div className="card hero">
        <div className="hero-num">
          <span className="big-num">{pct(cur.mesh)}</span>
          <span className="vs">vs</span>
          <span className="big-num dim">{pct(Math.max(cur.lww, cur.maj))}</span>
        </div>
        <div>
          <h2 className="hero-title">MemoryMesh {pct(cur.mesh)} vs naive memory {pct(Math.max(cur.lww, cur.maj))} on current-state questions</h2>
          <p className="muted">
            {data.seeds} randomized runs · ~{data.avg_statements} statements per run across {data.entities} entities ·
            ~{data.avg_false_claims} deliberately false claims per run (stale echoes, wrong values, outdated docs) ·
            ground truth comes from the generator's world model, never from the engine.
          </p>
        </div>
        <div className="hero-controls">
          <label className="muted">Runs</label>
          <select value={seeds} onChange={e => { const n = Number(e.target.value); setSeeds(n); load(n) }}>
            {[10, 30, 100].map(n => <option key={n} value={n}>{n}</option>)}
          </select>
        </div>
      </div>

      <div className="legend-row">
        {SYSTEMS.map(s => <span key={s.key}><i style={{ background: s.color }} />{s.name}</span>)}
      </div>

      <div className="metric-grid">
        {METRICS.map(m => (
          <div key={m.key} className="card metric">
            <div className="metric-head">
              <h3>{m.title}</h3>
              <span className="muted">{m.better === 'higher' ? '↑ higher is better' : '↓ lower is better'}</span>
            </div>
            <p className="muted metric-help">{m.help}</p>
            {SYSTEMS.map(s => {
              const v = a[m.key][s.key]
              return (
                <div key={s.key} className="bar-row"
                  onMouseMove={e => setTip({ x: e.clientX, y: e.clientY, text: `${s.name} · ${m.title}: ${(v * 100).toFixed(1)}% (mean of ${data.seeds} runs)` })}
                  onMouseLeave={() => setTip(null)}>
                  <span className="bar-name">{s.name}</span>
                  <div className="bar-track"><div className="bar-fill" style={{ width: `${Math.max(v * 100, 0.6)}%`, background: s.color }} /></div>
                  <span className="bar-val">{pct(v)}</span>
                </div>
              )
            })}
          </div>
        ))}
        <div className="card metric">
          <div className="metric-head"><h3>Where MemoryMesh still fails</h3><span className="muted">by case type</span></div>
          <p className="muted metric-help">Share of statements where memory's belief matches the truth. Hard cases are included on purpose.</p>
          <table className="tag-table">
            <tbody>
              {Object.entries(data.by_tag).sort((x, y) => x[1].rate - y[1].rate).map(([t, v]) => (
                <tr key={t} className={t.startsWith('hard') ? 'hard' : ''}>
                  <td>{t}</td><td className="num">{v.correct}/{v.total}</td><td className="num"><b>{pct(v.rate)}</b></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div className="card">
        <div className="card-head">
          <h2>Sample run (seed {data.sample.seed}): every decision</h2>
          <button className="small" onClick={() => setShowTable(s => !s)}>{showTable ? 'Hide' : `Show ${data.sample.rows.length} statements`}</button>
        </div>
        <div className="chips">
          {Object.entries(data.sample.actions).map(([k, v]) => <span key={k} className="badge" style={{ background: ACTION_COLOR[k], marginRight: 6 }}>{k} {v}</span>)}
          <span className="muted" style={{ marginLeft: 8 }}>Stale truth: {data.sample.stale.truth.join(', ')} · flagged: {data.sample.stale.flagged.join(', ') || 'none'}</span>
        </div>
        {showTable && (
          <div className="table-wrap">
            <table className="rows">
              <thead><tr><th>#</th><th>Arrives</th><th>Statement</th><th>Source</th><th>Case</th><th>True?</th><th>Decision</th><th>Memory right?</th></tr></thead>
              <tbody>
                {data.sample.rows.map(r => {
                  const ok = r.tag === 'dependent' || r.truth === r.adopted_mesh
                  return (
                    <tr key={r.n} className={ok ? '' : 'fail'}>
                      <td className="num">{r.n}</td><td className="num">{r.arrive}{r.arrive !== r.valid_from ? <span className="muted"> (about {r.valid_from})</span> : null}</td>
                      <td>{r.statement}</td><td>{r.source}</td><td className="muted">{r.tag}</td>
                      <td>{r.truth ? 'true' : 'false'}</td>
                      <td><span className="badge" style={{ background: ACTION_COLOR[r.action] }}>{r.action}</span>{r.cascade.length ? <span className="muted"> +stale {r.cascade.join(',')}</span> : null}</td>
                      <td>{ok ? '✓' : '✗ wrong'}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
      {tip && <div className="tooltip" style={{ left: tip.x + 12, top: tip.y + 12 }}>{tip.text}</div>}
    </div>
  )
}
