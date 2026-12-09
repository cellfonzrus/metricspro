'use client'
import { useState, useEffect, useCallback, useMemo, Fragment } from 'react'
import Link from 'next/link'
import { api, fmt, localToday } from '@/lib/client'
import { useAuth } from '@/lib/auth-context'
import { apiCached, LOOKUP } from '@/lib/cache'
import { ExportColumn } from '@/lib/export'
import ReportShell from '@/components/ReportShell'
import { MarketStorePicker, type StoreOpt } from '../_lib/MarketStorePicker'
import { WorkflowNext } from '@/components/WorkflowNext'
import { buildStoreMarket } from '@/lib/store-market'
// RULE TWO — the bill-pay processor's NAME is the tenant's own word, never spelled in code
// (`useReportLabels().term`, mig 953; the same call cash-recon-management already makes).
import { useReportLabels } from '@/lib/report-labels'

// Cash Deposit Reconciliation (OWNER DIRECTIVE 2026-08-05) — cross-checks cash COLLECTED (Daily
// Closing + POS X-Report) against cash DEPOSITED (commcalc.bank_deposit), per tenant-defined category,
// net of tenant-configurable adjustments (excluded by default — see /closing/cash-config). RULE FOUR/
// FIVE: ReportShell exports + the standard filter set (date range + market/store via the shared
// cascade picker). Also hosts the "record a deposit" mini-form (reused by the short-deposit modal for
// a supplemental deposit) — the same POST /closing/bank-deposit endpoint every other deposit-recording
// surface in this module uses.
function monthAgo(): string {
  const d = new Date(); d.setDate(1); d.setMonth(d.getMonth() - 1)
  return d.toISOString().slice(0, 10)
}

type DepRow = {
  store_code: string; store_address: string; close_date: string;
  closing_cash_total: number; xreport_cash: number | null; xreport_available: boolean;
  category_id: string | null; category_name: string; basis: string | null;
  cash_collected: number; adjustments_applied: number; expected_deposit: number;
  total_deposited: number; variance: number; status: string; remaining_short: number;
  deposits: any[];
}

export default function DepositReconPage() {
  const [dateFrom, setDateFrom] = useState(monthAgo())
  const [dateTo, setDateTo] = useState(() => localToday())
  const [includeExpenses, setIncludeExpenses] = useState(false)
  const [includeBillPayments, setIncludeBillPayments] = useState(false)
  const [includeOther, setIncludeOther] = useState(false)
  const [categoryId, setCategoryId] = useState('')
  const [statusOnly, setStatusOnly] = useState('')   // '' | 'short' | 'over'
  const [data, setData] = useState<any>(null)
  const [loading, setLoading] = useState(true)
  const [err, setErr] = useState('')
  const [cats, setCats] = useState<any[]>([])
  const [stores, setStores] = useState<any[]>([])
  const [expanded, setExpanded] = useState<Record<string, boolean>>({})

  const [fMarkets, setFMarkets] = useState<string[]>([])
  const [fStores, setFStores] = useState<string[]>([])

  useEffect(() => {
    api('/api/v1/closing/deposit-categories').then((d: any) => setCats(d?.categories || [])).catch(() => {})
    apiCached('/api/v1/closing/stores', LOOKUP).then((s: any) => setStores(Array.isArray(s) ? s : (s?.stores || []))).catch(() => {})
  }, [])

  const storesForCascade: StoreOpt[] = useMemo(
    () => stores.filter((s: any) => s.store_code).map((s: any) => ({ id: s.store_code, label: s.store_address || s.store_code, market: s.market || null })),
    [stores])

  const load = useCallback(() => {
    setLoading(true); setErr('')
    const qs = new URLSearchParams({
      date_from: dateFrom, date_to: dateTo,
      include_expenses: String(includeExpenses), include_bill_payments: String(includeBillPayments),
      include_other_adj: String(includeOther),
    })
    if (categoryId) qs.set('category_id', categoryId)
    if (fStores.length) qs.set('stores', fStores.join(','))
    api(`/api/v1/closing/deposit-recon?${qs.toString()}`)
      .then(setData)
      .catch((e: any) => { setErr(e?.message || String(e)); setData(null) })
      .finally(() => setLoading(false))
  }, [dateFrom, dateTo, includeExpenses, includeBillPayments, includeOther, categoryId, fStores])
  useEffect(() => { load() }, [load])

  const marketByCode = useMemo(() => buildStoreMarket(stores), [stores])
  const fMarketsFold = useMemo(() => new Set(fMarkets.map(m => m.trim().toLowerCase())), [fMarkets])

  const days: any[] = data?.days || []
  const flatRows: DepRow[] = useMemo(() => {
    const out: DepRow[] = []
    for (const day of days) {
      if (fMarketsFold.size && !fMarketsFold.has(marketByCode.marketOf(day.store_code).trim().toLowerCase())) continue
      for (const c of day.categories || []) {
        out.push({ store_code: day.store_code, store_address: day.store_address, close_date: day.close_date,
          closing_cash_total: day.closing_cash_total, xreport_cash: day.xreport_cash, xreport_available: day.xreport_available,
          category_id: c.category_id, category_name: c.category_name, basis: c.basis,
          cash_collected: c.cash_collected, adjustments_applied: c.adjustments_applied,
          expected_deposit: c.expected_deposit, total_deposited: c.total_deposited,
          variance: c.variance, status: c.status, remaining_short: c.remaining_short, deposits: c.deposits })
      }
      if (day.uncategorized) {
        const u = day.uncategorized
        out.push({ store_code: day.store_code, store_address: day.store_address, close_date: day.close_date,
          closing_cash_total: day.closing_cash_total, xreport_cash: day.xreport_cash, xreport_available: day.xreport_available,
          category_id: null, category_name: 'Uncategorized', basis: null,
          cash_collected: 0, adjustments_applied: 0, expected_deposit: 0, total_deposited: u.total_deposited,
          variance: u.total_deposited, status: 'uncategorized', remaining_short: 0, deposits: u.deposits })
      }
      // OWNER 2026-09-02 ("cash deposit capture should be shown as a separate line item under cash
      // deposit recon"): the pickup-flow deposit CAPTURE (slip photo + OCR amount recorded at the
      // pickup) as its OWN line item on the day — evidence beside the bank_deposit numbers, never
      // summed into expected/deposited (one number, one source).
      if (day.pickup_deposit) {
        const p = day.pickup_deposit
        out.push({ store_code: day.store_code, store_address: day.store_address, close_date: day.close_date,
          closing_cash_total: day.closing_cash_total, xreport_cash: day.xreport_cash, xreport_available: day.xreport_available,
          category_id: null,
          category_name: `Deposit capture (pickup slips)${p.missing_slip ? ' — ⚠ slip missing' : ''}`, basis: null,
          cash_collected: 0, adjustments_applied: 0, expected_deposit: 0, total_deposited: p.amount,
          variance: 0, status: p.missing_slip ? 'missing_slip' : 'capture', remaining_short: 0,
          deposits: (p.deposits || []).map((d: any) => ({
            amount: d.amount, employee_name: d.employee_name, created_at: d.deposited_at,
            capture: true, kind: d.kind, has_slip: d.has_slip, slip_url: d.deposit_slip_url, flagged: d.flagged,
          })) })
      }
    }
    return out
  }, [days, fMarketsFold, marketByCode])

  const filtered = useMemo(() => statusOnly ? flatRows.filter(r => r.status === statusOnly) : flatRows, [flatRows, statusOnly])

  const columns: ExportColumn[] = useMemo(() => [
    { header: 'Date', field: 'close_date', type: 'date', role: 'date', get: (r: DepRow) => r.close_date },
    { header: 'Store', field: 'store_address', role: 'store', get: (r: DepRow) => r.store_address },
    { header: 'Category', field: 'category_name', get: (r: DepRow) => r.category_name },
    { header: 'Closing cash (declared)', field: 'closing_cash_total', money: true, get: (r: DepRow) => r.closing_cash_total },
    { header: 'X-Report cash', field: 'xreport_cash', money: true, get: (r: DepRow) => r.xreport_available ? r.xreport_cash : 'pending' as any },
    { header: 'Cash collected (basis)', field: 'cash_collected', money: true, get: (r: DepRow) => r.cash_collected },
    { header: 'Adjustments applied', field: 'adjustments_applied', money: true, get: (r: DepRow) => r.adjustments_applied },
    { header: 'Expected deposit', field: 'expected_deposit', money: true, get: (r: DepRow) => r.expected_deposit },
    { header: 'Deposited', field: 'total_deposited', money: true, get: (r: DepRow) => r.total_deposited },
    { header: 'Variance', field: 'variance', money: true, get: (r: DepRow) => r.variance },
    { header: 'Status', field: 'status', get: (r: DepRow) => r.status.toUpperCase() },
    { header: 'Remaining short', field: 'remaining_short', money: true, get: (r: DepRow) => r.remaining_short },
  ], [])

  // ── Record a deposit (+ short-deposit modal) ──────────────────────────────────────────────────────
  const [dep, setDep] = useState({ close_date: localToday(), store_code: '', category_id: '', amount: '', employee_name: '', note: '' })
  const [depMsg, setDepMsg] = useState('')
  const [depBusy, setDepBusy] = useState(false)
  const [shortModal, setShortModal] = useState<any>(null)   // {recon, depositId, store_code, close_date, category_id}
  const [shortReason, setShortReason] = useState('')
  const [supplementalAmt, setSupplementalAmt] = useState('')

  async function saveDeposit(extra?: any) {
    const payload = { ...dep, amount: Number(extra?.amount ?? dep.amount) || 0, ...extra }
    if (!payload.store_code || !payload.category_id || !payload.amount) {
      setDepMsg('❌ Pick a store, a category, and enter an amount.'); return
    }
    setDepBusy(true); setDepMsg('')
    try {
      const r: any = await api('/api/v1/closing/bank-deposit', { method: 'POST', body: JSON.stringify(payload) })
      setDepMsg('✅ Deposit recorded.')
      if (r?.recon?.is_short) {
        setShortModal({ recon: r.recon, depositId: r.row?.id, store_code: payload.store_code,
          close_date: payload.close_date, category_id: payload.category_id })
        setShortReason(''); setSupplementalAmt('')
      } else {
        setDep(d => ({ ...d, amount: '', employee_name: '' }))
      }
      load()
    } catch (e: any) { setDepMsg('❌ ' + (e?.message || e)) }
    setDepBusy(false)
  }

  async function saveShortReason(willDepositMore: boolean) {
    if (!shortModal?.depositId) return
    try {
      await api(`/api/v1/closing/bank-deposit/${shortModal.depositId}`, {
        method: 'PUT', body: JSON.stringify({ short_reason: shortReason, will_deposit_more: willDepositMore }),
      })
    } catch { /* best-effort */ }
    if (!willDepositMore) { setShortModal(null); setDep(d => ({ ...d, amount: '', employee_name: '' })); load() }
  }

  async function saveSupplemental() {
    if (!shortModal || !supplementalAmt) return
    setDepBusy(true)
    try {
      const r: any = await api('/api/v1/closing/bank-deposit', {
        method: 'POST', body: JSON.stringify({
          close_date: shortModal.close_date, store_code: shortModal.store_code, category_id: shortModal.category_id,
          amount: Number(supplementalAmt) || 0, employee_name: dep.employee_name, parent_deposit_id: shortModal.depositId,
          will_deposit_more: false,
        }),
      })
      setShortModal(null); setSupplementalAmt(''); setDep(d => ({ ...d, amount: '', employee_name: '' })); load()
    } catch (e: any) { setDepMsg('❌ ' + (e?.message || e)) }
    setDepBusy(false)
  }

  const inp = { padding: '6px 9px', borderRadius: 7, border: '1px solid var(--border)', fontSize: 13, background: 'var(--surface)' }
  const shortCount = flatRows.filter(r => r.status === 'short').length
  const overCount = flatRows.filter(r => r.status === 'over').length

  return (
    <div>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', flexWrap: 'wrap', gap: 8, marginBottom: 6 }}>
        <div>
          <h1 style={{ fontSize: 22, fontWeight: 700, margin: 0 }}>💵 Cash Deposit Reconciliation</h1>
          <p className="pg-note" style={{ color: 'var(--text2)', fontSize: 14, margin: '4px 0 0', maxWidth: 780 }}>
            For every day with a recorded deposit: cash collected (Daily Closing + POS X-Report) vs cash
            deposited, per category, minus any adjustments you choose to include below (excluded by
            default). <Link href="/closing/deposit-categories" style={{ color: 'var(--accent)' }}>Manage categories</Link>.
          </p>
        </div>
        <Link href="/closing" className="btn btn-secondary" style={{ fontSize: 13 }}>← Dashboard</Link>
      </div>

      {/* Record a deposit */}
      <div className="card" style={{ padding: 14, marginBottom: 12, display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap' }}>
        <strong style={{ fontSize: 13 }}>Record a deposit:</strong>
        <input type="date" style={inp} value={dep.close_date} onChange={e => setDep(d => ({ ...d, close_date: e.target.value }))} />
        <select style={inp} value={dep.store_code} onChange={e => setDep(d => ({ ...d, store_code: e.target.value }))}>
          <option value="">Store…</option>
          {stores.map((s, i) => <option key={i} value={s.store_code}>{s.store_address || s.store_code}</option>)}
        </select>
        <select style={inp} value={dep.category_id} onChange={e => setDep(d => ({ ...d, category_id: e.target.value }))}>
          <option value="">Category…</option>
          {cats.map((c: any) => <option key={c.id || c.name} value={c.id || ''}>{c.name}</option>)}
        </select>
        <input style={{ ...inp, width: 110 }} inputMode="decimal" placeholder="Amount $" value={dep.amount} onChange={e => setDep(d => ({ ...d, amount: e.target.value }))} />
        <input style={{ ...inp, width: 130 }} placeholder="Deposited by" value={dep.employee_name} onChange={e => setDep(d => ({ ...d, employee_name: e.target.value }))} />
        <button className="btn" disabled={depBusy} onClick={() => saveDeposit()} style={{ background: 'var(--accent)', color: 'var(--c-fg-ffffff)' }}>{depBusy ? 'Saving…' : 'Save'}</button>
        {depMsg && <span style={{ fontSize: 12, color: depMsg.startsWith('❌') ? 'var(--c-fg-b91c1c)' : 'var(--text2)' }}>{depMsg}</span>}
      </div>

      <div className="card" style={{ padding: '10px 14px', display: 'flex', gap: 12, alignItems: 'center', marginBottom: 12, flexWrap: 'wrap' }}>
        <span style={{ fontSize: 12, display: 'flex', gap: 4, alignItems: 'center' }}>
          <input type="date" className="select" value={dateFrom} onChange={e => setDateFrom(e.target.value)} />
          →<input type="date" className="select" value={dateTo} onChange={e => setDateTo(e.target.value)} />
        </span>
        <MarketStorePicker
          stores={storesForCascade}
          selectedMarkets={fMarkets} onMarketsChange={setFMarkets}
          selectedStores={fStores} onStoresChange={setFStores}
        />
        <select className="select" value={categoryId} onChange={e => setCategoryId(e.target.value)}>
          <option value="">All categories</option>
          {cats.map((c: any) => <option key={c.id || c.name} value={c.id || ''}>{c.name}</option>)}
        </select>
        <select className="select" value={statusOnly} onChange={e => setStatusOnly(e.target.value)}>
          <option value="">All statuses</option>
          <option value="short">Short only</option>
          <option value="over">Over only</option>
        </select>
        <label style={{ fontSize: 12, display: 'flex', alignItems: 'center', gap: 5 }}>
          <input type="checkbox" checked={includeExpenses} onChange={e => setIncludeExpenses(e.target.checked)} /> Include expenses
        </label>
        <label style={{ fontSize: 12, display: 'flex', alignItems: 'center', gap: 5 }}>
          <input type="checkbox" checked={includeBillPayments} onChange={e => setIncludeBillPayments(e.target.checked)} /> Include bill payments
        </label>
        <label style={{ fontSize: 12, display: 'flex', alignItems: 'center', gap: 5 }}>
          <input type="checkbox" checked={includeOther} onChange={e => setIncludeOther(e.target.checked)} /> Include other adjustments
        </label>
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3,1fr)', gap: 14, marginBottom: 16 }}>
        <Stat label="Rows" value={String(filtered.length)} />
        <Stat label="Short" value={String(shortCount)} color={shortCount ? 'var(--c-fg-dc2626)' : 'var(--c-fg-059669)'} />
        <Stat label="Over" value={String(overCount)} color={overCount ? 'var(--c-fg-b45309)' : 'var(--c-fg-059669)'} />
      </div>

      {loading ? (
        <div style={{ display: 'flex', justifyContent: 'center', padding: 60 }}><div className="spinner" /></div>
      ) : err ? (
        <div className="card" style={{ padding: 16, color: 'var(--c-fg-b91c1c)' }}>Error: {err}</div>
      ) : (
        <>
          <ReportShell title="Cash Deposit Reconciliation" subtitle={`${dateFrom} → ${dateTo}`}
            filename={`cash-deposit-recon_${dateFrom}_${dateTo}`} columns={columns} rows={filtered} />
          <div className="card" style={{ padding: 0, marginTop: 12, overflow: 'auto' }}>
            {filtered.map((r, i) => (
              <div key={i} style={{ borderTop: i ? '1px solid var(--border)' : undefined, padding: '8px 12px' }}>
                <div style={{ cursor: 'pointer', fontSize: 12, color: 'var(--text3)' }}
                  onClick={() => setExpanded(e => ({ ...e, [i]: !e[i] }))}>
                  {expanded[i] ? '▾' : '▸'} {r.deposits.length} deposit(s) — {r.store_address} · {r.close_date} · {r.category_name}
                </div>
                {expanded[i] && r.deposits.map((d: any, j: number) => (
                  <div key={j} style={{ fontSize: 12, padding: '4px 0 4px 18px', color: 'var(--text2)' }}>
                    {fmt(d.amount)} {d.is_supplemental ? '(supplemental) ' : ''}{d.capture ? `(${d.kind === 'billpay' ? 'bill-pay ' : ''}pickup capture) ` : ''}
                    by {d.employee_name || d.recorded_by || '—'} at {d.created_at || '—'}
                    {d.short_reason ? ` — reason: ${d.short_reason}` : ''}
                    {d.capture && (d.has_slip
                      ? <> · <a href={d.slip_url} target="_blank" rel="noreferrer" style={{ color: 'var(--accent)' }}>slip</a></>
                      : <span style={{ color: 'var(--c-fg-dc2626)', fontWeight: 600 }}> · ⚠ no deposit slip on file</span>)}
                    {d.flagged ? <span style={{ color: 'var(--c-fg-b45309)' }}> · amount flagged</span> : null}
                  </div>
                ))}
              </div>
            ))}
          </div>
        </>
      )}

      {/* THE SCREEN'S FILTERS REACH THIS SECTION TOO (owner 2026-10-10: "Need filter standard in
          deposit accountability section"). The board shipped reading only the date range, so on a
          page whose header carries market and store pickers the accountability table below ignored
          both — the one surface in this module that could not answer "this market". The same
          selections now go to `/closing/deposit-accountability`, which applies them through the
          same three resolvers as every other closing endpoint. ONE filter bar, everything on the
          page obeying it: a second set of pickers inside the card would be a second answer to
          "what am I looking at". */}
      <AccountabilityBoard dateFrom={dateFrom} dateTo={dateTo} markets={fMarkets} stores={fStores} />

      {shortModal && (
        <div style={{ position: 'fixed', inset: 0, background: 'rgba(0,0,0,.5)', display: 'flex', alignItems: 'center', justifyContent: 'center', zIndex: 50 }}>
          <div className="card" style={{ padding: 20, maxWidth: 420, width: '90%' }}>
            <h3 style={{ margin: 0, fontSize: 16 }}>⚠️ Cash deposit is short by {fmt(shortModal.recon.remaining_short)}</h3>
            <p style={{ fontSize: 13, color: 'var(--text2)' }}>
              Expected {fmt(shortModal.recon.expected_deposit)}, deposited {fmt(shortModal.recon.total_deposited_today)} so far.
            </p>
            <textarea style={{ width: '100%', minHeight: 70, padding: 8, borderRadius: 6, border: '1px solid var(--border)', fontSize: 13 }}
              placeholder="Reason for the short deposit…" value={shortReason} onChange={e => setShortReason(e.target.value)} />
            <div style={{ display: 'flex', gap: 8, marginTop: 10, flexWrap: 'wrap', alignItems: 'center' }}>
              <input style={{ ...inp, width: 110 }} inputMode="decimal" placeholder="More $ now?" value={supplementalAmt}
                onChange={e => setSupplementalAmt(e.target.value)} />
              <button className="btn" disabled={depBusy || !supplementalAmt} onClick={saveSupplemental}
                style={{ background: 'var(--accent)', color: 'var(--c-fg-ffffff)' }}>I&apos;ll deposit more now</button>
              <button className="btn btn-secondary" onClick={async () => { await saveShortReason(true); }}>Save reason — will deposit more later</button>
              <button className="btn btn-secondary" onClick={async () => { await saveShortReason(false); }}>Save reason — that&apos;s final</button>
            </div>
          </div>
        </div>
      )}
      <WorkflowNext here="/closing/deposit-recon" />
    </div>
  )
}

// ── Deposit Accountability board (owner directive 2026-09-02, mig 943) ────────────────────────
// "if the cash has been handed over to the management then a check box should be there for all
// the dates of which the cash has been handed over to the management - then the management
// should be able to confirm that the cash has been received by them in the system as a check
// box and making the color green for the days the cash has been accounted for whether deposit
// or handed over, it should be a similar workflow as did for the approval."
// The approval-workflow mirror (payroll approvals precedent): pending → confirmed with actor +
// timestamp. GREEN day ⇔ every picked-up envelope is accounted (deposited WITH slip, or handed
// AND management-confirmed). The confirm checkbox is management-only (server-gated fail-closed,
// same gate as Cash Recon (Management)); everyone in span sees the board read-only. Marking a
// day "handed over" records the existing handed_to_mgmt disposition on each still-undisposed
// picked-up envelope (the same POST /pickup/deposit machinery the pickup pages use — no second
// write path); it is one-way here, like any disposition (undo stays a deliberate act).
// ── A COLUMN NAMED FOR AN EVENT REPORTS WHAT WAS RECORDED AT THAT EVENT ───────────────────────
// OWNER REPORT 2026-12-08 (B-559 / 2026-11-05): *"I don't see a figure of 25.94 on dm verify I see
// 25.94 under handed over under cash deposit recon - what is going on"*. That envelope's DECLARED
// snapshot is $25.94 and its hand-over record says $0.00 was handed over, so the column headed
// "Handed over" was showing the expectation. The server now sends the recorded figure beside the
// declared one, from the one home that asks every door a count can be recorded at
// (`pickup_actual.collected_total`, index §48.10) — this screen only renders what it is given and
// never picks a door itself.
// WHERE AN EXPECTED FIGURE COMES FROM, as the server sends it (owner report 2026-12-09). Named for
// what each figure IS. Every part is optional: an absent part means nobody recorded it, which is a
// different statement from $0.00, and the panel below says "not recorded" rather than a zero.
type ExpectedParts = {
  total_cash?: number | null; billpay_cash?: number | null; billpay_basis?: string | null
  store_cash?: number | null; envelope_expected?: number | null; note?: string | null
}
type ExpectedTotals = {
  total_cash?: number | null; billpay_cash?: number | null; store_cash?: number | null
  bases?: Record<string, number>; envelopes?: number; missing_parts?: number
}
type BoardEnvelope = {
  employee_name?: string | null; kind?: string; state?: string
  actual_picked_amount?: number | null; pickup_variance?: number | null
  pickup_variance_reason?: string | null; expected_parts?: ExpectedParts | null
}
type BoardDay = {
  expected_breakdown?: ExpectedTotals; envelopes?: BoardEnvelope[]
  collected?: CollectedBlock; pickup_day_variance?: number | null; pickup_day_reason?: string | null
}

type CollectedBlock = {
  collected_total: number | null; declared_total: number | null; measured_total: number | null
  measured_rows: number; unmeasured_rows: number; incomparable_rows: number
}

// The recorded figure, with the declared one named beside it whenever the two differ, and the word
// "declared" wherever nobody counted — so a figure nobody measured never wears a measurement's
// clothes, which is the whole defect being fixed here.
function recordedFigure(b: CollectedBlock | undefined, declared: number) {
  const c = b?.collected_total
  if (c == null) return <span>{fmt(declared)}</span>
  const measured = (b?.measured_rows || 0) > 0
  const gap = Math.abs(c - declared) >= 0.005
  return <>
    <span>{fmt(c)}</span>
    {!measured
      ? <span style={{ color: 'var(--text3)' }} title="Nobody counted this cash — this is the envelope's declared amount, not a measurement">{' '}· declared</span>
      : <>
          {gap ? <span style={{ color: 'var(--c-fg-b45309)' }} title={`The envelope was declared to hold ${fmt(declared)}; this is what was recorded as actually collected`}>{' '}· declared {fmt(declared)}</span> : null}
          {(b?.unmeasured_rows || 0) > 0 ? <span style={{ color: 'var(--text3)' }} title="Some envelopes of this day were never counted, so their declared amount is included above">{' '}· {b?.unmeasured_rows} not counted</span> : null}
        </>}
  </>
}

// CASH SHORT BY DM (owner directive 2026-09-08: "if the cash is short then it should generate a
// cash short report by DM"). Rendered on the accountability board rather than as a fourth screen:
// the board's own payload already carries it (`by_dm`), folded server-side from the very rows below
// via deposit_accountability.dm_shortage_rows, so the report and the board can never disagree and
// no second query exists to drift. Short/over is not re-derived anywhere — it is the mig-949 pickup
// variance (envelope_report's count_fields truth table).
//
// UNCOUNTED IS NOT SHORT, and the panel says so out loud: an envelope collected sealed has no count
// and belongs in neither bucket. A DM with a clean report and 40 uncounted envelopes has not been
// cleared of anything, and the numbers must not imply they have.
function CashShortByDm({ rows, summary }: { rows: any[]; summary: any }) {
  const [open, setOpen] = useState(false)
  const [showAll, setShowAll] = useState(false)
  if (!rows.length) return null
  const shortRows = rows.filter(r => r.is_short)
  const view = showAll ? rows : shortRows
  const cellS: React.CSSProperties = { padding: '6px 10px', borderTop: '1px solid var(--border)', fontSize: 12.5, whiteSpace: 'nowrap' }
  return (
    <div style={{ marginBottom: 10, border: '1px solid var(--border)', borderRadius: 8, overflow: 'hidden' }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap', padding: '8px 12px',
        background: summary.dms_short ? 'rgba(220,38,38,0.08)' : 'var(--surface2)', cursor: 'pointer' }}
        onClick={() => setOpen(o => !o)}>
        <span style={{ fontSize: 13, fontWeight: 700 }}>{summary.dms_short ? '⚠' : '✓'} Cash short by DM</span>
        <span style={{ fontSize: 12, color: 'var(--text2)' }}>
          {summary.dms_short
            ? <><b style={{ color: 'var(--c-fg-dc2626)' }}>{fmt(Math.abs(summary.short_amount || 0))}</b> short across {summary.short_rows} envelope{summary.short_rows === 1 ? '' : 's'} · {summary.dms_short} of {summary.dms} DM{summary.dms === 1 ? '' : 's'}</>
            : <>No short pickups counted in this range.</>}
          {summary.over_rows ? <span style={{ color: 'var(--c-fg-b45309)' }}> · {summary.over_rows} over (+{fmt(summary.over_amount || 0)})</span> : null}
          {summary.uncounted_rows ? <span style={{ color: 'var(--text3)' }}> · {summary.uncounted_rows} envelope{summary.uncounted_rows === 1 ? '' : 's'} collected sealed (not counted — neither short nor over)</span> : null}
        </span>
        <span style={{ marginLeft: 'auto', fontSize: 11, color: 'var(--text3)' }}>{open ? '▾ hide' : '▸ show'}</span>
      </div>
      {open && (
        <div style={{ padding: '4px 0 8px' }}>
          <div style={{ padding: '6px 12px', fontSize: 11.5, color: 'var(--text3)' }}>
            Short = the DM counted LESS than the envelope declared, at pickup time. Only envelopes the DM
            actually counted appear here; an envelope collected sealed is reported as uncounted, never as
            short. {shortRows.length === 0 && !showAll ? 'Nothing is short — ' : ''}
            <a onClick={(e) => { e.stopPropagation(); setShowAll(s => !s) }}
               style={{ color: 'var(--accent)', cursor: 'pointer', textDecoration: 'underline' }}>
              {showAll ? 'show only DMs with a shortage' : `show all ${rows.length} DM${rows.length === 1 ? '' : 's'}`}
            </a>
          </div>
          {view.length === 0 ? null : (
            <div className="table-wrapper" style={{ overflowX: 'auto' }}>
              <table style={{ width: '100%', borderCollapse: 'collapse' }}>
                <thead><tr style={{ background: 'var(--surface2)' }}>
                  {['DM (picked up by)', 'Short', 'Envelopes short', 'Over', 'Counted', 'Sealed / uncounted', 'Declared', 'Counted total', 'Stores · days'].map((h, i) =>
                    <th key={i} style={{ textAlign: i === 0 ? 'left' : 'right', padding: '7px 10px', fontSize: 11, fontWeight: 600, color: 'var(--text2)', whiteSpace: 'nowrap' }}>{h}</th>)}
                </tr></thead>
                <tbody>
                  {view.map((r: any) => (
                    <Fragment key={r.dm}>
                      <tr style={{ background: r.is_short ? 'rgba(220,38,38,0.06)' : undefined }}>
                        <td style={{ ...cellS, fontWeight: 600 }}>{r.dm}</td>
                        <td style={{ ...cellS, textAlign: 'right', color: r.is_short ? 'var(--c-fg-dc2626)' : 'var(--text3)', fontWeight: r.is_short ? 700 : 400 }}>
                          {r.short_rows ? fmt(Math.abs(r.short_amount)) : '—'}</td>
                        <td style={{ ...cellS, textAlign: 'right' }}>{r.short_rows || '—'}</td>
                        <td style={{ ...cellS, textAlign: 'right', color: r.over_rows ? 'var(--c-fg-b45309)' : 'var(--text3)' }}>{r.over_rows ? `+${fmt(r.over_amount)}` : '—'}</td>
                        <td style={{ ...cellS, textAlign: 'right' }}>{r.counted_rows}</td>
                        <td style={{ ...cellS, textAlign: 'right', color: 'var(--text3)' }}>{r.uncounted_rows}</td>
                        <td style={{ ...cellS, textAlign: 'right' }}>{fmt(r.declared_total)}</td>
                        <td style={{ ...cellS, textAlign: 'right' }}>{r.counted_rows ? fmt(r.actual_total) : '—'}</td>
                        <td style={{ ...cellS, textAlign: 'right', color: 'var(--text3)' }}>{r.stores_count} · {r.days_count}</td>
                      </tr>
                      {/* the actual short envelopes, so the report names the cash and not just the DM */}
                      {(r.shorts || []).map((s: any, i: number) => (
                        <tr key={`${r.dm}|${i}`}>
                          <td style={{ ...cellS, paddingLeft: 26, fontSize: 11.5, color: 'var(--text2)' }} colSpan={3}>
                            ↳ {s.day} · {s.store_name || s.store_code} · {s.employee_name || '—'}
                            {s.kind === 'billpay' ? <span style={{ color: 'var(--text3)' }}> (bill-pay)</span> : null}
                            {s.envelope_opened ? <span style={{ color: 'var(--text3)' }}> · 📂 opened</span> : null}
                          </td>
                          <td style={{ ...cellS, textAlign: 'right', fontSize: 11.5, color: 'var(--c-fg-dc2626)', fontWeight: 700 }} colSpan={2}>{fmt(s.variance)}</td>
                          <td style={{ ...cellS, textAlign: 'right', fontSize: 11.5, color: 'var(--text3)' }} colSpan={4}>
                            declared {fmt(s.declared)} · counted {fmt(s.actual)}
                          </td>
                        </tr>
                      ))}
                    </Fragment>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </div>
  )
}

function AccountabilityBoard({ dateFrom, dateTo, markets, stores }: {
  dateFrom: string; dateTo: string; markets: string[]; stores: string[]
}) {
  const { user } = useAuth()
  const [data, setData] = useState<any>(null)
  const [loading, setLoading] = useState(true)
  const [busyKey, setBusyKey] = useState('')
  const [msg, setMsg] = useState('')
  const [openEnv, setOpenEnv] = useState<any>(null)   // the envelope being opened and counted
  const [handModal, setHandModal] = useState<any>(null)   // the day whose envelopes are being handed over
  const [openDay, setOpenDay] = useState<Record<string, boolean>>({})   // days showing their cash breakdown
  // THE TENANT'S OWN WORD for the bill-pay processor (the house org calls it ePay). Neutral noun
  // behind it, so a tenant that has declared nothing still reads sensibly.
  const { term } = useReportLabels()
  const procName = term('processor', 'Bill-pay')

  const mKey = markets.join(','), sKey = stores.join(',')
  const load = useCallback(() => {
    if (!dateFrom || !dateTo) return
    setLoading(true)
    const qs = new URLSearchParams({ start: dateFrom, end: dateTo })
    if (sKey) qs.set('stores', sKey)
    if (mKey) qs.set('markets', mKey)
    api(`/api/v1/closing/deposit-accountability?${qs.toString()}`)
      .then(setData).catch(() => setData(null)).finally(() => setLoading(false))
  }, [dateFrom, dateTo, mKey, sKey])
  useEffect(() => { load() }, [load])

  const rows: any[] = data?.rows || []
  const s = data?.summary || {}
  const rowKey = (r: any) => `${r.day}|${r.store_code}`
  const envKey = (r: any, e: any) => `${r.day}|${r.store_code}|${e.employee_name || ''}|${e.kind || 'cash'}`

  async function confirmDay(r: any, checked: boolean) {
    setBusyKey(rowKey(r)); setMsg('')
    try {
      const res: any = await api('/api/v1/closing/deposit-mgmt-confirm', { method: 'POST', body: JSON.stringify({
        store_code: r.store_code, close_date: r.day, confirmed: checked, confirmed_by: user?.full_name || 'management',
      }) })
      setMsg(res.note ? `ℹ️ ${res.note}` : checked ? `✅ Receipt confirmed for ${r.store_name || r.store_code} · ${r.day}.` : `↩️ Confirmation revoked for ${r.store_name || r.store_code} · ${r.day}.`)
      load()
    } catch (e: any) { setMsg('❌ ' + (e?.message || e)) }
    finally { setBusyKey('') }
  }

  // HAND-OVER NOW RECORDS AN AMOUNT (owner 2026-10-10: "the field to enter the cash pick[ed] by
  // the manag[e]ment or handed over to the manag[e]ment"). A hand-over used to record only WHO and
  // WHEN, so management confirmed receipt with a checkbox and no figure ever stated what they
  // actually received — a hand-over short by $200 looked exactly like one that tied. The amount
  // goes to the SAME `deposit_amount` / `declared_amount` pair a deposit already records, through
  // the same endpoint, so the mismatch flag works identically on both dispositions. Per envelope,
  // because that is the grain the money is at; left blank it behaves exactly as before.
  // THE CORRECTION REACHES THE MANAGEMENT STEP (owner report 2026-12-05). Rajiv opened eight
  // envelopes, typed what he had counted, and then handed them over — and the hand-over asked for
  // the figure again with an empty box, so what reached management was the envelope's old snapshot.
  // A count already recorded on the envelope IS the corrected figure, so it is what this box
  // starts with; it stays editable, because management may count the bag again, and an envelope
  // with no count still opens blank (an absence is never pre-filled with a guess).
  type CountedEnv = { state?: string; employee_name?: string; kind?: string
                      actual_picked_amount?: number | null }
  const handoverPrefill = (r: { envelopes?: CountedEnv[] }) => Object.fromEntries(
    (r.envelopes || [])
      .filter((e: CountedEnv) => e.state === 'undisposed'
        && e.actual_picked_amount !== null && e.actual_picked_amount !== undefined)
      .map((e: CountedEnv) => [envKey(r, e), String(e.actual_picked_amount)]))

  async function markHanded(r: any, amounts?: Record<string, string>) {
    const undisposed = (r.envelopes || []).filter((e: any) => e.state === 'undisposed')
    if (!undisposed.length) return
    setBusyKey(rowKey(r)); setMsg('')
    try {
      for (const e of undisposed) {
        const raw = amounts?.[envKey(r, e)]
        const amt = raw !== undefined && String(raw).trim() !== '' ? Number(raw) : undefined
        await api(e.kind === 'billpay' ? '/api/v1/closing/billpay-pickup/deposit' : '/api/v1/closing/pickup/deposit', {
          method: 'POST', body: JSON.stringify({
            store_code: r.store_code, close_date: r.day, employee_name: e.employee_name,
            disposition: 'handed_to_mgmt', handed_to: user?.full_name || undefined,
            ...(Number.isFinite(amt as number) ? { deposit_amount: amt } : {}),
          }),
        })
      }
      setMsg(`🤝 ${undisposed.length} envelope(s) marked handed to management for ${r.store_name || r.store_code} · ${r.day} — awaiting management confirmation.`)
      load()
    } catch (e: any) { setMsg('❌ ' + (e?.message || e)) }
    finally { setBusyKey('') }
  }

  // OPEN A SEALED ENVELOPE HERE (owner 2026-10-10: "if the cash is not opened in cash pickup or
  // epay pick up it should [have] the option to open on this module"). It posts the SAME
  // open-and-count statement the pickup screens post — `envelope_opened` plus the count — to the
  // same pickup row, through `/pickup/open-count` (the billpay sibling for a bill-pay envelope).
  // The server runs the same gate: opened means the count is required. Nothing here re-derives
  // short/over; the board's existing chips read the stored count back.
  async function saveOpenCount() {
    const o = openEnv
    if (!o) return
    setBusyKey(o.rowK); setMsg('')
    try {
      const res: any = await api(o.kind === 'billpay'
        ? '/api/v1/closing/billpay-pickup/open-count' : '/api/v1/closing/pickup/open-count', {
        method: 'POST', body: JSON.stringify({
          store_code: o.store_code, close_date: o.day, employee_name: o.employee_name,
          envelope_opened: true, actual_amount: o.amount,
          counted_by: (o.counted_by || '').trim() || user?.full_name || undefined,
          // WHY it was changed, when this is a correction rather than a first count (mig 1071).
          note: (o.note || '').trim() || undefined,
        }),
      })
      // 'not_comparable' must NOT fall through to "matches" — that is the wrong answer, and it is
      // the one the old else-branch would have given (owner question 2026-10-10).
      const verdict = res?.status === 'short' ? `⚠ SHORT ${fmt(res.variance)}`
        : res?.status === 'over' ? `+${fmt(res.variance)} over`
        : res?.status === 'not_comparable'
          ? `not scored — ${res?.basis_reason || 'the expected figure counts a different cash than the envelope holds'}`
          : 'matches the expected amount'
      // A CORRECTION SAYS SO, and so does a trail that could not be written — "saved but its
      // history was not recorded" is a real state and hiding it is the silent-degradation defect.
      const corr = res?.corrections ? ` ${res.corrections} figure(s) changed and recorded.` : ''
      const nohist = res?.history_recorded === false
        ? ` ⚠ ${res?.history_detail || 'the correction history could not be recorded'}.` : ''
      setMsg(`📂 ${o.editing ? 'Corrected to' : 'Opened and counted'} ${fmt(res?.actual_picked_amount)} against ${fmt(res?.declared_amount)} expected — ${verdict}.${corr}${nohist}`)
      setOpenEnv(null)
      load()
    } catch (e: any) { setMsg('❌ ' + (e?.message || e)) }
    finally { setBusyKey('') }
  }

  function dayStatus(r: any) {
    if (r.green) return <span style={{ color: 'var(--c-fg-059669)', fontWeight: 700 }}>✅ accounted</span>
    const bits: React.ReactNode[] = []
    if (r.missing_slip_rows) bits.push(<span key="s" style={{ color: 'var(--c-fg-dc2626)', fontWeight: 600 }}>⚠ {r.missing_slip_rows} deposit(s) missing the slip</span>)
    if (r.unconfirmed_rows) bits.push(<span key="c" style={{ color: 'var(--c-fg-b45309)', fontWeight: 600 }}>🤝 awaiting mgmt confirmation</span>)
    if (r.undisposed_rows) bits.push(<span key="u" style={{ color: 'var(--text2)' }}>{r.undisposed_rows} pickup(s) not yet deposited/handed</span>)
    if (!bits.length) bits.push(<span key="n" style={{ color: 'var(--text3)' }}>no picked-up envelopes</span>)
    return <span style={{ display: 'inline-flex', gap: 8, flexWrap: 'wrap' }}>{bits}</span>
  }

  // Actual-vs-declared at pickup time (owner 2026-09-04, mig 949): a SHORT pickup is visible on
  // the day — display + flag only, it never gates green (the money posture is the owner-gated
  // pickup_actual_relieves_cash knob, not this board).
  // NOT COMPARABLE IS NOT A SHORTAGE, AND NOT A MATCH (owner question 2026-10-10). Where the
  // expected figure nets bill-payment cash by the POS and the envelope was netted by the rep's own
  // declared figure, the server refuses the comparison and sends the count as not-comparable. It is
  // shown as its own neutral chip: hiding it would lose a real finding, and colouring it red would
  // accuse somebody of the POS-versus-declared gap as though it were missing cash.
  function pickupVarianceChip(r: any) {
    const nc = r.pickup_not_comparable_rows || 0
    if (!r.pickup_short_rows && !r.pickup_over_rows && !nc) return null
    return (
      <span>
        {r.pickup_short_rows ? <span title={`DM-recorded count vs the envelope's expected figure: net ${fmt(r.pickup_variance_total)}`} style={{ color: 'var(--c-fg-dc2626)', fontWeight: 700 }}> · ⚠ {r.pickup_short_rows} short pickup{r.pickup_short_rows === 1 ? '' : 's'} ({fmt(r.pickup_variance_total)})</span> : null}
        {!r.pickup_short_rows && r.pickup_over_rows ? <span title={`DM-recorded count vs the envelope's expected figure: net ${fmt(r.pickup_variance_total)}`} style={{ color: 'var(--c-fg-b45309)', fontWeight: 600 }}> · +{fmt(r.pickup_variance_total)} over</span> : null}
        {nc ? <span title="Counted, but the expected figure counts a different cash than the envelope holds — so it cannot be scored short or over. Open the envelope to see why." style={{ color: 'var(--text3)', fontWeight: 600 }}> · {nc} not comparable</span> : null}
      </span>
    )
  }

  // ── WHERE THE DAY'S EXPECTED CASH COMES FROM ─────────────────────────────────────────────────
  // OWNER REPORT 2026-12-09: *"the system should show where the discrepancy is coming from not just
  // 79.63 short , the details of cash should be listed below where it is store cash or epay cash"*.
  // A single difference is not traceable, so the parts are listed: the whole declared drawer, the
  // bill-pay cash taken out of it and on WHICH basis, the store cash that leaves, and what
  // the DM actually counted. Every figure arrives from the server's own derivation — the same one
  // the pickup screen shows — so this panel and that screen cannot disagree.
  function cashBreakdown(r: BoardDay) {
    const b: ExpectedTotals = r.expected_breakdown || {}
    const envs: BoardEnvelope[] = (r.envelopes || []).filter(e => e.state !== 'unpicked')
    const money = (v: number | null | undefined) => (v === null || v === undefined
      ? <span style={{ color: 'var(--text3)' }}>not recorded</span> : fmt(v))
    return (
      <div style={{ fontSize: 12 }}>
        <div style={{ fontWeight: 600, marginBottom: 6 }}>
          Where this day&apos;s expected cash comes from
          {b.missing_parts ? <span style={{ color: 'var(--text3)', fontWeight: 400 }}> · {b.missing_parts} envelope{b.missing_parts === 1 ? '' : 's'} could not be broken down</span> : null}
        </div>
        <table style={{ borderCollapse: 'collapse' }}>
          <thead><tr style={{ color: 'var(--text2)' }}>
            {['Rep', 'Total cash declared', `${procName} cash`, 'Store cash expected', 'DM counted', 'Difference'].map((h, i) =>
              <th key={i} style={{ textAlign: 'left', padding: '3px 12px 3px 0', fontWeight: 600, whiteSpace: 'nowrap' }}>{h}</th>)}
          </tr></thead>
          <tbody>
            {envs.map((e, i) => {
              const p = e.expected_parts || null
              return (
                <tr key={i}>
                  <td style={{ padding: '3px 12px 3px 0', whiteSpace: 'nowrap' }}>{e.employee_name || '—'}{e.kind === 'billpay' ? <span style={{ color: 'var(--text3)' }}> · bill-pay</span> : null}</td>
                  <td style={{ padding: '3px 12px 3px 0' }}>{p ? money(p.total_cash) : <span style={{ color: 'var(--text3)' }}>—</span>}</td>
                  <td style={{ padding: '3px 12px 3px 0' }}>
                    {p ? <>{money(p.billpay_cash)}{p.billpay_basis ? <span style={{ color: 'var(--text3)' }}> · {p.billpay_basis === 'pos' ? 'from the POS' : p.billpay_basis === 'declared' ? 'as declared' : 'none declared'}</span> : null}</> : <span style={{ color: 'var(--text3)' }}>—</span>}
                  </td>
                  <td style={{ padding: '3px 12px 3px 0', fontWeight: 600 }}>{p ? money(p.store_cash) : <span style={{ color: 'var(--text3)' }}>—</span>}</td>
                  <td style={{ padding: '3px 12px 3px 0' }}>{e.actual_picked_amount === null || e.actual_picked_amount === undefined
                    ? <span style={{ color: 'var(--text3)' }}>not counted</span> : fmt(e.actual_picked_amount)}</td>
                  <td style={{ padding: '3px 12px 3px 0' }}>
                    {e.pickup_variance === null || e.pickup_variance === undefined
                      ? <span style={{ color: 'var(--text3)' }} title={e.pickup_variance_reason || 'Nothing to compare'}>{e.pickup_variance_reason ? 'not comparable' : '—'}</span>
                      : <span style={{ color: e.pickup_variance < 0 ? 'var(--c-fg-dc2626)' : 'var(--c-fg-166534)', fontWeight: 600 }}>{e.pickup_variance > 0 ? '+' : ''}{fmt(e.pickup_variance)}</span>}
                  </td>
                </tr>
              )
            })}
            {envs.length > 1 ? (
              <tr style={{ fontWeight: 700, borderTop: '1px solid var(--border)' }}>
                <td style={{ padding: '3px 12px 3px 0' }}>Day</td>
                <td style={{ padding: '3px 12px 3px 0' }}>{money(b.total_cash)}</td>
                <td style={{ padding: '3px 12px 3px 0' }}>{money(b.billpay_cash)}</td>
                <td style={{ padding: '3px 12px 3px 0' }}>{money(b.store_cash)}</td>
                <td style={{ padding: '3px 12px 3px 0' }}>{money(r.collected?.measured_total)}</td>
                <td style={{ padding: '3px 12px 3px 0' }}>{r.pickup_day_variance === null || r.pickup_day_variance === undefined
                  ? <span style={{ color: 'var(--text3)', fontWeight: 400 }} title={r.pickup_day_reason || ''}>—</span> : fmt(r.pickup_day_variance)}</td>
              </tr>
            ) : null}
          </tbody>
        </table>
        {envs.map((e, i) => e.expected_parts?.note
          ? <div key={i} style={{ marginTop: 6, color: 'var(--text2)' }}>{e.employee_name ? `${e.employee_name}: ` : ''}{e.expected_parts.note}</div>
          : null)}
      </div>
    )
  }

  // SEALED IS NOT SHORT, AND IT IS NOT COUNTED EITHER. An envelope with no recorded count is
  // reported as uncounted — never as a zero, never as a shortage — which is the same posture the
  // by-DM report and the pickup list already take. The button is the ONLY thing new here: it lets
  // the count be recorded now, by whoever has the envelope in their hands.
  function openedCell(r: any, k: string) {
    const envs: any[] = r.envelopes || []
    const picked = envs.filter(e => e.state !== 'unpicked')
    if (!picked.length) return <span style={{ color: 'var(--text3)' }}>—</span>
    const counted = picked.filter(e => e.actual_picked_amount !== null && e.actual_picked_amount !== undefined)
    const sealed = picked.filter(e => !(e.actual_picked_amount !== null && e.actual_picked_amount !== undefined))
    return (
      <span style={{ display: 'inline-flex', flexDirection: 'column', gap: 3 }}>
        {/* A COUNTED ENVELOPE IS EDITABLE (owner 2026-10-10: "also need to edit the cash entered by
            the management during cash recon"). It was read-only text, so a typo could not be fixed
            from the screen it was typed on. Every change is recorded (mig 1071) and shown under the
            figure, because replacing a cash figure a human typed without keeping the old one
            destroys evidence — and this figure can become a chargeback against the rep. */}
        {counted.map(e => (
          <span key={envKey(r, e) + ':c'} style={{ display: 'inline-flex', flexDirection: 'column', gap: 1 }}>
            <span style={{ color: 'var(--c-fg-166534)' }}>
              {fmt(e.actual_picked_amount)} counted
              {e.actual_counted_by ? <span style={{ color: 'var(--text3)' }}> · by {e.actual_counted_by}</span> : null}
              {e.employee_name ? <span style={{ color: 'var(--text3)' }}> · {e.employee_name}</span> : null}
              {e.kind === 'billpay' ? <span style={{ color: 'var(--text3)' }}> (bill-pay)</span> : null}
              {' '}
              <button className="btn btn-secondary" style={{ fontSize: 10.5, padding: '1px 6px' }}
                disabled={busyKey === k}
                title={`Correct this figure — declared ${fmt(e.amount)}. Every change is recorded with who made it.`}
                onClick={() => setOpenEnv({
                  rowK: k, kind: e.kind, store_code: r.store_code, day: r.day,
                  employee_name: e.employee_name, store_name: r.store_name || r.store_code,
                  declared: e.amount, basis_label: e.amount_basis_label, basis_reason: e.pickup_variance_reason, amount: String(e.actual_picked_amount ?? ''),
                  counted_by: e.actual_counted_by || user?.full_name || '', note: '',
                  editing: true, history: e.correction_history || [],
                })}>
                ✏️ edit
              </button>
            </span>
            {(e.corrections || 0) > 0 && (
              <span style={{ fontSize: 10.5, color: 'var(--c-fg-b45309)' }}
                title={(e.correction_history || []).join('\n')}>
                ✎ corrected {e.corrections} time{e.corrections === 1 ? '' : 's'}
              </span>
            )}
          </span>
        ))}
        {sealed.map(e => (
          <button key={envKey(r, e)} className="btn btn-secondary"
            style={{ fontSize: 11, padding: '2px 7px' }}
            disabled={busyKey === k}
            title={`Collected sealed — open it and record what was counted (declared ${fmt(e.amount)})`}
            onClick={() => setOpenEnv({
              rowK: k, kind: e.kind, store_code: r.store_code, day: r.day,
              employee_name: e.employee_name, store_name: r.store_name || r.store_code,
              declared: e.amount, basis_label: e.amount_basis_label, basis_reason: e.pickup_variance_reason, amount: '', counted_by: user?.full_name || '',
            })}>
            📂 open &amp; count{e.employee_name ? ` · ${e.employee_name}` : ''}{e.kind === 'billpay' ? ' (bill-pay)' : ''}
          </button>
        ))}
      </span>
    )
  }

  const bcell: React.CSSProperties = { padding: '7px 10px', borderTop: '1px solid var(--border)', fontSize: 12.5, verticalAlign: 'middle' }
  return (
    <div className="card" style={{ padding: 14, marginTop: 16 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 8, marginBottom: 6 }}>
        <div>
          <div style={{ fontSize: 15, fontWeight: 700 }}>🟩 Deposit Accountability <span style={{ fontWeight: 400, color: 'var(--text3)', fontSize: 12 }}>
            {dateFrom} → {dateTo}
            {/* The filters the SERVER actually applied, stated here rather than inferred from the
                pickers: a filter the viewer cannot see is a filter they will mis-read. */}
            {data?.filters?.markets?.length ? ` · markets: ${data.filters.markets.join(', ')}` : ''}
            {data?.filters?.stores?.length ? ` · ${data.filters.stores.length} store(s)` : ''}
          </span></div>
          <div style={{ fontSize: 12, color: 'var(--text2)', maxWidth: 780 }}>
            Every picked-up envelope must end accounted: <b>deposited with the bank deposit slip</b>, or <b>handed to
            management and confirmed received in the system</b>. Green days are fully accounted; management confirms
            with the checkbox (market manager and above — same workflow as approvals).
          </div>
        </div>
        {data && (
          <div style={{ fontSize: 12, color: 'var(--text2)' }}>
            <b style={{ color: 'var(--c-fg-059669)' }}>{s.green_days || 0}</b>/{s.store_days || 0} days green
            {s.missing_slip_days ? <span style={{ color: 'var(--c-fg-dc2626)' }}> · {s.missing_slip_days} missing slips</span> : null}
            {s.awaiting_confirm_days ? <span style={{ color: 'var(--c-fg-b45309)' }}> · {s.awaiting_confirm_days} awaiting confirm</span> : null}
            {s.short_pickup_days ? <span style={{ color: 'var(--c-fg-dc2626)' }}> · {s.short_pickup_days} short-pickup day{s.short_pickup_days === 1 ? '' : 's'}</span> : null}
          </div>
        )}
      </div>
      {msg && <div style={{ fontSize: 12, marginBottom: 8 }}>{msg}</div>}
      {!loading && <CashShortByDm rows={data?.by_dm || []} summary={data?.dm_summary || {}} />}
      {loading ? (
        <div style={{ display: 'flex', justifyContent: 'center', padding: 30 }}><div className="spinner" /></div>
      ) : rows.length === 0 ? (
        <div style={{ fontSize: 12, color: 'var(--text3)', padding: '10px 0' }}>No cash/bill-pay pickups recorded in this range.</div>
      ) : (
        <div className="table-wrapper" style={{ overflowX: 'auto' }}>
          <table style={{ width: '100%', borderCollapse: 'collapse' }}>
            <thead><tr style={{ background: 'var(--surface2)' }}>
              {['Day', 'Store', 'Picked up', 'Opened & counted', 'Deposited', 'Handed over', 'Mgmt confirmed', 'Status'].map((h, i) =>
                <th key={i} style={{ textAlign: 'left', padding: '8px 10px', fontSize: 11, fontWeight: 600, color: 'var(--text2)', whiteSpace: 'nowrap' }}>{h}</th>)}
            </tr></thead>
            <tbody>
              {rows.map((r: any) => {
                const k = rowKey(r); const busy = busyKey === k
                const undisposed = (r.envelopes || []).filter((e: any) => e.state === 'undisposed')
                return (
                  <Fragment key={k}>
                  <tr style={{ background: r.green ? 'rgba(5,150,105,0.10)' : undefined }}>
                    {/* WHERE THE CASH CAME FROM, one click away (owner report 2026-12-09: "the
                        system should show where the discrepancy is coming from not just 79.63
                        short, the details of cash should be listed below where it is store cash or
                        epay cash"). */}
                    <td style={{ ...bcell, color: 'var(--text3)', whiteSpace: 'nowrap' }}>
                      <button onClick={() => setOpenDay(m => ({ ...m, [k]: !m[k] }))}
                              title="Show where this day's expected cash comes from"
                              style={{ background: 'none', border: 0, cursor: 'pointer', padding: 0, marginRight: 4, color: 'var(--text2)' }}>
                        {openDay[k] ? '▾' : '▸'}
                      </button>
                      {r.green ? '🟢 ' : ''}{r.day}
                    </td>
                    <td style={bcell}>{r.store_name || r.store_code}{r.market ? <span style={{ color: 'var(--text3)' }}> · {r.market}</span> : null}</td>
                    {/* PICKED UP = WHAT THE DM RECORDED PICKING UP (owner report 2026-12-09: "I
                        just entered 1256 from Rajiv's login as the cash picked up thr system still
                        shows 1335.63"). His count HAD saved; this column was reporting the declared
                        envelope. Same renderer as the two disposition columns, so one rule decides
                        what a figure means on this board. */}
                    <td style={{ ...bcell, fontWeight: 600 }}>{recordedFigure(r.collected, r.picked_total)} <span style={{ color: 'var(--text3)', fontWeight: 400 }}>({r.picked_envelopes})</span>{pickupVarianceChip(r)}</td>
                    {/* OPEN A SEALED ENVELOPE HERE (owner 2026-10-10). An envelope collected sealed
                        reaches this board with no count at all, and until now the only place that
                        could record one was the pickup screen at confirm time. Each sealed envelope
                        gets its own button because the count belongs to the envelope, not the day. */}
                    <td style={bcell}>{openedCell(r, k)}</td>
                    <td style={bcell}>
                      {r.deposited_rows
                        ? <span>{recordedFigure(r.deposited_collected, r.deposited_total)}{r.missing_slip_rows
                            ? <span style={{ color: 'var(--c-fg-dc2626)', fontWeight: 600 }}> · ⚠ {r.missing_slip_rows} no slip</span>
                            : <span style={{ color: 'var(--c-fg-166534)' }}> · slips ✓</span>}
                            {r.flagged_rows ? <span style={{ color: 'var(--c-fg-b45309)' }}> · {r.flagged_rows} flagged</span> : null}</span>
                        : <span style={{ color: 'var(--text3)' }}>—</span>}
                    </td>
                    <td style={bcell}>
                      <label style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 12 }}
                             title={r.handed ? 'Cash was handed to management (recorded disposition — undo is a deliberate act on the pickup page)'
                               : undisposed.length ? 'Mark the remaining picked-up envelope(s) of this day as handed to management'
                               : 'No picked-up envelopes without a disposition'}>
                        <input type="checkbox" checked={!!r.handed} disabled={busy || r.handed || !undisposed.length}
                               onChange={() => setHandModal({ row: r, amounts: handoverPrefill(r) })} />
                        {r.handed ? <span>{recordedFigure(r.handed_collected, r.handed_total)}</span> : <span style={{ color: 'var(--text3)' }}>{undisposed.length ? 'mark handed' : '—'}</span>}
                      </label>
                    </td>
                    <td style={bcell}>
                      <label style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 12 }}
                             title={!r.handed_rows ? 'Nothing handed to management on this day'
                               : data?.can_confirm ? 'Confirm (or revoke) that management received this cash — recorded with your name and time'
                               : 'Market manager and above confirm receipt (same gate as Cash Recon Management)'}>
                        <input type="checkbox" checked={!!r.mgmt_confirmed}
                               disabled={busy || !r.handed_rows || !data?.can_confirm}
                               onChange={ev => confirmDay(r, ev.target.checked)} />
                        {r.mgmt_confirmed
                          ? <span style={{ color: 'var(--c-fg-166534)' }}>by {r.mgmt_confirmed_by || 'management'}{r.mgmt_confirmed_at ? ` · ${new Date(r.mgmt_confirmed_at).toLocaleString()}` : ''}</span>
                          : <span style={{ color: r.handed_rows ? 'var(--c-fg-b45309)' : 'var(--text3)' }}>{r.handed_rows ? 'pending' : '—'}</span>}
                      </label>
                    </td>
                    <td style={bcell}>{dayStatus(r)}</td>
                  </tr>
                  {openDay[k] && <tr><td colSpan={8} style={{ padding: '2px 10px 12px 34px', background: 'var(--surface2)' }}>{cashBreakdown(r)}</td></tr>}
                  </Fragment>
                )
              })}
            </tbody>
          </table>
        </div>
      )}

      {openEnv && (
        <div style={{ position: 'fixed', inset: 0, background: 'rgba(0,0,0,.5)', display: 'flex', alignItems: 'center', justifyContent: 'center', zIndex: 50 }}>
          <div className="card" style={{ padding: 20, maxWidth: 430, width: '90%' }}>
            <h3 style={{ margin: 0, fontSize: 16 }}>
              {openEnv.editing ? '✏️ Correct the counted cash' : '📂 Open and count this envelope'}
            </h3>
            <p style={{ fontSize: 13, color: 'var(--text2)', marginTop: 6 }}>
              {openEnv.store_name} · {openEnv.day}{openEnv.employee_name ? ` · ${openEnv.employee_name}` : ''}
              {openEnv.kind === 'billpay' ? ' · bill-payment envelope' : ''}
              {/* NOT "declared" — nobody declared this figure. It is what the system EXPECTS in
                  this envelope, and on a netted basis that is the drawer less the bill-payment
                  cash. Saying "declared" is what made a correct count read as money missing
                  (owner question 2026-10-10). The basis words come from the server. */}
              <br />Expected in this envelope: <b>{fmt(openEnv.declared)}</b>
              {openEnv.basis_label ? <> — {openEnv.basis_label}</> : null}.
              {openEnv.basis_reason
                ? <><br /><span style={{ color: 'var(--text3)' }}>A count here cannot be scored short or over: {openEnv.basis_reason}</span></>
                : null}
            </p>
            <div style={{ display: 'grid', gap: 8 }}>
              <input autoFocus className="select" inputMode="decimal" placeholder="Cash actually counted $"
                value={openEnv.amount} onChange={e => setOpenEnv((o: any) => ({ ...o, amount: e.target.value }))} />
              <input className="select" placeholder="Counted by"
                value={openEnv.counted_by} onChange={e => setOpenEnv((o: any) => ({ ...o, counted_by: e.target.value }))} />
              {openEnv.editing && (
                <input className="select" placeholder="Why it is being changed (optional)"
                  value={openEnv.note || ''}
                  onChange={e => setOpenEnv((o: any) => ({ ...o, note: e.target.value }))} />
              )}
            </div>
            {openEnv.editing && (openEnv.history || []).length > 0 && (
              <div style={{ marginTop: 10, fontSize: 11.5, color: 'var(--text2)' }}>
                <b>Already corrected:</b>
                {(openEnv.history || []).map((h: string, i: number) => (
                  <div key={i} style={{ color: 'var(--text3)' }}>· {h}</div>
                ))}
              </div>
            )}
            <p style={{ fontSize: 11.5, color: 'var(--text3)', margin: '8px 0 0' }}>
              An opened envelope must carry its count — a count of $0.00 is recorded as a real finding,
              but a blank is refused. Management&rsquo;s own later count stays on the Management Envelope Receipt.
              {openEnv.editing ? ' Changing this figure keeps the previous one on the record, with your name against the change.' : ''}
            </p>
            <div style={{ display: 'flex', gap: 8, marginTop: 12 }}>
              <button className="btn" style={{ background: 'var(--accent)', color: 'var(--c-fg-ffffff)' }}
                disabled={!!busyKey || String(openEnv.amount).trim() === ''} onClick={saveOpenCount}>
                {busyKey ? 'Saving…' : (openEnv.editing ? 'Save the correction' : 'Record the count')}
              </button>
              <button className="btn btn-secondary" onClick={() => setOpenEnv(null)}>Cancel</button>
            </div>
          </div>
        </div>
      )}

      {handModal && (
        <div style={{ position: 'fixed', inset: 0, background: 'rgba(0,0,0,.5)', display: 'flex', alignItems: 'center', justifyContent: 'center', zIndex: 50 }}>
          <div className="card" style={{ padding: 20, maxWidth: 470, width: '90%' }}>
            <h3 style={{ margin: 0, fontSize: 16 }}>🤝 Hand over to management</h3>
            <p style={{ fontSize: 13, color: 'var(--text2)', marginTop: 6 }}>
              {handModal.row.store_name || handModal.row.store_code} · {handModal.row.day}. Enter what
              management actually received for each envelope. An envelope that was already opened and
              counted starts with that count — change it if management counted it again. Leave one
              blank to record the hand-over without a figure, exactly as before.
            </p>
            <div style={{ display: 'grid', gap: 8 }}>
              {(handModal.row.envelopes || []).filter((e: any) => e.state === 'undisposed').map((e: any) => (
                <label key={envKey(handModal.row, e)} style={{ display: 'flex', gap: 8, alignItems: 'center', fontSize: 12.5 }}>
                  <span style={{ flex: 1 }}>
                    {e.employee_name || '—'}{e.kind === 'billpay' ? ' · bill-pay' : ''}
                    <span style={{ color: 'var(--text3)' }} title={e.amount_basis_label || undefined}> · expected {fmt(e.amount)}</span>
                    {e.actual_picked_amount !== null && e.actual_picked_amount !== undefined
                      ? <span style={{ color: 'var(--c-fg-166534)' }}> · {fmt(e.actual_picked_amount)} already counted{e.actual_counted_by ? ` by ${e.actual_counted_by}` : ''}</span>
                      : null}
                  </span>
                  <input className="select" style={{ width: 120 }} inputMode="decimal" placeholder="Received $"
                    value={handModal.amounts[envKey(handModal.row, e)] ?? ''}
                    onChange={ev => setHandModal((m: any) => ({ ...m, amounts: { ...m.amounts, [envKey(m.row, e)]: ev.target.value } }))} />
                </label>
              ))}
            </div>
            <div style={{ display: 'flex', gap: 8, marginTop: 12 }}>
              <button className="btn" style={{ background: 'var(--accent)', color: 'var(--c-fg-ffffff)' }} disabled={!!busyKey}
                onClick={async () => { const m = handModal; setHandModal(null); await markHanded(m.row, m.amounts) }}>
                {busyKey ? 'Saving…' : 'Mark handed over'}
              </button>
              <button className="btn btn-secondary" onClick={() => setHandModal(null)}>Cancel</button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

function Stat({ label, value, color }: { label: string; value: string; color?: string }) {
  return <div className="card" style={{ padding: '14px 16px' }}>
    <div style={{ fontSize: 11, fontWeight: 600, color: 'var(--text2)', textTransform: 'uppercase', letterSpacing: '.05em' }}>{label}</div>
    <div style={{ fontSize: 20, fontWeight: 700, marginTop: 4, color: color || 'var(--text1)' }}>{value}</div>
  </div>
}
