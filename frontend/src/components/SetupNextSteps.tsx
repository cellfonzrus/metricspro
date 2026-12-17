'use client'
// WHAT THIS NEW ITEM STILL NEEDS — one panel, rendered by every add-point in the platform.
//
// Owner 2026-12-17: "all new addtions should have a work flow assigned to … where ever we have any
// new item to be introduced the next logical step should be wired into it and a flow chart shown to
// tell the user what steps are required to complete the set up of that feature or kpi or import or
// employee or store etc".
//
// THE DEFECT THIS ENDS. Every add-point used to finish at a sentence — "✅ Carrier added." — and the
// person was alone with a thing that does not work yet. Fifteen screens, fifteen toasts, no next
// step anywhere. Wording them one page at a time is the patchwork the house rules forbid, so there
// is ONE panel and one registry (`core/item_setup_flow`, index §CORE-100) behind it: a page says WHICH
// KIND it just added and nothing else. It declares no step, no sentence and no order of its own, so
// a kind registered next month reaches every screen that adds it without a page edit.
//
// WHERE A GUIDED FLOW ALREADY EXISTS the panel hands over to it instead of competing with it: the
// employee and email-feed kinds name a flow in `core/workflow_index`, their steps are READ from that
// index, and the button opens the board ON the item just created. That is the owner's November
// complaint answered at the other end — a flow you are dropped into rather than one you must find.
//
// FAIL-SILENT, like every navigation aid here. No item, an unregistered kind, or a failed read
// renders nothing: the screen as it is today. A chart with the wrong steps on it would be worse than
// no chart, and an EMPTY chart is worst of all, because it reads as "fully set up".
import { useCallback, useEffect, useState } from 'react'
import Link from 'next/link'
import { api } from '@/lib/client'
import {
  boardHref, chart, chartLabel, summary, tone, worthShowing,
  type SetupPlan, type SetupStep,
} from '@/lib/item-setup-flow'

type Props = {
  /** The registry key of what was just added (`store`, `carrier`, `kpi_metric`, …). */
  kind: string
  /** The id the add-point knows the item by — the registry declares which column that is. */
  itemId: string
  /** Re-read when this changes, so saving a second thing refreshes the chart. */
  refreshKey?: string | number
  /** Hide the panel. The add-point owns this: the chart belongs to the thing just added. */
  onDismiss?: () => void
}

// Both themes, declared here because this is the only consumer of these tokens — and a CSS custom
// property defined nowhere kills the whole declaration it appears in rather than falling back.
const TOKENS = `
.isf-root { --isf-done:#16a34a; --isf-open:#d97706; --isf-progress:#2563eb;
            --isf-skipped:#6b7280; --isf-idle:#9ca3af; }
@media (prefers-color-scheme: dark) {
  .isf-root { --isf-done:#4ade80; --isf-open:#fbbf24; --isf-progress:#60a5fa;
              --isf-skipped:#9ca3af; --isf-idle:#6b7280; }
}
[data-theme="dark"] .isf-root { --isf-done:#4ade80; --isf-open:#fbbf24; --isf-progress:#60a5fa;
                                --isf-skipped:#9ca3af; --isf-idle:#6b7280; }
`

export default function SetupNextSteps({ kind, itemId, refreshKey, onDismiss }: Props) {
  // Held WITH the question it answers, so a panel never shows the previous item's chart while the
  // next one loads — the same shape WorkflowStepBar uses, for the same reason.
  const asked = `${kind}|${itemId}|${refreshKey ?? ''}`
  const [held, setHeld] = useState<{ asked: string; plan: SetupPlan | null } | null>(null)

  const load = useCallback(() => {
    if (!kind.trim() || !itemId.trim()) return undefined
    let live = true
    api(`/api/v1/core/item-setup?kind=${encodeURIComponent(kind)}&item_id=${encodeURIComponent(itemId)}`)
      .then((d: unknown) => { if (live) setHeld({ asked, plan: (d ?? null) as SetupPlan | null }) })
      .catch(() => { if (live) setHeld({ asked, plan: null }) })
    return () => { live = false }
  }, [kind, itemId, asked])

  useEffect(() => load(), [load])

  const plan = held?.asked === asked ? held.plan : null
  if (!worthShowing(plan)) return null
  const p = plan as SetupPlan

  const c = chart(p.steps, { perRow: 4 })
  const board = boardHref(p)

  return (
    <section className="isf-root" aria-label={`What ${p.item_label} still needs`} style={{
      marginTop: 18, padding: '14px 16px', border: '1px solid var(--border)', borderRadius: 10,
      background: 'var(--surface)', display: 'grid', gap: 12,
    }}>
      <style>{TOKENS}</style>

      <div style={{ display: 'flex', alignItems: 'baseline', gap: 10, flexWrap: 'wrap' }}>
        <span style={{
          fontSize: 11, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '.09em',
          color: 'var(--text3)',
        }}>
          Finish setting up {p.title.toLowerCase()} · {p.item_label}
        </span>
        <span style={{ fontSize: 12, color: 'var(--text3)', marginLeft: 'auto' }}>
          {p.required_done} of {p.required_total} required steps done
        </span>
        {onDismiss ? (
          <button type="button" onClick={onDismiss} className="btn btn-sm"
            style={{ fontSize: 11 }} aria-label="Hide these steps">✕</button>
        ) : null}
      </div>

      <div style={{ fontSize: 13, color: 'var(--text2)', lineHeight: 1.5 }}>{summary(p)}</div>

      {/* THE FLOW CHART. Hand-drawn SVG from the server's own step list — no chart library, no CDN,
          and every tone a theme token so it is legible on both themes. */}
      <div style={{ overflowX: 'auto', paddingBottom: 4 }}>
        <svg role="img" aria-label={chartLabel(p, c)}
          width={c.width} height={c.height} viewBox={`0 0 ${c.width} ${c.height}`}
          style={{ maxWidth: '100%', minWidth: Math.min(c.width, 320) }}>
          <defs>
            <marker id="isf-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6"
              markerHeight="6" orient="auto-start-reverse">
              <path d="M 0 0 L 10 5 L 0 10 z" fill="currentColor" />
            </marker>
          </defs>
          <g stroke="currentColor" strokeWidth="1.3" fill="none" opacity="0.45">
            {c.arrows.map(a => (
              <path key={`${a.from}-${a.to}`} d={a.d} markerEnd="url(#isf-arrow)"
                strokeDasharray={a.wrapped ? '4 3' : undefined} />
            ))}
          </g>
          {c.nodes.map((n, i) => {
            const step = p.steps.find(s => s.key === n.key) as SetupStep
            const col = tone(n.status)
            return (
              <g key={n.key}>
                <rect x={n.x} y={n.y} width={n.w} height={n.h} rx={6}
                  fill="var(--surface)" stroke={col} strokeWidth={p.resume === n.key ? 2.4 : 1.4} />
                <text x={n.x + 10} y={n.y + 19} fontSize="10" fontWeight="700" fill={col}>
                  {i + 1} · {step.label.toUpperCase()}
                </text>
                <text x={n.x + 10} y={n.y + 38} fontSize="12" fontWeight="600" fill="currentColor">
                  {n.title.length > 24 ? `${n.title.slice(0, 23)}…` : n.title}
                </text>
                <text x={n.x + 10} y={n.y + 55} fontSize="9.5" fill="currentColor" opacity="0.6">
                  {n.required ? 'required' : 'optional'}
                </text>
              </g>
            )
          })}
        </svg>
      </div>

      {/* The steps as text, because a drawing is not a door. Each open step links to the screen the
          registry declared for it — the place the work is really done, never a second copy of it. */}
      <ol style={{ display: 'grid', gap: 8, margin: 0, paddingLeft: 18, fontSize: 13 }}>
        {p.steps.map(s => (
          <li key={s.key} style={{ color: 'var(--text2)', lineHeight: 1.5 }}>
            <span style={{ fontWeight: 700, color: tone(s.status) }}>{s.label}</span>
            {' · '}
            {s.screen
              ? <Link href={s.screen} style={{ color: 'var(--accent)', fontWeight: 600 }}>{s.title}</Link>
              : <span style={{ fontWeight: 600 }}>{s.title}</span>}
            {s.needs_input.length
              ? <div style={{ fontSize: 12, color: 'var(--text3)' }}>{s.needs_input.join(' ')}</div>
              : null}
            {s.blocked_by.length
              ? <div style={{ fontSize: 12, color: 'var(--text3)' }}>Waiting on an earlier step.</div>
              : null}
          </li>
        ))}
      </ol>

      <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', alignItems: 'center' }}>
        {board ? (
          <Link href={board} className="btn btn-primary" style={{ fontSize: 12.5 }}>
            Open the guided flow →
          </Link>
        ) : null}
        <button type="button" className="btn btn-sm" style={{ fontSize: 12 }} onClick={() => load()}>
          ↻ Check again
        </button>
      </div>
    </section>
  )
}
