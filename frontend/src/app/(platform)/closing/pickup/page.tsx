'use client'
import { useState, useEffect, useCallback, useMemo, useRef } from 'react'
import Link from 'next/link'
import { api, fmt, localToday } from '@/lib/client'
import { apiCached, LOOKUP } from '@/lib/cache'
import { useAuth } from '@/lib/auth-context'
import { ExportButtons, ExportPayload } from '@/lib/export'
import { SendReportButton } from '@/lib/send-report'
import EntityPicker, { EntityOption } from '@/components/EntityPicker'
import { EntityPickerChips } from '../_lib/EntityPickerChips'
import { MarketStorePicker, type StoreOpt } from '../_lib/MarketStorePicker'
import { resolveStoreCodes } from '../_lib/market-store-cascade'
import EnvelopeViewLink from '@/components/EnvelopeViewLink'
import { repOptions } from '@/lib/rep-options'
import { WorkflowNext } from '@/components/WorkflowNext'
import DrillDownPanel, { DrillTileLinks, useDrillTile, type DrillPanel } from '@/components/DrillDownPanel'
import { DrillPickupStat as Stat, ENVELOPE_DRILL_COLUMNS as DRILL_COLUMNS } from '../_lib/DrillStat'

// DM cash pickup — see the day's cash envelopes, check off the ones collected with a note, confirm.
// On confirm, the assigned recipient gets an email + WhatsApp summary.
// OWNER DIRECTIVE 2026-08-04 ("cash on hand needs to be completed along with cash pickup"): the page
// also shows each STORE's true accumulated cash on hand (declared-to-date minus everything already
// taken — the same number Store Cash on Hand / Cash Position report, reused not recomputed) and a
// live "left after this pickup" preview as envelopes get checked off — closing the loop the two
// features previously left open (a DM working Day-mode never saw carryover cash sitting in a store).
const sel: React.CSSProperties = { padding: '6px 9px', borderRadius: 7, border: '1px solid var(--border)', fontSize: 13, background: 'var(--surface)' }
const inp: React.CSSProperties = { ...sel, width: '100%' }
const cell: React.CSSProperties = { padding: '8px 10px', borderTop: '1px solid var(--border)', fontSize: 13, verticalAlign: 'middle' }
const round2 = (n: number) => Math.round((n + Number.EPSILON) * 100) / 100

// WHO WORKED and WHO WAS EXPECTED are two fields on each not-closed store (index §CORE-08): `worked`
// is a punch and/or a sale, `scheduled_only` is what the roster expected on a day nobody worked.
type WorkedChip = { name?: string; email?: string | null; emails?: string[] | null; tag?: string }
const chipNames = (chips?: WorkedChip[]) => (chips || []).map(w => w?.name).filter(Boolean).join(', ')
const chipTitles = (chips: WorkedChip[]) => chips.map(w =>
  `${w.name}${w.emails ? ` — name shared by: ${w.emails.join(', ')}`
    : (w.email ? ` (${w.email})` : '')}${w.tag && w.tag !== 'clocked' ? ` [${w.tag}]` : ''}`).join('\n')

/** WHAT WAS ACTUALLY COLLECTED, as the backend's one home reports it (owner report 2026-12-07).
 *  `collected_source` names the door the figure came in by; the wording is declared ONCE here so
 *  the column, the tile and any later surface cannot word the same door two ways. */
type Collected = { collected_amount?: number | null; collected_source?: string }
const COLLECTED_DOOR: Record<string, string> = {
  counted_at_pickup: 'counted at pickup',
  counted_by_management: 'counted by management',
  deposit_record: 'recorded on the deposit',
  declared_envelope: 'declared — not counted',
}

export default function CashPickupPage() {
  const { user, permissions } = useAuth()
  const [rangeMode, setRangeMode] = useState(false)   // Day | Range (retail-ops-7 item 2)
  const [date, setDate] = useState(localToday())
  const [rangeStart, setRangeStart] = useState(localToday())
  const [rangeEnd, setRangeEnd] = useState(localToday())
  const [market, setMarket] = useState('')
  // OWNER DIRECTIVE 2026-08-04 (market->store cascade + checkbox picker): a manual, multi-select
  // market filter alongside `market` above (unchanged — that one stays the scope AUTO-default for a
  // market-scoped DM, sent to the server exactly as before). `fMarkets` is purely picker-side; it
  // narrows the store checkbox list and, when no explicit store is picked, RESOLVES to that market's
  // full store-code set for the `stores=` query param (owner Q2 — "the filter sent to the backend is
  // the resolved store set").
  const [fMarkets, setFMarkets] = useState<string[]>([])
  const [fStores, setFStores] = useState<string[]>([])   // multi-select stores (chips)
  const [fEmps, setFEmps] = useState<string[]>([])       // multi-select employees (chips) — one store,
                                                          // many closers/day
  const [fDm, setFDm] = useState('')
  const [data, setData] = useState<any>(null)
  const [loading, setLoading] = useState(true)
  const [sel_, setSel] = useState<Record<string, boolean>>({})
  const [notes, setNotes] = useState<Record<string, string>>({})
  // OWNER 2026-09-04 ("one more column is needed actual cash picked from envelope"): the ACTUAL
  // cash the DM physically takes out, typed per envelope at confirm time. Optional UNLESS the DM
  // ticks "opened" below — blank sends nothing (the server stores NULL "not recorded", never a
  // fake 0).
  const [actuals, setActuals] = useState<Record<string, string>>({})
  // OWNER 2026-09-08 ("it should have a check box asking if the cash envelope was opened", mig 990):
  // the DM's own statement about what they physically did. Ticked ⇒ the count above becomes
  // REQUIRED to confirm — an opened envelope recorded without its count is exactly how short cash
  // went unrecorded. Unticked ⇒ collected sealed, and the declared envelope amount stands.
  const [opened, setOpened] = useState<Record<string, boolean>>({})
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState('')
  const [cfg, setCfg] = useState<any>(null)
  const [cfgOpen, setCfgOpen] = useState(false)
  const [cfgMsg, setCfgMsg] = useState('')
  const [dep, setDep] = useState<any>(null)   // { e, disposition, deposit_amount, handed_to, slip } when depositing
  const [depBusy, setDepBusy] = useState(false)
  const [undoBusy, setUndoBusy] = useState<string | null>(null)   // key of the envelope being undone
  const [pStores, setPStores] = useState<any[]>([])   // store roster (RULE THREE picker — see below)
  const [pEmps, setPEmps] = useState<any[]>([])        // employee roster (RULE THREE picker — see below)

  function fileToDataUrl(f: File): Promise<string> {
    return new Promise((res, rej) => { const r = new FileReader(); r.onload = () => res(String(r.result)); r.onerror = rej; r.readAsDataURL(f) })
  }
  async function recordDeposit() {
    if (!dep) return
    setDepBusy(true)
    try {
      const r: any = await api('/api/v1/closing/pickup/deposit', { method: 'POST', body: JSON.stringify({
        store_code: dep.e.store_code, close_date: dep.e.close_date || date, employee_name: dep.e.employee_name,
        disposition: dep.disposition, deposit_amount: dep.deposit_amount || undefined, handed_to: dep.handed_to || undefined,
        // THE EXPECTED FIGURE IS THE SERVER'S (owner report 2026-12-05): it resolves this
        // envelope's own amount, its basis and any count already recorded on it from the one
        // home. A figure claimed from here was the second answer that made every hand-over
        // read as a mismatch.
        deposit_slip: dep.slip || undefined,
      }) })
      setMsg(dep.disposition === 'deposited'
        ? (r.flagged ? `⚠️ Deposit ${fmt(r.deposit_amount)} vs expected ${fmt(r.declared_amount)} — flagged for review.`
          : r.comparable === false ? `✅ Deposit recorded — not scored: ${r.basis_reason || 'the expected figure counts a different cash than the envelope holds'}.`
          : `✅ Deposit recorded${r.matched ? ' — matches declared cash.' : '.'}`)
        : '✅ Marked handed to management.')
      setDep(null); load()
    } catch (e: any) { setMsg('❌ ' + (e?.message || e)) }
    finally { setDepBusy(false) }
  }

  // Undo a mis-tapped pickup confirmation (OWNER DIRECTIVE 2026-08-04 — edit-safe recording).
  // Server refuses (409) once a disposition is already recorded; the cash-on-hand numbers re-derive
  // automatically on the next load() since they're always computed live from cash_pickup rows, never
  // a stored running balance.
  async function undoPickup(e: any) {
    const k = key(e)
    setUndoBusy(k); setMsg('')
    try {
      const r: any = await api('/api/v1/closing/pickup/undo', { method: 'POST', body: JSON.stringify({
        store_code: e.store_code, close_date: e.close_date, employee_name: e.employee_name,
      }) })
      setMsg(r.already ? 'Nothing to undo.' : `↩️ Pickup undone for ${e.store_name || e.store_code} · ${e.employee_name} — cash is back to "still to collect."`)
      load()
    } catch (er: any) { setMsg('❌ ' + (er?.message || er)) }
    finally { setUndoBusy(null) }
  }

  function exportPayload(): ExportPayload {
    // "Stores Not Closed" is single-date only (same restriction as the on-screen card above — a
    // range has no single day to report "not closed" against) and already reflects whatever
    // market/store/dm filters are ACTIVE (computed server-side inside GET /closing/pickups off the
    // same query, RULE FOUR — what you see is what exports).
    const notClosedSheet = (!rangeMode && date && (data?.not_closed || []).length > 0) ? [{
      name: 'Stores Not Closed',
      columns: [
        { header: 'Store', get: (r: any) => r.store_name || r.store_code },
        { header: 'Market', get: (r: any) => r.market || '' },
        { header: 'Who worked', get: (r: any) => r.worked_summary || 'no worked-signal recorded' },
        { header: 'Signal', get: (r: any) => r.worked_source === 'actual' ? 'clock-in/sale' : r.worked_source === 'scheduled' ? 'scheduled only' : 'none' },
        // WHO WORKED and WHO WAS EXPECTED are two facts (owner report 2026-10-14) — the roster guess
        // exports in its own column rather than inside the who-worked cell.
        { header: 'Scheduled (nobody worked)', get: (r: { scheduled_only?: WorkedChip[] }) => chipNames(r.scheduled_only) },
      ],
      rows: data?.not_closed || [],
    }] : []
    return {
      title: `Cash pickup — ${date}`, filename: `cash-pickup-${date}`,
      sheets: [{
        name: 'Cash Pickup',
        columns: [
          { header: 'Store', get: (r: any) => r.store_name || r.store_code },
          { header: 'Rep', get: (r: any) => r.employee_name },
          // owner 2026-10-02 — both figures, and WHICH of them is the amount being collected, so an
          // exported sheet carries the same statement the screen makes. The basis rides along so an
          // exported number taken from a rep's declaration is never mistaken for a POS-calculated one.
          { header: 'Cash from sales', get: (r: CashFigures) => r.cash_sales ?? '', money: true },
          { header: 'Total cash', get: (r: CashFigures) => r.cash_gross ?? r.cash, money: true },
          { header: 'Collecting', get: (r: CashFigures) => collecting(r) === 'sales' ? 'cash from sales' : 'total cash' },
          { header: 'Sales-cash basis', get: (r: CashFigures) => r.cash_sales_basis === 'pos' ? 'POS' : r.cash_sales_basis === 'declared' ? 'declared' : 'no bill-pay' },
          { header: 'Recorded basis (collected)', get: (r: CashFigures) => r.amount_basis ? (r.amount_basis.recorded ? r.amount_basis.label : 'not recorded') : '' },
          { header: 'Envelope opened', get: (r: any) => (r.picked_up ? (r.envelope_opened ? 'opened' : 'sealed') : '') },
          { header: 'Actual picked', get: (r: any) => r.actual_picked_amount ?? '', money: true },
          // WHAT WAS ACTUALLY COLLECTED, and by which door (owner report 2026-12-07). The column
          // above is the count taken AT PICKUP alone; this one is the backend's one home, so a
          // figure the DM recorded on the deposit — or management's own later count — is reported
          // here instead of the declaration silently standing in for it.
          { header: 'Collected (actual)', get: (r: Collected) => r.collected_amount ?? '', money: true },
          { header: 'Collected from', get: (r: Collected) => COLLECTED_DOOR[r.collected_source || ''] || '' },
          { header: 'Pickup variance', get: (r: any) => !r.pickup_variance_status ? '' : r.pickup_variance == null ? r.pickup_variance_status : `${r.pickup_variance} (${r.pickup_variance_status})` },
          { header: 'POS cash (store-day)', get: (r: any) => r.pos_cash ?? 'no POS data', money: true },
          { header: 'POS status', get: (r: any) => r.pos_status || '' },
          { header: 'Picked up', get: (r: any) => (r.picked_up ? 'Yes' : 'No') },
          { header: 'By (DM)', get: (r: any) => r.picked_up_by || '' },
          { header: 'Disposition', get: (r: any) => r.disposition || '' },
          { header: 'Deposit', get: (r: any) => r.deposit_amount ?? '', money: true },
          { header: 'Status', get: (r: any) => (r.deposit_flagged ? 'FLAGGED' : (r.deposit_matched ? 'matched' : '')) },
        ],
        rows: data?.envelopes || [],
      }, ...notClosedSheet],
    }
  }

  useEffect(() => { if (user?.market && permissions?.scope === 'market') setMarket(user.market) }, [user, permissions])
  useEffect(() => { api('/api/v1/closing/pickup-config').then(setCfg).catch(() => setCfg({})) }, [])
  // RULE THREE (§3b) pickers for the store/rep filters + the "handed to" field below: the SAME
  // rosters ClosingSubmitForm/cash-config already fetch elsewhere in this module — not derived from
  // the day's (possibly already-filtered) envelope rows, so the pickers stay full even on a slow day.
  useEffect(() => {
    apiCached('/api/v1/closing/stores', LOOKUP).then((s: any) => setPStores(Array.isArray(s) ? s : [])).catch(() => {})
    apiCached('/api/v1/storeops/employees?all_company=true', LOOKUP).then((r: any) => setPEmps(Array.isArray(r) ? r : (r?.employees || []))).catch(() => {})
  }, [])

  // Store roster shaped for the cascade widget (needs `.market` per store) — declared before `load`
  // so the resolved store-code set below can use it.
  const storesForCascade: StoreOpt[] = useMemo(
    () => pStores.filter((s: any) => s.store_code).map((s: any) => ({ id: s.store_code, label: s.store_address || s.store_code, market: s.market || null })),
    [pStores])
  // Resolved store-code set (owner Q2 semantics): explicit store picks win; markets-picked-with-no-
  // explicit-store expands to that market's whole store list; neither -> no store scoping at all. Fed
  // to the SAME `stores=` param the backend already accepted (mig-502-era, retail-ops-7) — no backend
  // change needed.
  const resolvedStores = useMemo(
    () => resolveStoreCodes(storesForCascade, fMarkets, fStores),
    [storesForCascade, fMarkets, fStores])

  const reqSeq = useRef(0)   // see the note inside load()
  const load = useCallback(() => {
    if (rangeMode ? !(rangeStart && rangeEnd) : !date) return
    // OWNER BUG REPORT 2026-09-08 ("if the declared cash pick by the dm is less then the sheet does
    // not update the actual cash picked up, it only shows the envelope amount") — HALF TWO of that
    // defect. This line used to read `setActuals({})`, wiping every typed count on ANY refetch. The
    // page refetches more often than it looks: `load` is a useCallback over `resolvedStores`, which
    // is a useMemo over the store roster fetched ASYNCHRONOUSLY on mount, so the roster landing is
    // itself a reload — as is the scope auto-apply (`setMarket(user.market)`) and every filter
    // change. A DM who started typing counts before the roster returned lost them silently, then
    // confirmed a batch that recorded no actual at all.
    //
    // Counts and notes are the DM's UNSAVED WORK, not server state: they SURVIVE a reload. Keys are
    // the same date|store|rep envelope key, so a value can never migrate to a different envelope;
    // entries for envelopes that are gone are simply unread.
    //
    // RAJIV, 2026-09-10 ("check mark and input amount entered — doesn't save"). This line used to
    // ALSO read `setSel({})`, clearing every tick on any refetch. That was defended as safety — a
    // stale checkbox might confirm an envelope no longer on screen — but the safety never depended
    // on it: `selectedKeys` is `ready.filter(...)`, an INTERSECTION with the rows currently loaded,
    // so a selection for a vanished or already-picked-up envelope is dropped on its own and nothing
    // off-screen can ever be submitted. Clearing the map bought no protection and destroyed the
    // DM's work: tick a row, start typing the count, and any of the reloads listed above (the store
    // roster landing, the scope auto-apply, a filter change) silently unticked it while leaving the
    // typed number on screen. Confirm then sent nothing — or refused, reading "Select at least one
    // envelope" over a screen full of entered amounts. Across 273 pickup rows in production, not one
    // has ever carried an actual count.
    setLoading(true)
    const qs = [
      rangeMode ? `start=${rangeStart}&end=${rangeEnd}` : `date=${date}`,
      market && `market=${encodeURIComponent(market)}`,
      resolvedStores.length && `stores=${encodeURIComponent(resolvedStores.join(','))}`,
      fEmps.length && `employees=${encodeURIComponent(fEmps.join(','))}`,
      fDm && `dm=${encodeURIComponent(fDm)}`,
    ].filter(Boolean).join('&')
    // ONE IN-FLIGHT ANSWER WINS, AND IT IS THE LATEST ONE ASKED FOR (owner bug report 2026-09-08,
    // with the screen: "the data for 103 Fulton showed for a few seconds then all stores came back
    // as results"). Every filter change fires a fetch, and these responses were applied in the order
    // they HAPPENED TO RETURN — so a slower, older, less-filtered request landing after the filtered
    // one silently replaced the filtered rows with everything. The filter chip stayed on screen, which
    // is what made it read as "the filter does not work". A monotonic ticket per request, checked
    // before touching state, makes a stale response a no-op instead of a rollback.
    const ticket = ++reqSeq.current
    api(`/api/v1/closing/pickups?${qs}`)
      .then(d => { if (ticket === reqSeq.current) setData(d) })
      .catch(e => { if (ticket === reqSeq.current) console.error(e) })
      .finally(() => { if (ticket === reqSeq.current) setLoading(false) })
  }, [rangeMode, date, rangeStart, rangeEnd, market, resolvedStores, fEmps, fDm])
  useEffect(() => { load() }, [load])

  // Filters/id use exact server-side matching (store_code exact-match; employee/dm substring on the
  // name) — the SAME query params as before, just picked instead of typed (id === label for the
  // employee/dm name fields; store's id is already the canonical store_code, not a hack).
  const empOptions: EntityOption[] = useMemo(() => repOptions(pEmps, data?.employee_options), [pEmps, data])

  const envelopes: any[] = data?.envelopes || []
  // key includes close_date (2026-07-15, range mode): the same store+employee can have a pending
  // envelope on SEVERAL different days when viewing a range — without the date in the key, checking
  // one day's envelope would also (de)select another day's for the same store+rep.
  const key = (e: any) => `${e.close_date || ''}|${e.store_code || ''}|${e.employee_name || ''}`
  // The fields THIS change reads, typed — so the two cash figures and the recorded basis cannot be
  // misspelled silently. (The rest of this page is untyped and stays that way; retyping it is not
  // this fix's job.)
  type CashFigures = {
    cash?: number | null
    cash_gross?: number | null
    cash_sales?: number | null
    cash_sales_basis?: string | null
    cash_billpay_used?: number | null
    billpay_note?: string | null
    billpay_pos_disagrees?: boolean | null
    billpay_pos_gap?: number | null
    // WHICH SIDE the gap is measured against, worded by the server's one home. The screen must not
    // word it itself: a chip written when 'pos' was the only basis said "vs declared" even on the
    // declared basis, which is the 2026-12-08 report ("collecting declared 25.94 vs declared").
    billpay_pos_gap_phrase?: string | null
    amount_basis?: { basis: string; recorded: boolean; label: string
                     in_force?: string; stale?: boolean; stale_note?: string } | null
  }

  // WHICH of the two columns is the amount actually being collected. The server already decided it —
  // `e.cash` IS that amount (netted or not, per the tenant's mig-989/1038 switch) — so this compares
  // rather than re-deriving the rule, and an envelope whose two figures are equal (no bill-pay cash
  // at all) reads as the total, which is what it is.
  const collecting = (e: CashFigures): 'sales' | 'total' =>
    (e.cash_sales != null && Math.abs((e.cash || 0) - e.cash_sales) < 0.005
      && Math.abs((e.cash_gross ?? e.cash ?? 0) - e.cash_sales) >= 0.005) ? 'sales' : 'total'

  const ready = envelopes.filter(e => !e.picked_up)
  const selectedKeys = ready.filter(e => sel_[key(e)])
  const selTotal = selectedKeys.reduce((s, e) => s + (e.cash || 0), 0)

  // ── §CORE-17: THE FOOTER AND ITS EVIDENCE ARE ONE FOLD ──────────────────────────────────────────
  // These figures used to be reduced here, over "the envelopes CURRENTLY ON SCREEN", on the reading
  // that a server total could not follow the filters. That reading was half wrong and checking it is
  // why this is now four lines: EVERY filter on this page (date/range, store, market, employee, DM) is
  // a QUERY PARAMETER, so `data.envelopes` already IS the filtered population and the server's fold
  // covers exactly it. So the footer reads the served totals, the server serves a panel per figure
  // naming the envelopes behind it, and there is one fold instead of two hoping to agree. The reduce
  // survives only as the fallback for an older payload that serves no `totals` block.
  //
  // The counted figures still cover only the collected envelopes that CARRY a count — an uncounted
  // envelope is reported beside the total, never folded in at its declared value and never as $0.00.
  // That rule now lives once, server-side, and the panel shows each excluded envelope with its reason.
  const footTotals = useMemo(() => {
    const t = data?.totals
    if (t) return { cash: t.total_cash || 0, salesCash: t.total_cash_sales || 0,
                    totalCash: t.total_cash_gross || 0, actual: t.collected_actual || 0,
                    actualCount: t.collected_actual_envelopes || 0,
                    missingCount: t.collected_actual_missing || 0,
                    variance: t.collected_actual_variance || 0 }
    let cash = 0, salesCash = 0, totalCash = 0, actual = 0, actualCount = 0, missingCount = 0, variance = 0
    for (const e of envelopes) {
      cash += e.cash || 0
      salesCash += e.cash_sales ?? 0
      totalCash += e.cash_gross ?? e.cash ?? 0
      if (!e.picked_up) continue
      if (e.actual_picked_amount == null) { missingCount++; continue }
      actual += e.actual_picked_amount
      variance += (e.actual_picked_amount - (e.cash || 0))
      actualCount++
    }
    return { cash: round2(cash), salesCash: round2(salesCash), totalCash: round2(totalCash),
             actual: round2(actual), actualCount, missingCount, variance: round2(variance) }
  }, [envelopes, data])
  // The panels, keyed by figure. No narrowing (`drill-narrow`) is applied or needed here — see above.
  const panels = useMemo<Record<string, DrillPanel>>(() => data?.drilldown || {}, [data])
  const drill = useDrillTile(panels)
  const dl = drill.dl

  // Per-store "cash on hand" + a live "left after this pickup" preview (OWNER DIRECTIVE 2026-08-04).
  // `by_store` (backend, reusing the SAME `_cash_position_core` Store Cash on Hand / Cash Position
  // read) already nets out every past pickup/EEP-withdrawal — subtracting just the CURRENTLY-SELECTED
  // envelopes' cash gives exactly what will remain once this batch is confirmed.
  const selByStore = useMemo(() => {
    const m: Record<string, number> = {}
    for (const e of selectedKeys) { const c = e.store_code || ''; m[c] = (m[c] || 0) + (e.cash || 0) }
    return m
  }, [selectedKeys])
  const byStoreView = useMemo(
    () => (data?.by_store || []).map((s: any) => ({
      ...s, selected: selByStore[s.store_code] || 0,
      after: round2((s.cash_on_hand || 0) - (selByStore[s.store_code] || 0)),
    })),
    [data, selByStore])

  // OWNER 2026-09-08 (mig 990): an envelope the DM ticked as OPENED must carry the count they made.
  // Mirrors the server's own gate (pickup_actual.gate_items / gate_message) so the DM is told before
  // the round-trip rather than by a 400 — the server stays the authority, this is only the warning.
  const openedNoCount = selectedKeys.filter(e => opened[key(e)] && (actuals[key(e)] || '').trim() === '')

  // THE OTHER HALF OF THE SAME REPORT. The page happily accepts a count (or an "opened" tick) on a
  // row whose PICKUP checkbox is not ticked — and `confirm()` maps over selected rows only, so that
  // work was dropped on the floor with no message at all. The DM's own account of it is "I entered
  // the amount and it didn't save", which is exactly what happened. Entered work is never discarded
  // in silence now: it is named, and the confirm is held until the DM either ticks the row for
  // pickup or clears what they typed. Deliberately NOT auto-selected — ticking a row for pickup is
  // the DM saying they physically took that envelope, and no amount of typing may say it for them.
  const strandedEdits = ready.filter(e => {
    const k = key(e)
    return !sel_[k] && (((actuals[k] || '').trim() !== '') || !!opened[k])
  })

  async function confirm() {
    if (strandedEdits.length) {
      setMsg('❌ You entered details for ' + strandedEdits.length + ' envelope(s) that are not ticked for pickup: '
        + strandedEdits.map(e => `${e.employee_name || e.store_name || e.store_code}${e.close_date ? ` (${e.close_date})` : ''}`).join(', ')
        + '. Tick them for pickup, or clear what you entered — otherwise those counts would not be saved.')
      return
    }
    if (!selectedKeys.length) {
      setMsg(ready.length
        ? 'Select at least one envelope — tick the box on the left of each envelope you picked up.'
        : 'There are no envelopes waiting for pickup in this view.')
      return
    }
    if (openedNoCount.length) {
      setMsg('❌ Enter the actual cash counted for the envelope(s) marked opened: '
        + openedNoCount.map(e => `${e.employee_name || e.store_name || e.store_code}${e.close_date ? ` (${e.close_date})` : ''}`).join(', ') + '.')
      return
    }
    setBusy(true); setMsg('')
    try {
      const r = await api('/api/v1/closing/pickup', { method: 'POST', body: JSON.stringify({
        date: rangeMode ? undefined : date, picked_up_by: user?.full_name || 'DM',
        // close_date PER ITEM (mig-502-era backend, retail-ops-7 item 2) so a range-mode multi-day
        // selection is never mis-stamped with one shared date.
        // `actual_amount` (mig 949) is sent ONLY when the DM typed one — an untouched input adds
        // no key at all, so the server stores nothing (NULL = not recorded, never a fake 0).
        items: selectedKeys.map(e => {
          const a = (actuals[key(e)] || '').trim()
          return { store_code: e.store_code, store_name: e.store_name, employee_name: e.employee_name, close_date: e.close_date, amount: e.cash, note: notes[key(e)] || '',
            ...(a !== '' ? { actual_amount: Number(a) } : {}),
            // mig 990 — the opened flag rides along only when the DM ticked it, so an untouched
            // row is byte-identical to what this page sent yesterday.
            ...(opened[key(e)] ? { envelope_opened: true } : {}) }
        }),
      }) })
      const n = (r.notify || []) as any[]
      const sent = n.filter(x => x.ok).map(x => x.channel)
      const failed = n.filter(x => !x.ok)
      setMsg(`✅ ${r.count} envelope(s) picked up (${fmt(r.total)}${r.actual_total != null ? ` · actual ${fmt(r.actual_total)}` : ''}).` +
        (r.opened_count ? ` ${r.opened_count} opened & counted.` : '') +
        (r.variance_short ? ` ⚠ ${r.variance_short} short.` : '') + (r.variance_over ? ` ${r.variance_over} over.` : '') +
        (sent.length ? ` Notified: ${sent.join(', ')}.` : '') +
        (failed.length ? ` ⚠️ ${failed.map(f => `${f.channel}: ${f.detail}`).join('; ')}` : ''))
      // These envelopes are now SAVED, so their unsaved-work entries are retired (the reload below
      // deliberately keeps everything else the DM has typed — see the note in load()).
      const submitted = new Set(selectedKeys.map(key))
      const prune = <T,>(m: Record<string, T>) => Object.fromEntries(Object.entries(m).filter(([k]) => !submitted.has(k)))
      setActuals(prune); setNotes(prune); setOpened(prune)
      load()
    } catch (e: any) { setMsg('❌ ' + (e?.message || e)) }
    finally { setBusy(false) }
  }

  async function saveCfg() {
    setCfgMsg('')
    try { const r = await api('/api/v1/closing/pickup-config', { method: 'PUT', body: JSON.stringify(cfg) }); setCfg(r); setCfgMsg('✅ Saved.') }
    catch (e: any) { setCfgMsg('❌ ' + (e?.message || e)) }
  }

  return (
    <div>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', flexWrap: 'wrap', gap: 8, marginBottom: 14 }}>
        <div>
          <h1 style={{ fontSize: 22, fontWeight: 700, margin: 0 }}>💵 Cash Pickup</h1>
          <p className="pg-note" style={{ color: 'var(--text2)', fontSize: 14, margin: '4px 0 0' }}>Check off each cash envelope you collected, add a note, and confirm. The assigned recipient is notified by email + WhatsApp.</p>
        </div>
        <Link href="/closing" className="btn btn-secondary" style={{ fontSize: 13 }}>← Dashboard</Link>
      </div>

      {/* Recipient config */}
      <div className="card" style={{ padding: 14, marginBottom: 16 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', cursor: 'pointer' }} onClick={() => setCfgOpen(o => !o)}>
          <span style={{ fontSize: 13, fontWeight: 600 }}>🔔 Pickup notification recipient {cfg?.recipient_email || cfg?.recipient_whatsapp ? '' : '— not set'}</span>
          <span style={{ fontSize: 12, color: 'var(--text3)' }}>{cfgOpen ? '▾' : '▸'}</span>
        </div>
        {cfgOpen && cfg && (
          <div style={{ marginTop: 12, display: 'flex', gap: 10, flexWrap: 'wrap', alignItems: 'flex-end' }}>
            <L t="Name"><input style={{ ...inp, width: 160 }} value={cfg.recipient_name || ''} onChange={e => setCfg({ ...cfg, recipient_name: e.target.value })} /></L>
            <L t={`Email${cfg.email_configured ? '' : ' (server not configured)'}`}><input style={{ ...inp, width: 220 }} value={cfg.recipient_email || ''} onChange={e => setCfg({ ...cfg, recipient_email: e.target.value })} placeholder="name@company.com" /></L>
            <L t={`WhatsApp${cfg.whatsapp_configured ? '' : ' (server not configured)'}`}><input style={{ ...inp, width: 180 }} value={cfg.recipient_whatsapp || ''} onChange={e => setCfg({ ...cfg, recipient_whatsapp: e.target.value })} placeholder="2125550123 or +1516…" /></L>
            <label style={{ fontSize: 12, display: 'flex', alignItems: 'center', gap: 5 }}><input type="checkbox" checked={cfg.notify_email !== false} onChange={e => setCfg({ ...cfg, notify_email: e.target.checked })} /> email</label>
            <label style={{ fontSize: 12, display: 'flex', alignItems: 'center', gap: 5 }}><input type="checkbox" checked={cfg.notify_whatsapp !== false} onChange={e => setCfg({ ...cfg, notify_whatsapp: e.target.checked })} /> whatsapp</label>
            <button className="btn btn-primary" style={{ fontSize: 13 }} onClick={saveCfg}>Save</button>
            {cfgMsg && <span style={{ fontSize: 12 }}>{cfgMsg}</span>}
          </div>
        )}
      </div>

      {/* Filters */}
      <div style={{ display: 'flex', gap: 10, alignItems: 'flex-start', marginBottom: 16, flexWrap: 'wrap' }}>
        <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
          <div style={{ display: 'inline-flex', border: '1px solid var(--border)', borderRadius: 8, overflow: 'hidden' }}>
            <button className="btn" style={{ borderRadius: 0, border: 'none', fontSize: 12, background: !rangeMode ? 'var(--accent)' : 'transparent', color: !rangeMode ? 'var(--c-fg-ffffff)' : 'var(--text2)' }} onClick={() => setRangeMode(false)}>Day</button>
            <button className="btn" style={{ borderRadius: 0, border: 'none', fontSize: 12, background: rangeMode ? 'var(--accent)' : 'transparent', color: rangeMode ? 'var(--c-fg-ffffff)' : 'var(--text2)' }} onClick={() => setRangeMode(true)}>Range</button>
          </div>
          {!rangeMode
            ? <input type="date" style={sel} value={date} onChange={e => setDate(e.target.value)} />
            : <span style={{ display: 'inline-flex', gap: 4, alignItems: 'center' }}>
                <input type="date" style={sel} value={rangeStart} onChange={e => setRangeStart(e.target.value)} />
                →<input type="date" style={sel} value={rangeEnd} onChange={e => setRangeEnd(e.target.value)} />
              </span>}
        </div>
        {/* Market->store cascade + checkbox picker (OWNER DIRECTIVE 2026-08-04). `market` (scope
            auto-default) is untouched above; this is the manual, editable multi-market/store filter. */}
        <MarketStorePicker
          stores={storesForCascade}
          selectedMarkets={fMarkets} onMarketsChange={setFMarkets}
          selectedStores={fStores} onStoresChange={setFStores}
        />
        <EntityPickerChips options={empOptions} value={fEmps} onChange={setFEmps} placeholder="Add a rep…" width={180} />
        <EntityPicker options={empOptions} value={fDm || null} onChange={v => setFDm(v || '')} placeholder="DM (picked up by)" width={200} />
        {(fMarkets.length > 0 || fStores.length > 0 || fEmps.length > 0 || fDm) && <button className="btn btn-secondary" style={{ fontSize: 12, padding: '4px 9px' }} onClick={() => { setFMarkets([]); setFStores([]); setFEmps([]); setFDm('') }}>Clear</button>}
        {market && <span style={{ fontSize: 12, color: 'var(--text3)' }}>Market: {market}</span>}
        {data && <span style={{ fontSize: 13, color: 'var(--text2)' }}>{data.ready} ready · {data.collected} collected{data.flagged ? ` · ${data.flagged} ⚠ flagged` : ''}</span>}
        {/* A div inside the span above would be invalid markup, so the flagged figure's link sits
            beside it rather than inside it. */}
        {data?.flagged ? <DrillTileLinks drills={dl('flagged', 'the flagged envelopes')} open={drill.open} onToggle={drill.toggle} /> : null}
        <div style={{ marginLeft: 'auto', display: 'flex', gap: 8, alignItems: 'center' }}>
          {(data?.envelopes || []).length > 0 && <><ExportButtons payload={exportPayload} compact /><SendReportButton exportPayload={exportPayload} compact /></>}
          <Link href="/closing/cash-position" style={{ fontSize: 12, color: 'var(--accent)', textDecoration: 'none' }}>💰 Cash Position</Link>
          <Link href="/closing/cash-config" style={{ fontSize: 12, color: 'var(--accent)', textDecoration: 'none' }}>⚙️ Setup</Link>
        </div>
      </div>

      {/* Day summary — total cash collected end-of-day + collection progress */}
      {data && (
        <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', marginBottom: 16 }}>
          <Stat label="Total cash (end of day)" value={fmt(data.total_cash || 0)} accent
            drill={drill} drills={dl('total_cash', 'these envelopes', 'total_cash_sales', 'the merchandise share')} />
          <Stat label="Collected (declared)" value={fmt(data.collected_cash || 0)} sub={`${data.collected} envelope${data.collected === 1 ? '' : 's'}`}
            drill={drill} drills={dl('collected_cash', 'what they declared', 'collected', 'the envelopes')} />
          {/* The COUNTED side beside the declared one. Collected(declared) is the envelope figure a
              short pickup does not change, so on its own it can never show a shortfall. */}
          <Stat label="Actually picked"
            value={data.collected_actual_envelopes ? fmt(data.collected_actual || 0) : '—'}
            color={data.collected_actual_variance < 0 ? 'var(--c-fg-dc2626)' : undefined}
            sub={data.collected_actual_envelopes
              ? `${data.collected_actual_variance === 0 ? 'ties'
                  : data.collected_actual_variance < 0 ? `${fmt(data.collected_actual_variance)} short`
                  : `+${fmt(data.collected_actual_variance)} over`} over ${data.collected_actual_envelopes} counted`
                + (data.collected_actual_missing ? ` · ${data.collected_actual_missing} not counted` : '')
              : `no counts recorded${data.collected ? ` on ${data.collected} collected` : ''}`}
            drill={drill} drills={dl('collected_actual', 'what was counted', 'collected_actual_variance', 'the difference', 'collected_actual_missing', 'the uncounted envelopes')} />
          {/* WHAT WAS ACTUALLY COLLECTED, every door (owner report 2026-12-07: "the system still
              captures 210" when the DM had recorded 190). "Actually picked" beside this one is the
              count taken AT PICKUP only; this tile is the backend's one home, so a figure recorded
              on the deposit or by management counts too, and the sub-line says how many of the
              envelopes carry a recorded figure at all — a declared fallback never passes for one. */}
          <Stat label="Collected (actual)"
            value={data.collected_total != null ? fmt(data.collected_total) : '—'}
            color={(data.collected_measured_vs_declared ?? 0) < 0 ? 'var(--c-fg-dc2626)' : undefined}
            sub={data.collected_measured_rows
              ? `${data.collected_measured_rows} of ${(data.collected_measured_rows || 0) + (data.collected_unmeasured_rows || 0)} recorded`
                + (data.collected_measured_vs_declared != null
                    ? ` · ${data.collected_measured_vs_declared >= 0 ? '+' : ''}${fmt(data.collected_measured_vs_declared)} vs declared` : '')
                + (data.collected_incomparable_rows ? ` · ${data.collected_incomparable_rows} not comparable` : '')
              : `nothing recorded${data.collected ? ` on ${data.collected} collected` : ''}`}
            drill={drill} drills={dl('collected_actual', 'what was counted', 'collected_actual_missing', 'the uncounted envelopes')} />
          <Stat label="Still to collect" value={fmt(data.ready_cash || 0)} sub={`${data.ready} envelope${data.ready === 1 ? '' : 's'}`}
            drill={drill} drills={dl('ready_cash', 'what is waiting', 'ready', 'the envelopes')} />
        </div>
      )}

      {/* ONE panel at a time, under the strip — the envelopes behind whichever figure was opened. */}
      {drill.open && (
        <div style={{ marginBottom: 16 }}>
          <DrillDownPanel panel={drill.panel} extraColumns={DRILL_COLUMNS}
            emptyNote="No envelope in this view contributed to this figure." />
        </div>
      )}

      {/* Per-store cash on hand (OWNER DIRECTIVE 2026-08-04): the TRUE accumulated balance for each
          store as of the filter's as-of date — includes carryover from days outside the current
          view, not just the envelopes on screen. Same number as Cash Position / Store Cash on Hand
          (reused via the backend's _cash_position_core), so this page never drifts from those
          reports. "Left after" updates live as envelopes get checked off below. */}
      {byStoreView.length > 0 && (
        <div className="card" style={{ padding: 14, marginBottom: 16 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 10 }}>
            <div style={{ fontSize: 13, fontWeight: 700 }}>🏦 Cash on hand by store <span style={{ fontWeight: 400, color: 'var(--text3)' }}>as of {data.as_of}</span></div>
            <Link href="/closing/store-cash-on-hand" style={{ fontSize: 12, color: 'var(--accent)', textDecoration: 'none' }}>Full Store Cash on Hand report →</Link>
          </div>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            {byStoreView.map((s: any) => (
              <div key={s.store_code} style={{ minWidth: 190, padding: '8px 12px', borderRadius: 8, border: '1px solid var(--border)', background: 'var(--surface2)' }}>
                <div style={{ fontSize: 12, fontWeight: 600 }}>{s.store_name}{s.market ? <span style={{ color: 'var(--text3)', fontWeight: 400 }}> · {s.market}</span> : null}</div>
                <div style={{ fontSize: 18, fontWeight: 700, marginTop: 2 }}>{fmt(s.cash_on_hand)}</div>
                {s.selected > 0 && (
                  <div style={{ fontSize: 11, color: 'var(--accent)', marginTop: 2 }}>− {fmt(s.selected)} selected → {fmt(s.after)} left</div>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Stores that did NOT submit a daily closing for the selected day (single-day only — ambiguous over a range).
          OWNER REQUEST 2026-08-06 ("it should also show the sales rep who worked that day"): each chip now names
          who to actually chase — reusing the backend's shared who-worked signal (clocked-in ∪ POS-sold), the SAME
          one DM-Verify's missing-rep check uses. `worked_source` distinguishes real signal from a scheduled-only
          fallback (labeled, never presented as fact) and "no worked-signal recorded" (data gap, not an empty store). */}
      {data && !rangeMode && date && (
        (data.not_closed || []).length > 0 ? (
          <div className="card" style={{ padding: 14, marginBottom: 16, borderLeft: '3px solid var(--c-bg-dc2626)' }}>
            <div style={{ fontSize: 13, fontWeight: 700, marginBottom: 8, color: 'var(--c-fg-dc2626)' }}>
              ⚠️ {data.not_closed.length} store{data.not_closed.length === 1 ? '' : 's'} did not do the daily closing for {date}
            </div>
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              {(data.not_closed as any[]).map(s => (
                <div key={s.store_code} style={{ fontSize: 12, padding: '6px 10px', borderRadius: 7, background: 'var(--surface2)', border: '1px solid var(--border)', minWidth: 200, maxWidth: 280 }}>
                  <div style={{ fontWeight: 600 }}>
                    {s.store_name || s.store_code}{s.market ? <span style={{ color: 'var(--text3)', fontWeight: 400 }}> · {s.market}</span> : null}
                  </div>
                  <div
                    style={{
                      marginTop: 3, fontSize: 11,
                      color: s.worked_source === 'actual' ? 'var(--text2)' : s.worked_source === 'scheduled' ? 'var(--c-fg-b45309)' : 'var(--text3)',
                      fontStyle: s.worked_source === 'none' ? 'italic' : 'normal',
                    }}
                    title={chipTitles([...(s.worked || []), ...(s.scheduled_only || [])])}
                  >
                    {s.worked_source === 'scheduled' && '📅 '}
                    {s.worked_summary || 'no worked-signal recorded'}
                  </div>
                </div>
              ))}
            </div>
          </div>
        ) : (
          <div style={{ fontSize: 12, color: 'var(--text3)', marginBottom: 16 }}>✅ All active stores submitted a closing for {date}.</div>
        )
      )}

      {loading ? (
        <div style={{ display: 'flex', justifyContent: 'center', padding: 60 }}><div className="spinner" /></div>
      ) : envelopes.length === 0 ? (
        <div className="card" style={{ textAlign: 'center', padding: 50, color: 'var(--text3)' }}>No cash envelopes for {rangeMode ? `${rangeStart} → ${rangeEnd}` : date}.</div>
      ) : (
        <>
          <div className="card table-wrapper" style={{ padding: 0 }}>
            <table style={{ width: '100%', borderCollapse: 'collapse' }}>
              <thead><tr style={{ background: 'var(--surface2)' }}>
                {/* OWNER BUG REPORT 2026-10-02: "cash pick up should only show the cash from sales
                    and a column for total cash". Both figures are columns now, and the one that IS
                    the amount being collected is marked — because WHICH of them is collected is the
                    tenant's bill-pay netting switch (mig 989/1038), not something this table can
                    decide, and a DM must never have to guess which number to count against. */}
                {[...(rangeMode ? ['Date'] : []), '', 'Store', 'Rep', 'Cash from sales', 'Total cash', 'Opened?', 'Actual picked', 'POS cash', 'Envelope', 'Note / status', 'Deposit'].map((h, i) =>
                  <th key={i} style={{ textAlign: 'left', padding: '8px 10px', fontSize: 11, fontWeight: 600, color: 'var(--text2)' }}>{h}</th>)}
              </tr></thead>
              <tbody>
                {envelopes.map(e => {
                  const k = key(e); const done = e.picked_up
                  return (
                    <tr key={k} style={{ background: done ? 'var(--surface2)' : undefined }}>
                      {rangeMode && <td style={{ ...cell, fontSize: 12, color: 'var(--text3)' }}>{e.close_date}</td>}
                      <td style={cell}>{done ? '✅' : <input type="checkbox" checked={!!sel_[k]} onChange={ev => setSel(s => ({ ...s, [k]: ev.target.checked }))} />}</td>
                      <td style={cell}>{e.store_name || e.store_code || '—'}</td>
                      <td style={cell}>{e.employee_name || '—'}</td>
                      {/* CASH FROM SALES — the drawer less the bill-pay cash that the bill-pay
                          screen collects (owner 2026-09-08 "total cash minus epay cash", owner
                          2026-10-02 "only show the cash from sales"). The BASIS is shown, never
                          hidden: a POS-calculated split (computed from the sales transactions) must
                          not look like one taken from the rep's own declaration, and "no bill-pay"
                          means no bill-pay figure existed at all for this store-day, so the whole
                          drawer is sales cash by default rather than by evidence. */}
                      {/* OWNER REPORT 2026-12-05 (B-652 / 12-01): the figure here was $288.19 while
                          the closing's own declaration left $245.00, and nothing on the screen said
                          why. The server's own sentence (`billpay_note`, which now words the
                          POS-versus-declared gap on BOTH sources) rides on the figure it explains,
                          and the chip below names the gap where the DM reads the number. */}
                      <td style={cell} title={
                        e.cash_sales_basis === 'pos' ? `POS-calculated: ${fmt(e.cash_gross ?? e.cash)} total cash − ${fmt(e.cash_billpay_used)} POS bill-pay cash${e.billpay_note ? `\n\n${e.billpay_note}` : ''}`
                          : e.cash_sales_basis === 'declared' ? `As declared on the closing: ${fmt(e.cash_gross ?? e.cash)} total cash − ${fmt(e.cash_billpay_used)} declared bill-pay cash${e.billpay_note ? `\n\n${e.billpay_note}` : ''}`
                          : 'No bill-pay cash recorded for this store-day — the whole drawer is sales cash'}>
                        {e.cash_sales == null ? <span style={{ color: 'var(--text3)' }}>—</span> : <>
                          <span style={{ fontWeight: collecting(e) === 'sales' ? 700 : 500 }}>{fmt(e.cash_sales)}</span>
                          <span style={{ display: 'block', fontSize: 10, fontWeight: 700, letterSpacing: 0.2, marginTop: 1,
                            color: e.cash_sales_basis === 'pos' ? 'var(--c-fg-166534)' : e.cash_sales_basis === 'declared' ? 'var(--c-fg-b45309)' : 'var(--text3)' }}>
                            {collecting(e) === 'sales' ? 'COLLECTING · ' : ''}
                            {e.cash_sales_basis === 'pos' ? 'POS' : e.cash_sales_basis === 'declared' ? 'DECLARED' : 'no bill-pay'}
                          </span>
                          {e.billpay_pos_disagrees && e.billpay_pos_gap ? (
                            <span style={{ display: 'block', fontSize: 10, fontWeight: 700, marginTop: 1, color: 'var(--c-fg-b45309)' }}
                                  title={e.billpay_note || undefined}>
                              ±{fmt(Math.abs(e.billpay_pos_gap))} {e.billpay_pos_gap_phrase || 'vs the other figure'}
                            </span>
                          ) : null}
                        </>}
                      </td>
                      {/* TOTAL CASH — the whole declared drawer, bill payments included (the
                          closing form's own field is "Total cash in store including Bill Payments").
                          Marked COLLECTING while the netting switch is off, which is what made the
                          2026-10-02 report look like a $258 shortage: the drawer was offered for
                          collection while the bill-pay share of it was collected on the other
                          screen. */}
                      <td style={cell} title={e.billpay_note || 'The whole declared drawer, bill payments included'}>
                        <span style={{ fontWeight: collecting(e) === 'total' ? 700 : 500 }}>{fmt(e.cash_gross ?? e.cash)}</span>
                        {collecting(e) === 'total' && (
                          <span style={{ display: 'block', fontSize: 10, fontWeight: 700, letterSpacing: 0.2, marginTop: 1, color: 'var(--text3)' }}>COLLECTING</span>
                        )}
                        {e.billpay_pos_disagrees && (
                          <span style={{ display: 'block', fontSize: 10, fontWeight: 700, marginTop: 1, color: 'var(--c-fg-b45309)' }}
                                title={`The POS bill-pay figure for this store-day differs from the declarations by ${fmt(Math.abs(e.billpay_pos_gap || 0))}`}>POS DISAGREES</span>
                        )}
                      </td>
                      {/* OPENED? (owner 2026-09-08: "it should have a check box asking if the cash
                          envelope was opened", mig 990). The DM's own statement about what they
                          physically did. Ticking it makes the count to the right REQUIRED — an
                          opened envelope confirmed with no count is exactly how short cash went
                          unrecorded. Left unticked the envelope was collected SEALED and the
                          declared amount stands, which is honest: nobody counted it. */}
                      <td style={cell}>
                        {done ? (
                          e.envelope_opened
                            ? <span style={{ fontSize: 12, fontWeight: 600 }} title="The DM opened and counted this envelope">📂 opened</span>
                            : <span style={{ fontSize: 12, color: 'var(--text3)' }} title="Collected sealed — the declared amount stands">✉️ sealed</span>
                        ) : (
                          <label style={{ display: 'inline-flex', alignItems: 'center', gap: 5, fontSize: 12, cursor: 'pointer' }}
                                 title="Tick if you opened this envelope. The actual cash counted then becomes required.">
                            <input type="checkbox" checked={!!opened[k]}
                              onChange={ev => setOpened(m => ({ ...m, [k]: ev.target.checked }))} />
                            <span style={{ color: 'var(--text3)' }}>opened</span>
                          </label>
                        )}
                      </td>
                      {/* Actual cash picked from the envelope (owner 2026-09-04, mig 949): the DM's
                          physical count at pickup time, recorded BESIDE the declared figure.
                          Optional — blank stores nothing ("not recorded", never a fake 0). Variance
                          uses the envelope report's short/over language; display + flag only (the
                          declared figure keeps relieving cash on hand unless the owner-gated
                          pickup_actual_relieves_cash knob is flipped). */}
                      <td style={cell}>
                        {done ? (
                          e.actual_picked_amount == null
                            ? <span style={{ color: 'var(--text3)', fontStyle: 'italic', fontSize: 12 }}>not recorded</span>
                            : <span style={{ fontWeight: 600 }}>
                                {fmt(e.actual_picked_amount)}
                                {e.pickup_variance_status === 'short' && <span style={{ color: 'var(--c-fg-dc2626)', fontWeight: 700 }}> ⚠ {fmt(e.pickup_variance)} short</span>}
                                {e.pickup_variance_status === 'over' && <span style={{ color: 'var(--c-fg-b45309)', fontWeight: 700 }}> +{fmt(e.pickup_variance)} over</span>}
                                {e.pickup_variance_status === 'match' && <span style={{ color: 'var(--c-fg-166534)' }}> ✓</span>}
                                {/* COUNTED BUT NOT SCOREABLE — shown, never silent (owner question
                                    2026-10-10). The expected figure nets bill-payment cash by the
                                    POS while the envelope was netted by the rep's own declared
                                    figure, so a short/over verdict here would be the gap between
                                    two declarations wearing a shortage's clothes. */}
                                {e.pickup_variance_status === 'not_comparable' && <span style={{ color: 'var(--text3)' }} title={e.pickup_variance_reason || undefined}> · not comparable</span>}
                                {/* mig 1039 — a pickup recorded on a DIFFERENT basis than the one
                                    this screen now works on. Its variance is what happened at the
                                    time and is never re-scored; what the reader is owed is the
                                    statement that the question has changed, so a shortage against
                                    the whole drawer is not read as a shortage of sales cash. */}
                                {e.amount_basis?.stale && (
                                  <span style={{ display: 'block', fontWeight: 400, fontSize: 10.5, color: 'var(--warn)', marginTop: 2 }}
                                        title={e.amount_basis.stale_note}>
                                    collected on {e.amount_basis.recorded ? e.amount_basis.label.split(' (')[0] : 'total cash (basis not recorded)'}
                                  </span>
                                )}
                              </span>
                        ) : (() => {
                          const a = (actuals[k] || '').trim()
                          const v = a === '' || isNaN(Number(a)) ? null : round2(Number(a) - (e.cash || 0))
                          const mustCount = !!opened[k] && a === ''
                          return (
                            <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                              {/* OWNER BUG REPORT 2026-09-08 ("if the declared cash pick by the dm is
                                  less then the sheet does not update the actual cash picked up, it
                                  only shows the envelope amount") — HALF ONE. This placeholder used
                                  to be `String(e.cash)`, so the envelope amount sat greyed INSIDE the
                                  empty box. A DM reads that as already filled in, types nothing, and
                                  confirms — no `actual_amount` is ever sent, the server stores NULL,
                                  and the row reads "not recorded" with only the envelope amount
                                  standing. An empty field must LOOK empty; the declared figure is one
                                  column to the left and does not need repeating inside the input. */}
                              <input type="number" inputMode="decimal" step="0.01"
                                style={{ ...sel, width: 96, ...(mustCount ? { borderColor: 'var(--c-bg-dc2626)', background: 'var(--c-bg-fef2f2)' } : {}) }}
                                placeholder={mustCount ? 'required' : 'count'} value={actuals[k] || ''}
                                onChange={ev => setActuals(m => ({ ...m, [k]: ev.target.value }))}
                                title={mustCount
                                  ? 'You marked this envelope opened — enter the cash you counted before confirming.'
                                  : 'Actual cash physically counted from this envelope (required once you tick "opened")'} />
                              {mustCount && <span style={{ fontSize: 11, fontWeight: 700, color: 'var(--c-fg-dc2626)' }}>count required</span>}
                              {v != null && v !== 0 && (
                                <span style={{ fontSize: 11, fontWeight: 700, color: v < 0 ? 'var(--c-fg-dc2626)' : 'var(--c-fg-b45309)' }}>
                                  {v < 0 ? `${fmt(v)} short` : `+${fmt(v)} over`}
                                </span>
                              )}
                              {v === 0 && <span style={{ fontSize: 11, color: 'var(--c-fg-166534)' }}>✓</span>}
                            </span>
                          )
                        })()}
                      </td>
                      {/* The SYSTEM'S number right next to the store-entered one (owner 2026-09-02):
                          POS X-report cash for this store-day — same resolution as Cash Recon
                          (Management), compared at store-day grain against the declared cash total.
                          No X-report imported => an honest "no POS data", never a fake zero. */}
                      <td style={{ ...cell, color: e.pos_status === 'mismatch' ? 'var(--c-fg-dc2626)' : 'var(--text2)', fontWeight: e.pos_status === 'mismatch' ? 700 : 400 }}
                          title={e.pos_status === 'no_pos_data' ? 'No POS X-report for this store-day'
                            : `Store-day declared ${fmt(e.pos_declared_day)} vs POS ${fmt(e.pos_cash)} (Δ ${fmt(e.pos_delta)})`}>
                        {e.pos_cash == null ? <span style={{ color: 'var(--text3)', fontStyle: 'italic' }}>no POS data</span>
                          : <>{fmt(e.pos_cash)}{e.pos_status === 'mismatch' ? ' ⚠' : e.pos_status === 'ok' ? <span style={{ color: 'var(--c-fg-166534)' }}> ✓</span> : null}</>}
                      </td>
                      <td style={cell}><EnvelopeViewLink row={e} label="📷 view" /></td>
                      <td style={cell}>
                        {done
                          ? <span style={{ fontSize: 12, color: 'var(--text3)' }}>by {e.picked_up_by} · {e.picked_up_at ? new Date(e.picked_up_at).toLocaleString() : ''}{e.note ? ` · ${e.note}` : ''}</span>
                          : <input style={{ ...inp, minWidth: 200 }} placeholder="Note (optional)" value={notes[k] || ''} onChange={ev => setNotes(n => ({ ...n, [k]: ev.target.value }))} />}
                      </td>
                      <td style={cell}>
                        {done && (e.disposition
                          ? <span style={{ fontSize: 12 }}>
                              {e.disposition === 'deposited' ? '🏦 Deposited' : '🤝 To mgmt'}
                              {e.deposit_flagged && <span style={{ color: 'var(--c-fg-dc2626)', fontWeight: 700 }}> · ⚠ {fmt(e.deposit_amount)} vs {fmt(e.cash)}</span>}
                              {e.deposit_matched && <span style={{ color: 'var(--c-fg-166534)' }}> · ✓ matched</span>}
                              {e.deposit_url && <> · <a href={e.deposit_url} target="_blank" rel="noreferrer" style={{ color: 'var(--accent)' }}>slip</a></>}
                            </span>
                          : <span style={{ display: 'flex', gap: 6, alignItems: 'center', flexWrap: 'wrap' }}>
                              <button className="btn btn-secondary" style={{ fontSize: 12, padding: '3px 9px' }} onClick={() => setDep({ e, disposition: 'deposited', deposit_amount: '' })}>💰 Record deposit</button>
                              {/* Undo (OWNER DIRECTIVE 2026-08-04 — edit-safe recording): only offered before a
                                  disposition is recorded; once deposited/handed off it's a completed cash event. */}
                              <button className="btn btn-secondary" style={{ fontSize: 11, padding: '3px 8px', color: 'var(--text3)' }}
                                      disabled={undoBusy === key(e)} onClick={() => undoPickup(e)} title="Undo this pickup confirmation">
                                {undoBusy === key(e) ? '…' : '↩ Undo'}
                              </button>
                            </span>)}
                        {!done && <span style={{ fontSize: 11, color: 'var(--text3)' }}>—</span>}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
              {/* FOOTER TOTALS (owner 2026-09-08: "does the cash pick up show the actual pick up and
                  total that at the bottom" — it did not). Totals the rows ON SCREEN, so the footer
                  always agrees with the filters above it.

                  "Actual picked" totals ONLY the collected envelopes that carry a count. An
                  envelope nobody counted is reported beside the total as "not counted", never added
                  in at its declared value (which would manufacture agreement) and never as 0.00
                  (which would manufacture a 100% shortfall). The variance covers exactly the
                  envelopes the total covers. */}
              <tfoot>
                <tr style={{ background: 'var(--surface2)', borderTop: '2px solid var(--border)', fontWeight: 700 }}>
                  {rangeMode && <td style={{ ...cell, border: 0 }} />}
                  <td style={{ ...cell, border: 0 }} />
                  <td style={{ ...cell, border: 0 }} colSpan={2}>
                    Totals <span style={{ fontWeight: 400, color: 'var(--text3)', fontSize: 11 }}>
                      · {envelopes.length} envelope{envelopes.length === 1 ? '' : 's'} shown</span>
                  </td>
                  {/* The two columns' own totals, in the columns' own order (owner 2026-10-02). The
                      bold one is whichever is being collected, so the bottom line and the Confirm
                      button can never be read as two different amounts. */}
                  <td style={{ ...cell, border: 0, color: footTotals.cash === footTotals.salesCash ? undefined : 'var(--text2)',
                               fontWeight: footTotals.cash === footTotals.salesCash ? 700 : 400 }}>{fmt(footTotals.salesCash)}
                    <DrillTileLinks drills={dl('total_cash_sales', 'these envelopes')} open={drill.open} onToggle={drill.toggle} /></td>
                  <td style={{ ...cell, border: 0, color: footTotals.cash === footTotals.totalCash ? undefined : 'var(--text2)',
                               fontWeight: footTotals.cash === footTotals.totalCash ? 700 : 400 }}>{fmt(footTotals.totalCash)}
                    <DrillTileLinks drills={dl('total_cash_gross', 'these envelopes')} open={drill.open} onToggle={drill.toggle} /></td>
                  <td style={{ ...cell, border: 0 }} />
                  <td style={{ ...cell, border: 0 }}>
                    {footTotals.actualCount === 0
                      ? <span style={{ fontWeight: 400, color: 'var(--text3)', fontSize: 11.5 }}>none counted</span>
                      : <>
                          {fmt(footTotals.actual)}
                          {footTotals.variance !== 0 && (
                            <span style={{ fontSize: 11, fontWeight: 700, marginLeft: 6,
                              color: footTotals.variance < 0 ? 'var(--c-fg-dc2626)' : 'var(--c-fg-b45309)' }}>
                              {footTotals.variance < 0 ? `${fmt(footTotals.variance)} short` : `+${fmt(footTotals.variance)} over`}
                            </span>
                          )}
                          {footTotals.variance === 0 && <span style={{ fontSize: 11, color: 'var(--c-fg-166534)', marginLeft: 6 }}>✓</span>}
                          <div style={{ fontWeight: 400, fontSize: 11, color: 'var(--text3)' }}>
                            over {footTotals.actualCount} counted envelope{footTotals.actualCount === 1 ? '' : 's'}
                            {footTotals.missingCount > 0 && ` · ${footTotals.missingCount} picked up but not counted`}
                          </div>
                          <DrillTileLinks
                            drills={dl('collected_actual', 'what was counted',
                                       'collected_actual_variance', 'the difference',
                                       'collected_actual_missing', 'the uncounted envelopes')}
                            open={drill.open} onToggle={drill.toggle} />
                        </>}
                  </td>
                  <td style={{ ...cell, border: 0 }} colSpan={4} />
                </tr>
              </tfoot>
            </table>
          </div>

          <div style={{ display: 'flex', gap: 12, alignItems: 'center', marginTop: 14, flexWrap: 'wrap' }}>
            {/* mig 990 — an envelope ticked OPENED cannot be confirmed without its count. The
                server enforces the same rule (pickup_actual.gate_items), so this only saves the
                DM a round-trip; it is not the guard itself. */}
            <button className="btn btn-primary" style={{ fontSize: 14 }}
                    disabled={busy || !selectedKeys.length || openedNoCount.length > 0 || strandedEdits.length > 0} onClick={confirm}
                    title={openedNoCount.length ? 'Enter the actual cash counted for every envelope marked opened.' : undefined}>
              {busy ? '⏳ Confirming…' : `✅ Confirm pickup (${selectedKeys.length} · ${fmt(selTotal)})`}
            </button>
            {openedNoCount.length > 0 && (
              <span style={{ fontSize: 12, fontWeight: 600, color: 'var(--c-fg-dc2626)' }}>
                ⚠ {openedNoCount.length} envelope(s) marked opened still need the cash you counted.
              </span>
            )}
            {/* Entered work that would not be saved is called out HERE, beside the button, rather
                than only when Confirm is pressed — the DM should see it while the row is still in
                front of them, not after they think they are done. */}
            {strandedEdits.length > 0 && (
              <span style={{ fontSize: 12, fontWeight: 600, color: 'var(--c-fg-b45309)' }}>
                ⚠ You entered details for {strandedEdits.length} envelope(s) you have not ticked for
                pickup — tick them, or clear what you entered. They would not be saved.
              </span>
            )}
            {msg && <span style={{ fontSize: 13 }}>{msg}</span>}
          </div>
        </>
      )}

      {dep && (
        <div style={{ position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.45)', display: 'flex', alignItems: 'center', justifyContent: 'center', zIndex: 50 }} onClick={() => !depBusy && setDep(null)}>
          <div className="card" style={{ padding: 22, width: 420, maxWidth: '92vw' }} onClick={e => e.stopPropagation()}>
            <div style={{ fontWeight: 700, fontSize: 16, marginBottom: 4 }}>Record cash disposition</div>
            <div style={{ fontSize: 13, color: 'var(--text2)', marginBottom: 12 }}>{dep.e.store_name || dep.e.store_code} · {dep.e.employee_name} · declared {fmt(dep.e.cash)}</div>
            <div style={{ display: 'flex', gap: 8, marginBottom: 12 }}>
              {['deposited', 'handed_to_mgmt'].map(d => (
                <button key={d} className={dep.disposition === d ? 'btn btn-primary' : 'btn btn-secondary'} style={{ fontSize: 13 }} onClick={() => setDep({ ...dep, disposition: d })}>
                  {d === 'deposited' ? '🏦 Deposited' : '🤝 Handed to mgmt'}</button>
              ))}
            </div>
            {dep.disposition === 'deposited' ? (
              <>
                <div style={{ fontSize: 12, fontWeight: 600 }}>Deposit slip photo (OCR reads the amount)
                  <div style={{ display: 'flex', gap: 8, marginTop: 4, flexWrap: 'wrap', alignItems: 'center' }}>
                    {/* Camera (capture) + file picker (no capture) — owner directive 2026-08-19. */}
                    <label className="btn btn-secondary" style={{ fontSize: 12, cursor: 'pointer' }}>📷 Take photo
                      <input type="file" accept="image/*" capture="environment" style={{ display: 'none' }} onChange={async e => { const f = e.target.files?.[0]; if (f) setDep({ ...dep, slip: await fileToDataUrl(f) }); e.currentTarget.value = '' }} /></label>
                    <label className="btn btn-secondary" style={{ fontSize: 12, cursor: 'pointer' }}>🖼️ Upload from files
                      <input type="file" accept="image/*" style={{ display: 'none' }} onChange={async e => { const f = e.target.files?.[0]; if (f) setDep({ ...dep, slip: await fileToDataUrl(f) }); e.currentTarget.value = '' }} /></label>
                    {dep.slip && <span style={{ fontSize: 12, color: 'var(--green)', fontWeight: 600 }}>✓ attached</span>}
                  </div>
                </div>
                <label style={{ fontSize: 12, fontWeight: 600, display: 'block', marginTop: 10 }}>Deposit amount {dep.slip ? '(leave blank to auto-read)' : '(enter manually)'}<br />
                  <input type="number" style={{ ...inp, marginTop: 4 }} placeholder={String(dep.e.cash)} value={dep.deposit_amount} onChange={e => setDep({ ...dep, deposit_amount: e.target.value })} /></label>
              </>
            ) : (
              <label style={{ fontSize: 12, fontWeight: 600 }}>Handed to<br />
                <div style={{ marginTop: 4 }}>
                  <EntityPicker options={empOptions} value={dep.handed_to || null}
                    onChange={v => setDep({ ...dep, handed_to: v || '' })} placeholder="Manager name" width="100%" />
                </div>
              </label>
            )}
            <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end', marginTop: 16 }}>
              <button className="btn btn-secondary" style={{ fontSize: 13 }} disabled={depBusy} onClick={() => setDep(null)}>Cancel</button>
              <button className="btn btn-primary" style={{ fontSize: 13 }} disabled={depBusy} onClick={recordDeposit}>{depBusy ? 'Saving…' : 'Save'}</button>
            </div>
          </div>
        </div>
      )}
      <WorkflowNext here="/closing/pickup" />
    </div>
  )
}

const L = ({ t, children }: { t: string; children: React.ReactNode }) => (
  <label style={{ fontSize: 11, color: 'var(--text3)' }}><div style={{ marginBottom: 3 }}>{t}</div>{children}</label>
)

