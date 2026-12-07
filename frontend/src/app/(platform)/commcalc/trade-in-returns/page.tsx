'use client'
import { useEffect, useMemo, useState } from 'react'
import { api, getActiveOrg } from '@/lib/client'
import ReportShell from '@/components/ReportShell'
import StandardFilterBar from '@/components/StandardFilterBar'
import { emptyStandardFilter, type StandardFilterValue } from '@/lib/standard-filters'
import { type ExportColumn } from '@/components/ReportExportBar'

// TRADE-IN RETURNS — the handsets a store still owes back (owner ask 2026-12-07, index §COMMCALC-105).
//
// Owner: "update the employee dashboard with the required phones they need to send back as per teh due
// date or teh fololwig friday if tehre is no due date, the dm will get the report for all stores under
// them and the regional manager will get the report for the entore company like the admins".
//
// THE DEADLINE'S BASIS IS A COLUMN, NOT A FOOTNOTE. "Due 9 Dec because the portal said so" and "due
// 11 Dec because our Friday cut-off filled it in" are two different facts. A screen that printed only
// the date would show a house guess as the portal's own deadline, and a rep would ship — or not ship —
// on a date nobody actually gave them. Every row says which it is, on screen and in every export.
//
// A DEVICE WITH NO DERIVABLE DEADLINE READS "no deadline" AND SORTS LAST. It is never given today's
// Friday: a list that looks complete is how the rows needing a human hide in plain sight.
//
// RULE FOUR / §CORE-27: <ReportShell> (Excel / PDF / Print + 📤 Send by email & WhatsApp) over the
// rows on screen, and <StandardFilterBar> for the standard set (period · stores · market). Every
// filter is applied SERVER-side, so the tiles, the table and the exports are one set of numbers by
// construction — and the server's own RBAC bound is applied BEFORE any filter, so a picked store can
// only ever narrow what this login may see (§COMMCALC-103.4).
//
// ACCESS: no page-level gate of its own. The backend bounds every read to the caller's reach through
// the platform's one resolver — a rep sees the store(s) they worked, a manager the org-unit subtree
// they are assigned, and a company-wide role everything. The three tiers the owner asked for are that
// one mechanism, not a branch on a role's name.

const orgParam = () => { const o = getActiveOrg(); return o ? `&org_id=${encodeURIComponent(o)}` : '' }

const tile: React.CSSProperties = { flex: 1, minWidth: 150, border: '1px solid var(--border)', borderRadius: 10, padding: '12px 14px' }
const tileCap: React.CSSProperties = { fontSize: 11, color: 'var(--text3)', fontWeight: 700, textTransform: 'uppercase' }

// The words a reader sees for each derived state. The server serves the vocabulary (`states`), and
// this maps it to a sentence — one place, so the screen and the mailed file agree.
const STATE_WORD: Record<string, string> = {
  overdue: 'Overdue',
  due_today: 'Due today',
  due_this_week: 'Due this week',
  scheduled: 'Scheduled',
  no_deadline: 'No deadline',
}
const STATE_TINT: Record<string, string> = {
  overdue: 'var(--c-fg-b91c1c, #b91c1c)',
  due_today: 'var(--c-fg-b45309, #b45309)',
  due_this_week: 'var(--text)',
  scheduled: 'var(--text2)',
  no_deadline: 'var(--text3)',
}
// WHERE A DEADLINE CAME FROM, in words a recipient can act on.
const BASIS_WORD: Record<string, string> = {
  declared: 'the portal',
  following: 'our cut-off day',
  undated: 'nothing to derive it from',
}

// THE SHAPES THIS PAGE READS, written out rather than `any`: the frontend lint register may only
// SHRINK (frontend/eslint_pending.txt), so a new page that leaned on `any` could not land — and a
// named row is what makes the deadline's BASIS a field a reader can see rather than a string nobody
// typed. `due_basis` and `due_state` are the server's own vocabularies, served on the response.
type Row = {
  reference?: string | null
  imei?: string | null
  device_label?: string | null
  store_code?: string | null
  store_label?: string | null
  employee_name?: string | null
  trade_date?: string | null
  status?: string | null
  tracking?: string | null
  value?: number | null
  due_effective?: string | null
  due_basis?: string | null
  due_declared?: boolean
  due_state?: string | null
  days_left?: number | null
}
type Payload = {
  rows: Row[]
  states?: string[]
  notes?: string[]
  today?: string
  available?: boolean
  bounded?: boolean
  overdue?: number
  received?: number
  undated?: number
  unplaced?: number
  unavailable_reason?: string
}

export default function TradeInReturnsPage() {
  const [sf, setSf] = useState<StandardFilterValue>(emptyStandardFilter())
  const [state, setState] = useState('')
  const [includeDone, setIncludeDone] = useState(false)
  const [d, setD] = useState<Payload | null>(null)
  const [msg, setMsg] = useState('')

  // THE QUERY IS DERIVED, never a second copy of the filter state. `period` / `periodTo` are the
  // standard bar's own range state (range mode) and become the report's window, so this page keeps no
  // date state of its own.
  const query = useMemo(() => {
    const p = new URLSearchParams()
    if (sf.period) p.set('date_from', sf.period)
    if (sf.periodTo) p.set('date_to', sf.periodTo)
    if (sf.stores?.length) p.set('store', sf.stores.join(','))
    if (sf.markets?.length) p.set('market', sf.markets.join(','))
    if (state) p.set('state', state)
    if (includeDone) p.set('include_done', '1')
    return p.toString()
  }, [sf, state, includeDone])

  // THE FETCH IS STARTED IN THE EFFECT AND EVERY setState HAPPENS IN ITS CALLBACKS. A state write in
  // the effect BODY is what `react-hooks/set-state-in-effect` fails the build over, and the lint
  // ratchet may only shrink, so this is written the compliant way rather than registered as debt.
  // There is deliberately no `busy` flag: setting one is itself a body write, and "we have nothing
  // yet" is already answerable from the state we keep (`d === null` with no error).
  useEffect(() => {
    let alive = true
    api(`/api/v1/commcalc/trade-in-returns?${query}${orgParam()}`)
      .then((payload: Payload) => { if (alive) { setD(payload); setMsg('') } })
      .catch((e: unknown) => {
        if (!alive) return
        setMsg(e instanceof Error && e.message ? e.message : 'Could not load the trade-in returns')
        setD(null)
      })
    return () => { alive = false }
  }, [query])

  const rows: Row[] = d?.rows || []

  const cols: ExportColumn[] = useMemo(() => [
    { header: 'Due', field: 'due_effective', type: 'date', get: (r: Row) => r.due_effective || '',
      tip: 'The deadline for sending this device back. The portal’s own due date when it gave one, otherwise the following cut-off day after the trade-in. Blank means neither was available, so no deadline could be derived — it was NOT given one.' },
    { header: 'Deadline from', field: 'due_basis', get: (r: Row) => BASIS_WORD[r.due_basis || ''] || r.due_basis || '',
      tip: 'Which of the two produced the date beside it. “the portal” is the deadline you were actually given; “our cut-off day” is this company’s own Friday rule filling in a blank. Shipping to the second believing it was the first is what this column exists to prevent.' },
    { header: 'State', field: 'due_state', get: (r: Row) => STATE_WORD[r.due_state || ''] || r.due_state || '',
      render: (r: Row) => <span style={{ color: STATE_TINT[r.due_state || ''] || 'var(--text)', fontWeight: r.due_state === 'overdue' ? 700 : 400 }}>{STATE_WORD[r.due_state || ''] || r.due_state}</span>,
      tip: 'Measured against today in this company’s own timezone, never the server’s.' },
    { header: 'Days left', field: 'days_left', type: 'number', get: (r: Row) => r.days_left ?? '',
      tip: 'Negative means the deadline has passed. Blank where there is no deadline to count to.' },
    { header: 'Store', field: 'store_code', role: 'store', get: (r: Row) => r.store_code || r.store_label || '',
      tip: 'The store that took the device in. Blank where the portal’s spelling is not mapped to a store here — those devices are counted in the notice above and are not attributed to anybody.' },
    { header: 'Device', field: 'device_label', get: (r: Row) => r.device_label || '' },
    { header: 'IMEI', field: 'imei', get: (r: Row) => r.imei || '' },
    { header: 'Reference', field: 'reference', get: (r: Row) => r.reference || '' },
    { header: 'Taken in by', field: 'employee_name', role: 'rep', get: (r: Row) => r.employee_name || '',
      tip: 'Who rang the trade-in. Shown so a device has a person beside it; no pay or deduction is computed from this report.' },
    { header: 'Traded', field: 'trade_date', type: 'date', get: (r: Row) => r.trade_date || '' },
    { header: 'Status', field: 'status', get: (r: Row) => r.status || '' },
    { header: 'Tracking', field: 'tracking', get: (r: Row) => r.tracking || '' },
    { header: 'Value', field: 'value', money: true, get: (r: Row) => r.value,
      tip: 'What the trade-in was credited at, as the portal states it. Blank means the export said nothing — it is deliberately not $0.00, which would assert the device is worth nothing.' },
  ], [])

  const notice = useMemo(() => {
    const ns: string[] = (d?.notes || []).filter((n: string) => !!n)
    if (!ns.length) return undefined
    return <div style={{ lineHeight: 1.6 }}>{ns.map(n => <div key={n}>{n}</div>)}</div>
  }, [d])

  return (
    <div style={{ padding: 16 }}>
      <h1 style={{ fontSize: 20, fontWeight: 700, marginBottom: 2 }}>Trade-In Returns</h1>
      <div style={{ fontSize: 13, color: 'var(--text2)', marginBottom: 12 }}>
        The traded-in handsets still to be sent back, soonest deadline first. Every row says whether its
        deadline came from the portal or from this company’s own cut-off day.
      </div>

      <StandardFilterBar
        value={sf} onChange={setSf} periodMode="range"
        show={{ period: true, stores: true, markets: true, reps: false }}
        optionsUrl="/api/v1/core/filter-options"
      />

      <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', alignItems: 'center', margin: '10px 0' }}>
        <label style={{ fontSize: 12, color: 'var(--text2)', display: 'inline-flex', alignItems: 'center', gap: 5 }}>
          Showing
          <select value={state} onChange={e => setState(e.target.value)}
            style={{ padding: '6px 9px', borderRadius: 8, border: '1px solid var(--border)', fontSize: 13, background: 'var(--surface)' }}>
            <option value="">every deadline</option>
            {(d?.states || []).map((s: string) => <option key={s} value={s}>{STATE_WORD[s] || s}</option>)}
          </select>
        </label>
        <label style={{ fontSize: 12, color: 'var(--text2)', display: 'inline-flex', alignItems: 'center', gap: 5 }}>
          <input type="checkbox" checked={includeDone} onChange={e => setIncludeDone(e.target.checked)} />
          include devices already received back
        </label>
      </div>

      {msg && <div className="card" style={{ padding: 14, fontSize: 13 }}>{msg}</div>}

      {/* A FIGURE IS ONLY PRINTED WHEN IT WAS MEASURED. `available === false` means the list could
          not be read — and five tiles of 0 beside that sentence is the page saying "nothing is
          outstanding", which is the one answer it must never give by accident. The notice carries
          the reason; the counts stay away until there is something to count. The rep's own card
          already worked this way, and the security pass found the page did not. */}
      {d && <>
        {d.available === false
          ? <div className="card" style={{ padding: 14, fontSize: 13, marginBottom: 12 }}>
              No figures are shown below, because this list could not be read just now — so there is
              nothing here to count, and a zero would be wrong rather than reassuring.
            </div>
          : <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', marginBottom: 12 }}>
          <div style={tile}><div style={tileCap}>To send back</div>
            <div style={{ fontSize: 22, fontWeight: 700 }}>{rows.length}</div></div>
          <div style={tile}><div style={tileCap}>Overdue</div>
            <div style={{ fontSize: 22, fontWeight: 700, color: STATE_TINT.overdue }}>{d.overdue ?? 0}</div></div>
          <div style={tile}><div style={tileCap}>Received back</div>
            <div style={{ fontSize: 22, fontWeight: 700 }}>{d.received ?? 0}</div></div>
          <div style={tile}><div style={tileCap}>No deadline we can derive</div>
            <div style={{ fontSize: 22, fontWeight: 700 }}>{d.undated ?? 0}</div></div>
          <div style={tile}><div style={tileCap}>Store not mapped</div>
            <div style={{ fontSize: 22, fontWeight: 700 }}>{d.unplaced ?? 0}</div></div>
        </div>}

        <ReportShell
          title="Trade-In Returns — devices to send back"
          subtitle={d.available === false
            ? 'This list could not be read just now, so nothing below is a measurement.'
            : `${rows.length} outstanding · ${d.overdue ?? 0} overdue · as of ${d.today || ''}`}
          notice={notice}
          noticeTone={(d.overdue || !d.available) ? 'warn' : 'info'}
          filename={`trade-in-returns-${d.today || ''}`}
          columns={cols}
          rows={rows}
          stickyHeader
          rowStyle={(r: Row) => (r.due_state === 'overdue' ? { background: 'rgba(239,68,68,0.06)' }
            : r.due_state === 'due_today' ? { background: 'rgba(245,158,11,0.07)' } : undefined)}
        />

        <div style={{ fontSize: 12, color: 'var(--text3)', marginTop: 14, lineHeight: 1.6 }}>
          There is deliberately <b>no TOTAL row</b>: a count of devices and a sum of credit values
          answer different questions, and adding the values of phones that have not shipped would read
          as money at risk when some of it is not. A device is taken off this list only when the portal
          confirms it arrived, or marks the return cancelled — an unrecognised status leaves the device
          on the list on purpose, because a phone wrongly shown costs a question and a phone wrongly
          hidden costs a chargeback.
        </div>
      </>}

      {!d && !msg && <div className="card" style={{ padding: 14, fontSize: 13 }}>Loading…</div>}
    </div>
  )
}
