import { useEffect, useState } from 'react'
import { ACTION_COLOR, STATUS_COLOR, type Fact, type Judge } from './api'
import JudgeNote from './JudgeNote'

interface Step {
  seq: number; action: string; fact_id: string; label: string; subject: string; source: string
  trust: number; statement: string; reason: string; confidence: number; on_path: boolean
  judge?: Judge | null
}
interface Chain {
  fact: Fact
  lineage: { id: string; label: string; status: string; valid_from: string; valid_to: string | null }[]
  steps: Step[]; sources: { source: string; trust: number }[]; formula: string
  dependents: { id: string; label: string; subject: string; status: string; note: string }[]
}

export default function Why({ ids, onClose, onSelect }: { ids: string[]; onClose: () => void; onSelect: (id: string) => void }) {
  const [chains, setChains] = useState<Chain[] | null>(null)
  useEffect(() => {
    fetch(`/api/why?ids=${ids.join(',')}`).then(r => r.json()).then(d => setChains(d.chains))
  }, [ids])

  return (
    <div className="why-overlay" onClick={onClose}>
      <div className="why" onClick={e => e.stopPropagation()}>
        <div className="drawer-head"><h3>Why does memory believe this?</h3><button className="small" onClick={onClose}>✕</button></div>
        {!chains && <p className="muted">Tracing…</p>}
        {chains?.map(c => (
          <div key={c.fact.id} className="chain">
            <div className="lineage">
              {c.lineage.map((l, i) => (
                <span key={l.id} className="lin">
                  {i > 0 && <span className="arrow">→</span>}
                  <button className="chip" style={{ borderColor: STATUS_COLOR[l.status] }} onClick={() => onSelect(l.id)}>
                    {l.id} · {l.label} <span className="muted">{l.valid_from} → {l.valid_to || 'now'}</span>
                  </button>
                </span>
              ))}
            </div>
            <ol className="steps">
              {c.steps.map(s => (
                <li key={s.seq} className={s.on_path ? '' : 'side'}>
                  <span className="step-dot" style={{ background: ACTION_COLOR[s.action] }} />
                  <div>
                    <div className="step-head">
                      <span className="badge" style={{ background: ACTION_COLOR[s.action] }}>{s.action}</span>
                      <b>{s.fact_id}</b> <span>{s.subject} · {s.label}</span>
                      <span className="src-chip">{s.source} · trust {s.trust.toFixed(2)}</span>
                    </div>
                    <div className="quote">“{s.statement}”</div>
                    <div className="event-reason">{s.reason}</div>
                    {s.judge && <JudgeNote judge={s.judge} />}
                  </div>
                </li>
              ))}
              <li className="final">
                <span className="step-dot" style={{ background: STATUS_COLOR[c.fact.status] }} />
                <div>
                  <div className="step-head">
                    <span className="badge" style={{ background: STATUS_COLOR[c.fact.status] }}>{c.fact.status}</span>
                    <b>{c.fact.id}</b> <span>{c.fact.subject} · {c.fact.label}</span>
                  </div>
                  <div className="event-reason">
                    Valid {c.fact.valid_from} → {c.fact.valid_to || 'now'} · confidence <code>{c.formula}</code>
                    {' '}· sources: {c.sources.map(s => `${s.source} (${s.trust.toFixed(2)})`).join(', ')}
                  </div>
                </div>
              </li>
              {c.dependents.map(d => (
                <li key={d.id} className="impact">
                  <span className="step-dot" style={{ background: STATUS_COLOR[d.status] }} />
                  <div>
                    <div className="step-head"><span className="badge" style={{ background: STATUS_COLOR[d.status] }}>{d.status === 'STALE' ? 'IMPACT' : 'DEPENDENT'}</span>
                      <b>{d.id}</b> <span>{d.subject} · {d.label}</span></div>
                    <div className="event-reason">{d.note || 'Depends on this memory and is still consistent with it.'}</div>
                  </div>
                </li>
              ))}
            </ol>
          </div>
        ))}
      </div>
    </div>
  )
}
