'use client'
// Weekly payroll-hours approval — DM approves, then HR, then it goes to whoever pays (migration 431).
//
// OWNER DIRECTIVE 2026-08-10: "dm needs to approve the hours for the employees who have worked and
// then the hr approves it to send to accounting or the related parties to pay it."
//
// RULE FIVE: the standard filter bar drives the table AND the export (what you see is what exports).
// RULE FOUR: ReportExportBar gives Excel / PDF / Print / email / WhatsApp on the visible rows.
// RULE THREE: the payer is PICKED from the configured list, never typed.
//
// The server is the authority on every gate here (HR cannot approve before the DM; only an admin can
// override or dispatch). This page shows the right controls for the person looking at it, but it is
// the API that refuses — the UI hiding a button is never the security boundary.
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import Link from 'next/link'
import { api } from '@/lib/client'
import { apiCached, CONFIG } from '@/lib/cache'
import { useAuth } from '@/lib/auth-context'
import { currentPeriodFromSettingsResponse, stepPeriod, rangeLabel } from '@/lib/pay-period'
import StandardFilterBar from '@/components/StandardFilterBar'
import { ReportExportBar, type ExportColumn } from '@/components/ReportExportBar'
import type { StandardFilterValue } from '@/lib/standard-filters'
// THE one home for "what will this save do to the payroll?" — the dialog renders it and the request
// is built from the SAME object, so the confirmation cannot describe a save that differs from the one
// that goes. Proved by frontend/prove_hours_approval_preview.mjs.
import { buildPreview, previewToRows, type Preview } from '@/lib/hours-approval-preview'

type Row = {
  employee_id: string; name?: string; store?: string
  scheduled_hours?: number | null; hours_source?: number | null
  hours_approved?: number | null; hours_effective?: number | null; hours_corrected?: boolean
  pay_rate?: number; pay_effective?: number
  // An active employee the clock holds nothing for, plus the days the POS proves they worked.
  no_clock_record?: boolean; worked_days_evidence?: string[]
  dm_status: string; dm_by?: string | null; dm_at?: string | null; dm_note?: string | null
  hr_status: string; hr_by?: string | null; hr_at?: string | null; hr_note?: string | null
  payer_id?: string | null; payer_name?: string | null; payer_kind?: string | null; payer_from?: string | null
  override_by?: string | null; override_reason?: string | null
  // mig 746. hours_worked is GROSS; hours_source is already NET of lunch (the payroll screen
  // subtracts it there), so payable = hours_source + adjustment, NOT hours_worked − lunch + adj
  // computed off hours_source — that would take lunch out twice.
  hours_worked?: number | null; lunch_hours?: number | null
  adjustment_hours?: number | null; adjustment_reason?: string | null
  hours_payable?: number | null; hours_drifted?: boolean
  worked_at_approval?: number | null; lunch_at_approval?: number | null
  // A correction a manager already typed on the Time Clock screen that this board's figure does NOT
  // contain (GET /storeops/payroll does not read storeops.manual_hours). Shown so a reviewer stops
  // rebuilding by hand a correction the system already holds; `manual_hours_counted` is false by
  // name and nothing here is added to any figure.
  manual_hours_uncounted?: number | null
  manual_hours_days?: { work_date: string; hours: number; reason: string }[]
  manual_hours_counted?: boolean
  dispatch_status?: string; dispatched_at?: string | null; dispatch_to?: string | null
  held?: boolean; payable?: boolean
}
type Payer = { id: string; name: string; kind: string; email?: string | null; is_default?: boolean }
// WHO IS BEING PAID — the SERVER's answer, never re-derived here (index §STOREOPS-18).
//
// OWNER REPORT 2026-12-09: *"the payroll report for teh pdf to be downloaded shoudl only be for eth
// people whoia re checked off as to be paid ,, the report comes for all people whoa re int eh
// system"*. The export bar used to be handed every row of the pay period as its `rows`, while
// the dispatch request sent no selection at all, so the document printed everyone and the email sent
// nobody. Both now read THIS: `POST /storeops/payroll/approvals/dispatch-set`, which is
// `payroll_dispatch_set.build` over the same rows, the ticked selection, and the resolved payer. The
// page computes no population of its own: a second copy of the rule is what let the two disagree.
type Excluded = { employee_id: string; name: string; store: string; reason: string; why: string }
// READ IT BEFORE YOU SEND IT (owner 2026-12-10: *"i shoudl eb able to see teh content of what is
// being snt nefore sending"*). `Doc` is the WHOLE message the payroll company receives — recipient,
// subject line and body — produced by the one producer the send itself dereferences
// (`payroll_approval.statement_for`, index §STOREOPS-18.6). This screen renders it and composes
// nothing: a second template is how what a person READ stops being what was SENT.
type Doc = { to: string; label: string; subject: string; html: string
             employees: number; hours: number; pay: number | null }
// Named for the thing itself: `Preview` is already the hours-change confirmation on this page.
type StatementPreview = {
  ready?: boolean; note?: string; documents?: Doc[]; nothing_to_send?: boolean
  summary?: string; included_count?: number; excluded?: Excluded[]
}
type DSet = {
  ready?: boolean; note?: string
  selection_mode?: 'checked' | 'all_payable'
  included?: Row[]; included_count?: number; included_empty?: boolean
  groups?: { to: string; label: string; employees: number; hours: number; pay: number | null }[]
  excluded?: Excluded[]; excluded_counts?: Record<string, number>
  summary?: string
}
// What a reviewer has typed but not yet submitted: an hours correction and/or an adjustment, each
// with its own reason. Both reasons are required by the server when the number actually moves.
type Edit = { hours: string; reason: string; adj: string; adjReason: string }
const EMPTY_EDIT: Edit = { hours: '', reason: '', adj: '', adjReason: '' }

const card: React.CSSProperties = { background: 'var(--surface)', border: '1px solid var(--border)', borderRadius: 12, padding: 16 }
const btn: React.CSSProperties = { padding: '7px 13px', borderRadius: 8, border: '1px solid var(--border)', background: 'var(--surface)', fontSize: 13, cursor: 'pointer', fontWeight: 600 }
const btnP: React.CSSProperties = { ...btn, background: 'var(--accent)', color: 'var(--c-fg-ffffff)', border: 'none' }
const money = (n?: number | null) => `$${(n || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`

function Pill({ status }: { status: string }) {
  const map: Record<string, [string, string, string]> = {
    approved: ['#dcfce7', '#15803d', 'Approved'],
    pending: ['#f1f5f9', '#64748b', 'Pending'],
    sent_back: ['#fef3c7', '#b45309', 'Sent back'],
  }
  const [bg, fg, label] = map[status] || map.pending
  return <span style={{ background: bg, color: fg, borderRadius: 999, padding: '2px 9px', fontSize: 11, fontWeight: 700, whiteSpace: 'nowrap' }}>{label}</span>
}

export default function PayrollApprovalsPage() {
  const { permissions } = useAuth()
  const isAdmin = !!(permissions?.modules?.admin || permissions?.scope === 'all')

  const [f, setF] = useState<StandardFilterValue>({ period: '', periodTo: '', stores: [], markets: [], reps: [] })
  const [rows, setRows] = useState<Row[]>([])
  const [payers, setPayers] = useState<Payer[]>([])
  const [totals, setTotals] = useState<any>(null)
  const [period, setPeriod] = useState<{ start: string; end: string } | null>(null)
  // The pay CYCLE the shown period belongs to (server-resolved from the tenant's own settings, the same
  // ones the schedule grid uses). `payday` is present only when the range IS a configured period.
  const [cycle, setCycle] = useState<{ pay_period_type?: string; week_starts_on?: string; payday?: string | null; matches_cycle?: boolean } | null>(null)
  // Phase W2 period coherence (owner directive 2026-09-01): the board's server default is DELIBERATELY
  // the PREVIOUS complete pay period (payroll_approval.previous_pay_period — half a fortnight isn't
  // approvable), while schedule/payroll/payroll-tax default to the CURRENT one. To make that
  // relationship explicit rather than implicit, we ALSO resolve the shared current period client-side
  // (same resolver every sibling uses: @/lib/pay-period over GET /core/tenant-settings preview[0]),
  // derive previous = stepPeriod(current, settings, -1), and show a cycle chip naming both.
  const [shared, setShared] = useState<{ current: { start: string; end: string }; previous: { start: string; end: string } } | null>(null)
  useEffect(() => {
    let cancelled = false
    apiCached('/api/v1/core/tenant-settings', CONFIG).then((r: any) => {
      if (cancelled) return
      const cur = currentPeriodFromSettingsResponse(r)
      if (cur) setShared({ current: { start: cur.period.start, end: cur.period.end },
                           previous: stepPeriod(cur.period, cur.settings, -1) })
    }).catch(() => {})
    return () => { cancelled = true }
  }, [])
  // Owner 2026-08-11: a DM / market manager approves HOURS and must not see anyone's pay scale. The
  // server withholds the values; this only controls whether the columns are rendered at all.
  const [canSeePay, setCanSeePay] = useState(true)
  const [ready, setReady] = useState(true)
  const [note, setNote] = useState('')
  const [msg, setMsg] = useState('')
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const [chip, setChip] = useState('all')
  const [sel, setSel] = useState<Record<string, boolean>>({})
  // The server's population answer for what is on screen right now, plus the honest "we could not
  // ask" state. When it is unavailable the export is DISABLED rather than falling back to every row
  // — exporting the wrong population silently is the defect being fixed, and a blocked export says
  // so out loud.
  const [dset, setDset] = useState<DSet | null>(null)
  const [dsetErr, setDsetErr] = useState('')
  const [dsetBusy, setDsetBusy] = useState(false)
  const [edits, setEdits] = useState<Record<string, Edit>>({})
  // The statements as the payroll company will receive them. Null until asked for; the server sends
  // nothing and writes nothing to produce them.
  const [preview, setPreview] = useState<StatementPreview | null>(null)
  const [previewBusy, setPreviewBusy] = useState(false)
  const [docIdx, setDocIdx] = useState(0)

  // One updater for all four fields, so adding the adjustment pair cannot drop the hours pair on
  // the floor the way two independent setEdits calls would.
  function setEdit(id: string, patch: Partial<Edit>) {
    setEdits(s => ({ ...s, [id]: { ...(s[id] ?? EMPTY_EDIT), ...patch } }))
  }

  // REQUEST SEQUENCING. Typing in the From/To boxes fires a load per keystroke, and an intermediate
  // value ("end is before start") answers 400. Without a sequence the LATE failure overwrote the
  // GOOD response's state, so the board sat on a red banner describing a range the user had already
  // corrected — reported 2026-10-26 with a valid 10/05 -> 10/18 range on screen. Only the newest
  // request may touch state; every older answer, success or failure, is dropped.
  const seq = useRef(0)
  const [refreshing, setRefreshing] = useState(false)

  const load = useCallback(async (opts?: { keepMessages?: boolean }) => {
    const mine = ++seq.current
    if (!opts?.keepMessages) { setErr(''); setMsg('') }
    setRefreshing(true)
    const qs = new URLSearchParams()
    if (f.period && f.periodTo) { qs.set('start', f.period); qs.set('end', f.periodTo) }
    if (f.stores.length) qs.set('store_code', f.stores.join(','))
    if (f.markets.length) qs.set('market', f.markets.join(','))
    // The person picker's option id is the person's NAME (GET /core/filter-options keys `reps` by
    // name), and the server now resolves an id OR a name through core.person_identity. Sending the
    // name as `employee_id` against 'E043' is what made this filter match nobody, ever.
    if (f.reps.length) qs.set('employee_id', f.reps.join(','))
    try {
      const d = await api(`/api/v1/storeops/payroll/approvals?${qs.toString()}`)
      if (mine !== seq.current) return
      setReady(d?.ready !== false); setNote(d?.note || '')
      setRows(d?.rows || []); setPayers(d?.payers || []); setTotals(d?.totals || null)
      if (d?.period_start) setPeriod({ start: d.period_start, end: d.period_end })
      setCycle(d?.cycle || null)
      // Server decides; the UI only mirrors it. Absent key => treat as allowed (an older backend
      // still sends the rates, so hiding the columns would blank data the caller is entitled to).
      setCanSeePay(d?.can_see_pay_rates !== false)
      // TYPED WORK IS NEVER THROWN AWAY BY A RELOAD (owner report 2026-10-26: *"i had to enter hours
      // for simarjyot 3 times"*). This used to clear `edits` and `sel` on every load — including the
      // reload after a REFUSED save — so a missing reason cost the reviewer every number they had
      // typed, with nothing on screen saying why. A save now clears only the rows the server
      // confirmed (see `post`), and a plain refresh clears nothing.
    } catch (e: any) {
      if (mine !== seq.current) return
      setErr(e?.message || 'Could not load the pay period')
    } finally {
      if (mine === seq.current) setRefreshing(false)
    }
  }, [f.period, f.periodTo, f.stores, f.markets, f.reps])

  useEffect(() => { load() }, [load])

  // The API already applied every filter, so the chips are the only client-side narrowing.
  const shown = useMemo(() => rows.filter(r => (
    chip === 'all' ? true
      : chip === 'pending_dm' ? r.dm_status === 'pending'
      : chip === 'pending_hr' ? r.dm_status === 'approved' && r.hr_status === 'pending'
      : chip === 'approved' ? r.dm_status === 'approved' && r.hr_status === 'approved'
      : chip === 'held' ? r.held
      : true)), [rows, chip])

  const selIds = Object.keys(sel).filter(k => sel[k])
  // How many rows carry an UNSAVED change right now. Derived from the same preview the dialog shows,
  // so the button's count and the dialog's line count can never disagree.
  const dirty = useMemo(() => buildPreview(rows, edits, null), [rows, edits])
  const editedCount = dirty.lines.length
  const allShown = shown.length > 0 && shown.every(r => sel[r.employee_id])

  // ── ASK THE SERVER WHO IS BEING PAID ────────────────────────────────────────────────────────────
  // Debounced, because ticking three boxes must not be three round trips. The REQUEST carries the
  // page's own facts — the ticked ids, the ids the chip has left on screen, and the standard filter
  // bar's values — because the server must answer over exactly the rows being looked at; it is not
  // allowed to guess any of them (`payroll_dispatch_set` takes them as required arguments).
  const selKey = selIds.slice().sort().join(',')
  const visKey = shown.map(r => r.employee_id).join(',')
  const canAsk = !!period && ready
  useEffect(() => {
    let cancelled = false
    // Every state write happens in a callback, never in the effect body: a synchronous write here
    // cascades a render on every keystroke of the filter bar (react-hooks/set-state-in-effect).
    const t = setTimeout(() => {
      if (!canAsk || !period) { setDset(null); setDsetErr(''); return }
      setDsetBusy(true)
      api('/api/v1/storeops/payroll/approvals/dispatch-set', {
        method: 'POST',
        body: JSON.stringify({
          period_start: period.start, period_end: period.end,
          employee_ids: selKey ? selKey.split(',') : [],
          visible_ids: visKey ? visKey.split(',') : [],
          store_code: f.stores.join(','), market: f.markets.join(','), person: f.reps.join(','),
        }),
      }).then((d: DSet | null) => {
        if (cancelled) return
        setDset(d || null); setDsetErr(d?.ready === false ? (d?.note || '') : '')
      }).catch((e: unknown) => {
        if (cancelled) return
        setDset(null)
        setDsetErr((e instanceof Error && e.message)
          || 'Could not work out who is being paid — the export is held back rather than printing the wrong people.')
      }).finally(() => { if (!cancelled) setDsetBusy(false) })
    }, 350)
    return () => { cancelled = true; clearTimeout(t) }
  }, [canAsk, period, selKey, visKey, f.stores, f.markets, f.reps])

  const payingRows = dset?.included || []
  const excluded = dset?.excluded || []

  async function post(path: string, body: any, okMsg: (d: any) => string, clearIds?: string[]) {
    if (!period) return
    setBusy(true); setErr(''); setMsg('')
    try {
      const d = await api(`/api/v1/storeops/payroll/${path}`, {
        method: 'POST',
        body: JSON.stringify({ period_start: period.start, period_end: period.end, ...body }),
      })
      const errs = (d?.errors || []).filter(Boolean)
      if (errs.length) setErr(errs.map((x: any) => `${x.employee_id || ''}: ${x.error}`).join(' · '))
      setMsg(okMsg(d))
      // ONLY the rows the server CONFIRMED lose their typed values. A row it refused keeps what was
      // typed, sitting beside the reason it was refused, so the reviewer corrects one field instead
      // of retyping the batch — that retyping is what "i had to enter hours 3 times" was.
      const applied: string[] = ((d?.results || []) as { employee_id?: string }[])
        .map(r => r?.employee_id).filter((x): x is string => !!x)
      const confirmed = new Set(applied.length ? applied : (clearIds || []))
      if (confirmed.size) {
        setEdits(cur => {
          const next = { ...cur }
          confirmed.forEach(id => { delete next[id] })
          return next
        })
      }
      await load({ keepMessages: true })
    } catch (e: any) { setErr(e?.message || 'That did not go through') }
    setBusy(false)
  }

  // ── the confirmation (owner directive 2026-10-26) ────────────────────────────────────────────
  // *"the system should confirm that the new hours will be this after the change and to save it every
  // time, if multiple hours are adjusted it should show multiple hours before saving what the new
  // payroll will be"*. One dialog, one preview object, one request built from that same object.
  const [pending, setPending] = useState<
    { stage: 'dm' | 'hr'; action: 'save' | 'approve'; note?: string; ids: string[]; preview: Preview } | null
  >(null)

  function askToSave(stage: 'dm' | 'hr', action: 'save' | 'approve') {
    // A save with nothing selected still saves every row the reviewer touched: the selection is for
    // approving, and losing a typed correction because a tick box was not also ticked is the defect.
    const ids = selIds.length ? selIds : Object.keys(edits)
    const preview = buildPreview(rows, edits, action === 'approve' ? selIds : ids)
    if (action === 'save' && preview.empty) {
      setErr('Nothing has been changed yet — type a figure in Adjustment or Approve hours first.')
      return
    }
    setErr(''); setMsg('')
    setPending({ stage, action, ids: action === 'approve' ? selIds : ids, preview })
  }

  function confirmPending() {
    if (!pending) return
    const { stage, action, preview, ids } = pending
    setPending(null)
    // Rows that carry a change go with their correction; a selected row with nothing typed is still
    // approved (an approval of the computed figure is the normal case).
    const changedRows = previewToRows(preview, action)
    const changedIds = new Set(changedRows.map(r => String(r.employee_id)))
    const plain = action === 'approve' ? ids.filter(id => !changedIds.has(id)).map(id => ({ employee_id: id, action })) : []
    const body = { stage, rows: [...changedRows, ...plain] }
    const verb = action === 'approve' ? 'Approved' : 'Saved'
    post('approvals/decide', body,
         d => `${verb} ${d.applied} of ${body.rows.length}.`,
         body.rows.map(r => String(r.employee_id)))
  }

  function decide(stage: 'dm' | 'hr', action: 'approve' | 'send_back' | 'reset') {
    if (!selIds.length) return
    if (action === 'approve') { askToSave(stage, 'approve'); return }
    let note = ''
    if (action === 'send_back') {
      note = window.prompt('Why is this going back? The DM/store will see this note.') || ''
      if (!note.trim()) return
    }
    const body = { stage, rows: selIds.map(id => ({ employee_id: id, action, note: note || undefined })) }
    const verb = action === 'send_back' ? 'Sent back' : 'Reset'
    post('approvals/decide', body, d => `${verb} ${d.applied} of ${selIds.length}.`, selIds)
  }

  function setPayer(payerId: string) {
    if (!selIds.length) return
    post('approvals/payer', { employee_ids: selIds, payer_id: payerId || null },
      d => `Routed ${d.updated} employee(s).`)
  }

  function override() {
    if (!selIds.length) return
    const reason = window.prompt('These hours are not fully approved. Why are you paying them anyway?\n(recorded against your account)') || ''
    if (!reason.trim()) return
    post('approvals/override', { employee_ids: selIds, reason }, d => `Override recorded for ${d.updated}.`)
  }

  // READ BEFORE SEND. Asks the server for the finished documents and shows them verbatim. It is a
  // read: nothing is emailed and nothing is recorded, so it is safe to press at any time.
  async function openPreview() {
    if (!period) return
    setPreviewBusy(true); setErr(''); setMsg('')
    try {
      const d = await api('/api/v1/storeops/payroll/approvals/preview', {
        method: 'POST',
        body: JSON.stringify({ period_start: period.start, period_end: period.end,
                               employee_ids: selIds, visible_ids: shown.map(r => r.employee_id),
                               store_code: f.stores?.[0] || '', market: f.markets?.[0] || '',
                               person: f.reps?.[0] || '' }),
      })
      setDocIdx(0)
      setPreview(d)
    } catch (e: unknown) { setErr((e as Error)?.message || 'Could not read the statements') }
    setPreviewBusy(false)
  }

  async function dispatch(dry: boolean) {
    if (!period) return
    setBusy(true); setErr(''); setMsg('')
    try {
      const d = await api('/api/v1/storeops/payroll/approvals/dispatch', {
        method: 'POST',
        // THE TICKED ROWS GO WITH THE REQUEST. This used to send no selection at all, so HR's ticks
        // were discarded and the server fell back to the whole approved period (owner 2026-12-09).
        body: JSON.stringify({ period_start: period.start, period_end: period.end,
                               employee_ids: selIds, dry_run: dry }),
      })
      // THE SERVER'S OWN SENTENCE, never a count dressed up as an outcome. "Sent 0 employee(s) to 0
      // payer(s)" is what this screen said while nothing had ever been emailed on any tenant.
      if (dry) {
        const lines = (d.would_send || []).map((x: any) => `${x.label} (${x.to}): ${x.employees} employee(s)${x.pay == null ? '' : `, ${money(x.pay)}`}`)
        setMsg(lines.length ? `Would send — ${lines.join(' · ')}` : (d.summary || 'Nothing to send.'))
      } else {
        const ok = (d.sent || []).reduce((a: number, x: any) => a + x.employees, 0)
        setMsg(ok
          ? `Sent ${ok} employee(s) to ${(d.sent || []).length} payer(s). ${d.summary || ''}`.trim()
          : (d.summary || 'Nothing was sent.'))
      }
      const bad = [...(d.unroutable || []).map((x: any) => `${x.name}: ${x.why}`),
                   ...(d.failed || []).map((x: any) => `${x.to}: ${x.error}`)]
      if (bad.length) setErr(bad.join(' · '))
      if (!dry) await load()
    } catch (e: any) { setErr(e?.message || 'Send failed') }
    setBusy(false)
  }

  const cols: ExportColumn[] = [
    { header: 'Employee', field: 'name', role: 'rep', get: (r: Row) => r.name || r.employee_id },
    { header: 'Employee ID', field: 'employee_id', get: (r: Row) => r.employee_id },
    { header: 'Store', field: 'store', role: 'store', get: (r: Row) => r.store || '' },
    { header: 'Scheduled', field: 'scheduled_hours', type: 'number', get: (r: Row) => r.scheduled_hours ?? '' },
    { header: 'Worked Hours', field: 'hours_worked', type: 'number', get: (r: Row) => r.hours_worked ?? '' },
    { header: 'Lunch', field: 'lunch_hours', type: 'number', get: (r: Row) => r.lunch_hours ?? '' },
    { header: 'Adjustment', field: 'adjustment_hours', type: 'number', get: (r: Row) => r.adjustment_hours ?? '' },
    { header: 'Adjustment reason', field: 'adjustment_reason', get: (r: Row) => r.adjustment_reason || '' },
    { header: 'Payable Hours', field: 'hours_payable', type: 'number', get: (r: Row) => r.hours_payable ?? '' },
    { header: 'No clock record', field: 'no_clock_record', get: (r: Row) => (r.no_clock_record ? 'yes' : '') },
    { header: 'Days worked (POS)', field: 'worked_days_evidence',
      get: (r: Row) => (r.worked_days_evidence || []).join(' ') },
    { header: 'Computed Hours (net)', field: 'hours_source', type: 'number', get: (r: Row) => r.hours_source ?? '' },
    { header: 'Approved Hours', field: 'hours_effective', type: 'number', get: (r: Row) => r.hours_effective ?? '' },
    { header: 'Corrected', field: 'hours_corrected', get: (r: Row) => (r.hours_corrected ? 'yes' : '') },
    // Pay-scale columns are DROPPED for a caller who may not see rates (owner 2026-08-11), not blanked
    // — the server already withholds the values, so an exported blank column would only advertise them.
    ...(canSeePay ? [
      { header: 'Rate', field: 'pay_rate', type: 'number', get: (r: Row) => r.pay_rate ?? '' },
      { header: 'Pay', field: 'pay_effective', type: 'number', get: (r: Row) => r.pay_effective ?? '' },
    ] as ExportColumn[] : []),
    { header: 'DM', field: 'dm_status', get: (r: Row) => r.dm_status },
    { header: 'HR', field: 'hr_status', get: (r: Row) => r.hr_status },
    { header: 'Paid by', field: 'payer_name', get: (r: Row) => r.payer_name || 'not routed' },
    { header: 'Held', field: 'held', get: (r: Row) => (r.held ? 'HELD — not approved' : '') },
    { header: 'Override reason', field: 'override_reason', get: (r: Row) => r.override_reason || '' },
    { header: 'Sent to', field: 'dispatch_to', get: (r: Row) => r.dispatch_to || '' },
  ]

  // The second sheet of every exported document: who was left out, and why — in the SERVER's words
  // (`payroll_dispatch_set.REASON_WORDS`), so the paper and the screen cannot explain it differently.
  const exclCols: ExportColumn[] = [
    { header: 'Employee', field: 'name', role: 'rep', get: (r: Excluded) => r.name || r.employee_id },
    { header: 'Employee ID', field: 'employee_id', get: (r: Excluded) => r.employee_id },
    { header: 'Store', field: 'store', role: 'store', get: (r: Excluded) => r.store || '' },
    { header: 'Not included because', field: 'why', get: (r: Excluded) => r.why },
  ]

  const chips: [string, string, number][] = [
    ['all', 'All', rows.length],
    ['pending_dm', 'Waiting on DM', rows.filter(r => r.dm_status === 'pending').length],
    ['pending_hr', 'Waiting on HR', rows.filter(r => r.dm_status === 'approved' && r.hr_status === 'pending').length],
    ['approved', 'Fully approved', rows.filter(r => r.dm_status === 'approved' && r.hr_status === 'approved').length],
    ['held', 'Held from payout', rows.filter(r => r.held).length],
  ]

  return (
    <div>
      <div style={{ display: 'flex', alignItems: 'baseline', gap: 12, flexWrap: 'wrap', marginBottom: 4 }}>
        <h1 style={{ fontSize: 22, fontWeight: 700, margin: 0 }}>Hours Approval</h1>
        {period && (
          <span style={{ color: 'var(--text2)', fontSize: 14 }}>
            {/* Never the hardcoded word "week": a biweekly tenant's period is a fortnight, and calling
                it a week is how the board stopped matching the schedule and the payday. */}
            {cycle?.matches_cycle === false ? 'custom range' : 'pay period'}{' '}
            <b>{period.start}</b> → <b>{period.end}</b>
            {cycle?.payday && <> · payable <b>{cycle.payday}</b></>}
          </span>
        )}
        <div style={{ flex: 1 }} />
        <Link href="/storeops/payroll/payers" style={{ ...btn, textDecoration: 'none', color: 'var(--text1)' }}>⚙️ Who pays</Link>
      </div>
      <p className="pg-note" style={{ color: 'var(--text2)', fontSize: 13, margin: '0 0 14px', maxWidth: '78ch' }}>
        The district manager checks the closed pay period&apos;s hours, corrects anything wrong, and approves. HR approves
        after them, then sends each payer the people they pay. Hours can only be changed here with a reason,
        and every change is written to the payroll change log.
      </p>

      {/* Cycle chip (Phase W2, owner directive 2026-09-01): name BOTH periods so the deliberate
          previous-period default is visible, not mysterious. Hidden while a custom range filter is
          active — the relationship statement would be false for an arbitrary range. */}
      {shared && cycle?.matches_cycle !== false && (
        <div style={{ display: 'inline-flex', gap: 8, alignItems: 'center', flexWrap: 'wrap', marginBottom: 12,
          padding: '6px 12px', borderRadius: 999, border: '1px solid var(--border)', background: 'var(--surface2)', fontSize: 12.5 }}>
          <span>🗓️ Approving the <b>last complete pay period</b> — {rangeLabel(shared.previous.start, shared.previous.end)}</span>
          <span style={{ color: 'var(--text3)' }}>·</span>
          <span style={{ color: 'var(--text2)' }}>
            the current period ({rangeLabel(shared.current.start, shared.current.end)}) — the one Schedule, Payroll and
            Payroll Tax default to — becomes approvable when it ends
          </span>
        </div>
      )}

      {!ready && <div style={{ ...card, background: 'var(--c-bg-fff7ed)', borderColor: 'var(--c-bg-fdba74)', color: 'var(--c-fg-9a3412)', marginBottom: 12 }}>{note}</div>}
      {err && <div style={{ ...card, background: 'var(--c-bg-fef2f2)', borderColor: 'var(--c-bg-fca5a5)', color: 'var(--c-fg-991b1b)', marginBottom: 12, fontSize: 13 }}>{err}</div>}
      {msg && <div style={{ ...card, background: 'var(--c-bg-ecfdf5)', borderColor: 'var(--c-bg-a7f3d0)', color: 'var(--c-fg-065f46)', marginBottom: 12, fontSize: 13 }}>{msg}</div>}

      <div style={{ ...card, marginBottom: 12 }}>
        <StandardFilterBar value={f} onChange={setF} periodMode="range"
          show={{ period: true, stores: true, markets: true, reps: true }}
          optionsUrl="/api/v1/core/filter-options" />
      </div>

      {totals && (
        <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', marginBottom: 12 }}>
          {[['Employees', String(totals.employees)], ['Hours', String(totals.hours)],
            ...(canSeePay ? [['Payroll', money(totals.pay)], ['Ready to pay', money(totals.payable_pay)]] : []),
            ['Held', String(totals.held)]].map(([k, v]) => (
            <div key={k} style={{ ...card, padding: '10px 16px', minWidth: 120 }}>
              <div style={{ fontSize: 11, color: 'var(--text3)', textTransform: 'uppercase', letterSpacing: '.06em', fontWeight: 700 }}>{k}</div>
              <div style={{ fontSize: 19, fontWeight: 700, marginTop: 2, color: k === 'Held' && totals.held > 0 ? 'var(--c-fg-b45309)' : 'var(--text1)' }}>{v}</div>
            </div>
          ))}
        </div>
      )}

      <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap', marginBottom: 10 }}>
        {chips.map(([k, label, n]) => (
          <button key={k} onClick={() => setChip(k)} style={{ ...btn, fontSize: 12, padding: '4px 11px', borderRadius: 20,
            background: chip === k ? 'var(--accent)' : 'var(--surface)', color: chip === k ? 'var(--c-fg-ffffff)' : 'var(--text2)',
            border: chip === k ? 'none' : '1px solid var(--border)' }}>{label} ({n})</button>
        ))}
        <div style={{ flex: 1 }} />
        {/* REFRESH THIS VIEW (owner ask 2026-10-26: *"there should be a button of refresh also so only
            the data we are working on should be refreshed"*). Re-reads the period and filters exactly
            as they stand — it changes no filter, drops no selection and keeps every figure typed and
            not yet saved, which is the whole difference between this and reloading the browser. */}
        <button style={{ ...btn, fontSize: 12, padding: '4px 11px' }} disabled={refreshing || busy}
          title="Re-read the rows on screen. Your filters, selection and unsaved figures are kept."
          onClick={() => load()}>{refreshing ? '⟳ Refreshing…' : '⟳ Refresh'}</button>
        {/* THE DOCUMENT IS THE PAYROLL POPULATION, NOT THE BOARD (owner 2026-12-09). This used to be
            handed every row of the period, so the downloaded PDF listed everybody in the system
            while the email to the payer went to the approved few. Both now print the server's one
            answer, and the document NAMES whoever it left out and why, on its own second sheet. */}
        {dsetErr
          ? <span style={{ fontSize: 12, color: 'var(--c-fg-991b1b)', fontWeight: 600 }}
                  title={dsetErr}>Export held back — who is being paid could not be worked out</span>
          : <ReportExportBar title="Payroll — Being paid this period"
              subtitle={period
                ? `Pay period ${period.start} to ${period.end}${cycle?.payday ? ` · payable ${cycle.payday}` : ''}`
                  + (dset?.summary ? ` · ${dset.summary}` : '')
                : dset?.summary}
              sheets={[
                { name: 'Being paid', columns: cols, rows: payingRows,
                  heading: 'Payroll — being paid this pay period',
                  subheading: dset?.summary || '' },
                { name: 'Not included', columns: exclCols, rows: excluded,
                  heading: 'Not included in this payroll, and why',
                  subheading: 'Every row of the pay period that is NOT in the list above, with the reason.',
                  pageBreakBefore: true },
              ]} />}
      </div>

      <div style={{ ...card, padding: 0, marginBottom: 12, display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
        <div style={{ padding: '10px 14px', display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
          <span style={{ fontSize: 13, color: 'var(--text2)', fontWeight: 600 }}>{selIds.length} selected</span>
          {/* SAVE, on its own, with no sign-off. Before this the only way to persist a typed figure
              was to approve in the same click, so a reviewer who corrected hours and then did
              anything else lost the number silently. Needs no selection: it saves every row touched. */}
          <button style={{ ...btnP, opacity: editedCount && !busy ? 1 : 0.5 }} disabled={!editedCount || busy}
            title="Save the hours you have changed, without approving anything"
            onClick={() => askToSave('dm', 'save')}>💾 Save hours{editedCount ? ` (${editedCount})` : ''}</button>
          <button style={{ ...btnP, opacity: selIds.length && !busy ? 1 : 0.5 }} disabled={!selIds.length || busy}
            onClick={() => decide('dm', 'approve')}>✓ Approve as DM</button>
          <button style={{ ...btnP, opacity: selIds.length && !busy ? 1 : 0.5 }} disabled={!selIds.length || busy}
            onClick={() => decide('hr', 'approve')}>✓✓ Approve as HR</button>
          <button style={{ ...btn, opacity: selIds.length && !busy ? 1 : 0.5 }} disabled={!selIds.length || busy}
            onClick={() => decide('dm', 'send_back')}>↩ Send back</button>
          <select disabled={!selIds.length || busy} defaultValue=""
            onChange={e => { setPayer(e.target.value); e.currentTarget.value = '' }}
            style={{ ...btn, fontWeight: 500, opacity: selIds.length ? 1 : 0.5 }}>
            <option value="" disabled>Paid by…</option>
            {payers.map(p => <option key={p.id} value={p.id}>{p.name}{p.is_default ? ' (default)' : ''}</option>)}
          </select>
          {isAdmin && (
            <button style={{ ...btn, opacity: selIds.length && !busy ? 1 : 0.5, color: 'var(--c-fg-b45309)' }}
              disabled={!selIds.length || busy} onClick={override}>⚠ Pay without approval</button>
          )}
          <div style={{ width: 1, height: 22, background: 'var(--border)' }} />
          {isAdmin && (
            <button style={{ ...btn, opacity: busy || previewBusy ? 0.5 : 1 }}
              disabled={busy || previewBusy} onClick={openPreview}
              title="Read the exact email each payroll company will receive. Sends nothing.">
              {previewBusy ? 'Reading…' : '👁 Preview email'}
            </button>
          )}
          <button style={{ ...btn, opacity: busy ? 0.5 : 1 }} disabled={busy} onClick={() => dispatch(true)}>Preview send</button>
          <button style={{ ...btnP, opacity: busy ? 0.5 : 1 }} disabled={busy} onClick={() => {
            if (window.confirm('Send each payer the employees they pay? Only fully-approved (or overridden) rows go.')) dispatch(false)
          }}>📤 Send to payers</button>
        </div>
        {/* THE POPULATION, SAID OUT LOUD, so nobody has to guess what Send or Download will cover.
            Owner 2026-12-09: the ticks and the thing that got paid were two different facts. This is
            the server's own sentence about the rows on screen right now (index §STOREOPS-18). */}
        <div style={{ padding: '0 14px 10px', fontSize: 12.5, color: 'var(--text2)', width: '100%' }}>
          <b>Who gets paid:</b>{' '}
          {selIds.length
            ? `the ${selIds.length} row(s) ticked above`
            : 'nothing is ticked, so every approved row of this pay period'}
          {' — '}
          {dsetErr
            ? <span style={{ color: 'var(--c-fg-991b1b)', fontWeight: 600 }}>{dsetErr}</span>
            : dsetBusy && !dset
              ? 'working it out…'
              : <span>{dset?.summary || '—'}</span>}
          {!dsetErr && !!excluded.length && (
            <span style={{ color: 'var(--text3)' }}>
              {' '}The downloaded PDF/Excel carries the same list, plus a second sheet naming all{' '}
              {excluded.length} row(s) it leaves out.
            </span>
          )}
        </div>
      </div>

      <div className="table-wrapper">
        <table>
          <thead>
            <tr>
              <th style={{ width: 34 }}>
                <input type="checkbox" checked={allShown}
                  onChange={e => setSel(e.target.checked ? Object.fromEntries(shown.map(r => [r.employee_id, true])) : {})} />
              </th>
              <th>Employee</th><th>Store</th>
              <th style={{ textAlign: 'right' }}>Sched</th>
              <th style={{ textAlign: 'right' }} title="Gross hours from the clock, before the lunch deduction">Worked</th>
              <th style={{ textAlign: 'right' }} title="Auto lunch deduction, already applied on the Payroll screen">Lunch</th>
              <th style={{ textAlign: 'right' }} title="Manual +/- correction. Needs a reason — it moves a payroll number">Adjustment</th>
              <th style={{ textAlign: 'right' }} title="Worked − lunch ± adjustment. This is the figure being approved">Payable</th>
              <th style={{ textAlign: 'right' }}>Approve hours</th>
              {canSeePay && <th style={{ textAlign: 'right' }}>Pay</th>}
              <th>DM</th><th>HR</th><th>Paid by</th><th>State</th>
            </tr>
          </thead>
          <tbody>
            {shown.length === 0 && (
              <tr><td colSpan={15} style={{ color: 'var(--text3)', padding: 22, textAlign: 'center' }}>
                {ready ? 'Nobody worked in this week, or your filters exclude everyone.' : 'Not activated yet.'}
              </td></tr>
            )}
            {shown.map(r => {
              const e = edits[r.employee_id]
              const typed = e?.hours ?? ''
              const changed = typed !== '' && Number(typed) !== (r.hours_source ?? 0)
              const adjusted = (e?.adj ?? '') !== '' && Number(e?.adj) !== (r.adjustment_hours ?? 0)
              return (
                <tr key={r.employee_id} style={{ background: r.held ? 'var(--c-bg-fffbeb)' : undefined }}>
                  <td><input type="checkbox" checked={!!sel[r.employee_id]}
                    onChange={ev => setSel(s => ({ ...s, [r.employee_id]: ev.target.checked }))} /></td>
                  <td>
                    <div style={{ fontWeight: 600 }}>{r.name || r.employee_id}</div>
                    <div style={{ fontSize: 11, color: 'var(--text3)' }}>{r.employee_id}</div>
                    {/* A 0.00 that means "the clock has nothing" must not look like a real zero. When
                        the POS proves they were working, say so — that is the correction to make. */}
                    {/* A CORRECTION THE FIGURE DOES NOT CONTAIN. GET /storeops/payroll does not read
                        storeops.manual_hours, so hours typed on the Time Clock screen never reach this
                        board's `Worked`. Measured on E043 / 2026-10-05..18: six rows, −16.00 h, all
                        reasoned "wrong clock out" — invisible here, so the reviewer rebuilt the
                        correction by hand and landed 5.03 h away from it. Shown, never folded:
                        folding it would move a pay figure, which is the owner's decision. */}
                    {!!r.manual_hours_uncounted && (
                      <div style={{ fontSize: 10.5, color: 'var(--c-fg-b45309)', marginTop: 3,
                        borderLeft: '2px solid var(--c-bg-f59e0b)', paddingLeft: 5 }}
                        title={(r.manual_hours_days || []).map(d => `${d.work_date}: ${d.hours > 0 ? '+' : ''}${d.hours}h — ${d.reason}`).join('\n')}>
                        <b>{r.manual_hours_uncounted > 0 ? '+' : ''}{r.manual_hours_uncounted.toFixed(2)}h</b>{' '}
                        already corrected on the Time Clock screen
                        <div style={{ color: 'var(--text3)', fontSize: 10 }}>
                          over {(r.manual_hours_days || []).length} day(s) — NOT in Worked or Payable. Hover for the days.
                        </div>
                      </div>
                    )}
                    {r.no_clock_record && (
                      <div style={{ fontSize: 10.5, color: 'var(--c-fg-b45309)', marginTop: 2 }}>
                        {r.worked_days_evidence?.length
                          ? `no clock record — POS shows ${r.worked_days_evidence.length} day(s) worked`
                          : 'no clock record this period'}
                        {!!r.worked_days_evidence?.length && (
                          <div style={{ color: 'var(--text3)', fontSize: 10 }}>
                            {r.worked_days_evidence.slice(0, 7).join(', ')}
                            {r.worked_days_evidence.length > 7 ? ` +${r.worked_days_evidence.length - 7} more` : ''}
                          </div>
                        )}
                      </div>
                    )}
                  </td>
                  <td>{r.store || <span style={{ color: 'var(--text3)' }}>—</span>}</td>
                  <td style={{ textAlign: 'right', fontVariantNumeric: 'tabular-nums' }}>{r.scheduled_hours ?? '—'}</td>
                  <td style={{ textAlign: 'right', fontVariantNumeric: 'tabular-nums' }}>
                    {r.hours_worked ?? '—'}
                    {r.hours_drifted && (
                      <div style={{ fontSize: 10, color: 'var(--c-fg-b45309)' }} title={`Was ${r.worked_at_approval} when this was approved`}>
                        changed since sign-off
                      </div>
                    )}
                  </td>
                  <td style={{ textAlign: 'right', fontVariantNumeric: 'tabular-nums', color: r.lunch_hours ? 'var(--c-fg-b45309)' : 'var(--text3)' }}>
                    {r.lunch_hours ? `− ${r.lunch_hours.toFixed(2)}` : '—'}
                  </td>
                  <td style={{ textAlign: 'right' }}>
                    <input value={e?.adj ?? ''} placeholder={String(r.adjustment_hours ?? 0)} inputMode="decimal"
                      onChange={ev => setEdit(r.employee_id, { adj: ev.target.value })}
                      title="+ adds hours, − takes them away"
                      style={{ width: 60, padding: '4px 6px', textAlign: 'right', borderRadius: 6, fontSize: 13,
                        border: `1px solid ${adjusted ? 'var(--c-bg-f59e0b)' : 'var(--border)'}`, background: 'var(--surface)' }} />
                    {adjusted && (
                      <input value={e?.adjReason || ''} placeholder="reason (required)"
                        onChange={ev => setEdit(r.employee_id, { adjReason: ev.target.value })}
                        style={{ display: 'block', marginTop: 4, width: 150, padding: '4px 6px', fontSize: 11.5,
                          borderRadius: 6, border: '1px solid var(--c-bg-f59e0b)', background: 'var(--surface)' }} />
                    )}
                    {!adjusted && !!r.adjustment_hours && (
                      <div style={{ fontSize: 10.5, color: 'var(--c-fg-b45309)' }} title={r.adjustment_reason || ''}>
                        {r.adjustment_reason ? r.adjustment_reason.slice(0, 24) : 'adjusted'}
                      </div>
                    )}
                  </td>
                  {/* THE FIGURE BEING APPROVED, and it must be the one the SERVER will pay. It used to
                      render `hours_payable` — worked − lunch ± adjustment — which ignores a saved
                      `hours_approved` entirely, so a reviewer who corrected the hours saw the OLD
                      number in the board's boldest column and concluded the save had not worked
                      ("still i cannot see the correct hours", 2026-10-26). `hours_effective` is the
                      server's own resolution (a correction outranks the computation); an unsaved typed
                      figure previews over it so the cell always shows what the next save will pay. */}
                  <td style={{ textAlign: 'right', fontVariantNumeric: 'tabular-nums', fontWeight: 700 }}>
                    {(() => {
                      const live = typed !== '' && Number.isFinite(Number(typed)) ? Number(typed)
                        : adjusted && Number.isFinite(Number(e?.adj))
                          && (r.hours_approved === null || r.hours_approved === undefined)
                          ? (r.hours_source ?? 0) + Number(e?.adj)
                          : (r.hours_effective ?? r.hours_payable ?? 0)
                      const saved = r.hours_effective ?? r.hours_payable ?? 0
                      const previewing = Math.abs(live - saved) > 0.001
                      return (
                        <>
                          <span style={{ color: previewing ? 'var(--c-fg-b45309)' : undefined }}>{live.toFixed(2)}</span>
                          {previewing && (
                            <div style={{ fontSize: 10, color: 'var(--text3)', fontWeight: 400 }}>
                              not saved · now {saved.toFixed(2)}
                            </div>
                          )}
                        </>
                      )
                    })()}
                  </td>
                  <td style={{ textAlign: 'right' }}>
                    <input value={typed} placeholder={String(r.hours_effective ?? '')} inputMode="decimal"
                      onChange={ev => setEdit(r.employee_id, { hours: ev.target.value })}
                      style={{ width: 66, padding: '4px 6px', textAlign: 'right', borderRadius: 6, fontSize: 13,
                        border: `1px solid ${changed ? 'var(--c-bg-f59e0b)' : 'var(--border)'}`, background: 'var(--surface)' }} />
                    {changed && (
                      <input value={e?.reason || ''} placeholder="reason (required)"
                        onChange={ev => setEdit(r.employee_id, { reason: ev.target.value })}
                        style={{ display: 'block', marginTop: 4, width: 150, padding: '4px 6px', fontSize: 11.5,
                          borderRadius: 6, border: '1px solid var(--c-bg-f59e0b)', background: 'var(--surface)' }} />
                    )}
                    {/* A SAVED correction said so only as the input's grey PLACEHOLDER, which reads as
                        "nothing here". Stated as a saved fact instead, with the figure it replaced. */}
                    {r.hours_corrected && !changed && (
                      <div style={{ fontSize: 10.5, color: 'var(--c-fg-15803d)', fontWeight: 600 }}>
                        saved {Number(r.hours_approved).toFixed(2)}
                        <span style={{ color: 'var(--text3)', fontWeight: 400 }}> · clock said {r.hours_source}</span>
                      </div>
                    )}
                  </td>
                  {canSeePay && <td style={{ textAlign: 'right', fontVariantNumeric: 'tabular-nums' }}>{money(r.pay_effective)}</td>}
                  <td><Pill status={r.dm_status} />{r.dm_by && <div style={{ fontSize: 10, color: 'var(--text3)' }}>{r.dm_by}</div>}</td>
                  <td><Pill status={r.hr_status} />{r.hr_by && <div style={{ fontSize: 10, color: 'var(--text3)' }}>{r.hr_by}</div>}</td>
                  <td>
                    {r.payer_name
                      ? <><div>{r.payer_name}</div><div style={{ fontSize: 10, color: 'var(--text3)' }}>via {r.payer_from}</div></>
                      : <span style={{ color: 'var(--c-fg-b45309)', fontSize: 12 }}>not routed</span>}
                  </td>
                  <td style={{ fontSize: 11.5 }}>
                    {r.dispatch_status === 'sent' && <span style={{ color: 'var(--c-fg-15803d)', fontWeight: 600 }}>sent {(r.dispatched_at || '').slice(0, 10)}</span>}
                    {r.dispatch_status === 'failed' && <span style={{ color: 'var(--c-fg-991b1b)', fontWeight: 600 }}>send failed</span>}
                    {r.dispatch_status !== 'sent' && r.dispatch_status !== 'failed' && r.held &&
                      <span style={{ color: 'var(--c-fg-b45309)', fontWeight: 600 }}>held</span>}
                    {r.override_by && <div style={{ color: 'var(--c-fg-b45309)' }}>override: {r.override_reason}</div>}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>

      {/* ── the confirmation ─────────────────────────────────────────────────────────────────────
          Every adjusted row, old hours -> new hours, and what the payroll becomes. It states the
          save that is actually about to go: the rows below and the request body are built from ONE
          preview object, so the dialog cannot describe a different write than the one that lands. */}
      {pending && (
        <div role="dialog" aria-modal="true" aria-label="Confirm the hours change"
          style={{ position: 'fixed', inset: 0, background: 'rgba(15,23,42,.55)', zIndex: 60,
            display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 16 }}
          onClick={() => setPending(null)}>
          <div style={{ ...card, maxWidth: 760, width: '100%', maxHeight: '86vh', overflow: 'auto' }}
            onClick={ev => ev.stopPropagation()}>
            <h2 style={{ fontSize: 17, fontWeight: 700, margin: '0 0 4px' }}>
              {pending.action === 'approve' ? 'Approve these hours?' : 'Save these hours?'}
            </h2>
            <p style={{ color: 'var(--text2)', fontSize: 13, margin: '0 0 12px' }}>
              {pending.preview.lines.length === 1
                ? 'One row changes.'
                : `${pending.preview.lines.length} rows change.`}{' '}
              {pending.action === 'approve'
                ? 'Saving the figures below and signing them off as ' + (pending.stage === 'dm' ? 'the DM' : 'HR') + '.'
                : 'Nothing is approved — only the figures are recorded.'}{' '}
              Every change is written to the payroll change log with your name and reason.
            </p>

            {pending.preview.empty && (
              <div style={{ ...card, background: 'var(--surface2)', fontSize: 13, marginBottom: 12 }}>
                No hours change — these rows are being approved at the figures already on the board.
              </div>
            )}

            {!pending.preview.empty && (
              <div className="table-wrapper" style={{ marginBottom: 12 }}>
                <table>
                  <thead><tr>
                    <th>Employee</th>
                    <th style={{ textAlign: 'right' }}>Hours now</th>
                    <th style={{ textAlign: 'right' }}>Hours after</th>
                    <th style={{ textAlign: 'right' }}>Change</th>
                    {canSeePay && <th style={{ textAlign: 'right' }}>Pay after</th>}
                    <th>Reason</th>
                  </tr></thead>
                  <tbody>
                    {pending.preview.lines.map(l => (
                      <tr key={l.employee_id}>
                        <td>
                          <div style={{ fontWeight: 600 }}>{l.name}</div>
                          <div style={{ fontSize: 11, color: 'var(--text3)' }}>
                            {l.store || '—'}
                            {l.clears_correction && ' · correction removed'}
                            {l.changed_adjustment && !l.changed_hours && ' · adjustment'}
                          </div>
                        </td>
                        <td style={{ textAlign: 'right', fontVariantNumeric: 'tabular-nums' }}>{l.hours_before.toFixed(2)}</td>
                        <td style={{ textAlign: 'right', fontVariantNumeric: 'tabular-nums', fontWeight: 700 }}>{l.hours_after.toFixed(2)}</td>
                        <td style={{ textAlign: 'right', fontVariantNumeric: 'tabular-nums',
                          color: l.hours_delta === 0 ? 'var(--text3)' : l.hours_delta > 0 ? 'var(--c-fg-15803d)' : 'var(--c-fg-b45309)' }}>
                          {l.hours_delta > 0 ? '+' : ''}{l.hours_delta.toFixed(2)}
                        </td>
                        {canSeePay && <td style={{ textAlign: 'right', fontVariantNumeric: 'tabular-nums' }}>{money(l.pay_after)}</td>}
                        <td style={{ fontSize: 12 }}>
                          {l.reason || l.adjustment_reason || <span style={{ color: 'var(--c-fg-991b1b)' }}>missing</span>}
                          {l.hours_delta === 0 && l.changed_adjustment && (
                            <div style={{ color: 'var(--c-fg-b45309)', fontSize: 11 }}>
                              recorded, but the approved-hours correction on this row still decides the pay
                            </div>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            {/* WHAT THE NEW PAYROLL WILL BE — the figure the owner asked to see before saving. It is
                the sum of the lines above and nothing else, so it reconciles by inspection. */}
            {!pending.preview.empty && (
              <div style={{ ...card, background: 'var(--surface2)', marginBottom: 14, fontSize: 13.5 }}>
                <div style={{ display: 'flex', gap: 18, flexWrap: 'wrap' }}>
                  <div><b>Hours on these rows:</b>{' '}
                    {pending.preview.totals.hours_before.toFixed(2)} → <b>{pending.preview.totals.hours_after.toFixed(2)}</b>
                    {' '}({pending.preview.totals.hours_delta > 0 ? '+' : ''}{pending.preview.totals.hours_delta.toFixed(2)})</div>
                  {canSeePay && (
                    <div><b>Payroll on these rows:</b>{' '}
                      {money(pending.preview.totals.pay_before)} → <b>{money(pending.preview.totals.pay_after)}</b>
                      {' '}({pending.preview.totals.pay_delta > 0 ? '+' : ''}{money(pending.preview.totals.pay_delta)})</div>
                  )}
                </div>
                {canSeePay && totals && (
                  <div style={{ color: 'var(--text2)', marginTop: 6 }}>
                    Whole period, every row on screen: {money(totals.pay)} → <b>{money((totals.pay || 0) + pending.preview.totals.pay_delta)}</b>
                  </div>
                )}
              </div>
            )}

            {!!pending.preview.problems.length && (
              <div style={{ ...card, background: 'var(--c-bg-fef2f2)', borderColor: 'var(--c-bg-fca5a5)',
                color: 'var(--c-fg-991b1b)', fontSize: 13, marginBottom: 12 }}>
                <b>These will be refused:</b>
                <ul style={{ margin: '6px 0 0', paddingLeft: 20 }}>
                  {pending.preview.problems.map((x, i) => <li key={i}>{x}</li>)}
                </ul>
              </div>
            )}

            <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
              <button style={btn} onClick={() => setPending(null)}>Go back and edit</button>
              <button style={{ ...btnP, opacity: pending.preview.problems.length ? 0.5 : 1 }}
                disabled={!!pending.preview.problems.length}
                onClick={confirmPending}>
                {pending.action === 'approve' ? '✓ Save and approve' : '💾 Save these hours'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* THE DOCUMENT, BEFORE IT GOES (owner 2026-12-10, §STOREOPS-18.6). Every statement pressing
          Send would post, with its recipient and subject line, rendered in an isolated frame so what
          is on screen is the message's own markup rather than this page's interpretation of it. The
          Send button sits in this dialog, so the thing approved is the thing read. */}
      {preview && (
        <div role="dialog" aria-modal="true" aria-label="The payroll statement before it is sent"
          style={{ position: 'fixed', inset: 0, background: 'rgba(15,23,42,.55)', zIndex: 60,
            display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 16 }}
          onClick={() => setPreview(null)}>
          <div style={{ ...card, maxWidth: 900, width: '100%', maxHeight: '90vh', overflow: 'auto' }}
            onClick={ev => ev.stopPropagation()}>
            <h2 style={{ fontSize: 17, fontWeight: 700, margin: '0 0 4px' }}>
              What will be sent to the payroll company
            </h2>
            <p style={{ color: 'var(--text2)', fontSize: 13, margin: '0 0 12px' }}>
              {preview.summary || ''} Nothing has been sent or recorded by opening this.
            </p>

            {!preview.documents?.length ? (
              <div style={{ ...card, background: 'var(--c-bg-fef2f2)', borderColor: 'var(--c-bg-fca5a5)',
                color: 'var(--c-fg-991b1b)', fontSize: 13 }}>
                <b>There is no statement to send.</b>
                <div style={{ marginTop: 6 }}>{preview.note || preview.summary || ''}</div>
                {!!preview.excluded?.length && (
                  <div style={{ marginTop: 6 }}>
                    {preview.excluded.length} row(s) are left out — the table behind this dialog says why
                    for each one, and the downloaded document carries the same list.
                  </div>
                )}
              </div>
            ) : (
              <>
                {preview.documents.length > 1 && (
                  <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginBottom: 10 }}>
                    {preview.documents.map((d, i) => (
                      <button key={d.to + i} onClick={() => setDocIdx(i)}
                        style={{ ...btn, ...(i === docIdx ? { borderColor: 'var(--accent)', fontWeight: 700 } : {}) }}>
                        {d.label} ({d.employees})
                      </button>
                    ))}
                  </div>
                )}
                {(() => {
                  const d = preview.documents![Math.min(docIdx, preview.documents!.length - 1)]
                  return (
                    <>
                      <div style={{ ...card, background: 'var(--surface2)', fontSize: 13, marginBottom: 10 }}>
                        <div><b>To:</b> {d.to}</div>
                        <div><b>Subject:</b> {d.subject}</div>
                        <div style={{ color: 'var(--text2)', marginTop: 4 }}>
                          {d.employees} employee(s) · {d.hours.toFixed(2)} hours
                          {d.pay == null ? '' : ` · ${money(d.pay)}`}
                        </div>
                      </div>
                      {/* srcDoc, not dangerouslySetInnerHTML: the statement is rendered in its own
                          document, so its markup cannot reach this page's DOM or its styles. */}
                      <iframe title={`Statement for ${d.label}`} srcDoc={d.html} sandbox=""
                        // No background here: the statement declares its own canvas, so the frame
                        // shows exactly what the recipient will see rather than this theme's colours.
                        style={{ width: '100%', height: '46vh', border: '1px solid var(--border)',
                          borderRadius: 8 }} />
                    </>
                  )
                })()}
              </>
            )}

            <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end', marginTop: 12 }}>
              <button style={btn} onClick={() => setPreview(null)}>Close</button>
              <button style={{ ...btnP, opacity: preview.documents?.length && !busy ? 1 : 0.5 }}
                disabled={!preview.documents?.length || busy}
                onClick={() => {
                  if (window.confirm('Send each payroll company the statement you just read?')) {
                    setPreview(null); dispatch(false)
                  }
                }}>📤 Send this now</button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
