'use client'
import { useState, useEffect } from 'react'
import { api, ORG_ID, fmt, fmtN, localToday } from '@/lib/client'
import { FixItNotice, useFixGuide } from '@/lib/fix-it'
import { usePeriod } from '@/lib/period-context'
import GoalTypesLink from '@/components/commcalc/GoalTypesLink'
import { ExportButtons, ExportPayload } from '@/lib/export'
import { SendReportButton } from '@/lib/send-report'
import { MultiSelect } from '@/lib/multiselect'
import { LinkedText } from '@/components/ScreenLink'
import { useTargetAxis } from '@/lib/target-axis'
// ── WHICH GOAL THIS TABLE IS REPORTED AGAINST (§COMMCALC-94) ─────────────────────────────────────
// Owner, 2026-12-03: *"i addded the tablets to teh target but it does not appear int eh store target
// and neifther it gives the emplloye target"*. The server had every figure; the Store Summary read
// `categories.activations` / `categories.accessories` BY NAME and the rep row carried only the four
// built-ins, so no declared goal could appear on either. Neither table names a category now: the
// goal is picked from the axis and a cell asks the payload what it answers. See the module header.
import {
  summaryGoalOptions, defaultSummaryGoal, storeGoalCells, repGoalCell, repGoalsByName,
} from '@/lib/store-summary'
// ── EVERY REP WORKING A SCOPE, BESIDE THE SCOPE'S OWN BASELINE (§COMMCALC-92) ────────────────────
// Owner, 2026-12-03: *"when the targets are exported for the store level there should be an option
// to export the target for all reps working in the market or company or the store to dsiaplay with
// the store or the company targets whichever is the baseline"*. The baselines, the per-rep goals
// and every "do these foot" verdict are the SERVER's own fold (`rep_target_scopes` on the summary
// payload); this page lays them out and adds up nothing — see the module header.
import {
  repTargetRows, repTargetColumns, repTargetSubtitle, REP_EXPORT_SCOPES, SCOPE_LABEL,
  type RepExportScope, type RepTargetScopes, type RepTargetBlock,
} from '@/lib/rep-target-export'
// WHERE MUST THE YEAR LAND (§COMMCALC-79). On THIS screen because the owner asked for the goal
// "where the targets have to be declared"; it computes nothing and serves its own read.
import PeriodGoalCard from '@/components/commcalc/PeriodGoalCard'
import DrillDownPanel, {
  DrillTileLinks, useDrillTile, type DrillExtraColumn, type DrillPanel, type DrillRow,
} from '@/components/DrillDownPanel'

// ── WHERE EACH FIGURE CAME FROM (§CORE-17.3m) ────────────────────────────────────────────────────
// The server folds one panel per category ACHIEVED figure and one for the scheduled hours, over the
// DAYS each was summed over, and names the feed (or the store's own daily closing, for a declared
// category) per row. This page renders them through the shared component and hand-rolls nothing.
//
// NO CLIENT NARROWING. Every filter on this screen is a QUERY PARAMETER — the store/market/rep bar
// is applied server-side and the detail panel is a separate request per scope — so the server's own
// fold already covers exactly what is on screen and `lib/drill-narrow` is deliberately not wired in.
//
// WHAT HAS NO DRILL, AND WHY (so nobody reads a missing link as an oversight): a MONTHLY TARGET for
// one scope is a leaf — one column of one stored settings row; `Need` is that leaf minus this
// scope's own achieved total, subtracted at the TOTAL; `Today's target` is composed from the
// schedule weighting plus yesterday's cumulative shortfall; `Pace` is a quotient; and the
// conversion RATE is a quotient whose numerator and denominator are already printed beside it.
const dtext = (r: DrillRow, field: string) => {
  const v = r.fields?.[field]
  return v == null || v === '' ? '' : String(v)
}
const DAY_DRILL_COLUMNS: DrillExtraColumn[] = [
  { header: 'Hours', get: r => dtext(r, 'hours') || '—', sortValue: r => Number(r.fields?.hours ?? -1) },
  { header: 'Day', get: r => dtext(r, 'day') || '—', sortValue: r => dtext(r, 'day') },
]

// THE CATEGORY LIST IS NOT HERE. It is asked of the tenant's own axis (lib/target-axis), so a
// category the admin declared on Count Fields gets a column on this table the day it is declared.
// `harness_target_axis_lock.py` fails the build on a screen that grows its own list again.
type CatKey = string

function val(unit: string, n: number) {
  return unit === 'dollars' ? fmt(n || 0) : fmtN(n || 0, 1)
}

interface CatMetrics {
  unit: string; monthly: number; achieved_mtd: number; need: number
  base_today: number; today_target: number; pace: number; open_days_left: number
}
interface CalDay {
  date: string; hours: number; is_today: boolean; is_past: boolean
  cats: Record<string, { base: number; achieved: number | null }>
}
interface ConvT {
  boxes: number; billpays: number; rate: number; target: number
  meets_target: boolean; below_store?: boolean
}
interface CalResp {
  /** §CORE-17.3m — one panel per `achieved_<category>`, plus `scheduled_hours`. */
  drilldown?: Record<string, DrillPanel>
  period: string; scope: string; store_code: string; rep: string | null
  scheduled_hours_total: number; open_days_total: number; today: string
  has_schedule: boolean; projected_open_days?: number
  categories: Record<string, CatMetrics>; calendar: CalDay[]; reps: string[]
  conversion?: { store: ConvT; rep?: ConvT }
}

function convColor(c?: ConvT) {
  if (!c) return 'var(--text3)'
  return c.rate >= c.target ? 'var(--green)' : '#dc2626'
}

import { targetState } from '@/lib/target-state'
import { rowStripe } from '@/lib/surface'
export default function DailyTargetsPage() {
  const { period } = usePeriod()
  // The tenant's own target axis — the four built-ins plus every category it declared.
  const { cats: CATS, failed: axisFailed } = useTargetAxis(period)
  const [summary, setSummary] = useState<any[]>([])
  const [loadingSum, setLoadingSum] = useState(true)
  const [storeCode, setStoreCode] = useState('')
  const [scope, setScope] = useState<'store' | 'rep'>('store')
  const [rep, setRep] = useState('')
  const [detail, setDetail] = useState<CalResp | null>(null)
  const [loadingDetail, setLoadingDetail] = useState(false)
  // WHAT THE VIEWER PICKED, not what is reported. '' means "nothing picked yet", and the goal
  // actually reported is DERIVED below. Storing the resolved goal instead would need an effect to
  // keep it in step with the axis, and a state that mirrors a prop is a state that can disagree
  // with it — `react-hooks/set-state-in-effect` names exactly that, and it is right.
  const [pickedGoal, setPickedGoal] = useState<string>('')
  const [pickedCalCat, setPickedCalCat] = useState<string>('')
  const [expanded, setExpanded] = useState<Record<string, boolean>>({})
  const [freshness, setFreshness] = useState<{ daily?: any; dlar?: any } | null>(null)
  // RULE FIVE standardized filters — store(s) / market(s) / rep(s), applied SERVER-SIDE to the summary.
  const [selStores, setSelStores] = useState<string[]>([])
  const [selMarkets, setSelMarkets] = useState<string[]>([])
  const [selReps, setSelReps] = useState<string[]>([])
  const [filterOpts, setFilterOpts] = useState<{ stores: any[]; markets: string[]; reps: string[] }>({ stores: [], markets: [], reps: [] })
  // §COMMCALC-92 — the server's rep-goal roll-ups at store / market / company, and which of the
  // three the export is for. Nothing here is derived: see `lib/rep-target-export`.
  const [repScopes, setRepScopes] = useState<RepTargetScopes | null>(null)
  const [repScope, setRepScope] = useState<RepExportScope>('store')
  // Explicit "configure X" hints from the server (e.g. no roster/targets, or sales not matched to a target
  // store) so the page never shows a silent blank when a setup step is missing.
  const [setupHint, setSetupHint] = useState<string[]>([])
  // The shared guide for "no target is set" — the steps, whether this viewer may set one, and who to
  // ask when they may not (owner 2026-11-09, §CORE-39).
  const targetFix = useFixGuide('store_targets', 'Targets')
  // §CORE-17.3m — the server's own panels for the scope on screen; one open at a time.
  const drill = useDrillTile(detail?.drilldown || {})
  // The picked goal's own label and unit, read from the axis — so a dollars goal cannot print as a
  // count and the header cannot name a goal the tenant does not have.
  // THE AXIS DECIDES WHICH GOAL IS REPORTED, NOT THIS FILE — derived, never stored. A pick the
  // viewer made stands; a pick the axis no longer carries (the goal type was deleted, or the period
  // has a different set of declarations) falls back rather than reporting against nothing; and
  // before the axis has loaded the fall back IS the axis's first entry, so nothing renders empty.
  const goalOf = (picked: string) =>
    (picked && CATS.some(c => c.key === picked)) ? picked : defaultSummaryGoal(CATS)
  const sumGoal = goalOf(pickedGoal)
  const calCat = goalOf(pickedCalCat) as CatKey
  const goalCat = CATS.find(c => c.key === sumGoal)
  const goalLabel = goalCat?.label || 'Goal'
  const goalIsMoney = goalCat?.unit === 'dollars'
  /** One of the picked goal's figures, printed in the goal's OWN unit. A figure the payload does
   *  not carry is a dash: a zero would read as "the store sold none". */
  const goalVal = (v: number | null, dp = 0) => (v === null ? '—' : goalIsMoney ? fmt(v) : fmtN(v, dp))

  useEffect(() => { loadSummary() }, [period, selStores, selMarkets, selReps])
  useEffect(() => { if (storeCode) loadDetail() }, [storeCode, scope, rep, period])
  useEffect(() => { loadFreshness() }, [period])

  async function loadFreshness() {
    try {
      const [hist, dlar] = await Promise.all([
        api(`/api/v1/commcalc/upload/history?org_id=${ORG_ID}&period=${encodeURIComponent(period)}`).catch(() => []),
        api(`/api/v1/commcalc/dlar/sweep/config?org_id=${ORG_ID}`).catch(() => null),
      ])
      const rows = Array.isArray(hist) ? hist : []
      const daily = rows.find((r: any) => r.file_type === 'daily_sales') || rows.find((r: any) => r.file_type === 'sales')
      setFreshness({ daily, dlar })
    } catch { setFreshness(null) }
  }

  async function loadSummary() {
    setLoadingSum(true)
    try {
      const qs = new URLSearchParams()
      qs.set('org_id', ORG_ID); qs.set('today', localToday())
      selStores.forEach((s) => qs.append('stores', s))
      selMarkets.forEach((s) => qs.append('markets', s))
      selReps.forEach((s) => qs.append('reps', s))
      const d = await api(`/api/v1/commcalc/targets/${encodeURIComponent(period)}/summary?${qs.toString()}`)
      setSummary(d.stores || [])
      setSetupHint(Array.isArray(d.setup_hint) ? d.setup_hint : [])
      setFilterOpts(d.filters || { stores: [], markets: [], reps: [] })
      setRepScopes(d.rep_target_scopes || null)
      // keep the detail panel in sync with the filter — if the selected store is filtered out, jump to the first shown.
      if (d.stores?.length && !d.stores.some((s: any) => s.store_code === storeCode)) setStoreCode(d.stores[0].store_code)
    } catch (e) { console.error(e) }
    setLoadingSum(false)
  }

  async function loadDetail() {
    setLoadingDetail(true)
    try {
      const q = `scope=${scope}&store_code=${encodeURIComponent(storeCode)}${scope === 'rep' && rep ? `&rep=${encodeURIComponent(rep)}` : ''}&org_id=${ORG_ID}&today=${localToday()}`
      const d: CalResp = await api(`/api/v1/commcalc/targets/${encodeURIComponent(period)}/calendar?${q}`)
      setDetail(d)
      if (scope === 'rep' && !rep && d.reps?.length) setRep(d.reps[0])
    } catch (e) { console.error(e) }
    setLoadingDetail(false)
  }

  const th: React.CSSProperties = { textAlign: 'left', padding: '10px 14px', fontSize: 11, fontWeight: 600, color: 'var(--text2)', textTransform: 'uppercase', letterSpacing: '0.05em' }
  const td: React.CSSProperties = { padding: '8px 14px', fontSize: 13 }

  // Condensed export (Excel / PDF / Print) of the selected store/rep's daily targets + conversion.
  function buildPayload(): ExportPayload {
    if (!detail) return { title: 'Daily Targets', filename: 'daily-targets', sheets: [] }
    const who = scope === 'rep' && detail.rep ? detail.rep : (summary.find(s => s.store_code === storeCode)?.address || storeCode)
    const rows: any[] = CATS.map(c => {
      // A category the payload does not carry (an older response, or one declared since this page
      // loaded) reads as zeros in its own unit rather than throwing.
      const m = detail.categories[c.key] || { unit: c.unit }
      return { category: c.label, today: val(m.unit, m.today_target), pace: val(m.unit, m.pace),
        need: val(m.unit, m.need), monthly: val(m.unit, m.monthly), achieved: val(m.unit, m.achieved_mtd) }
    })
    const conv = scope === 'rep' ? detail.conversion?.rep : detail.conversion?.store
    if (conv && detail.conversion) {
      rows.push({
        category: 'Conversion (boxes ÷ bill-pay)', today: `${conv.rate}%`,
        pace: `tgt ${detail.conversion.store.target}%`,
        need: scope === 'rep' && detail.conversion.rep?.below_store ? 'below store' : '',
        monthly: `store ${detail.conversion.store.rate}%`,
        achieved: `${conv.boxes} box / ${conv.billpays} bp`,
      })
    }
    const cols = [
      { header: 'Target', get: (r: any) => r.category },
      { header: 'Today', get: (r: any) => r.today, align: 'right' as const },
      { header: 'Pace/day', get: (r: any) => r.pace, align: 'right' as const },
      { header: 'Need', get: (r: any) => r.need, align: 'right' as const },
      { header: 'Monthly', get: (r: any) => r.monthly, align: 'right' as const },
      { header: 'Achieved', get: (r: any) => r.achieved, align: 'right' as const },
    ]
    return {
      title: `Daily Targets — ${who}`,
      subtitle: `${scope === 'rep' ? 'Rep · ' : ''}${period} · as of ${detail.today}`,
      filename: `Daily-Targets-${String(who).replace(/[^a-z0-9]+/gi, '-')}-${period.replace(/\s+/g, '-')}`,
      sheets: [{ name: 'Daily Targets', columns: cols, rows }],
    }
  }

  // All-stores summary export (Excel/PDF/Print/Send) — includes the Trending columns and honors the
  // active RULE FIVE filters (the `summary` rows are already server-filtered).
  function buildSummaryPayload(): ExportPayload {
    const cols = [
      { header: 'Store', get: (s: any) => s.address || s.store_code },
      { header: 'Market', get: (s: any) => s.market || '' },
      // THE EXPORT FOLLOWS THE PICKED GOAL (§COMMCALC-94). These five read `categories.activations`
      // by name, so a reader who switched the table to Tablets exported activations and had no way
      // to tell: the screen and the sheet answered different questions under identical headers.
      // A figure the payload does not carry exports BLANK, never 0 — a zero in a sheet is a claim.
      { header: `${goalLabel} monthly`, money: goalIsMoney,
        get: (s: any) => storeGoalCells(s, sumGoal).monthly ?? '' },
      { header: 'Achieved', money: goalIsMoney,
        get: (s: any) => storeGoalCells(s, sumGoal).achieved ?? '' },
      { header: 'Need', money: goalIsMoney,
        get: (s: any) => storeGoalCells(s, sumGoal).need ?? '' },
      { header: "Today's Target", money: goalIsMoney,
        get: (s: any) => storeGoalCells(s, sumGoal).today ?? '' },
      { header: 'Pace/day', money: goalIsMoney,
        get: (s: any) => storeGoalCells(s, sumGoal).pace ?? '' },
      { header: 'Trending Box', get: (s: any) => s.trending_box ?? 0 },
      // Same basis as 'Acc. Achieved (MTD)' below (accessory $ + device set-up fee) — projecting the
      // pure-accessory basis next to a set-up-fee-inclusive achieved was the 2026-07-30 mismatch.
      { header: 'Trending Acc. $ (acc. + set-up)', get: (s: any) => s.trending_acc_target ?? s.trending_acc_sales ?? 0, money: true },
      { header: 'Acc. Achieved (MTD)', get: (s: any) => s.categories?.accessories?.achieved_mtd ?? 0, money: true },
      { header: "Acc. Today's Target", get: (s: any) => s.categories?.accessories?.today_target ?? 0, money: true },
      { header: 'Acc. $/day needed', get: (s: any) => s.categories?.accessories?.pace ?? 0, money: true },
      { header: 'Device set-up fee (MTD, in acc.)', get: (s: any) => s.categories?.accessories?.setup_fee_mtd ?? 0, money: true },
      { header: 'Conversion %', get: (s: any) => s.conversion ? s.conversion.rate : '' },
    ]
    return {
      title: 'Daily Targets — Store Summary',
      subtitle: `${period} · ${goalLabel} & Trending`,
      filename: `Daily-Targets-Summary-${period.replace(/\s+/g, '-')}`,
      sheets: [{ name: 'Store Summary', columns: cols, rows: summary }],
    }
  }

  // ── THE REP BREAKDOWN EXPORT (§COMMCALC-92) ───────────────────────────────────────────────────
  // One baseline row per scope group (the store, the market, or the whole company), then every
  // person working it with the share of its scheduled hours they hold and their own goal — and,
  // when the server says the parts do not foot, the remainder named rather than left to be
  // discovered. The category columns are the TENANT'S own axis, handed in as a required argument.
  function buildRepTargetPayload(): ExportPayload {
    const label = SCOPE_LABEL[repScope]
    if (!repScopes) return { title: 'Rep Targets', filename: 'rep-targets', sheets: [] }
    const blocks: RepTargetBlock[] = summary.map(s => s.rep_targets).filter(Boolean)
    return {
      title: `Daily Targets — rep targets by ${label.toLowerCase()}`,
      subtitle: repTargetSubtitle(repScopes, repScope, period),
      filename: `Rep-Targets-${label}-${period.replace(/\s+/g, '-')}`,
      sheets: [{
        name: `Rep targets (${label})`,
        columns: repTargetColumns(CATS, repScope),
        rows: repTargetRows(blocks, repScopes, repScope, CATS),
      }],
    }
  }

  return (
    <div>
      <div style={{ display: 'flex', gap: 6, marginBottom: 16 }}>
        <a href="/commcalc/targets" style={{ padding: '7px 16px', borderRadius: 9, fontSize: 13, fontWeight: 600, textDecoration: 'none', background: 'var(--accent)', color: 'var(--c-fg-ffffff)', border: '1px solid var(--border)' }}>Daily Targets</a>
        <a href="/commcalc/targets/action-plan" style={{ padding: '7px 16px', borderRadius: 9, fontSize: 13, fontWeight: 600, textDecoration: 'none', background: 'var(--surface2)', color: 'var(--text2)', border: '1px solid var(--border)' }}>Action Plan</a>
      </div>
      <div style={{ marginBottom: 20 }}>
        <h1 style={{ fontSize: 22, fontWeight: 700, margin: 0 }}>Daily Targets</h1>
        <p className="pg-note" style={{ color: 'var(--text2)', fontSize: 14, margin: '4px 0 0' }}>
          {period} · Schedule-weighted daily targets with daily catch-up. Today&apos;s target rolls in any shortfall;
          pace spreads the remaining balance over the open days left.
        </p>
        <GoalTypesLink note="The categories below are the ones this business declares." />
      </div>

      {/* A FAILED READ IS NOT AN ANSWER (§CORE-44): the columns below are the four built-ins, not
          this business's own list, and a screen that cannot say so looks complete while hiding
          every declared category. */}
      {axisFailed && (
        <div className="card" style={{ padding: '10px 16px', marginBottom: 14, fontSize: 13 }}>
          ⚠ <strong>Only the built-in categories are shown.</strong> The list of categories this
          business counts could not be loaded, so any other category has no column below. Reload the
          page; if it keeps saying this, the server could not be reached.
        </div>
      )}

      {/* The YEAR above the months (§COMMCALC-79). One store when exactly one is selected, else
          the whole company — the goal is declared per scope and this card never guesses which. */}
      <PeriodGoalCard storeCode={selStores.length === 1 ? selStores[0] : ''} />

      <FreshnessBanner daily={freshness?.daily} dlar={freshness?.dlar} period={period} />

      {/* RULE FIVE standardized filter bar — store(s) / market(s) / rep(s), pick-don't-type over the org's
          real data, applied server-side so the store summary + rep breakdown reflect the selection. */}
      <div style={{ display: 'flex', gap: 10, alignItems: 'center', marginBottom: 14, flexWrap: 'wrap' }}>
        {filterOpts.stores.length > 0 && <MultiSelect allLabel="All stores" width={160} value={selStores} options={filterOpts.stores} onChange={setSelStores} searchable />}
        {filterOpts.markets.length > 0 && <MultiSelect allLabel="All markets" width={140} value={selMarkets} options={filterOpts.markets} onChange={setSelMarkets} />}
        {filterOpts.reps.length > 0 && <MultiSelect allLabel="All reps" width={150} value={selReps} options={filterOpts.reps} onChange={setSelReps} searchable />}
        {(selStores.length > 0 || selMarkets.length > 0 || selReps.length > 0) && <button className="btn btn-secondary" style={{ fontSize: 12 }} onClick={() => { setSelStores([]); setSelMarkets([]); setSelReps([]) }}>Clear filters</button>}
        {selReps.length > 0 && <span style={{ fontSize: 11, color: 'var(--text3)' }}>rep filter narrows the per‑store breakdown; store totals stay whole‑store</span>}
      </div>

      {/* ── All-stores summary ── */}
      <div className="card" style={{ padding: 0, marginBottom: 24, overflowX: 'auto' }}>
        <div style={{ padding: '12px 16px', borderBottom: '1px solid var(--border)', fontWeight: 600, display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
          {/* THE PANEL NAMES THE GOAL IT IS REPORTING, AND THE GOAL IS PICKED (§COMMCALC-94).
              It used to read "Activations" because that is what the row read, by name. */}
          <span style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <span>Store Summary —</span>
            <select className="input" style={{ fontSize: 13, padding: '4px 8px', width: 170, fontWeight: 600 }}
              value={sumGoal} onChange={e => setPickedGoal(e.target.value)}
              title="Which goal these columns report. Every goal your business has declared is here.">
              {summaryGoalOptions(CATS).map(c => <option key={c.key} value={c.key}>{c.label}</option>)}
            </select>
            <span>&amp; Trending</span>
          </span>
          {summary.length > 0 && <span style={{ display: 'flex', gap: 8 }}><ExportButtons payload={buildSummaryPayload} compact /><SendReportButton exportPayload={buildSummaryPayload} compact /></span>}
        </div>
        {/* ── REP TARGETS, AT THE SCOPE THE READER CHOOSES (§COMMCALC-92) ───────────────────────
            The option the owner asked for: the same export, with every rep working the STORE, the
            MARKET or the COMPANY shown under whichever of those baselines was picked. Exported and
            sendable through the standard bar, like every other report on this platform. */}
        {summary.length > 0 && repScopes && (
          <div style={{ padding: '10px 16px', borderBottom: '1px solid var(--border)', display: 'flex',
            gap: 10, alignItems: 'center', flexWrap: 'wrap', fontSize: 13 }}>
            <span style={{ color: 'var(--text2)' }}>Rep targets — baseline:</span>
            <select className="input" style={{ fontSize: 13, padding: '5px 8px', width: 130 }}
              value={repScope} onChange={e => setRepScope(e.target.value as RepExportScope)}>
              {REP_EXPORT_SCOPES.map(sc => <option key={sc} value={sc}>{SCOPE_LABEL[sc]}</option>)}
            </select>
            <span style={{ color: 'var(--text3)', fontSize: 12 }}>
              {repScope === 'store' ? 'each store\u2019s own goal, split between the people working it'
                : repScope === 'market' ? 'each market\u2019s goal, with every rep working that market'
                : 'the company goal, with every rep working it'}
              {' \u00b7 '}
              {(repScope === 'company' ? [repScopes.company]
                : repScope === 'market' ? repScopes.markets : repScopes.stores)
                .reduce((n, r) => n + (r.rep_count || 0), 0)} people
            </span>
            <span style={{ display: 'flex', gap: 8, marginLeft: 'auto' }}>
              <ExportButtons payload={buildRepTargetPayload} compact />
              <SendReportButton exportPayload={buildRepTargetPayload} compact />
            </span>
          </div>
        )}
        {/* NOTHING DECLARED MEANS NOTHING IDENTIFIED, AND THE SURFACE SAYS SO (2026-10-30). */}
        {(repScopes?.notice?.length || 0) > 0 && (
          <div style={{ margin: '10px 16px 0', padding: '9px 12px', borderRadius: 6, fontSize: 12.5,
            background: 'var(--warning-bg, var(--c-bg-fff7ed))', border: '1px solid var(--warning, var(--c-bg-f59e0b))', color: 'var(--text2)' }}>
            {repScopes!.notice.join(' ')}
          </div>
        )}
        {setupHint.length > 0 && summary.length > 0 && (
          <div style={{ margin: '10px 16px 0', padding: '9px 12px', borderRadius: 6, fontSize: 12.5,
            background: 'var(--warning-bg, var(--c-bg-fff7ed))', border: '1px solid var(--warning, var(--c-bg-f59e0b))', color: 'var(--text2)' }}>
            {setupHint.map((h, i) => <div key={i}>⚙️ <LinkedText text={h} /></div>)}
          </div>
        )}
        {loadingSum ? (
          <div style={{ textAlign: 'center', padding: 30, color: 'var(--text3)' }}>Loading…</div>
        ) : summary.length === 0 ? (
          <div style={{ textAlign: 'center', padding: 30, color: 'var(--text3)' }}>
            {setupHint.length > 0 ? (
              <div style={{ display: 'inline-block', textAlign: 'left', maxWidth: 560 }}>
                {setupHint.map((h, i) => <div key={i} style={{ marginBottom: 6 }}>⚙️ <LinkedText text={h} /></div>)}
              </div>
            ) : (
              /* THE SETUP GAP, WITH ITS FIX (owner 2026-11-09, §CORE-39). This used to be a sentence
                 pointing at a page half the people who read it may not open. The shared notice
                 carries the steps, asks the server whether THIS viewer may close it, and offers
                 whoever can when they may not — one home, `lib/fix-it.tsx` / `core/setup_fix.py`. */
              <div style={{ display: 'inline-block', textAlign: 'left', maxWidth: 560 }}>
                <FixItNotice fix={targetFix} />
              </div>
            )}
          </div>
        ) : (
          <table style={{ width: '100%', borderCollapse: 'collapse', minWidth: 760 }}>
            <thead>
              <tr style={{ borderBottom: '1px solid var(--border)', background: 'var(--surface2)' }}>
                {/* The first five figures belong to the PICKED goal, so the header names it rather
                    than leaving the reader to assume activations. The accessory and trending
                    columns keep their own labels: they are separate measures, not this goal. */}
                {['Store', `${goalLabel} monthly`, 'Achieved', 'Need', "Today's Target", 'Pace/day', 'Trending Box', 'Trending Acc.', 'Acc. Ach.', 'Acc. Today', 'Acc. $/day', 'Conversion', ''].map(h => <th key={h} style={th}>{h}</th>)}
              </tr>
            </thead>
            <tbody>
              {summary.flatMap((s, i) => {
                // THE PICKED GOAL'S FIGURES, ASKED (§COMMCALC-94). This used to be
                // `s.categories?.activations` — one tenant's word, in code, on the table that is
                // the whole point of the page.
                const g = storeGoalCells(s, sumGoal)
                const ac: CatMetrics = s.categories?.accessories
                const setupMtd = Number((ac as any)?.setup_fee_mtd || 0)
                const storeRow = (
                  <tr key={s.store_code} style={{ borderBottom: '1px solid var(--border)', background: rowStripe(i) }}>
                    <td style={td}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                        {(s.reps?.length > 0) && (
                          <button onClick={() => setExpanded(e => ({ ...e, [s.store_code]: !e[s.store_code] }))}
                            style={{ border: 'none', background: 'none', cursor: 'pointer', fontSize: 11, color: 'var(--text3)', padding: 0, width: 14, lineHeight: 1 }}
                            title={expanded[s.store_code] ? 'Hide reps' : 'Show reps'}>
                            {expanded[s.store_code] ? '▼' : '▶'}
                          </button>
                        )}
                        <div>
                          <div style={{ fontWeight: 600 }}>{s.address || s.store_code}</div>
                          <div style={{ fontSize: 11, color: 'var(--text3)' }}>{s.store_code}{s.market ? ` · ${s.market}` : ''}{s.reps?.length ? ` · ${s.reps.length} reps` : ''}
                            {/* A store switched off in StoreOps is normally not on this page at all; it only
                                appears for a month where it already had a target or real sales, so the
                                history reads correctly. `!== false` (never `=== true`) — the flag is nullable. */}
                            {s.is_active === false && (
                              <span style={{ color: 'var(--c-fg-b91c1c)', marginLeft: 6, fontWeight: 600 }}
                                title="This store is switched off in StoreOps. It is shown here because it had a target or sales in this month.">
                                · closed store
                              </span>
                            )}
                          </div>
                        </div>
                      </div>
                    </td>
                    <td style={td}>{goalVal(g.monthly)}</td>
                    <td style={td}>{goalVal(g.achieved)}</td>
                    {/* Green on a 0 'need' said "met" even where no target exists — shared verdict. */}
                    <td style={{ ...td, color: targetState(g.monthly ?? undefined, g.need ?? undefined).color }}>{goalVal(g.need)}</td>
                    <td style={{ ...td, fontWeight: 700, color: 'var(--accent)' }}>{goalVal(g.today, 1)}</td>
                    <td style={td}>{goalVal(g.pace, 1)}</td>
                    <td style={{ ...td, color: 'var(--accent)', fontWeight: 600 }} title="Projected month-end activations (same source as Executive MTD)">{fmtN(s.trending_box, 0)}</td>
                    <td style={{ ...td, color: 'var(--accent)', fontWeight: 600 }} title={`Projected month-end on the SAME basis as Acc. Ach. — accessory $ + device set-up fee (same computation as Executive MTD). Executive MTD's accessory-only projection for this store is ${fmt(s.trending_acc_sales)}.`}>{fmt(s.trending_acc_target ?? s.trending_acc_sales)}</td>
                    <td style={td} title="Accessory $ achieved MTD (incl. device set-up fee) — the actual accessory sales flowing from the feed">{fmt(ac?.achieved_mtd)}</td>
                    <td style={{ ...td, fontWeight: 700, color: 'var(--accent)' }} title={`Accessory $ needed today${setupMtd ? ` · includes ${fmt(setupMtd)} device set-up fee in achieved` : ''}`}>{fmt(ac?.today_target)}</td>
                    <td style={td} title={`Accessory $ needed per open day left${setupMtd ? ` · set-up fee counted toward the accessory target (${fmt(setupMtd)} MTD)` : ''}`}>{fmt(ac?.pace)}</td>
                    <td style={{ ...td, fontWeight: 600, color: convColor(s.conversion) }}>
                      {s.conversion ? `${s.conversion.rate}%` : '—'}
                      {s.conversion && (
                        <span style={{ display: 'block', fontSize: 10, fontWeight: 400, color: 'var(--text3)' }}>
                          {s.conversion.boxes}/{s.conversion.billpays} · tgt {s.conversion.target}%
                        </span>
                      )}
                    </td>
                    <td style={td}>
                      <button className="btn" style={{ fontSize: 12, padding: '4px 10px' }}
                        onClick={() => { setScope('store'); setRep(''); setStoreCode(s.store_code) }}>
                        View →
                      </button>
                    </td>
                  </tr>
                )
                // Reps who worked/sold at this store, just below its row — their MTD
                // performance + conversion, so the store breaks down by person.
                // Each person's own goal for the picked category, from the server's §COMMCALC-93
                // split (their share of THIS store's baseline, on their own scheduled hours). Keyed
                // once per store rather than searched per cell.
                const repGoals = repGoalsByName(s.rep_targets)
                const repRows = (expanded[s.store_code] ? (s.reps || []) : []).map((rp: any) => (
                  <tr key={s.store_code + ':' + rp.rep} style={{ borderBottom: '1px solid var(--border)', background: rowStripe(i) }}>
                    <td style={{ ...td, paddingLeft: 28 }}>
                      <div style={{ fontSize: 12, color: 'var(--text2)' }}>↳ {rp.rep}{rp.below_store && rp.conversion?.billpays > 0 ? ' ⚠️ below store' : ''}</div>
                      <div style={{ fontSize: 10, color: 'var(--text3)' }}>{fmtN(rp.upgrades, 0)} upg · {fmt(rp.accessories)} acc{rp.accessory_setup_fee ? ` (incl ${fmt(rp.accessory_setup_fee)} set-up fee)` : ''}</div>
                    </td>
                    {/* THE PERSON'S OWN GOAL, AND THEIR ACHIEVED FIGURE WHERE ONE EXISTS
                        (§COMMCALC-94). The achieved column used to print `rp.activations` by name,
                        so switching the goal above changed the store row and left the rep rows
                        reporting activations. A goal the per-rep payload cannot answer yet still
                        shows the TARGET — which is the half of the report that read as "it does
                        not give the employee target". */}
                    {(() => {
                      const rc = repGoalCell(sumGoal, rp, repGoals[String(rp.rep || '')])
                      return (
                        <>
                          <td style={{ ...td, fontSize: 12 }}>{rc.goal === null ? '' : goalVal(rc.goal)}</td>
                          <td style={{ ...td, fontSize: 12 }}>
                            {rc.achievedKnown ? goalVal(rc.achieved) : (
                              <span style={{ color: 'var(--text3)' }} title="This goal has no per-person achieved figure yet — only the target is split per rep.">—</span>
                            )}
                          </td>
                        </>
                      )
                    })()}
                    <td style={td}></td>
                    <td style={td}></td>
                    <td style={td}></td>
                    <td style={td}></td>
                    <td style={td}></td>
                    <td style={td}></td>
                    <td style={td}></td>
                    <td style={{ ...td, fontSize: 12, fontWeight: 600, color: convColor(rp.conversion) }}>
                      {rp.conversion?.billpays > 0 ? `${rp.conversion.rate}%` : '—'}
                    </td>
                    <td style={td}>
                      <button className="btn" style={{ fontSize: 11, padding: '3px 8px' }}
                        onClick={() => { setScope('rep'); setRep(rp.rep); setStoreCode(s.store_code) }}>
                        View →
                      </button>
                    </td>
                  </tr>
                ))
                return [storeRow, ...repRows]
              })}
            </tbody>
          </table>
        )}
      </div>

      {/* ── Detail controls ── */}
      <div style={{ display: 'flex', gap: 12, alignItems: 'center', marginBottom: 16, flexWrap: 'wrap' }}>
        <select className="input" value={storeCode} onChange={e => { setStoreCode(e.target.value); setRep('') }} style={{ minWidth: 220 }}>
          {summary.map(s => <option key={s.store_code} value={s.store_code}>{s.address || s.store_code}</option>)}
        </select>
        <div style={{ display: 'flex', gap: 4, background: 'var(--surface2)', padding: 4, borderRadius: 10 }}>
          {(['store', 'rep'] as const).map(sc => (
            <button key={sc} className="btn" onClick={() => setScope(sc)} style={{
              background: scope === sc ? 'var(--c-bg-ffffff)' : 'transparent',
              color: scope === sc ? 'var(--accent)' : 'var(--text2)', fontSize: 13,
              boxShadow: scope === sc ? '0 1px 3px rgba(0,0,0,0.1)' : 'none',
            }}>{sc === 'store' ? 'Store' : 'By Rep'}</button>
          ))}
        </div>
        {scope === 'rep' && (
          <select className="input" value={rep} onChange={e => setRep(e.target.value)} style={{ minWidth: 200 }}>
            <option value="">Select rep…</option>
            {detail?.reps?.map(r => <option key={r} value={r}>{r}</option>)}
          </select>
        )}
        {detail && <span style={{ fontSize: 12, color: 'var(--text3)' }}>
          {fmtN(detail.scheduled_hours_total, 0)}h scheduled · {detail.open_days_total} open days{detail.projected_open_days ? ` (${detail.projected_open_days} projected)` : ''} · today {detail.today}
          <DrillTileLinks drills={drill.dl('scheduled_hours', 'the days behind these hours')} open={drill.open} onToggle={drill.toggle} />
        </span>}
        {detail && <span style={{ marginLeft: 'auto' }}><><ExportButtons payload={buildPayload} compact /><SendReportButton exportPayload={buildPayload} compact /></></span>}
      </div>

      {detail && !detail.has_schedule && (
        <div style={{ background: 'var(--c-bg-fffbeb)', border: '1px solid var(--c-bg-fde68a)', borderRadius: 10, padding: '8px 14px', marginBottom: 16, fontSize: 13, color: 'var(--c-fg-92400e)' }}>
          ⚠️ No StoreOps schedule loaded for this {scope === 'rep' ? 'rep' : 'store'} this period — targets can&apos;t be schedule-weighted, so the full remaining balance is shown under <strong>Pace</strong> and today&apos;s target is 0.
        </div>
      )}

      {loadingDetail ? (
        <div style={{ textAlign: 'center', padding: 40, color: 'var(--text3)' }}>Loading…</div>
      ) : !detail ? null : (
        <>
          {/* Category tiles */}
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 14, marginBottom: 24 }}>
            {CATS.map(c => {
              const m = detail.categories[c.key]
              if (!m) return null
              return (
                <div key={c.key} className="card">
                  <div style={{ fontWeight: 700, fontSize: 14, marginBottom: 10 }}>{c.label}</div>
                  <div style={{ display: 'grid', gridTemplateColumns: '1fr auto', rowGap: 6, fontSize: 13 }}>
                    <span style={{ color: 'var(--text2)' }}>Monthly target</span>
                    <span style={{ fontWeight: 600 }}>{val(m.unit, m.monthly)}</span>
                    <span style={{ color: 'var(--text2)' }}>Achieved so far</span>
                    <span style={{ fontWeight: 600 }}>
                      {val(m.unit, m.achieved_mtd)}
                      {/* THE ROWS BEHIND IT — the days this was summed over, each naming its feed. */}
                      <DrillTileLinks drills={drill.dl(`achieved_${c.key}`, 'the days behind this')} open={drill.open} onToggle={drill.toggle} />
                    </span>
                    <span style={{ color: 'var(--text2)' }}>Need to achieve</span>
                    <span style={{ fontWeight: 600, color: targetState(m.monthly, m.need).color }}>{val(m.unit, m.need)}</span>
                    <span style={{ color: 'var(--text2)', paddingTop: 6, borderTop: '1px solid var(--border)' }}>Today&apos;s target</span>
                    <span style={{ fontWeight: 700, color: 'var(--accent)', paddingTop: 6, borderTop: '1px solid var(--border)' }}>{val(m.unit, m.today_target)}</span>
                    <span style={{ color: 'var(--text2)' }}>Pace / open day</span>
                    <span style={{ fontWeight: 600 }}>{val(m.unit, m.pace)}</span>
                  </div>
                </div>
              )
            })}
          </div>

          {/* ONE panel open at a time, below the tiles — the shared renderer (§CORE-17.3m). */}
          {drill.panel && (
            <div style={{ marginBottom: 24 }}>
              <DrillDownPanel panel={drill.panel} extraColumns={DAY_DRILL_COLUMNS} />
            </div>
          )}

          {/* Conversion (boxes ÷ bill-payments) */}
          {detail.conversion && (
            <div className="card" style={{ marginBottom: 24 }}>
              <div style={{ display: 'flex', alignItems: 'baseline', justifyContent: 'space-between', flexWrap: 'wrap', gap: 8 }}>
                <div style={{ fontWeight: 700, fontSize: 14 }}>Conversion <span style={{ fontWeight: 400, color: 'var(--text3)', fontSize: 12 }}>· boxes ÷ bill-payments · target {detail.conversion.store.target}%</span></div>
              </div>
              <div style={{ display: 'flex', gap: 28, marginTop: 12, flexWrap: 'wrap' }}>
                {detail.scope === 'rep' && detail.conversion.rep && (
                  <div>
                    <div style={{ fontSize: 11, color: 'var(--text2)', textTransform: 'uppercase', letterSpacing: '0.05em' }}>{detail.rep}</div>
                    <div style={{ fontSize: 28, fontWeight: 800, color: convColor(detail.conversion.rep), lineHeight: 1.1 }}>{detail.conversion.rep.rate}%</div>
                    <div style={{ fontSize: 11, color: 'var(--text3)' }}>{detail.conversion.rep.boxes} boxes / {detail.conversion.rep.billpays} bill-pays</div>
                  </div>
                )}
                <div>
                  <div style={{ fontSize: 11, color: 'var(--text2)', textTransform: 'uppercase', letterSpacing: '0.05em' }}>Store</div>
                  <div style={{ fontSize: 28, fontWeight: 800, color: convColor(detail.conversion.store), lineHeight: 1.1 }}>{detail.conversion.store.rate}%</div>
                  <div style={{ fontSize: 11, color: 'var(--text3)' }}>{detail.conversion.store.boxes} boxes / {detail.conversion.store.billpays} bill-pays</div>
                </div>
              </div>
              {detail.scope === 'rep' && detail.conversion.rep?.below_store && (
                <div style={{ marginTop: 12, background: 'var(--c-bg-fef2f2)', border: '1px solid var(--c-bg-fecaca)', borderRadius: 8, padding: '8px 12px', fontSize: 13, color: 'var(--c-fg-b91c1c)' }}>
                  ⚠️ <strong>{detail.rep}</strong>&apos;s conversion ({detail.conversion.rep.rate}%) is below the store ({detail.conversion.store.rate}%) — this rep is pulling the store&apos;s productivity down.
                </div>
              )}
            </div>
          )}

          {/* Reps at this store — full breakdown, above the calendar */}
          {scope === 'store' && (() => {
            const storeReps = (summary.find(s => s.store_code === storeCode)?.reps || []) as any[]
            if (!storeReps.length) return null
            // EVERY GOAL ON THE AXIS GETS A COLUMN (§COMMCALC-94). This used to keep only
            // `source === 'sales_feed'` categories, on the reasoning that "declarations are a store
            // fact — nobody types a drop-off per rep". That was true until mig 1144, and it was
            // never the whole question: the server splits EVERY goal's target per person by their
            // scheduled hours, so a column has something to print whether or not a per-rep achieved
            // figure exists. A goal that has neither prints blank, which is the honest cell.
            const repGoals = repGoalsByName(summary.find(s => s.store_code === storeCode)?.rep_targets)
            const repCats = CATS.filter(c => storeReps.some(r => r[c.key] !== undefined)
              || storeReps.some(r => repGoalCell(c.key, r, repGoals[String(r.rep || '')]).goal !== null))
            return (
              <div className="card" style={{ padding: 0, marginBottom: 24, overflowX: 'auto' }}>
                <div style={{ padding: '12px 16px', borderBottom: '1px solid var(--border)', fontWeight: 600 }}>
                  Reps at this store <span style={{ fontWeight: 400, color: 'var(--text3)', fontSize: 12 }}>· MTD performance ({storeReps.length})</span>
                </div>
                <table style={{ width: '100%', borderCollapse: 'collapse', minWidth: 620 }}>
                  <thead>
                    <tr style={{ borderBottom: '1px solid var(--border)', background: 'var(--surface2)' }}>
                      {/* The per-rep columns are the TENANT'S OWN axis, asked rather than listed:
                          a column appears when the payload answers that goal for somebody, or when
                          the server computed somebody's target for it. */}
                      {['Rep', ...repCats.map(c => c.label), 'Conversion', ''].map(h => <th key={h} style={th}>{h}</th>)}
                    </tr>
                  </thead>
                  <tbody>
                    {storeReps.map((rp, i) => (
                      <tr key={rp.rep} style={{ borderBottom: '1px solid var(--border)', background: rowStripe(i) }}>
                        <td style={td}>
                          <span style={{ fontWeight: 600 }}>{rp.rep}</span>
                          {rp.below_store && rp.conversion?.billpays > 0 && <span style={{ color: 'var(--c-fg-dc2626)', fontSize: 11 }}> · ⚠️ below store</span>}
                        </td>
                        {repCats.map(c => {
                          const rc = repGoalCell(c.key, rp, repGoals[String(rp.rep || '')])
                          const money = c.unit === 'dollars'
                          const show = (v: number | null) => (v === null ? '—' : money ? fmt(v) : fmtN(v, 0))
                          return (
                            <td key={c.key} style={td}>
                              {/* Achieved on top where the feed answers this goal for a person;
                                  their own target underneath, so the cell says what they are being
                                  asked for and not only what they have done. */}
                              {rc.achievedKnown ? show(rc.achieved) : <span style={{ color: 'var(--text3)' }}>—</span>}
                              {rc.goal !== null && (
                                <span style={{ display: 'block', fontSize: 10, fontWeight: 400, color: 'var(--text3)' }}
                                  title="This person's own share of the store's goal, split by their scheduled hours.">
                                  goal {show(rc.goal)}
                                </span>
                              )}
                            </td>
                          )
                        })}
                        <td style={{ ...td, fontWeight: 600, color: convColor(rp.conversion) }}>
                          {rp.conversion?.billpays > 0 ? `${rp.conversion.rate}%` : '—'}
                        </td>
                        <td style={td}>
                          <button className="btn" style={{ fontSize: 12, padding: '4px 10px' }}
                            onClick={() => { setScope('rep'); setRep(rp.rep) }}>View →</button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )
          })()}

          {/* Calendar */}
          <div className="card" style={{ padding: 0 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '12px 16px', borderBottom: '1px solid var(--border)' }}>
              <div style={{ fontWeight: 600 }}>Target Calendar</div>
              <div style={{ display: 'flex', gap: 4 }}>
                {CATS.map(c => (
                  <button key={c.key} className="btn" onClick={() => setPickedCalCat(c.key)} style={{
                    background: calCat === c.key ? 'var(--accent)' : 'transparent',
                    color: calCat === c.key ? 'var(--c-fg-ffffff)' : 'var(--text2)', fontSize: 12, padding: '4px 10px',
                  }}>{c.label}</button>
                ))}
              </div>
            </div>
            <table style={{ width: '100%', borderCollapse: 'collapse' }}>
              <thead>
                <tr style={{ borderBottom: '1px solid var(--border)', background: 'var(--surface2)' }}>
                  {['Date', 'Hours', 'Base target', 'Achieved'].map(h => <th key={h} style={th}>{h}</th>)}
                </tr>
              </thead>
              <tbody>
                {detail.calendar.map(d => {
                  const cell = d.cats[calCat]
                  const unit = detail.categories[calCat]?.unit || 'count'
                  return (
                    <tr key={d.date} style={{
                      borderBottom: '1px solid var(--border)',
                      background: d.is_today ? 'var(--c-bg-eff6ff)' : 'transparent',
                    }}>
                      <td style={{ ...td, fontWeight: d.is_today ? 700 : 400 }}>
                        {d.date}{d.is_today ? ' · today' : ''}
                      </td>
                      <td style={td}>{fmtN(d.hours, 1)}</td>
                      <td style={td}>{val(unit, cell?.base ?? 0)}</td>
                      <td style={{ ...td, color: cell?.achieved == null ? 'var(--text3)' : (cell.achieved >= (cell.base ?? 0) ? 'var(--green)' : 'var(--c-fg-b45309)') }}>
                        {cell?.achieved == null ? '—' : val(unit, cell.achieved)}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  )
}

// ── data-freshness banner: when was the data behind Daily Targets last refreshed ──
function FreshnessBanner({ daily, dlar, period }: { daily?: any; dlar?: any; period: string }) {
  const daysAgo = (iso?: string) => {
    if (!iso) return null
    return Math.floor((Date.now() - new Date(iso).getTime()) / 86400000)
  }
  const fmtDate = (iso?: string) => iso
    ? new Date(iso).toLocaleString('en-US', { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })
    : '—'
  const dAge = daysAgo(daily?.uploaded_at)
  const dlarAge = daysAgo(dlar?.last_run_at)
  // amber if a day+ stale, red if missing entirely
  const tone = daily ? (dAge != null && dAge >= 2 ? '#b45309' : 'var(--text2)') : '#dc2626'
  const bg = daily ? (dAge != null && dAge >= 2 ? 'var(--c-bg-fffbeb)' : 'var(--surface2)') : 'var(--c-bg-fef2f2)'
  const border = daily ? (dAge != null && dAge >= 2 ? 'var(--c-bg-fde68a)' : 'var(--border)') : 'var(--c-bg-fecaca)'
  return (
    <div className="card" style={{ padding: '10px 14px', marginBottom: 20, background: bg, border: `1px solid ${border}`, fontSize: 13, display: 'flex', gap: 18, flexWrap: 'wrap', alignItems: 'center' }}>
      <span style={{ fontWeight: 600, color: 'var(--text2)' }}>📥 Data freshness</span>
      <span style={{ color: tone }}>
        <strong>Daily Sales</strong> (drives Achieved):{' '}
        {daily
          ? <>uploaded {fmtDate(daily.uploaded_at)}{dAge != null ? ` · ${dAge === 0 ? 'today' : dAge === 1 ? '1 day ago' : `${dAge} days ago`}` : ''}
              {' '}· {Number(daily.rows_saved || 0).toLocaleString()} rows{daily.period && daily.period !== period ? ` · ${daily.period} file` : ''}</>
          : <>no upload for {period} — Achieved reads 0 until you upload the daily sales file</>}
      </span>
      {dlar?.last_run_at && (
        <span style={{ color: 'var(--text3)' }}>
          <strong>Metrics KPIs</strong> (conversion/KPIs): synced {fmtDate(dlar.last_run_at)}{dlarAge != null ? ` · ${dlarAge === 0 ? 'today' : `${dlarAge}d ago`}` : ''}
          {dlar.last_status && dlar.last_status !== 'ok' ? ` (${dlar.last_status})` : ''}
        </span>
      )}
      <a href="/commcalc/upload" style={{ marginLeft: 'auto', fontSize: 12, color: 'var(--accent)', textDecoration: 'none' }}>Upload →</a>
    </div>
  )
}
