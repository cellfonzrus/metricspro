'use client'
import { useState, useEffect, useCallback, Suspense } from 'react'
import Link from 'next/link'
import { api, fmt, getActiveOrg } from '@/lib/client'
import { usePeriod } from '@/lib/period-context'
import { useUrlTab } from '@/lib/useUrlTab'
import { MultiSelect } from '@/lib/multiselect'
import ReportExportBar, { type ExportColumn } from '@/components/ReportExportBar'
import DrillDownPanel, {
  DrillTileLinks, useDrillTile, type DrillExtraColumn, type DrillPanel, type DrillRow,
} from '@/components/DrillDownPanel'
import { GoogleRatingChips, ratingsText, useGoogleRatings } from '../_lib/googleRatings'

// WHERE EVERY FIGURE CAME FROM (index §CORE-17.3t). The server serves a panel per store-header
// figure from commcalc/performance_coaching_drilldown.py, folded over the SAME employee rows this
// page prints — boxes and accessory dollars out of whichever sales relations the period actually
// read, hours out of the time clock alone.
//
// THIS PAGE IS SERVER-FOLDED AND IS DELIBERATELY *NOT* NARROWED. Every filter on it is a QUERY
// PARAMETER — the store, market and employee pickers are appended to the request URL — so the
// server folds again on every change and each panel follows its figure by construction. There is no
// browser fold here and `lib/drill-narrow` must not appear in this file;
// `harness_batch20_drilldown.py` §F fails the build in BOTH directions if that changes.
//
// The three RATES in each store header get no panel (§CORE-17.3h) — boxes per hour, accessory
// dollars per hour, and every `vs store` index, which is a rate over a rate. The three figures they
// divide are printed beside them and are the ones that open. The Stack Ranking and Performance
// Review tabs carry only weighted-attainment SCORES, refused for the same reason.

// The panel's second column is WHICHEVER RELATION ANSWERED for the hours, in that relation's own
// words — the server stamps `schedule` on a scheduled row and `time clock` on a clocked one
// (§COMMCALC-114). Reading only one of the two keys would print an em dash over a figure that is
// there, which is how the old single-key column behaved the moment the basis became the schedule.
const PROD_DRILL_COLUMNS: DrillExtraColumn[] = [
  { header: 'Hours', get: (r: DrillRow) => String(r.fields?.hours ?? '—'),
    sortValue: (r: DrillRow) => Number(r.fields?.hours ?? 0) },
  { header: 'Recorded by', get: (r: DrillRow) => String(r.fields?.schedule ?? r.fields?.['time clock'] ?? '—'),
    sortValue: (r: DrillRow) => String(r.fields?.schedule ?? r.fields?.['time clock'] ?? '') },
]

// ★ WHICH HOURS THE RATES DIVIDED BY ★ (owner 2026-12-09: "per hour the employee has been
// schduled"). The SCHEDULE is the platform's own rule — targets and the commission ladder are both
// proportional to it — and it is the only basis that can answer for a tenant whose people clock in
// a carrier back office rather than in this app. The CLOCK stays available and says so. The server
// validates the value and states the basis it used on every row it returns; this is a label, never a
// second opinion.
type Basis = 'scheduled' | 'clocked'
const BASIS_LABEL: Record<Basis, string> = { scheduled: 'Scheduled hours', clocked: 'Clocked hours' }
const BASIS_NOTE: Record<Basis, string> = {
  scheduled: 'Hours come from the published schedule — the same hours each person\u2019s target and commission tier are proportional to.',
  clocked: 'Hours come from closed time-clock punches only. A tenant whose people clock elsewhere has none, and is told so rather than shown zero.',
}
// The panel key the server serves one store header's figure under. Spelled once on this side.
const storeKey = (code: string, figure: string) => ['store', code, figure].join('.')

// Productivity · Stack Ranking · Performance Review — mod-commission, NON-money (display/analytics).
// Feature 1: output per hour worked (StoreOps time-clock) vs the store's own baseline. Feature 2: weighted
// stack ranking. Feature 3: performance-review scorecard. ONE unified per-org item registry (⚙️ Config)
// drives both the ranker and the review. RULE FIVE filter bar + RULE FOUR exports throughout.

const orgParam = () => { const o = getActiveOrg(); return o ? `&org_id=${encodeURIComponent(o)}` : '' }
const orgQ = () => { const o = getActiveOrg(); return o ? `?org_id=${encodeURIComponent(o)}` : '' }

const th: React.CSSProperties = { textAlign: 'right', padding: '7px 8px', fontSize: 11, fontWeight: 600, color: 'var(--text2)', whiteSpace: 'nowrap' }
const thL: React.CSSProperties = { ...th, textAlign: 'left' }
const td: React.CSSProperties = { textAlign: 'right', padding: '6px 8px', borderTop: '1px solid var(--border)', fontSize: 12.5, whiteSpace: 'nowrap' }
const tdL: React.CSSProperties = { ...td, textAlign: 'left' }

const n2 = (n: any) => (n == null ? '—' : Number(n).toFixed(2))
const n3 = (n: any) => (n == null ? '—' : Number(n).toFixed(3))
const pct = (n: any) => (n == null ? '—' : `${Number(n).toFixed(1)}%`)
const idx = (n: any) => (n == null ? '—' : `${Number(n).toFixed(2)}×`)

//: The three blocks §COMMCALC-114 added to the payload, typed — `null` throughout where a figure
//: was NOT MEASURED, which is the distinction every cell on this page has to keep.
type Figure = number | null
type Figures = Record<string, Figure>
type UnmeasuredPerson = { rep: string; rep_key: string; store_code?: string; store_label?: string; reason?: string | null }
type ExcusedPerson = { rep: string; rep_key: string }
type RankFacts = {
  values?: Figures
  person_targets?: Figures
  person_achieved?: Figures
  target_basis?: string | null
  target_reason?: string | null
}

// THE TAB LIVES IN THE URL (`?tab=<key>`, index §19.40) through the one reader `lib/useUrlTab.ts`.
// A dashboard tile, a sidebar row or a shared link can therefore open the STACK RANKER directly
// (`/commcalc/productivity?tab=ranking`) — OWNER DIRECTIVE 2026-12-11, *"Where is the stack ranker,
// put it in thr management dashboard also"*: the ranking was reachable only by loading this page and
// then pressing a tab, which is why it read as missing. These keys are the ONLY ones a
// `/commcalc/productivity?tab=` link anywhere may name, and harness_nav_deep_link_lock.py reads this
// array to prove it. An unknown or absent key degrades to the page's own default, never to a blank.
const PROD_TABS = ['productivity', 'ranking', 'review', 'config'] as const
type Tab = typeof PROD_TABS[number]

// `useUrlTab` reads useSearchParams, so the body sits inside a Suspense boundary (lib/useUrlTab.ts).
export default function ProductivityPage() {
  return (
    <Suspense fallback={<div style={{ padding: 40, color: 'var(--text3)' }}>Loading…</div>}>
      <ProductivityPageBody />
    </Suspense>
  )
}

function ProductivityPageBody() {
  const { period } = usePeriod()
  const [tab, setTab] = useUrlTab(PROD_TABS, 'productivity')
  const [data, setData] = useState<any>(null)
  const [loading, setLoading] = useState(true)
  const [err, setErr] = useState<string | null>(null)
  const [selStores, setSelStores] = useState<string[]>([])
  const [selMarkets, setSelMarkets] = useState<string[]>([])
  const [selReps, setSelReps] = useState<string[]>([])
  const [basis, setBasis] = useState<Basis>('scheduled')

  const endpoint = tab === 'ranking' ? 'productivity/rankings' : tab === 'review' ? 'productivity/review' : 'productivity'

  const load = useCallback(() => {
    if (!period || tab === 'config') return
    setLoading(true); setErr(null)
    const qs = new URLSearchParams()
    selStores.forEach((s) => qs.append('stores', s))
    selMarkets.forEach((s) => qs.append('markets', s))
    selReps.forEach((s) => qs.append('reps', s))
    qs.append('hours_basis', basis)
    api(`/api/v1/commcalc/${endpoint}/${encodeURIComponent(period)}?${qs.toString()}${orgParam()}`)
      .then(setData).catch((e) => setErr(String(e?.message || e))).finally(() => setLoading(false))
  }, [period, tab, endpoint, selStores, selMarkets, selReps, basis])
  useEffect(() => { load() }, [load])

  const opt = data?.filters || {}
  const hasFilter = selStores.length + selMarkets.length + selReps.length > 0
  const clearFilters = () => { setSelStores([]); setSelMarkets([]); setSelReps([]) }

  return (
    <div>
      <div style={{ marginBottom: 12 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
          <h1 style={{ fontSize: 21, fontWeight: 700, margin: 0 }}>🏅 Productivity &amp; Reviews — {period}</h1>
          <Link href="/commcalc/kpi" style={{ fontSize: 12 }}>← KPI Metrics</Link>
        </div>
        <p className="pg-note" style={{ color: 'var(--text2)', fontSize: 13.5, margin: '4px 0 0' }}>
          Output per hour worked vs each store&apos;s baseline · weighted stack ranking · performance review.
          Display-only — nothing here changes commission pay.
        </p>
      </div>

      <div style={{ display: 'inline-flex', border: '1px solid var(--border)', borderRadius: 8, overflow: 'hidden', marginBottom: 12 }}>
        {([['productivity', 'Productivity'], ['ranking', 'Stack Ranking'], ['review', 'Performance Review'], ['config', '⚙️ Config']] as [Tab, string][]).map(([k, lbl]) => (
          <button key={k} onClick={() => setTab(k)}
            style={{ padding: '6px 14px', fontSize: 13, fontWeight: 600, border: 'none', cursor: 'pointer',
              background: tab === k ? 'var(--accent)' : 'transparent', color: tab === k ? 'var(--c-fg-ffffff)' : 'var(--text2)' }}>
            {lbl}
          </button>
        ))}
      </div>

      {tab === 'config' ? (
        <ConfigPanel />
      ) : (
        <>
          {/* RULE FIVE standardized filter bar — pick-don't-type over the org's real data, applied server-side. */}
          <div style={{ display: 'flex', gap: 10, alignItems: 'center', marginBottom: 10, flexWrap: 'wrap' }}>
            {(opt.stores || []).length > 0 && <MultiSelect allLabel="All stores" width={150} value={selStores} options={opt.stores} onChange={setSelStores} searchable />}
            {(opt.markets || []).length > 0 && <MultiSelect allLabel="All markets" width={140} value={selMarkets} options={opt.markets} onChange={setSelMarkets} />}
            {(opt.reps || []).length > 0 && <MultiSelect allLabel="All employees" width={150} value={selReps} options={opt.reps} onChange={setSelReps} searchable />}
            {hasFilter && <button className="btn btn-secondary" style={{ fontSize: 12 }} onClick={clearFilters}>Clear filters</button>}
            {tab !== 'review' && (
              <div style={{ display: 'inline-flex', border: '1px solid var(--border)', borderRadius: 8, overflow: 'hidden' }}>
                {(['scheduled', 'clocked'] as Basis[]).map((b) => (
                  <button key={b} onClick={() => setBasis(b)} title={BASIS_NOTE[b]}
                    style={{ padding: '5px 11px', fontSize: 12, fontWeight: 600, border: 'none', cursor: 'pointer',
                      background: basis === b ? 'var(--accent)' : 'transparent',
                      color: basis === b ? 'var(--c-fg-ffffff)' : 'var(--text2)' }}>
                    {BASIS_LABEL[b]}
                  </button>
                ))}
              </div>
            )}
          </div>
          {/* The basis the SERVER says it used, not the one this page asked for — so a degraded
              payload cannot be labelled as though it had answered. */}
          {tab !== 'review' && data?.hours_basis && (
            <div style={{ fontSize: 12, color: 'var(--text2)', marginBottom: 10 }}>
              Per <b>{BASIS_LABEL[(data.hours_basis as Basis)] || data.hours_basis}</b>. {BASIS_NOTE[(data.hours_basis as Basis)] || ''}
            </div>
          )}

          {loading ? (
            <div style={{ display: 'flex', justifyContent: 'center', padding: 60 }}><div className="spinner" /></div>
          ) : err ? (
            <div className="card" style={{ padding: 16, borderLeft: '3px solid var(--c-bg-b42318)', color: 'var(--c-fg-b42318)', fontSize: 13 }}>Could not load: {err}</div>
          ) : tab === 'productivity' ? (
            <ProductivityView data={data} period={period} hasFilter={hasFilter} clearFilters={clearFilters} />
          ) : tab === 'ranking' ? (
            <RankingView data={data} period={period} />
          ) : (
            <ReviewView data={data} period={period} />
          )}
        </>
      )}
    </div>
  )
}

// ── FEATURE 1 — productivity vs the store baseline (grouped by store, rep rows) ──────────────────────
function ProductivityView({ data, period, hasFilter, clearFilters }: any) {
  const stores: any[] = data?.stores || []
  const prodPanels: Record<string, DrillPanel> = data?.drilldown || {}
  // The shared offer gate with NO extra condition: the server folded both the figure and the panel
  // over the same rows, so a link is offered for exactly the figures it served a panel for.
  const prodDrill = useDrillTile(prodPanels)
  const basis: Basis = (data?.hours_basis as Basis) || 'scheduled'
  const hoursHead = basis === 'scheduled' ? 'Hours scheduled' : 'Hours clocked'
  const unmeasured: UnmeasuredPerson[] = data?.hours_unmeasured || []
  if (stores.length === 0) {
    return <div className="card" style={{ textAlign: 'center', padding: 50, color: 'var(--text3)' }}>
      {hasFilter ? <>No sales/hours match the filter. <span style={{ color: 'var(--accent)', cursor: 'pointer' }} onClick={clearFilters}>Clear filters</span>.</>
        : <>No sales or hours for {period}. {BASIS_NOTE[basis]}</>}
    </div>
  }
  // Export: one flat sheet — store baseline rows + rep rows (what you see).
  const flat: any[] = []
  for (const s of stores) {
    flat.push({ scope: 'STORE', store: s.store_label, rep: '', boxes: s.store_boxes, acc: s.store_acc, hours: s.store_hours, bhr: s.store_boxes_per_hr, ahr: s.store_acc_per_hr, bidx: '', aidx: '' })
    for (const r of s.reps) flat.push({ scope: 'rep', store: s.store_label, rep: r.rep, boxes: r.boxes, acc: r.acc_sales, hours: r.hours, bhr: r.boxes_per_hr, ahr: r.acc_per_hr, bidx: r.boxes_index, aidx: r.acc_index })
  }
  // RULE FOUR — the EXPORT names the basis in its own headers, because a spreadsheet leaves the
  // screen and a column called "Hours/hr" with no basis is unreadable a week later.
  const cols: ExportColumn[] = [
    { header: 'Store', field: 'store', role: 'store', get: (r) => r.store },
    { header: 'Employee', field: 'rep', role: 'rep', get: (r) => r.rep },
    { header: 'Boxes', field: 'boxes', type: 'number', get: (r) => r.boxes },
    { header: 'Acc $', field: 'acc', money: true, get: (r) => r.acc },
    { header: hoursHead, field: 'hours', type: 'number', get: (r) => r.hours },
    { header: `Boxes / ${basis} hr`, field: 'bhr', type: 'number', get: (r) => r.bhr },
    { header: `Acc $ / ${basis} hr`, field: 'ahr', type: 'number', get: (r) => r.ahr },
    { header: 'Boxes idx', field: 'bidx', type: 'number', get: (r) => r.bidx },
    { header: 'Acc idx', field: 'aidx', type: 'number', get: (r) => r.aidx },
  ]
  return (
    <>
      <div style={{ display: 'flex', justifyContent: 'flex-end', marginBottom: 8 }}>
        <ReportExportBar title={`Productivity ${period}`} filename={`productivity_${String(period).replace(/\s+/g, '_')}`}
          columns={cols} rows={flat} />
      </div>
      {stores.map((s) => (
        <div key={s.store_code} className="card table-wrapper" style={{ padding: 0, marginBottom: 12 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '8px 12px', background: 'var(--surface2)', flexWrap: 'wrap', gap: 8 }}>
            <div style={{ fontWeight: 700, fontSize: 14 }}>{s.store_label} {s.market && <span style={{ color: 'var(--text3)', fontWeight: 400, fontSize: 12 }}>· {s.market}</span>}</div>
            <div style={{ fontSize: 12, color: 'var(--text2)' }}>
              Store baseline: <b>{n3(s.store_boxes_per_hr)}</b> boxes/hr · <b>{fmt(s.store_acc_per_hr)}</b>/hr
              <span style={{ color: 'var(--text3)' }}> ({n2(s.store_boxes)} boxes · {fmt(s.store_acc)} · {n2(s.store_hours)} hrs)</span>
              <DrillTileLinks
                drills={prodDrill.dl(storeKey(s.store_code, 'boxes'), 'boxes behind this',
                  storeKey(s.store_code, 'acc_sales'), 'accessory dollars behind this',
                  storeKey(s.store_code, 'hours'), 'hours behind this')}
                open={prodDrill.open} onToggle={prodDrill.toggle} />
            </div>
          </div>
          {prodDrill.open?.startsWith(storeKey(s.store_code, '')) && prodDrill.panel && (
            <div style={{ padding: '0 12px' }}>
              <DrillDownPanel panel={prodDrill.panel} extraColumns={PROD_DRILL_COLUMNS} />
            </div>
          )}
          <table style={{ width: '100%', borderCollapse: 'collapse' }}>
            <thead><tr>
              <th style={thL}>Employee</th><th style={th}>Boxes</th><th style={th}>Acc $</th><th style={th}>{hoursHead}</th>
              <th style={th}>Boxes/hr</th><th style={th}>Acc $/hr</th><th style={th}>vs store (boxes)</th><th style={th}>vs store (acc)</th>
            </tr></thead>
            <tbody>
              {s.reps.map((r: any, i: number) => (
                <tr key={i}>
                  <td style={{ ...tdL, fontWeight: 600 }}>{r.rep}
                    {/* NOT MEASURED ≠ ZERO. A person the chosen basis holds no row for is flagged
                        for what it is — nobody recorded their hours — and a person recorded at zero
                        hours is not flagged at all, which the old `hours <= 0` badge could not tell
                        apart (§COMMCALC-114). */}
                    {r.hours_measured === false
                      ? <span title={basis === 'scheduled' ? 'No shift published for this person at this store' : 'No closed time-clock punch for this person at this store'}
                          style={{ marginLeft: 6, fontSize: 10, color: 'var(--amber)' }}>⚠ hours not recorded</span>
                      : r.no_hours && <span title="Recorded, and the figure is zero" style={{ marginLeft: 6, fontSize: 10, color: 'var(--text3)' }}>0 hrs</span>}
                    {(r.rep_spelling_count || 0) > 1 && <span title={`Folded from: ${(r.rep_spellings || []).join(', ')}`} style={{ marginLeft: 6, fontSize: 10, color: 'var(--text3)' }}>· {r.rep_spelling_count} spellings</span>}
                  </td>
                  <td style={td}>{n2(r.boxes)}</td>
                  <td style={td}>{fmt(r.acc_sales)}</td>
                  <td style={td}>{n2(r.hours)}</td>
                  <td style={td}>{n3(r.boxes_per_hr)}</td>
                  <td style={td}>{r.acc_per_hr == null ? '—' : fmt(r.acc_per_hr)}</td>
                  <td style={{ ...td, color: r.boxes_index == null ? 'var(--text3)' : r.boxes_index >= 1 ? 'var(--green)' : 'var(--red)' }}>{idx(r.boxes_index)}</td>
                  <td style={{ ...td, color: r.acc_index == null ? 'var(--text3)' : r.acc_index >= 1 ? 'var(--green)' : 'var(--red)' }}>{idx(r.acc_index)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ))}
      {unmeasured.length > 0 && (
        <div className="card" style={{ padding: '10px 12px', fontSize: 12, color: 'var(--text2)', borderLeft: '3px solid var(--amber)' }}>
          <b>{unmeasured.length} {unmeasured.length === 1 ? 'person' : 'people'} could not be measured on this basis</b>
          {' — '}{data?.hours_unmeasured_reason || ''}
          <div style={{ marginTop: 6, color: 'var(--text3)' }}>
            {unmeasured.map((u: UnmeasuredPerson, i: number) => (
              <span key={i}>{i ? ' · ' : ''}{u.rep}{u.store_label ? ` (${u.store_label})` : ''}</span>
            ))}
          </div>
        </div>
      )}
    </>
  )
}

// ── FEATURE 2 — weighted stack ranking (explainable per-metric attainment) ──────────────────────────
function RankingView({ data, period }: any) {
  const rows: any[] = data?.rows || []
  const items: any[] = data?.items || []
  const excused: ExcusedPerson[] = data?.excused || []
  const folded: Record<string, string[]> = data?.folded_spellings || {}
  // ★ THE THREE COLUMNS THE OWNER ASKED FOR, beside the rank ★ (2026-12-09): hours SCHEDULED,
  // output per one of them, and this person's OWN target against what they achieved. Read off
  // `values`, which carries every catalog source's own figure, so these print whether or not a
  // ranking ITEM happens to be configured for each of them — a rank with no figures beside it
  // cannot be argued with, which is the whole use of this screen in a one-to-one.
  const v = (r: RankFacts, k: string) => (r?.values || {})[k]
  const goal = (r: RankFacts, k: string) => (r?.person_targets || {})[k]
  const got = (r: RankFacts, k: string) => (r?.person_achieved || {})[k]
  // Google store rating per employee (owner 2026-08-06) — ONE batched call for exactly the employees
  // the current filters left on screen, so the chips can never disagree with the table or the export.
  // Display-only; invisible until the Google Reviews endpoints are live (see _lib/googleRatings).
  const { ratingsFor, hasAny: hasGoogle } = useGoogleRatings(rows.map((r) => r.rep))
  if (rows.length === 0) return <div className="card" style={{ textAlign: 'center', padding: 50, color: 'var(--text3)' }}>No ranked employees for {period}. Enable ranking metrics under ⚙️ Config.</div>
  const flat = rows.map((r) => {
    const o: any = {
      rank: r.rank, rep: r.rep, score: r.score, google: ratingsText(ratingsFor(r.rep)),
      stores: (r.stores || []).join(' / '),
      sched: v(r, 'scheduled_hours'), bsh: v(r, 'boxes_per_sched_hour'), ash: v(r, 'acc_per_sched_hour'),
      tgt_act: goal(r, 'activations'), got_act: got(r, 'activations'),
      att_act: v(r, 'target_attainment_activations'),
      tgt_acc: goal(r, 'accessories'), got_acc: got(r, 'accessories'),
      att_acc: v(r, 'target_attainment_accessories'),
    }
    for (const b of (r.breakdown || [])) o[b.item_key] = b.attainment
    return o
  })
  const cols: ExportColumn[] = [
    { header: 'Rank', field: 'rank', type: 'number', get: (r) => r.rank },
    { header: 'Employee', field: 'rep', role: 'rep', get: (r) => r.rep },
    { header: 'Stores', field: 'stores', role: 'store', get: (r) => r.stores },
    { header: 'Score', field: 'score', type: 'number', get: (r) => r.score },
    { header: 'Hours scheduled', field: 'sched', type: 'number', get: (r) => r.sched },
    { header: 'Boxes / scheduled hr', field: 'bsh', type: 'number', get: (r) => r.bsh },
    { header: 'Acc $ / scheduled hr', field: 'ash', type: 'number', get: (r) => r.ash },
    { header: 'Activation target', field: 'tgt_act', type: 'number', get: (r) => r.tgt_act },
    { header: 'Activations achieved', field: 'got_act', type: 'number', get: (r) => r.got_act },
    { header: 'Activation target %', field: 'att_act', type: 'number', get: (r) => r.att_act },
    { header: 'Accessory target', field: 'tgt_acc', money: true, get: (r) => r.tgt_acc },
    { header: 'Accessories achieved', field: 'got_acc', money: true, get: (r) => r.got_acc },
    { header: 'Accessory target %', field: 'att_acc', type: 'number', get: (r) => r.att_acc },
    // RULE FOUR — the rating exports with everything else, and only when it actually has data.
    ...(hasGoogle ? [{ header: 'Google rating', field: 'google', get: (r: any) => r.google } as ExportColumn] : []),
    ...items.map((it) => ({ header: `${it.label} %`, field: it.item_key, type: 'number' as const, get: (r: any) => r[it.item_key] })),
  ]
  return (
    <>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8, flexWrap: 'wrap', gap: 8 }}>
        <div style={{ fontSize: 12, color: 'var(--text2)' }}>
          Weighted attainment (Σ attainment×weight ÷ Σ weight). Metrics with no absolute standard rank <b>relative</b> to the field. Per-metric % shown so a rep can see why.
          {data?.grain === 'person' && <> <b>{rows.length} {rows.length === 1 ? 'person' : 'people'}</b> ranked — one row each, however many stores they worked or spellings their name was filed under.</>}
        </div>
        <ReportExportBar title={`Stack Ranking ${period}`} filename={`stack_ranking_${String(period).replace(/\s+/g, '_')}`} columns={cols} rows={flat} />
      </div>
      <div className="card table-wrapper" style={{ padding: 0 }}>
        <table style={{ width: '100%', borderCollapse: 'collapse' }}>
          <thead><tr style={{ background: 'var(--surface2)' }}>
            <th style={th}>#</th><th style={thL}>Employee</th><th style={th}>Score</th>
            <th style={th} title="Published scheduled hours — the hours this person\u2019s target and tier are proportional to">Hrs sched</th>
            <th style={th}>Boxes/sched hr</th>
            <th style={th} title="This person\u2019s OWN share of their store\u2019s goal, not the store figure">Activations: target → got</th>
            <th style={th}>Acc $: target → got</th>
            {hasGoogle && <th style={thL} title="Google rating vs target, per store this employee works at">Google</th>}
            {items.map((it) => <th key={it.item_key} style={th} title={`weight ${it.weight}`}>{it.label}</th>)}
          </tr></thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={i}>
                <td style={{ ...td, fontWeight: 700 }}>{r.rank}</td>
                <td style={{ ...tdL, fontWeight: 600 }}>{r.rep}{r.market && <span style={{ color: 'var(--text3)', fontWeight: 400, fontSize: 11 }}> · {r.market}</span>}
                  {(r.spellings || []).length > 1 && <span title={`Folded from: ${(r.spellings || []).join(', ')}`} style={{ color: 'var(--text3)', fontWeight: 400, fontSize: 10 }}> · {r.spellings.length} spellings</span>}
                  {(r.stores || []).length > 1 && <span title={(r.stores || []).join(', ')} style={{ color: 'var(--text3)', fontWeight: 400, fontSize: 10 }}> · {r.stores.length} stores</span>}
                </td>
                <td style={{ ...td, fontWeight: 700 }}>{r.score == null ? '—' : r.score.toFixed(1)}</td>
                {/* NOT MEASURED ≠ ZERO, in every one of these cells: a person whose shifts were never
                    published gets no figure and the REASON, never a goal of zero or a rate of zero. */}
                <td style={td} title={v(r, 'scheduled_hours') == null ? (r.target_reason || 'No shift published for this person') : ''}>
                  {v(r, 'scheduled_hours') == null ? 'not recorded' : n2(v(r, 'scheduled_hours'))}
                </td>
                <td style={td}>{n3(v(r, 'boxes_per_sched_hour'))}</td>
                <td style={td} title={r.target_reason || ''}>
                  {goal(r, 'activations') == null
                    ? <span style={{ color: 'var(--text3)' }}>no target</span>
                    : <>{n2(goal(r, 'activations'))} → <b>{n2(got(r, 'activations') ?? 0)}</b> <span style={{ color: v(r, 'target_attainment_activations') == null ? 'var(--text3)' : Number(v(r, 'target_attainment_activations')) >= 100 ? 'var(--green)' : 'var(--red)' }}>({pct(v(r, 'target_attainment_activations'))})</span></>}
                </td>
                <td style={td} title={r.target_reason || ''}>
                  {goal(r, 'accessories') == null
                    ? <span style={{ color: 'var(--text3)' }}>no target</span>
                    : <>{fmt(goal(r, 'accessories') ?? 0)} → <b>{fmt(got(r, 'accessories') ?? 0)}</b> <span style={{ color: v(r, 'target_attainment_accessories') == null ? 'var(--text3)' : Number(v(r, 'target_attainment_accessories')) >= 100 ? 'var(--green)' : 'var(--red)' }}>({pct(v(r, 'target_attainment_accessories'))})</span></>}
                </td>
                {hasGoogle && <td style={tdL}><GoogleRatingChips list={ratingsFor(r.rep)} compact /></td>}
                {items.map((it) => {
                  const b = (r.breakdown || []).find((x: any) => x.item_key === it.item_key)
                  return <td key={it.item_key} style={{ ...td, color: b?.na ? 'var(--text3)' : b?.met === false ? 'var(--red)' : 'var(--text)' }}
                    title={b ? `value ${b.value ?? '—'} / std ${b.standard ?? 'relative'}` : ''}>{b ? pct(b.attainment) : '—'}</td>
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {excused.length > 0 && (
        <div className="card" style={{ marginTop: 10, padding: '10px 12px', fontSize: 12, color: 'var(--text2)' }}>
          <b>Not ranked:</b> {excused.map((e: ExcusedPerson) => e.rep).join(' · ')}
          <div style={{ color: 'var(--text3)', marginTop: 4 }}>{data?.excused_reason || ''}</div>
        </div>
      )}
      {Object.keys(folded).length > 0 && (
        <div style={{ fontSize: 11.5, color: 'var(--text3)', marginTop: 8 }}>
          One row per person: {Object.entries(folded).map(([k, sp], i) => (
            <span key={k}>{i ? ' · ' : ''}{(sp || []).join(' = ')}</span>
          ))}
        </div>
      )}
    </>
  )
}

// ── FEATURE 3 — performance review scorecards (per employee, vs definable standards) ────────────────
function ReviewView({ data, period }: any) {
  const rows: any[] = data?.rows || []
  const items: any[] = data?.items || []
  // Same batched Google-rating read as the ranking tab — attached to the FILTERED scorecards on screen.
  const { ratingsFor, hasAny: hasGoogle } = useGoogleRatings(rows.map((r) => r.rep))
  if (rows.length === 0) return <div className="card" style={{ textAlign: 'center', padding: 50, color: 'var(--text3)' }}>No review scorecards for {period}. Enable review items under ⚙️ Config.</div>
  // One export sheet per employee (a printable per-employee review sheet — one per page in PDF) + a summary.
  const itemCols: ExportColumn[] = [
    { header: 'Item', field: 'label', get: (r) => r.label },
    { header: 'Value', field: 'value', type: 'number', get: (r) => r.value },
    { header: 'Standard', field: 'standard', type: 'number', get: (r) => r.standard },
    { header: 'Attainment %', field: 'attainment', type: 'number', get: (r) => r.attainment },
    { header: 'Weight', field: 'weight', type: 'number', get: (r) => r.weight },
    { header: 'Weighted', field: 'weighted', type: 'number', get: (r) => r.weighted },
  ]
  const summaryCols: ExportColumn[] = [
    { header: 'Employee', field: 'rep', role: 'rep', get: (r) => r.rep },
    { header: 'Review score', field: 'review_score', type: 'number', get: (r) => r.review_score },
    // RULE FOUR — the scorecard's Google rating rides along in the export (only when populated).
    ...(hasGoogle ? [{ header: 'Google rating', field: 'google', get: (r: any) => ratingsText(ratingsFor(r.rep)) } as ExportColumn] : []),
  ]
  const sheets = [
    { name: 'Summary', columns: summaryCols, rows },
    ...rows.map((r) => ({ name: (r.rep || 'rep').slice(0, 26), columns: itemCols, rows: r.items || [] })),
  ]
  return (
    <>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8, flexWrap: 'wrap', gap: 8 }}>
        <div style={{ fontSize: 12, color: 'var(--text2)' }}>Each item measured against its definable standard (⚙️ Config). A missing-source item shows <b>n/a</b> and is excluded from the total.</div>
        <ReportExportBar title={`Performance Review ${period}`} filename={`performance_review_${String(period).replace(/\s+/g, '_')}`} sheets={sheets} />
      </div>
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(360px, 1fr))', gap: 12 }}>
        {rows.map((r, i) => (
          <div key={i} className="card" style={{ padding: 0 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '9px 12px', background: 'var(--surface2)' }}>
              <div style={{ fontWeight: 700, fontSize: 14 }}>
                {r.rep}{r.market && <span style={{ color: 'var(--text3)', fontWeight: 400, fontSize: 11 }}> · {r.market}</span>}
                {/* Google store rating for the store(s) this employee works at — renders nothing when
                    the tenant has no Google Reviews data. Display-only, never part of the score. */}
                <span style={{ display: 'block', marginTop: 3 }}><GoogleRatingChips list={ratingsFor(r.rep)} compact /></span>
              </div>
              <div style={{ fontWeight: 800, fontSize: 16, color: r.review_score == null ? 'var(--text3)' : r.review_score >= 100 ? 'var(--green)' : r.review_score >= 70 ? 'var(--amber)' : 'var(--red)' }}>{r.review_score == null ? '—' : r.review_score.toFixed(1)}</div>
            </div>
            <table style={{ width: '100%', borderCollapse: 'collapse' }}>
              <thead><tr><th style={thL}>Item</th><th style={th}>Value</th><th style={th}>Std</th><th style={th}>Attain</th><th style={th}>Wt</th></tr></thead>
              <tbody>
                {(r.items || []).map((b: any, j: number) => (
                  <tr key={j}>
                    <td style={tdL}>{b.label}</td>
                    <td style={{ ...td, color: b.na ? 'var(--text3)' : 'var(--text)' }}>{b.na ? 'n/a' : n2(b.value)}</td>
                    <td style={td}>{b.standard == null ? '—' : n2(b.standard)}</td>
                    <td style={{ ...td, color: b.na ? 'var(--text3)' : b.met === false ? 'var(--red)' : 'var(--green)' }}>{b.na ? '—' : pct(b.attainment)}</td>
                    <td style={td}>{n2(b.weight)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ))}
      </div>
    </>
  )
}

// ── ⚙️ CONFIG — the unified item registry (drives BOTH the ranker and the review) ───────────────────
function ConfigPanel() {
  const [cfg, setCfg] = useState<any>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [msg, setMsg] = useState<string | null>(null)
  const reload = useCallback(() => {
    api(`/api/v1/commcalc/productivity/config${orgQ()}`).then(setCfg).catch((e) => setMsg(String(e?.message || e)))
  }, [])
  useEffect(() => { reload() }, [reload])

  const save = (item: any) => {
    setBusy(item.item_key); setMsg(null)
    api(`/api/v1/commcalc/productivity/config${orgQ()}`, { method: 'PUT', body: JSON.stringify(item) })
      .then((r) => { if (r?.ok === false) setMsg(r.hint || r.error || 'save failed'); reload() })
      .catch((e) => setMsg(String(e?.message || e))).finally(() => setBusy(null))
  }
  const del = (item_key: string) => {
    if (!confirm(`Remove "${item_key}"?`)) return
    setBusy(item_key)
    api(`/api/v1/commcalc/productivity/config/${encodeURIComponent(item_key)}${orgQ()}`, { method: 'DELETE' })
      .then(reload).catch((e) => setMsg(String(e?.message || e))).finally(() => setBusy(null))
  }
  const reset = () => { if (!confirm('Reset all items to system defaults?')) return; api(`/api/v1/commcalc/productivity/config/reset${orgQ()}`, { method: 'POST' }).then(reload) }
  const addItem = () => {
    const src = cfg.sources[0]
    const key = `custom_${Date.now().toString(36)}`
    save({ item_key: key, label: 'New item', source_key: src.source_key, standard: src.default_standard ?? null,
      standard_type: src.value_type, weight: 1, count_in_stack_ranker: true, count_in_review: false, enabled: true })
  }

  if (!cfg) return <div className="card" style={{ padding: 16 }}>{msg ? <span style={{ color: 'var(--c-fg-b42318)' }}>{msg}</span> : 'Loading…'}</div>
  const patch = (ik: string, field: string, val: any) =>
    setCfg((c: any) => ({ ...c, items: c.items.map((it: any) => it.item_key === ik ? { ...it, [field]: val } : it) }))

  return (
    <div className="card" style={{ padding: 16 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8, flexWrap: 'wrap', gap: 8 }}>
        <div style={{ fontWeight: 700, fontSize: 14 }}>Metric registry — powers the Stack Ranker and the Performance Review</div>
        <div style={{ display: 'flex', gap: 8 }}>
          <button className="btn btn-secondary" style={{ fontSize: 12 }} onClick={addItem}>+ Add item</button>
          <button className="btn btn-secondary" style={{ fontSize: 12 }} onClick={reset}>Reset to defaults</button>
        </div>
      </div>
      <p style={{ fontSize: 12, color: 'var(--text3)', margin: '0 0 10px' }}>
        Every item picks a <b>source</b> from the system catalog (pick-don&apos;t-type — no free-form formulas), a
        <b> standard</b> to measure against, and a <b>weight</b>. Toggle whether it counts in the ranker, the review,
        or both. Editing here does <b>not</b> change commission pay.
      </p>
      {msg && <div style={{ fontSize: 12, color: 'var(--c-fg-b42318)', marginBottom: 8 }}>{msg}</div>}
      <div className="table-wrapper" style={{ overflowX: 'auto' }}>
        <table style={{ width: '100%', borderCollapse: 'collapse', minWidth: 900 }}>
          <thead><tr style={{ background: 'var(--surface2)' }}>
            <th style={thL}>On</th><th style={thL}>Label</th><th style={thL}>Source</th><th style={th}>Standard</th>
            <th style={thL}>Type</th><th style={th}>Weight</th><th style={th}>Rank</th><th style={th}>Review</th><th style={th}></th>
          </tr></thead>
          <tbody>
            {cfg.items.map((it: any) => (
              <tr key={it.item_key}>
                <td style={tdL}><input type="checkbox" checked={!!it.enabled} onChange={(e) => patch(it.item_key, 'enabled', e.target.checked)} /></td>
                <td style={tdL}><input value={it.label || ''} onChange={(e) => patch(it.item_key, 'label', e.target.value)} style={inp(150)} /></td>
                <td style={tdL}>
                  <select value={it.source_key || ''} onChange={(e) => patch(it.item_key, 'source_key', e.target.value)} style={inp(170)}>
                    {cfg.sources.map((s: any) => <option key={s.source_key} value={s.source_key}>{s.label}</option>)}
                  </select>
                </td>
                <td style={td}><input type="number" value={it.standard ?? ''} onChange={(e) => patch(it.item_key, 'standard', e.target.value === '' ? null : Number(e.target.value))} placeholder="relative" style={{ ...inp(80), textAlign: 'right' }} /></td>
                <td style={tdL}>
                  <select value={it.standard_type || 'number'} onChange={(e) => patch(it.item_key, 'standard_type', e.target.value)} style={inp(90)}>
                    {(cfg.value_types || ['number', 'dollar', 'percent', 'score']).map((v: string) => <option key={v} value={v}>{v}</option>)}
                  </select>
                </td>
                <td style={td}><input type="number" value={it.weight ?? 1} onChange={(e) => patch(it.item_key, 'weight', Number(e.target.value))} style={{ ...inp(60), textAlign: 'right' }} /></td>
                <td style={td}><input type="checkbox" checked={!!it.count_in_stack_ranker} onChange={(e) => patch(it.item_key, 'count_in_stack_ranker', e.target.checked)} /></td>
                <td style={td}><input type="checkbox" checked={!!it.count_in_review} onChange={(e) => patch(it.item_key, 'count_in_review', e.target.checked)} /></td>
                <td style={td}>
                  <button className="btn" style={{ fontSize: 11, padding: '3px 8px' }} disabled={busy === it.item_key} onClick={() => save(it)}>{busy === it.item_key ? '…' : 'Save'}</button>
                  <button className="btn btn-secondary" style={{ fontSize: 11, padding: '3px 6px', marginLeft: 4 }} onClick={() => del(it.item_key)}>✕</button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div style={{ marginTop: 12, padding: '9px 11px', background: 'var(--surface2)', borderRadius: 8, fontSize: 12, color: 'var(--text2)' }}>
        <b>Commission tie-in (inert):</b> this module exposes each rep&apos;s <code>performance_score</code> and
        per-item <code>perf:&lt;item&gt;</code> attainment as KPI inputs the payout engine can reference. It is
        <b> inert</b> — no payout changes unless an Incentive Plan explicitly references one of these keys and the
        owner re-runs the calc.
      </div>
    </div>
  )
}

const inp = (w: number): React.CSSProperties => ({ fontSize: 12, padding: '4px 7px', border: '1px solid var(--border)', borderRadius: 6, width: w })
