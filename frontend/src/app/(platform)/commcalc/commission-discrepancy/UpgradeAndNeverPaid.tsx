'use client'
// THE THREE SURFACES OWNER ASK 2026-12-16 ADDS TO THE COMMISSION DISCREPANCY HUB (§COMMCALC-133):
//
//   1. WHAT THE CARRIER TOTAL-PAID FOR A PRODUCT, beside what we sold of it — period grain, split by
//      the payment families this company declared, with a multi-month ladder as its own month columns.
//   2. THE MONTHS 2..7 WE WERE NEVER PAID — every pertinent detail drilled in, with the annual portal
//      CHECK-OFF against each line and the priced claim it produces.
//   3. THE CARRIER'S OWN CLAIM COLUMNS — upload their claim file and the export comes out in their
//      columns, in their order.
//
// ★ THIS FILE DECIDES NOTHING. Every figure, every notice and every verdict is the server's
// (`product_pay_vs_event.py`, `never_paid_months.py`, `claim_export_layout.py`). The browser holds no
// rate, no product word, no month list and no "is this a carrier problem" judgement of its own — the
// same posture the hub's appeal buttons take, where ALLOWED_NEXT is a display twin and the server
// stays authoritative.
//
// ★ A ZERO IS NEVER PRINTED WHERE NOTHING WAS DECLARED. An unpriced claim renders as "—" with the
// server's own sentence, never as $0.00, because a zero there reads as "the carrier owes nothing"
// (index §COMMCALC-22). A product with no declaration renders its notice INSTEAD of a table.
//
// Standard filters: the never-paid table carries the full bar (store · rep · search) because its rows
// carry all three. The pay-versus-sold table is PERIOD GRAIN — one row per month, no store and no
// salesperson on it — so its bar shows the period controls only and the deviation is stated on the
// screen, exactly as this hub already states its market deviation (RULE FIVE allows applying the core
// set where meaningful, never substituting it).
import { useCallback, useEffect, useMemo, useState } from 'react'
import { api, fmt, ORG_ID } from '@/lib/client'
import { actorLabel } from '@/lib/actor'
import ReportExportBar from '@/components/ReportExportBar'
import StandardFilterBar from '@/components/StandardFilterBar'
import { emptyStandardFilter, matchesStandardFilter, type StandardFilterValue } from '@/lib/standard-filters'
// A SETUP DETAIL REACHES THE PLATFORM SUPER ADMIN AND NOBODY ELSE. A tenant-facing sentence that
// names a migration file is the §19.36 breach `harness_carrier_vocab_guard.py` fails the build on —
// it caught this file's first draft, which printed the filename verbatim.
// HEADERS SORT THROUGH THE ONE HOME (owner directive 2026-08-10, index §19.29). Neither table
// compares a value of its own: `useTableSort` holds the direction and `sortRows` holds the
// comparison, so a money column that is NULL for "nothing declared" sorts LAST in both directions
// here exactly as it does everywhere else — which is the whole point on these two tables, where an
// absence is the finding and must never be read as a zero.
import { SortableTh, useTableSort } from '@/components/SortableTh'
import { SetupNotice } from '@/lib/setupNotice'

type Family = { family: string; label: string; rows: number; amount: number }
type LadderCell = { month: number; rows: number; amount: number }
type PayPeriod = {
  period: string; period_sort?: number; events: number; paid_total: number; paid_per_event: number | null
  by_family: Family[]; ladder: LadderCell[]; event_charges: number; event_charge_rows: number
}
type PayResp = {
  product_key: string; answers: boolean; notice: string; grain_note: string
  families: { family: string; label: string }[]; ladder_months: number[]
  periods: PayPeriod[]; products: string[]
  totals: {
    events: number; paid_total: number; paid_per_event: number | null
    event_charges: number; event_charge_rows: number; rows_examined: number
    ladder_gap_amount: number; ladder_gap_rows: number
  }
  declared: { classes: number; names: number; proposed_names: number }
  event_charge_note?: string; source_label?: string
}

type MonthCell = { month_of_life: number; period: number | null; state: string }
type Verification = {
  checked: boolean; customer_paid: string; qualifies: string; note: string
  checked_by: string; checked_at: string; as_of_period: string
}
type NeverRow = {
  line_key: string; mdn: string; imei: string; subscriber_id: string; customer_plan: string
  store_address: string; store_code: string; rep: string
  activation_period: number | null; activation_amount: number | null
  ladder: { months: MonthCell[]; missing_count: number; not_yet_due_count: number; paid_count: number
            window: { month_from: number; month_to: number } }
  verification: Verification
  claim_due: boolean; claim_reason: string
  claim: { amount: number | null; priced_months: { month_of_life: number; value: number }[]
           unpriced_months: number[]; fully_priced: boolean; note: string }
}
type ExportBlock = {
  basis: string; basis_note: string; note: string; claim_count: number
  columns: { header: string; target_field: string; mapped: boolean }[]
  gaps: { unmapped_headers: string[]; missing_required: string[] }
  rows: Record<string, unknown>[]
}
type NeverResp = {
  period: string; rows: NeverRow[]
  summary: {
    line_count: number; missing_month_count: number; not_yet_due_count: number
    checked_count: number; unchecked_count: number; claim_due_count: number
    priced_count: number; unpriced_count: number; claim_amount: number | null
    not_priced_note: string
  }
  evidence: Record<string, unknown> & { unanswerable_note?: string; verifications_ready?: boolean }
  window: { month_from: number; month_to: number }
  overlap: { never_count: number; stopped_count: number; both_count: number; note: string; disjoint: boolean }
  export: ExportBlock
}

const ANSWERS = ['unknown', 'yes', 'no'] as const
const STATE_MARK: Record<string, string> = { paid: '✓', missing: '✗', not_yet_due: '·' }
const STATE_COLOR: Record<string, string> = {
  paid: 'var(--c-fg-166534)', missing: 'var(--c-fg-991b1b)', not_yet_due: 'var(--text3)',
}
const STATE_TITLE: Record<string, string> = {
  paid: 'the carrier paid this month',
  missing: 'the feed reached this month and nothing was paid',
  not_yet_due: 'the feed has not reached this month yet — not a claim',
}

const sel: React.CSSProperties = {
  padding: '6px 9px', borderRadius: 8, border: '1px solid var(--border)', fontSize: 13,
  background: 'var(--surface)',
}
const th: React.CSSProperties = {
  textAlign: 'left', padding: '7px 9px', fontSize: 11.5, color: 'var(--text2)', fontWeight: 600,
  textTransform: 'uppercase', letterSpacing: '.03em', borderBottom: '1px solid var(--border)',
  whiteSpace: 'nowrap',
}
const td: React.CSSProperties = { padding: '7px 9px', fontSize: 13, borderBottom: '1px solid var(--border)' }

/** An amount the server priced, or the em dash it did NOT price. Never 0.00 for an absence. */
function money(v: number | null | undefined) {
  return v === null || v === undefined ? <span style={{ color: 'var(--text3)' }}>—</span> : <>{fmt(v)}</>
}

function Notice({ children, tone = 'info' }: { children: React.ReactNode; tone?: 'info' | 'warn' }) {
  const bg = tone === 'warn' ? 'var(--c-bg-fffbeb)' : 'var(--surface2)'
  const fg = tone === 'warn' ? 'var(--c-fg-92400e)' : 'var(--text2)'
  return (
    <div style={{ background: bg, color: fg, padding: '10px 14px', borderRadius: 8, fontSize: 12.5,
                  margin: '0 0 12px', lineHeight: 1.55 }}>{children}</div>
  )
}

// ════════════════════════════════════════════════════════════════════════════════════════════════
// 1. WHAT THE CARRIER TOTAL-PAID FOR A PRODUCT, BESIDE WHAT WE SOLD OF IT
// ════════════════════════════════════════════════════════════════════════════════════════════════
export function ProductPayVsEvent({ dateFrom, dateTo }: { dateFrom: string; dateTo: string }) {
  const [productKey, setProductKey] = useState('')
  // The loaded answer carries the question it answers, so "is this still loading" is DERIVED rather
  // than a second piece of state the effect would have to set synchronously.
  const [loaded, setLoaded] = useState<{ key: string; resp: PayResp } | null>(null)
  const [err, setErr] = useState('')
  const [filt, setFilt] = useState<StandardFilterValue>(emptyStandardFilter())

  // NO setState IN THE EFFECT BODY. The fetch is started and every state change happens in its
  // callbacks, so this effect synchronises with an external system and nothing else — which is what
  // `react-hooks/set-state-in-effect` is asking for, and is why no new row is added to
  // `frontend/eslint_pending.txt` (that register may only SHRINK).
  useEffect(() => {
    let alive = true
    api(`/api/v1/commcalc/product-pay-vs-event?org_id=${ORG_ID}` +
      `&product_key=${encodeURIComponent(productKey)}` +
      `&period_from=${encodeURIComponent(dateFrom || '')}&period_to=${encodeURIComponent(dateTo || '')}`)
      .then((r: PayResp) => { if (alive) { setLoaded({ key: productKey, resp: r }); setErr('') } })
      .catch((e: unknown) => {
        if (alive) setErr(e instanceof Error ? e.message : 'Could not load the product pay report')
      })
    return () => { alive = false }
  }, [productKey, dateFrom, dateTo])
  const data = loaded?.resp ?? null
  const loading = (loaded?.key ?? null) !== productKey && !err

  const periods = useMemo(() => data?.periods || [], [data])
  const families = useMemo(() => data?.families || [], [data])
  const ladder = useMemo(() => data?.ladder_months || [], [data])
  // The server's own order is the DEFAULT (no initial sort), and the month column sorts through
  // `canon_display_period`'s sort key carried on the row — a locale compare would put August before
  // February. Nothing else here is compared by this file.
  const payCell = useCallback((r: PayPeriod, field: string) => {
    if (field === 'period') return r.period_sort ?? r.period
    if (field === 'events') return r.events
    if (field === 'paid_total') return r.paid_total
    if (field === 'paid_per_event') return r.paid_per_event
    if (field.startsWith('fam:')) return r.by_family.find(x => x.family === field.slice(4))?.amount ?? null
    if (field.startsWith('mon:')) return r.ladder.find(x => x.month === Number(field.slice(4)))?.amount ?? null
    return null
  }, [])
  const ps = useTableSort<PayPeriod>(periods, payCell)

  const sheets = useMemo(() => ([{
    name: 'Paid vs sold', rows: periods, columns: [
      { header: 'Month', get: (r: PayPeriod) => r.period },
      { header: 'Sold', get: (r: PayPeriod) => r.events },
      { header: 'Paid', get: (r: PayPeriod) => r.paid_total, money: true },
      { header: 'Paid per sale', get: (r: PayPeriod) => r.paid_per_event, money: true },
      ...families.map(f => ({
        header: f.label,
        get: (r: PayPeriod) => r.by_family.find(x => x.family === f.family)?.amount ?? null,
        money: true,
      })),
      ...ladder.map(m => ({
        header: `Ladder month ${m}`,
        get: (r: PayPeriod) => r.ladder.find(x => x.month === m)?.amount ?? null,
        money: true,
      })),
      { header: 'Money on sale lines', get: (r: PayPeriod) => r.event_charges, money: true },
    ],
  }]), [periods, families, ladder])

  return (
    <section className="card" style={{ padding: 16, margin: '16px 0' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap' }}>
        <div>
          <h2 style={{ fontSize: 17, fontWeight: 700, margin: 0 }}>What the carrier paid for this product</h2>
          <p style={{ fontSize: 12.5, color: 'var(--text2)', margin: '4px 0 0', maxWidth: 820, lineHeight: 1.55 }}>
            What was <b>sold</b> in each month, beside what the carrier <b>paid</b> in that month, split by
            the payment families this company has declared.
          </p>
        </div>
        <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
          <label style={{ fontSize: 12, color: 'var(--text2)' }}>Product{' '}
            <select value={productKey} onChange={e => setProductKey(e.target.value)} style={sel}>
              <option value="">Pick a product…</option>
              {(data?.products || []).map(p => <option key={p} value={p}>{p}</option>)}
            </select>
          </label>
          {periods.length > 0 && (
            <ReportExportBar title="Carrier pay vs product sold"
                             subtitle={`${productKey} · ${dateFrom || 'start'} → ${dateTo || 'today'}`}
                             filename={`carrier-pay-vs-sold-${productKey || 'product'}`}
                             sheets={sheets} filters={filt} />
          )}
        </div>
      </div>

      {/* RULE FIVE, applied where meaningful and the deviation STATED. These rows are one per MONTH:
          a month has no store and no salesperson, so those controls are omitted rather than rendered
          and ignored. The period controls are the ones that mean something here. */}
      <div style={{ margin: '10px 0' }}>
        <StandardFilterBar value={filt} onChange={setFilt} periodMode="none"
                           show={{ period: false, stores: false, markets: false, reps: false }} />
      </div>

      {err && <Notice tone="warn">{err}</Notice>}
      {loading && <div style={{ fontSize: 13, color: 'var(--text2)' }}>Loading…</div>}

      {/* ★ NOTHING DECLARED MEANS NOTHING IDENTIFIED, AND THE SURFACE SAYS SO — never a zero. */}
      {data && !data.answers && data.notice && <Notice tone="warn">{data.notice}</Notice>}

      {data?.answers && (
        <>
          <Notice>{data.grain_note}</Notice>
          {data.event_charge_note ? <Notice tone="warn">{data.event_charge_note}</Notice> : null}
          {data.totals.ladder_gap_rows > 0 && (
            <Notice tone="warn">
              {data.totals.ladder_gap_rows} payment line(s) worth {fmt(data.totals.ladder_gap_amount)} belong to a
              family that pays by month but carry no month of their own, so they sit in no month column.
              Declare their month and they move into one.
            </Notice>
          )}
          <div style={{ overflowX: 'auto' }}>
            <table style={{ width: '100%', borderCollapse: 'collapse' }}>
              <thead>
                <tr>
                  <SortableTh field="period" sort={ps.sort} onSort={ps.toggle} style={th}>Month</SortableTh>
                  <SortableTh field="events" sort={ps.sort} onSort={ps.toggle}
                              style={{ ...th, textAlign: 'right' }}>Sold</SortableTh>
                  <SortableTh field="paid_total" sort={ps.sort} onSort={ps.toggle}
                              style={{ ...th, textAlign: 'right' }}>Paid</SortableTh>
                  <SortableTh field="paid_per_event" sort={ps.sort} onSort={ps.toggle}
                              style={{ ...th, textAlign: 'right' }}>Paid per sale</SortableTh>
                  {families.map(f => (
                    <SortableTh key={f.family} field={`fam:${f.family}`} sort={ps.sort} onSort={ps.toggle}
                                style={{ ...th, textAlign: 'right' }}>{f.label}</SortableTh>
                  ))}
                  {ladder.map(m => (
                    <SortableTh key={m} field={`mon:${m}`} sort={ps.sort} onSort={ps.toggle}
                                style={{ ...th, textAlign: 'right' }}
                                title="a month of the declared payment ladder">M{m}</SortableTh>
                  ))}
                </tr>
              </thead>
              <tbody>
                {ps.sorted.map(p => (
                  <tr key={p.period}>
                    <td style={td}>{p.period}</td>
                    <td style={{ ...td, textAlign: 'right' }}>{p.events}</td>
                    <td style={{ ...td, textAlign: 'right', fontWeight: 600 }}>{money(p.paid_total)}</td>
                    <td style={{ ...td, textAlign: 'right' }}>{money(p.paid_per_event)}</td>
                    {families.map(f => (
                      <td key={f.family} style={{ ...td, textAlign: 'right' }}>
                        {money(p.by_family.find(x => x.family === f.family)?.amount ?? null)}
                      </td>
                    ))}
                    {ladder.map(m => (
                      <td key={m} style={{ ...td, textAlign: 'right' }}>
                        {money(p.ladder.find(x => x.month === m)?.amount ?? null)}
                      </td>
                    ))}
                  </tr>
                ))}
                <tr style={{ fontWeight: 700, background: 'var(--surface2)' }}>
                  <td style={td}>Total</td>
                  <td style={{ ...td, textAlign: 'right' }}>{data.totals.events}</td>
                  <td style={{ ...td, textAlign: 'right' }}>{money(data.totals.paid_total)}</td>
                  <td style={{ ...td, textAlign: 'right' }}>{money(data.totals.paid_per_event)}</td>
                  {families.map(f => <td key={f.family} style={td} />)}
                  {ladder.map(m => <td key={m} style={td} />)}
                </tr>
              </tbody>
            </table>
          </div>
          <p style={{ fontSize: 11.5, color: 'var(--text3)', margin: '8px 0 0' }}>
            {data.declared.names} declared line(s) across {data.declared.classes} family(ies)
            {data.declared.proposed_names > 0 &&
              <> · {data.declared.proposed_names} proposed mapping(s) are NOT counted until confirmed</>}
            {data.source_label ? <> · {data.source_label}</> : null}
          </p>
        </>
      )}
    </section>
  )
}

// ════════════════════════════════════════════════════════════════════════════════════════════════
// 2 + 3. THE MONTHS WE WERE NEVER PAID, THE PORTAL CHECK-OFF, AND THE CARRIER-FORMAT EXPORT
// ════════════════════════════════════════════════════════════════════════════════════════════════
export function NeverPaidMonths({ period }: { period: string }) {
  const [data, setData] = useState<NeverResp | null>(null)
  const [reloads, setReloads] = useState(0)
  const [err, setErr] = useState('')
  const [msg, setMsg] = useState('')
  const [saving, setSaving] = useState('')
  const [filt, setFilt] = useState<StandardFilterValue>(emptyStandardFilter())
  const [search, setSearch] = useState('')
  const [onlyUnchecked, setOnlyUnchecked] = useState(false)
  const [layoutMsg, setLayoutMsg] = useState('')

  // See the note in the report above: the effect starts the fetch and sets no state synchronously.
  // `reloads` is how a save asks for a fresh read — the claim is priced SERVER-SIDE from the declared
  // structure and must be re-read, never patched into the row by this file.
  useEffect(() => {
    let alive = true
    api(`/api/v1/commcalc/never-paid-months?org_id=${ORG_ID}` +
      `&period=${encodeURIComponent(period || '')}`)
      .then((r: NeverResp) => { if (alive) { setData(r); setErr('') } })
      .catch((e: unknown) => {
        if (alive) setErr(e instanceof Error ? e.message : 'Could not load the never-paid report')
      })
    return () => { alive = false }
  }, [period, reloads])
  const load = useCallback(() => setReloads(n => n + 1), [])
  const loading = data === null && !err

  const rows = useMemo(() => data?.rows || [], [data])
  const filtered = useMemo(() => rows.filter(r => {
    if (!matchesStandardFilter(r, filt, {
      store: x => x.store_address || x.store_code, rep: x => x.rep,
    })) return false
    if (onlyUnchecked && r.verification.checked) return false
    if (search) {
      const s = search.toLowerCase()
      if (![r.mdn, r.imei, r.subscriber_id, r.customer_plan, r.rep, r.store_address]
        .some(v => (v || '').toLowerCase().includes(s))) return false
    }
    return true
  }), [rows, filt, onlyUnchecked, search])
  // The server already sorts priced-first and UNPRICED LAST, and `useTableSort` with no initial sort
  // preserves that order until a header is clicked. A claim with no declared rate carries `null`, so
  // it keeps sorting last in BOTH directions once one is — an absence is not the smallest amount.
  const neverCell = useCallback((r: NeverRow, field: string) => {
    switch (field) {
      case 'mdn': return r.mdn
      case 'store': return r.store_address || r.store_code
      case 'rep': return r.rep
      case 'imei': return r.imei
      case 'customer_plan': return r.customer_plan
      case 'activation_period': return r.activation_period
      case 'checked': return r.verification.checked ? 1 : 0
      case 'customer_paid': return r.verification.customer_paid
      case 'qualifies': return r.verification.qualifies
      case 'claim': return r.claim.amount
      case 'why': return r.claim_reason
      default:
        if (field.startsWith('mon:')) {
          const m = r.ladder.months.find(x => x.month_of_life === Number(field.slice(4)))
          return m ? m.state : null
        }
        return null
    }
  }, [])
  const ns = useTableSort<NeverRow>(filtered, neverCell)

  const saveCheck = async (row: NeverRow, patch: Partial<Verification>) => {
    setSaving(row.line_key); setMsg('')
    try {
      const r = await api(`/api/v1/commcalc/never-paid-months/verify?org_id=${ORG_ID}`, {
        method: 'PUT',
        body: JSON.stringify({
          line_key: row.line_key,
          as_of_period: row.verification.as_of_period || undefined,
          checked: patch.checked ?? row.verification.checked,
          customer_paid: patch.customer_paid ?? row.verification.customer_paid,
          qualifies: patch.qualifies ?? row.verification.qualifies,
          note: patch.note ?? row.verification.note,
        }),
      })
      setMsg((r as { checked?: boolean })?.checked
        ? 'Check recorded. Reloading so the claim is priced from the declared structure…'
        : 'Check cleared.')
      // ★ THE CLAIM IS PRICED SERVER-SIDE AND RE-READ, never patched in the browser. Pricing is
      // `carrier_expected_comp.resolve`'s answer and this file must not hold a second one.
      load()
    } catch (e: unknown) { setErr(e instanceof Error ? e.message : 'Could not save the check') }
    finally { setSaving('') }
  }

  // A CLAIM LAYOUT IS A HEADER ROW, so the whole file is never needed and the cap is generous but
  // real: `file.text()` on a 200 MB export freezes the tab, and a frozen tab is a denial of service
  // the user performs on themselves. Only the first line is parsed and only the headings are sent.
  const MAX_LAYOUT_BYTES = 5 * 1024 * 1024

  const uploadLayout = async (file: File) => {
    setLayoutMsg(''); setErr('')
    if (file.size > MAX_LAYOUT_BYTES) {
      setLayoutMsg('That file is larger than 5 MB. A claim layout is just its column headings — '
        + 'save the header row on its own and upload that.')
      return
    }
    try {
      const text = await file.slice(0, 256 * 1024).text()
      const firstLine = (text.split(/\r?\n/).find(l => l.trim()) || '')
      // The header ROW is all that is read, and all that is sent. A claim layout is a list of column
      // names; the carrier's own data is not wanted here and never leaves the browser.
      const headers = firstLine.split(/,|\t|;/).map(h => h.replace(/^"|"$/g, '').trim()).filter(Boolean)
      if (!headers.length) { setLayoutMsg('No column headings were found in the first row of that file.'); return }
      const r = await api(`/api/v1/commcalc/carrier-claim-layout?org_id=${ORG_ID}`, {
        method: 'POST', body: JSON.stringify({ headers }),
      })
      setLayoutMsg((r as { note?: string })?.note || 'Layout saved.')
      load()
    } catch (e: unknown) {
      setErr(e instanceof Error ? e.message : 'Could not read that claim file')
    }
  }

  const s = data?.summary
  const ex = data?.export
  const win = data?.window
  const sheets = useMemo(() => {
    const months = win ? Array.from({ length: Math.max(0, win.month_to - win.month_from + 1) },
                                   (_, i) => win.month_from + i) : []
    return [{
      name: 'Never paid', rows: filtered, columns: [
        { header: 'Phone number', get: (r: NeverRow) => r.mdn },
        { header: 'Device', get: (r: NeverRow) => r.imei },
        { header: 'Subscriber', get: (r: NeverRow) => r.subscriber_id },
        { header: 'Plan', get: (r: NeverRow) => r.customer_plan },
        { header: 'Store', get: (r: NeverRow) => r.store_address || r.store_code },
        { header: 'Salesperson', get: (r: NeverRow) => r.rep },
        { header: 'Activated', get: (r: NeverRow) => r.activation_period || '' },
        ...months.map(m => ({
          header: `M${m}`,
          get: (r: NeverRow) => r.ladder.months.find(x => x.month_of_life === m)?.state || '',
        })),
        { header: 'Months missing', get: (r: NeverRow) => r.ladder.missing_count },
        { header: 'Not yet due', get: (r: NeverRow) => r.ladder.not_yet_due_count },
        { header: 'Checked in portal', get: (r: NeverRow) => (r.verification.checked ? 'yes' : 'no') },
        { header: 'Customer paid', get: (r: NeverRow) => r.verification.customer_paid },
        { header: 'Do we qualify', get: (r: NeverRow) => r.verification.qualifies },
        { header: 'Checked by', get: (r: NeverRow) => actorLabel(r.verification.checked_by) },
        { header: 'Claim', get: (r: NeverRow) => r.claim.amount, money: true },
        { header: 'Why', get: (r: NeverRow) => r.claim_reason },
      ],
    }, {
      // THE CARRIER'S OWN COLUMNS — rendered by the server from the uploaded layout, so the sheet and
      // the screen cannot disagree about what is being claimed.
      name: 'Carrier claim file',
      rows: ex?.rows || [],
      columns: (ex?.columns || []).map(c => ({
        header: c.header,
        get: (r: Record<string, unknown>) => (r[c.header] ?? '') as string | number,
      })),
    }]
  }, [filtered, win, ex])

  return (
    <section className="card" style={{ padding: 16, margin: '16px 0' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap' }}>
        <div>
          <h2 style={{ fontSize: 17, fontWeight: 700, margin: 0 }}>
            Months {win?.month_from ?? 2}–{win?.month_to ?? 7} the carrier never paid
          </h2>
          <p style={{ fontSize: 12.5, color: 'var(--text2)', margin: '4px 0 0', maxWidth: 860, lineHeight: 1.55 }}>
            One row per phone line, with the month-by-month record of what the carrier paid. Tick a line
            once somebody has checked it in the carrier portal and said whether the customer made the
            payments and whether we qualify — a ticked, qualifying line is priced from the declared
            expected commission and joins the claim file.
          </p>
        </div>
        {filtered.length > 0 && (
          <ReportExportBar title="Months never paid"
                           subtitle={`${data?.period || period} · months ${win?.month_from}–${win?.month_to}`}
                           filename={`never-paid-months-${data?.period || period}`}
                           sheets={sheets} filters={filt} />
        )}
      </div>

      <div style={{ margin: '10px 0' }}>
        <StandardFilterBar value={filt} onChange={setFilt} periodMode="none"
                           show={{ period: false, stores: true, markets: false, reps: true }}
                           storeOptions={Array.from(new Set(rows.map(r => r.store_address || r.store_code).filter(Boolean)))}
                           repOptions={Array.from(new Set(rows.map(r => r.rep).filter(Boolean)))
                             .map(r => ({ id: r, label: r }))}
                           right={<>
                             <label style={{ fontSize: 12, color: 'var(--text2)' }}>Search{' '}
                               <input value={search} onChange={e => setSearch(e.target.value)}
                                      placeholder="number, device, plan…" style={sel} /></label>
                             <label style={{ fontSize: 12, color: 'var(--text2)', display: 'inline-flex', gap: 5, alignItems: 'center' }}>
                               <input type="checkbox" checked={onlyUnchecked}
                                      onChange={e => setOnlyUnchecked(e.target.checked)} />
                               Not yet checked
                             </label>
                           </>} />
      </div>

      {err && <Notice tone="warn">{err}</Notice>}
      {msg && <Notice>{msg}</Notice>}
      {loading && <div style={{ fontSize: 13, color: 'var(--text2)' }}>Loading…</div>}

      {/* ★ WHAT THIS REPORT COULD NOT SEE, BEFORE ANY COUNT IS READ. The server's own sentence. */}
      {data?.evidence?.unanswerable_note ? <Notice tone="warn">{data.evidence.unanswerable_note}</Notice> : null}
      {data && data.evidence.verifications_ready === false && (
        <Notice tone="warn">
          <SetupNotice lead="The portal check-off cannot be saved yet. The lines below still list, and the claim for each one is still priced."
                       detail="1166_upgrade_vocabulary_and_line_verification.sql" />
        </Notice>
      )}
      {/* THE OWNER'S OWN FIRST QUESTION, answered with the measurement behind it. */}
      {data?.overlap && (
        <Notice>
          {data.overlap.note}{' '}
          <b>Measured now: {data.overlap.both_count} line(s) appear in both lists</b>
          {' '}({data.overlap.never_count} here, {data.overlap.stopped_count} paid-then-stopped).
        </Notice>
      )}
      {s?.not_priced_note ? <Notice tone="warn">{s.not_priced_note}</Notice> : null}

      {s && (
        <div style={{ display: 'flex', gap: 12, margin: '12px 0', flexWrap: 'wrap', fontSize: 12.5 }}>
          <div><b>{s.line_count}</b> line(s) · <b>{s.missing_month_count}</b> month(s) unpaid</div>
          <div><b>{s.not_yet_due_count}</b> month(s) not yet due <span style={{ color: 'var(--text3)' }}>(not a claim)</span></div>
          <div><b>{s.checked_count}</b> checked · <b>{s.unchecked_count}</b> not checked</div>
          <div>Claim: <b>{money(s.claim_amount)}</b> over {s.priced_count} priced line(s),
            {' '}{s.unpriced_count} unpriced</div>
        </div>
      )}

      {/* THE CARRIER-FORMAT EXPORT SLOT. The basis is always named — a default layout can never pass
          as the carrier's own format. */}
      {ex && (
        <div style={{ border: '1px solid var(--border)', borderRadius: 8, padding: 12, margin: '12px 0' }}>
          <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap' }}>
            <b style={{ fontSize: 13 }}>Claim file columns:</b>
            <span style={{ fontSize: 12.5, color: 'var(--text2)' }}>
              {ex.basis === 'declared' ? 'the carrier’s own' : 'our own (default)'}
              {' '}· {ex.columns.length} column(s) · {ex.claim_count} claim line(s)
            </span>
            <label className="btn" style={{ fontSize: 12, cursor: 'pointer' }}>
              Upload the carrier’s claim file
              <input type="file" accept=".csv,.tsv,.txt" style={{ display: 'none' }}
                     onChange={e => { const f = e.target.files?.[0]; if (f) uploadLayout(f) }} />
            </label>
          </div>
          <p style={{ fontSize: 12, color: 'var(--text2)', margin: '6px 0 0', lineHeight: 1.55 }}>{ex.note}</p>
          {layoutMsg && <p style={{ fontSize: 12, color: 'var(--c-fg-166534)', margin: '6px 0 0' }}>{layoutMsg}</p>}
        </div>
      )}

      <div style={{ overflowX: 'auto' }}>
        <table style={{ width: '100%', borderCollapse: 'collapse' }}>
          <thead>
            <tr>
              <SortableTh field="mdn" sort={ns.sort} onSort={ns.toggle} style={th}>Phone number</SortableTh>
              <SortableTh field="store" sort={ns.sort} onSort={ns.toggle} style={th}>Store</SortableTh>
              <SortableTh field="rep" sort={ns.sort} onSort={ns.toggle} style={th}>Salesperson</SortableTh>
              <SortableTh field="imei" sort={ns.sort} onSort={ns.toggle} style={th}>Device</SortableTh>
              <SortableTh field="customer_plan" sort={ns.sort} onSort={ns.toggle} style={th}>Plan</SortableTh>
              <SortableTh field="activation_period" sort={ns.sort} onSort={ns.toggle} style={th}>Activated</SortableTh>
              {(win ? Array.from({ length: Math.max(0, win.month_to - win.month_from + 1) },
                                 (_, i) => win.month_from + i) : []).map(m => (
                <SortableTh key={m} field={`mon:${m}`} sort={ns.sort} onSort={ns.toggle}
                            style={{ ...th, textAlign: 'center' }}>M{m}</SortableTh>
              ))}
              <SortableTh field="checked" sort={ns.sort} onSort={ns.toggle}
                          style={{ ...th, textAlign: 'center' }}>Checked</SortableTh>
              <SortableTh field="customer_paid" sort={ns.sort} onSort={ns.toggle} style={th}>Customer paid</SortableTh>
              <SortableTh field="qualifies" sort={ns.sort} onSort={ns.toggle} style={th}>Qualify</SortableTh>
              <SortableTh field="claim" sort={ns.sort} onSort={ns.toggle}
                          style={{ ...th, textAlign: 'right' }}>Claim</SortableTh>
              <SortableTh field="why" sort={ns.sort} onSort={ns.toggle} style={th}>Why</SortableTh>
            </tr>
          </thead>
          <tbody>
            {ns.sorted.map(r => (
              <tr key={r.line_key}>
                <td style={{ ...td, fontFamily: 'var(--font-mono, monospace)' }}>{r.mdn}</td>
                <td style={td}>{r.store_address || r.store_code}</td>
                <td style={td}>{r.rep}</td>
                <td style={{ ...td, fontFamily: 'var(--font-mono, monospace)', fontSize: 12 }}>{r.imei}</td>
                <td style={td}>{r.customer_plan}</td>
                <td style={td}>{r.activation_period || ''}</td>
                {r.ladder.months.map(m => (
                  <td key={m.month_of_life} style={{ ...td, textAlign: 'center', color: STATE_COLOR[m.state] }}
                      title={STATE_TITLE[m.state]}>{STATE_MARK[m.state] || ''}</td>
                ))}
                <td style={{ ...td, textAlign: 'center' }}>
                  <input type="checkbox" checked={r.verification.checked}
                         disabled={saving === r.line_key || data?.evidence.verifications_ready === false}
                         onChange={e => saveCheck(r, { checked: e.target.checked })}
                         title="somebody has looked this line up in the carrier portal" />
                </td>
                <td style={td}>
                  <select value={r.verification.customer_paid} style={{ ...sel, padding: '3px 6px', fontSize: 12 }}
                          disabled={saving === r.line_key || data?.evidence.verifications_ready === false}
                          onChange={e => saveCheck(r, { customer_paid: e.target.value })}>
                    {ANSWERS.map(a => <option key={a} value={a}>{a}</option>)}
                  </select>
                </td>
                <td style={td}>
                  <select value={r.verification.qualifies} style={{ ...sel, padding: '3px 6px', fontSize: 12 }}
                          disabled={saving === r.line_key || data?.evidence.verifications_ready === false}
                          onChange={e => saveCheck(r, { qualifies: e.target.value })}>
                    {ANSWERS.map(a => <option key={a} value={a}>{a}</option>)}
                  </select>
                </td>
                <td style={{ ...td, textAlign: 'right', fontWeight: 600 }}>{money(r.claim.amount)}</td>
                <td style={{ ...td, color: 'var(--text2)', fontSize: 12, maxWidth: 320 }}>
                  {r.claim_reason}
                  {r.verification.checked_by &&
                    <> <span style={{ color: 'var(--text3)' }}>— {actorLabel(r.verification.checked_by)}</span></>}
                </td>
              </tr>
            ))}
            {!loading && filtered.length === 0 && (
              <tr><td style={{ ...td, color: 'var(--text2)' }} colSpan={20}>
                No line in this range is missing one of these months. Read that beside the notes above —
                an empty list and an unanswered question are different results.
              </td></tr>
            )}
          </tbody>
        </table>
      </div>
    </section>
  )
}
