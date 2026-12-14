'use client'
// THE GOAL SEEK — "I want to take home $X this month; how do I get there?"
//
// OWNER DIRECTIVE 2026-12-14: a rep should be able to say what they want to earn and be shown the ways
// to reach it, so they can weigh one kind of sale against another. Index §COMMCALC-124.
//
// ★ ZERO PAY MATH LIVES IN THIS FILE, exactly as in PaySimulator beside it. Every dollar — each route's
// total, each item's "one more is worth" — comes back from POST /commcalc/pay-simulator/goal, which
// prices every candidate month through the REAL engine (commission_engine.preview). The browser's only
// job is to collect a target and render the server's answer. A formula here is the documented failure
// mode for a tool like this: it keeps quoting last quarter's rules after the plan changes.
//
// ★ EVERY ITEM IS THE TENANT'S OWN DECLARATION. The items a route moves are the levers the rep's own
// plan produced; there is no list of product kinds in this file and there must never be one. A tenant
// that declares a new component gets it in their routes with no code change (OWNER DIRECTIVE
// 2026-10-30), and a tenant that declares none is TOLD so rather than shown another tenant's words.
//
// ★ SELF-ONLY. The backend resolves who from the bearer token and 403s any request aimed at another
// rep. This screen names nobody and asks for nobody.
//
// STANDARD CHROME: the routes table is a ReportShell, so it carries the platform's standard notice
// bar, column legend, sort, Excel/PDF/Print export and 📤 Send without this page implementing any of
// them (project report rule 2026-10-30).
import { useCallback, useMemo, useState } from 'react'
import { api, fmt } from '@/lib/client'
import { ReportShell } from '@/components/ReportShell'
import { LinkedText } from '@/components/ScreenLink'

type UnitValue = {
  key: string; label: string; unit_value: number; count_unit: string
  payout_kind?: string; tiered?: boolean; current_units: number
  measured: boolean; note: string | null
  /** ★ What the engine DEFERRED for one more of this item — earned on the sale but paid across the
   *  plan's instalment schedule. `null` means the engine said nothing, which is UNKNOWN and not
   *  zero. Never added to `unit_value`: this month's cheque and what a sale is worth over time are
   *  two different questions, and folding them would overstate the cheque. */
  deferred_value?: number | null
  deferred_reason?: string | null
}
type RouteItem = {
  key: string; label: string; extra_units: number; count_unit: string
  unit_value: number; from_units: number; to_units: number
}
type Route = {
  key: string; title: string; why: string; pay: number; gain: number
  reaches: boolean; shortfall: number; total_extra_units: number; items: RouteItem[]
}
type GoalReply = {
  ok: boolean; reason?: string | null; target?: number; baseline?: number | null
  gap?: number; already_there?: boolean; reached?: boolean
  routes?: Route[]; unit_values?: UnitValue[]
  excluded?: { key: string; label: string; reason: string }[]
  engine_calls?: number; period?: string; rep?: string
  plan?: { id: string; name: string } | null
  seeded_from_actuals?: boolean
  unsupported?: string; needs_rep?: boolean
}

/** One row of the export table: one ITEM of one ROUTE. Named rather than `any` so a column getter
 *  cannot quietly read a field the row does not carry. */
type GoalRow = {
  route: string; item: string; extra_units: number; count_unit: string
  from_units: number; to_units: number; unit_value: number
  route_pays: number; reaches: string; shortfall: number
}

const box: React.CSSProperties = {
  width: 160, padding: '9px 12px', borderRadius: 9, border: '1px solid var(--border)',
  fontSize: 20, fontWeight: 700, background: 'var(--surface)', textAlign: 'right',
}
const th: React.CSSProperties = { textAlign: 'left', padding: '6px 8px', fontSize: 11, color: 'var(--text2)', fontWeight: 700 }
const td: React.CSSProperties = { padding: '6px 8px', fontSize: 13 }

/** One unit of this item, in the plan's own words. "units" → "unit", "lines" → "line". */
const one = (countUnit: string) => {
  const u = (countUnit || 'units').trim()
  return u.endsWith('s') ? u.slice(0, -1) : u
}

export function usePayGoal(period: string, rep: string) {
  const [target, setTarget] = useState<string>('')
  const [data, setData] = useState<GoalReply | null>(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')

  const run = useCallback((value?: string) => {
    const n = parseFloat(String(value ?? target).replace(/[^0-9.\-]/g, ''))
    if (!isFinite(n) || n <= 0) { setErr('Enter the amount you want to take home this month.'); return }
    setErr(''); setBusy(true)
    api('/api/v1/commcalc/pay-simulator/goal', {
      method: 'POST',
      body: JSON.stringify({ period, target: n, rep: rep || '' }),
    }).then((d: GoalReply) => setData(d))
      .catch((e) => setErr(String(e?.message || e)))
      .finally(() => setBusy(false))
  }, [period, rep, target])

  return { target, setTarget, data, busy, err, run }
}

/** What one more of each item is worth — the answer to "would I rather sell one of these or one of
 *  those". MEASURED by the engine, not read off a rate column, so a tier, a gate or a qualifier is
 *  already inside the number. */
function WorthTable({ rows }: { rows: UnitValue[] }) {
  const sorted = useMemo(() => [...rows].sort((a, b) => b.unit_value - a.unit_value), [rows])
  if (sorted.length === 0) return null
  return (
    <div style={{ marginTop: 16 }}>
      <div style={{ fontWeight: 700, fontSize: 13, marginBottom: 2 }}>What one more is worth</div>
      <div style={{ fontSize: 11, color: 'var(--text3)', marginBottom: 8 }}>
        Each figure is your real plan run once more with one extra sale of that item — so your tier,
        your gates and your qualifiers are already in it. Some items earn on the sale but are paid
        across your plan’s schedule rather than at the sale; those show what they earn as “later”,
        and the routes above only ever use money that lands this month.
      </div>
      <table style={{ width: '100%', borderCollapse: 'collapse' }}>
        <thead>
          <tr style={{ borderBottom: '1px solid var(--border)' }}>
            <th style={th}>Item</th>
            <th style={{ ...th, textAlign: 'right' }}>You have</th>
            <th style={{ ...th, textAlign: 'right' }}>One more pays</th>
          </tr>
        </thead>
        <tbody>
          {sorted.map(u => (
            <tr key={u.key} style={{ borderBottom: '1px solid var(--border)' }}>
              <td style={td}>
                {u.label}
                {u.tiered && <span className="badge" style={{ marginLeft: 6, fontSize: 10 }}>tiered</span>}
                {/* A $0 is NEVER left to speak for itself — the note says why, every time. */}
                {u.note && <div style={{ fontSize: 11, color: 'var(--text3)' }}>{u.note}</div>}
              </td>
              <td style={{ ...td, textAlign: 'right', color: 'var(--text2)' }}>
                {u.current_units} {u.count_unit}
              </td>
              <td style={{ ...td, textAlign: 'right', fontWeight: 600,
                           color: u.unit_value > 0 ? 'var(--accent)' : 'var(--text3)' }}>
                {u.unit_value > 0 ? `${fmt(u.unit_value)} / ${one(u.count_unit)}` : '—'}
                {/* ★ EARNED, PAID LATER — shown as its own line, never summed into the figure above.
                    A dash alone here would tell a rep the sale earns nothing when the engine says it
                    earns and defers. */}
                {!(u.unit_value > 0) && typeof u.deferred_value === 'number' && u.deferred_value > 0 && (
                  <div style={{ fontSize: 11, fontWeight: 600, color: 'var(--text2)' }}>
                    {fmt(u.deferred_value)} / {one(u.count_unit)} later
                  </div>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

/** One way to get there. The shape of the CHOICE is the point: the same target reached by fewer
 *  high-value sales or by more of something easier, so the rep can pick the month they would rather
 *  sell. */
function RouteCard({ route, target }: { route: Route; target: number }) {
  return (
    <div className="card" style={{
      padding: 14, borderLeft: `3px solid ${route.reaches ? 'var(--green)' : 'var(--amber, #f59e0b)'}`,
      display: 'flex', flexDirection: 'column', gap: 6, minWidth: 250, flex: '1 1 250px',
    }}>
      <div style={{ fontWeight: 700, fontSize: 14 }}>{route.title}</div>
      <div style={{ fontSize: 12, color: 'var(--text2)' }}>{route.why}</div>
      <ul style={{ margin: '2px 0 0', paddingLeft: 16, fontSize: 13 }}>
        {route.items.map(i => (
          <li key={i.key}>
            <b>+{i.extra_units}</b> {i.count_unit} of {i.label}
            <span style={{ color: 'var(--text3)' }}> ({i.from_units} → {i.to_units})</span>
          </li>
        ))}
      </ul>
      <div style={{ marginTop: 'auto', paddingTop: 8, borderTop: '1px solid var(--border)' }}>
        <div style={{ fontSize: 22, fontWeight: 800, color: route.reaches ? 'var(--green)' : 'var(--text)' }}>
          {fmt(route.pay)}
        </div>
        {/* SHORT IS SAID. A projection that rounds itself up to the target is a lie a rep acts on. */}
        <div style={{ fontSize: 11, color: 'var(--text3)' }}>
          {route.reaches
            ? `reaches your ${fmt(target)} goal`
            : `${fmt(route.shortfall)} short of your ${fmt(target)} goal`}
        </div>
      </div>
    </div>
  )
}

export default function PayGoal({ period, rep = '' }: { period: string; rep?: string }) {
  const { target, setTarget, data, busy, err, run } = usePayGoal(period, rep)
  // Their OWN memo: a `data?.x || []` expression is a new array identity on every render, which makes
  // the rows memo below recompute each time (react-hooks/exhaustive-deps says so by name).
  const routes = useMemo(() => data?.routes || [], [data])
  const unitValues = useMemo(() => data?.unit_values || [], [data])

  // The routes table, for the standard export / Send chrome. ONE ROW PER ITEM PER ROUTE, because a
  // route is a mix and a single cell cannot be filtered, sorted or summed.
  const rows: GoalRow[] = useMemo(() => routes.flatMap(r => r.items.map(i => ({
    route: r.title,
    item: i.label,
    extra_units: i.extra_units,
    count_unit: i.count_unit,
    from_units: i.from_units,
    to_units: i.to_units,
    unit_value: i.unit_value,
    route_pays: r.pay,
    reaches: r.reaches ? 'yes' : 'no',
    shortfall: r.shortfall,
  }))), [routes])

  // ★ `agg: 'none'` ON EVERY ROUTE-LEVEL FIGURE. A route is one row per ITEM, so "Route pays" repeats
  // down a route's rows — summing it would print a figure the data never contained, which is the
  // documented total-row trap in lib/report-totals. Only the per-item unit counts add up.
  const columns = useMemo(() => ([
    { header: 'Route', field: 'route', get: (r: GoalRow) => r.route, type: 'text' as const,
      tip: 'One way to reach the target. Every route is built only from items your own plan pays on.' },
    { header: 'Item', field: 'item', get: (r: GoalRow) => r.item, type: 'text' as const,
      tip: "The plan item, in your plan's own words." },
    { header: 'Extra', field: 'extra_units', get: (r: GoalRow) => r.extra_units, align: 'right' as const,
      type: 'number' as const,
      tip: 'How many more of this item this route asks for, on top of what you have already sold.' },
    { header: 'Counted in', field: 'count_unit', get: (r: GoalRow) => r.count_unit, type: 'text' as const },
    { header: 'From', field: 'from_units', get: (r: GoalRow) => r.from_units, align: 'right' as const,
      type: 'number' as const, agg: 'none' as const,
      tip: 'What you have sold of this item so far in the period.' },
    { header: 'To', field: 'to_units', get: (r: GoalRow) => r.to_units, align: 'right' as const,
      type: 'number' as const, agg: 'none' as const },
    { header: 'One more pays', field: 'unit_value', get: (r: GoalRow) => r.unit_value, money: true,
      align: 'right' as const, agg: 'none' as const,
      tip: 'Measured by running your real pay plan with one extra sale of this item — tier and gates included.' },
    { header: 'Route pays', field: 'route_pays', get: (r: GoalRow) => r.route_pays, money: true,
      align: 'right' as const, agg: 'none' as const,
      tip: 'The whole route priced by the engine that pays you. It repeats on every row of a route, so it is deliberately not summed.' },
    { header: 'Reaches goal', field: 'reaches', get: (r: GoalRow) => r.reaches, type: 'text' as const },
    { header: 'Short by', field: 'shortfall', get: (r: GoalRow) => r.shortfall, money: true,
      align: 'right' as const, agg: 'none' as const,
      tip: 'How far this route lands below the target. Zero when it reaches it.' },
  ]), [])

  return (
    <div>
      <div style={{ display: 'flex', gap: 10, alignItems: 'flex-end', flexWrap: 'wrap' }}>
        <div>
          <label htmlFor="pg-target" style={{ display: 'block', fontSize: 12, color: 'var(--text2)', fontWeight: 700, marginBottom: 4 }}>
            I want to take home this month
          </label>
          <input id="pg-target" type="number" min={0} step={50} style={box} value={target}
                 placeholder="0" inputMode="decimal"
                 onChange={e => setTarget(e.target.value)}
                 onKeyDown={e => { if (e.key === 'Enter') run() }} />
        </div>
        <button onClick={() => run()} disabled={busy}
                style={{ padding: '10px 18px', borderRadius: 9, fontWeight: 700, fontSize: 14,
                         border: '1px solid var(--border)', background: 'var(--accent)',
                         color: 'var(--c-fg-ffffff)', cursor: busy ? 'wait' : 'pointer' }}>
          {busy ? 'Working it out…' : 'Show me how'}
        </button>
      </div>

      {err && (
        <div style={{ marginTop: 10, borderLeft: '3px solid var(--c-bg-d97706)', background: 'var(--surface2)',
                      borderRadius: 8, padding: '10px 12px', fontSize: 12, color: 'var(--text2)' }}>
          <LinkedText text={err} />
        </div>
      )}

      {data && !data.ok && !err && (
        <div style={{ marginTop: 10, borderLeft: '3px solid var(--c-bg-d97706)', background: 'var(--surface2)',
                      borderRadius: 8, padding: '10px 12px' }}>
          <div style={{ fontWeight: 700, fontSize: 13, marginBottom: 3 }}>
            {data.already_there ? 'You are already there' : 'No route to show'}
          </div>
          <div style={{ fontSize: 12, color: 'var(--text2)' }}>
            <LinkedText text={String(data.reason || 'There is nothing to show for this target.')} />
          </div>
        </div>
      )}

      {data?.ok && (
        <div style={{ marginTop: 14 }}>
          <div style={{ fontSize: 12, color: 'var(--text3)', marginBottom: 10 }}>
            Your plan is paying <b>{fmt(data.baseline || 0)}</b> on what you have sold so far in{' '}
            {data.period}{data.plan?.name ? <> under <b>{data.plan.name}</b></> : null}
            {(data.gap || 0) > 0 ? <> — <b>{fmt(data.gap || 0)}</b> to go.</> : '.'}
          </div>

          {routes.length > 0 && (
            <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap' }}>
              {routes.map(r => <RouteCard key={r.key} route={r} target={Number(data.target || 0)} />)}
            </div>
          )}

          <WorthTable rows={unitValues} />

          {/* An item of the rep's plan that cannot be projected is NAMED, with its reason. Leaving it
              out silently is indistinguishable from a plan that does not contain it. */}
          {(data.excluded || []).length > 0 && (
            <div style={{ marginTop: 14 }}>
              <div style={{ fontWeight: 700, fontSize: 13, marginBottom: 4 }}>
                Not included in these routes
              </div>
              <ul style={{ margin: 0, paddingLeft: 16, fontSize: 12, color: 'var(--text3)' }}>
                {(data.excluded || []).map(e => (
                  <li key={e.key}><b>{e.label}</b> — {e.reason}</li>
                ))}
              </ul>
            </div>
          )}

          {rows.length > 0 && (
            <div style={{ marginTop: 18 }}>
              <ReportShell
                title="Ways to reach your goal"
                subtitle={`${data.rep || 'You'} · ${data.period || ''} · target ${fmt(Number(data.target || 0))}`}
                filename={`pay-goal-${(data.period || '').replace(/\s+/g, '-').toLowerCase()}`}
                notice={data.reached
                  ? 'Every figure here was priced by the engine that pays you. It is a projection: nothing is saved and no pay is changed.'
                  : String(data.reason || '')}
                noticeTone={data.reached ? 'info' : 'warn'}
                columns={columns}
                rows={rows}
                defaultGroupBy="Route"
                collapsibleGroups
              />
            </div>
          )}
        </div>
      )}
    </div>
  )
}
