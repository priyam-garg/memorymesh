import { useEffect, useMemo, useRef, useState } from 'react'
import ForceGraph2D, { type ForceGraphMethods } from 'react-force-graph-2d'
import { LINK_COLOR, STATUS_COLOR, type GLink, type GNode, type Graph } from './api'

interface Props { graph: Graph; highlight: Set<string>; selected: string | null; onSelect: (id: string | null) => void }

export default function GraphView({ graph, highlight, selected, onSelect }: Props) {
  const wrap = useRef<HTMLDivElement>(null)
  const fg = useRef<ForceGraphMethods<GNode, GLink> | undefined>(undefined)
  const [size, setSize] = useState({ w: 600, h: 420 })
  const positions = useRef(new Map<string, { x?: number; y?: number; vx?: number; vy?: number }>())

  useEffect(() => {
    const el = wrap.current
    if (!el) return
    const ro = new ResizeObserver(() => setSize({ w: el.clientWidth, h: el.clientHeight }))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  // Keep node positions stable across refreshes so the graph doesn't jump.
  const data = useMemo(() => {
    const nodes = graph.nodes.map(n => ({ ...n, ...(positions.current.get(n.id) || {}) }))
    const links = graph.links.map(l => ({ ...l, source: typeof l.source === 'string' ? l.source : l.source.id, target: typeof l.target === 'string' ? l.target : l.target.id }))
    return { nodes, links }
  }, [graph])

  // Re-fit once the layout settles, but only when the node count changed (don't fight the user's zoom).
  const fittedFor = useRef(-1)
  const fit = () => {
    if (fittedFor.current !== data.nodes.length && data.nodes.length > 0) {
      fittedFor.current = data.nodes.length
      fg.current?.zoomToFit(500, 50)
    }
  }

  useEffect(() => {
    fg.current?.d3Force('charge')?.strength(-220)
    fg.current?.d3Force('link')?.distance((l: GLink) => (l.type === 'has' ? 55 : 85))
  }, [])

  return (
    <div ref={wrap} className="graph-wrap">
      {graph.nodes.length === 0 && <div className="graph-empty">Memory is empty. Press <b>Next step</b> to start the scenario.</div>}
      <ForceGraph2D<GNode, GLink>
        ref={fg}
        width={size.w}
        height={size.h}
        graphData={data}
        backgroundColor="rgba(0,0,0,0)"
        cooldownTicks={120}
        onEngineStop={fit}
        onEngineTick={() => data.nodes.forEach(n => positions.current.set(n.id, { x: n.x, y: n.y }))}
        onNodeClick={n => onSelect(n.kind === 'fact' ? n.id : null)}
        onBackgroundClick={() => onSelect(null)}
        linkColor={l => LINK_COLOR[l.type] || '#475569'}
        linkWidth={l => (l.type === 'has' ? 1 : 2)}
        linkLineDash={l => (l.type === 'depends_on' ? [4, 3] : l.type === 'contradicts' ? [2, 2] : null)}
        linkDirectionalArrowLength={l => (l.type === 'has' ? 0 : 5)}
        linkDirectionalArrowRelPos={0.9}
        linkDirectionalParticles={l => (l.type === 'supersedes' || l.type === 'depends_on' ? 2 : 0)}
        linkDirectionalParticleWidth={2}
        nodeCanvasObjectMode={() => 'replace'}
        nodeCanvasObject={(n, ctx, scale) => {
          const x = n.x ?? 0, y = n.y ?? 0
          const isEnt = n.kind === 'entity'
          const r = isEnt ? 9 : 6 + (n.confidence ?? 0.5) * 4
          const color = isEnt ? '#38bdf8' : STATUS_COLOR[n.status || 'CURRENT']
          ctx.globalAlpha = n.active ? 1 : 0.22
          if (highlight.has(n.id)) {
            const pulse = 4 + 3 * Math.abs(Math.sin(Date.now() / 250))
            ctx.beginPath(); ctx.arc(x, y, r + pulse, 0, 2 * Math.PI)
            ctx.fillStyle = color + '33'; ctx.fill()
          }
          ctx.beginPath(); ctx.arc(x, y, r, 0, 2 * Math.PI)
          ctx.fillStyle = isEnt ? '#0c4a6e' : color; ctx.fill()
          ctx.lineWidth = n.id === selected ? 3 / scale + 1 : 1.5
          ctx.strokeStyle = n.id === selected ? '#fff' : color; ctx.stroke()
          if (n.status === 'REJECTED' || n.status === 'STALE') {
            ctx.fillStyle = '#0b1020'; ctx.font = `bold ${r * 1.3}px sans-serif`
            ctx.textAlign = 'center'; ctx.textBaseline = 'middle'
            ctx.fillText(n.status === 'REJECTED' ? '×' : '!', x, y + 0.5)
          }
          const fs = Math.max(11 / scale, 3)
          ctx.font = `${isEnt ? 600 : 400} ${fs}px Inter, system-ui, sans-serif`
          ctx.textAlign = 'center'; ctx.textBaseline = 'top'
          ctx.fillStyle = isEnt ? '#e0f2fe' : '#cbd5e1'
          ctx.fillText(isEnt ? n.label : `${n.id} · ${n.label}`, x, y + r + 2)
          ctx.globalAlpha = 1
        }}
        nodePointerAreaPaint={(n, color, ctx) => {
          ctx.fillStyle = color; ctx.beginPath(); ctx.arc(n.x ?? 0, n.y ?? 0, 12, 0, 2 * Math.PI); ctx.fill()
        }}
        autoPauseRedraw={highlight.size === 0}
      />
    </div>
  )
}
