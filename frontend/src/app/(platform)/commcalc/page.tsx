'use client'
import { useState, useEffect, useRef } from 'react'
import { api, fmt, ORG_ID } from '@/lib/client'
import { usePeriod } from '@/lib/period-context'
import { useAuth } from '@/lib/auth-context'
import { carrierMode, payoutRefused } from '@/lib/rbac'
import { buttonState, isError, isRunning, settleStatus, nextPollDelay, POLL_GIVE_UP_MS } from '@/lib/job-run'
import StatTile from '@/components/StatTile'
import DrillDownPanel, {
  DrillTileLinks, useDrillTile, type DrillExtraColumn, type DrillPanel, type DrillRow,
} from '@/components/DrillDownPanel'
import { GoogleRatingChips, useGoogleRatings } from './_lib/googleRatings'
import { bandDistribution, kpiTierPct, tierBadge, type StoredTierRow, type TierDisplay } from '@/lib/tierDisplay'
import { twoPaneColumns, useNarrowViewport } from '@/lib/viewport'

// WHERE EACH OF THESE TILES CAME FROM (index §CORE-17.3v). The server serves a panel per figure it
// can stand behind, from commcalc/rep_incentive_drilldown.py, folded over the SAME rep rows this
// page lists below — one row per person the month's calculation wrote down, out of the calculated
// rep-commission snapshot. `GET /commissions/{period}` is a bare JSON list with nowhere to hang a
// `drilldown` key, so the panels come from `…/drilldown` beside it.
//
// THIS PAGE IS SERVER-FOLDED AND IS DELIBERATELY *NOT* NARROWED, AND IT IS THE INTERESTING CASE OF
// THE BATCH. It does reduce its tiles in the browser — but it has NO FILTER AT ALL, so the reduce
// runs over exactly the rows the server folded and narrowing would be the identity. The call is not
// "does this page add anything up", it is "does this page fold a figure over a population the server
// did not" (§CORE-17.3o). `lib/drill-narrow` must not appear in this file;
// `harness_batch22_drilldown.py` §G fails the build in BOTH directions if that changes.
//
// WHAT GETS NO LINK, AND WHY. TOTAL ACTIVATIONS is premium + BYOD added here, at the total, from two
// of the report's own counts — a figure composed from two totals has no rows of its own
// (§CORE-17.3k), so the tile offers BOTH HALVES instead. REPS CALCULATED is a cardinality rather
// than Σ of a field, and so is every tier count beside a bar whose width is a share of them
// (§CORE-17.3h) — the same refusal the Daily Closing dashboard's `days` tile and comp-trend's
// "Reps paid" already carry.
const DASH_DRILL_COLUMNS: DrillExtraColumn[] = [
  { header: 'Store', get: (r: DrillRow) => String(r.fields?.store ?? '—'),
    sortValue: (r: DrillRow) => String(r.fields?.store ?? '') },
  // THE BASIS THE PAY WAS SCALED ON, not a stored not-applicable (§COMMCALC-116). A plan tenant's
  // `tier` is 1.0 — the identity element of a multiplication the plan engine never performs — so
  // printing it here read as a full score. The panel's rows carry no tier_display of their own, so
  // the shared reader answers from `tier_source` alone and gives a dash rather than "100%".
  { header: 'Tier', get: (r: DrillRow) => tierBadge(null, r.fields as StoredTierRow).text,
    sortValue: (r: DrillRow) => Number(r.fields?.tier ?? 0) },
  { header: 'Payout', get: (r: DrillRow) => String(r.fields?.payout ?? '—'),
    sortValue: (r: DrillRow) => Number(r.fields?.payout ?? 0) },
]

interface RepRow {
  epay_salesperson: string
  store: string
  tier: number
  // READ ONLY TO BE REFUSED: `tier_source` is what tells a KPI-tiered tenant's real score from a
  // plan tenant's 1.0 not-applicable, and `lib/tierDisplay` owns that one predicate (§COMMCALC-116).
  tier_source?: string | null
  kpis_met: number
  total_payout: number
  subtotal: number
  premium_acts: number
  byod_acts: number
  upgrade_acts: number
  acima_comm: number
}

// WHAT A RUN DID NOT PAY (§COMMCALC-21). The server already separates a non-payment somebody CHOSE
// from one that needs a human, by `severity`: a decision arrives as 'decided'. This screen reads that
// field and never re-derives the test from a notice's `type` or its wording — the engine owns which
// exclusions are decisions (commcalc/installment_category), and a notice with no severity reads as
// open, so an older server shows exactly what it always did.
interface CalcNotice {
  message: string
  severity?: string | null
  by_rep?: Record<string, number> | null
}

const decidedNotice = (n: CalcNotice): boolean => String(n?.severity ?? '') === 'decided'
const openNotice = (n: CalcNotice): boolean => !decidedNotice(n)

// Badge colour per job-run phase. The PHASES are owned by job-run.ts; only their colour is local.
const BADGE_COLOR: Record<string, string> = {
  idle: 'var(--text3)',
  running: 'var(--amber)',
  overdue: 'var(--amber)',
  done: 'var(--green)',
  error: 'var(--red)',
}

export default function CommCalcDashboard() {
  const narrow = useNarrowViewport()   // §CORE-25 — a pinned pane stacks rather than starving its sibling on a phone
  const { period } = usePeriod()
  const { carriers, permissions } = useAuth()
  const isBoost = carrierMode(carriers) === 'boost'   // non-Boost carriers pay via plans, not KPI tiers
  const [reps, setReps] = useState<RepRow[]>([])
  const [loading, setLoading] = useState(true)
  const [calcStatus, setCalcStatus] = useState<string>('')
  const [calcError, setCalcError] = useState<string>('')
  // CALC WARNINGS (mig 243): a calc can SUCCEED and still leave real activations paid by nothing —
  // plan rules have no exclusivity and the multi-month engine has its own trigger, so a rule that stops
  // matching does not hand its lines to anything else. Read-only; never blocks anything.
  const [calcWarn, setCalcWarn] = useState<any>(null)
  const [calcNotices, setCalcNotices] = useState<CalcNotice[]>([])   // mig 247 — what the calc did NOT pay
  const [drill, setDrill] = useState<Record<string, DrillPanel>>({})   // §CORE-17.3v — the rows behind each tile
  // WHEN THIS PAGE STARTED A RUN (owner report 2026-10-06, index §6q). `job-run.ts` is the ONE home
  // for what the control shows; this ref is only the local fact it needs — the epoch ms of OUR press,
  // so a status read that PREDATES the press cannot downgrade it back to "not calculated yet". That
  // downgrade is what made the button look pressable mid-run and earned the server's 409.
  const pressedAt = useRef<number | null>(null)
  const [submitting, setSubmitting] = useState(false)
  // Whether the run we started has outlived job-run's poll schedule. A BOOLEAN rather than a live
  // elapsed-ms figure on purpose: reading the clock during render makes the render impure, and the
  // only thing the control needs to know is whether we have stopped following the run.
  const [overdue, setOverdue] = useState(false)
  // EACH REP'S REAL BANDS, keyed by the feed's own spelling of their name (§COMMCALC-116). Its own
  // request, like the drill panels beside it: the commissions read is a bare list with nowhere to
  // hang it, and a failure here costs the badges and never the report.
  const [tierByRep, setTierByRep] = useState<Record<string, TierDisplay>>({})

  useEffect(() => {
    // A new month is a different job: forget our press so the new period's real status is shown.
    // `pressedAt` is a ref, so this costs no render; `overdue` is cleared by the press itself.
    pressedAt.current = null
    loadData()
  }, [period])

  // FOLLOW THE RUN TO ITS END (owner report 2026-10-06). The page used to ask the server once, two
  // seconds after the press, and never again — against a job that takes about a minute. The schedule
  // lives in job-run.POLL_SCHEDULE (quick at first, then backing off, then stopping) so no surface
  // invents its own cadence and none polls forever.
  useEffect(() => {
    if (pressedAt.current === null || !isRunning(calcStatus)) return
    let alive = true
    // The clock is read HERE, in the effect, never during render.
    const delay = nextPollDelay(Date.now() - pressedAt.current)
    if (delay === null) return
    const t = setTimeout(() => {
      if (!alive) return
      if (pressedAt.current !== null && nextPollDelay(Date.now() - pressedAt.current) === null) setOverdue(true)
      loadData()
    }, delay)
    return () => { alive = false; clearTimeout(t) }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [calcStatus, overdue])

  async function loadData() {
    setLoading(true)
    try {
      const enc = encodeURIComponent(period)
      const [comms, status, dd, tt] = await Promise.all([
        api(`/api/v1/commcalc/commissions/${enc}?org_id=${ORG_ID}`),
        api(`/api/v1/commcalc/calc-status/${enc}?org_id=${ORG_ID}`),
        // The rows behind the tiles (§CORE-17.3v). Its own request because the commissions read is
        // a bare list; a failure here costs the drill links and never the report.
        api(`/api/v1/commcalc/commissions/${enc}/drilldown?org_id=${ORG_ID}`).catch(() => null),
        // WHICH BANDS EACH REP IS ACTUALLY ON (§COMMCALC-116). Composed on the server by
        // `plan_tier_targets.tier_display` from the same selectors the pay path bands on — this page
        // reads it and computes no band, threshold or distance of its own.
        api(`/api/v1/commcalc/rep-tier-targets/${enc}?org_id=${ORG_ID}`).catch(() => null),
      ])
      setReps(comms || [])
      setTierByRep(Object.fromEntries(
        ((tt?.reps || []) as { rep?: string; tier_display?: TierDisplay }[])
          .filter(r => r.rep && r.tier_display)
          .map(r => [String(r.rep).trim().toUpperCase(), r.tier_display as TierDisplay])))
      setDrill((dd?.drilldown || {}) as Record<string, DrillPanel>)
      // ONE rule for reconciling our press with the server's word (job-run.settleStatus): a read
      // that is not strictly later than the press may not contradict it.
      setCalcStatus(settleStatus(status?.calc_status, { pressedAt: pressedAt.current, readAt: Date.now() }))
      // Surface a REFUSED / error calc (e.g. the R1 unconfigured-tenant guard) instead of a silent
      // "0 reps" — save_errors carries the actionable message.
      const errs = status?.save_errors
      setCalcError(isError(status?.calc_status)
        ? (Array.isArray(errs) ? errs.join(' ') : (errs || 'Calculation failed.')) : '')
      // pre-mig-243 the column doesn't exist, so fall back to computing them live
      const w = status?.calc_warnings
      if (w && (w.counts?.unpaid_activations || w.counts?.unassigned_reps)) setCalcWarn(w)
      else {
        try {
          const live = await api(`/api/v1/commcalc/commission-plans/pay-warnings?period=${enc}&org_id=${ORG_ID}`)
          setCalcWarn((live?.counts?.unpaid_activations || live?.counts?.unassigned_reps) ? live : null)
        } catch { setCalcWarn(null) }
      }
      // WHAT THIS CALCULATION DID NOT PAY (mig 247). A successful run that deliberately skipped
      // activations — an unticked device category, an activation we could not classify, one with no
      // identifiable rate-plan line — used to have NO channel at all: save_errors is only rendered on a
      // failed calc. The owner reads this panel after every recalculation.
      setCalcNotices(Array.isArray(status?.calc_notices) ? status.calc_notices : [])
    } catch (e) {
      console.error(e)
    }
    setLoading(false)
  }

  // Google store rating chips for the Top Earners list (owner 2026-08-06) — ONE batched call for the
  // ten rows shown, display-only, and completely invisible until the Google Reviews endpoints exist.
  // THE ONE lookup, and the ONE place a colour is chosen. `tierBadge` decides WHAT is said; the
  // colour is purely cosmetic and is never allowed to imply a band this page worked out itself.
  const tierOf = (r: RepRow) =>
    tierBadge(tierByRep[String(r.epay_salesperson || '').trim().toUpperCase()], r)
  const badgeClass = (kind: string, r: RepRow) =>
    kind === 'kpi' ? (r.tier >= 1 ? 'badge-green' : r.tier >= 0.75 ? 'badge-amber' : 'badge-red')
      : kind === 'bands' ? 'badge-green' : ''

  const topReps = reps.slice(0, 10)
  const { ratingsFor: googleFor } = useGoogleRatings(
    topReps.map(r => (r as any).storeops_name || r.epay_salesperson))

  // The control's whole appearance, from the ONE home. `idleLabel` is this page's own wording for
  // the action; everything else (label while running, disabled, badge) is derived there so no second
  // surface can spell "running" differently.
  const btn = buttonState({
    status: calcStatus,
    idleLabel: '⚡ Run Calculation',
    elapsedMs: overdue ? POLL_GIVE_UP_MS + 1 : null,
    submitting,
  })

  const totalPayout = reps.reduce((s, r) => s + (r.total_payout || 0), 0)
  const totalActs   = reps.reduce((s, r) => s + (r.premium_acts || 0) + (r.byod_acts || 0), 0)
  const totalUpgrades = reps.reduce((s, r) => s + (r.upgrade_acts || 0), 0)
  // THE KPI FOLD, and it now REFUSES a row that has no score (§COMMCALC-116). `kpiTierPct`
  // returns null for a plan tenant's 1.0 not-applicable, so such a row is no longer counted as
  // full marks in a chart about KPI attainment. The `* 100` lives in `lib/tierDisplay` alone.
  const tierCounts = { 100: 0, 75: 0, 50: 0 } as Record<number, number>
  reps.forEach(r => {
    const t = kpiTierPct(r)
    if (t === null) return
    tierCounts[t] = (tierCounts[t] || 0) + 1
  })
  // AND THE PLAN TENANT'S OWN DISTRIBUTION, folded from the SERVED band numbers — the panel beside
  // this one used to be prose, because nothing on this page knew which bands existed.
  const bandDist = bandDistribution(Object.values(tierByRep))

  // THE SERVER'S FOLD, printed as served. The shared offer gate carries NO extra condition here:
  // this page applies no filter, so a tile and its panel are the same population by construction.
  const tileDrill = useDrillTile(drill)

  const KPI_CARDS = [
    { label: 'Total Incentive Payout', value: fmt(totalPayout), color: 'var(--accent)', icon: '💰', hero: true,
      drills: tileDrill.dl('total_payout', 'the people behind this payout') },
    // NO LINK FOR THE FIGURE ITSELF (§CORE-17.3k): this is premium + BYOD added at the TOTAL from two
    // of the report's own counts, so it has no rows of its own — both halves open instead.
    { label: 'Total Activations', value: totalActs.toLocaleString(), color: 'var(--green)', icon: '📱',
      drills: tileDrill.dl('premium_acts', 'the premium half', 'byod_acts', 'the BYOD half') },
    { label: 'Total Upgrades', value: totalUpgrades.toLocaleString(), color: 'var(--c-fg-7c3aed)', icon: '🔄',
      drills: tileDrill.dl('upgrade_acts', 'the people behind this count') },
    // A CARDINALITY GETS NO PANEL: this counts the rows every panel's own header already states.
    { label: 'Reps Calculated', value: reps.length.toLocaleString(), color: 'var(--amber)', icon: '👥',
      drills: [] as { key: string; label: string }[] },
  ]

  return (
    <div>
      {/* Header */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: 24 }}>
        <div>
          <h1 style={{ fontSize: 22, fontWeight: 700, margin: 0 }}>CommCalc Dashboard</h1>
          <p className="pg-note" style={{ color: 'var(--text2)', fontSize: 14, margin: '4px 0 0' }}>
            {period} · {reps.length} reps
            {/* ONE source for the badge AND the button (job-run.buttonState), so the two can never
                disagree — the reported defect was exactly that disagreement. */}
            <span style={{ marginLeft: 8, color: BADGE_COLOR[btn.phase] }}>
              {btn.phase === 'error' ? '⚠ Calculation refused' : btn.badge}
            </span>
          </p>
        </div>
        <button
          disabled={btn.disabled}
          title={btn.disabled ? btn.badge : undefined}
          onClick={async () => {
            // A PRESS IS A REQUEST, and the job is running until the SERVER says it is not. We mark
            // the press FIRST so settleStatus can protect it from a status read that predates it.
            if (btn.disabled) return
            pressedAt.current = Date.now()
            setOverdue(false)
            setSubmitting(true)
            setCalcStatus('running')
            try {
              await api(`/api/v1/commcalc/calculate/${encodeURIComponent(period)}?org_id=${ORG_ID}`, { method: 'POST' })
            } catch (e: any) {
              // A 409 here means a calculation for this month is ALREADY running (single-flight guard).
              // The button being disabled while we know a run is in flight means this is now reachable
              // only when ANOTHER tab or the landing hook started one — so keep 'running' and let the
              // poll follow that run, rather than alerting and forgetting it.
              const busy = /already running/i.test(String(e?.message || ''))
              if (!busy) { pressedAt.current = null; alert(e.message) }
            } finally {
              // Only the SUBMIT is over here. Clearing a busy flag in `finally` as if the JOB were
              // over is the class of defect this page was fixed for — see job-run.ts.
              setSubmitting(false)
            }
            loadData()
          }}
          className="btn btn-primary"
        >
          {btn.label}
        </button>
      </div>

      {/* WHAT THIS CALCULATION DID NOT PAY (mig 247) — excluded device categories, unclassifiable
          activations, unresolved monthly charges, duplicate device-months. Shown after a SUCCESSFUL
          run: a deliberate non-payment must be as visible as a failure. */}
      {calcNotices.filter(openNotice).length > 0 && (
        <div className="card" style={{ borderLeft: '4px solid var(--amber)', background: 'var(--surface2)', marginBottom: 24 }}>
          <div style={{ fontWeight: 700, marginBottom: 6 }}>What this calculation did not pay</div>
          <ul style={{ margin: '0 0 6px 18px', padding: 0, fontSize: 13, color: 'var(--text2)', lineHeight: 1.6 }}>
            {calcNotices.filter(openNotice).map((n: CalcNotice, i: number) => (
              <li key={i}>
                {n.message}
                {n.by_rep && Object.keys(n.by_rep).length > 0 && (
                  <span style={{ color: 'var(--text3)' }}>
                    {' '}({Object.entries(n.by_rep).map(([r, v]) => `${r} ${fmt(v as number)}`).join(' · ')})
                  </span>
                )}
              </li>
            ))}
          </ul>
          <a href="/commcalc/plan-installments#categories" style={{ color: 'var(--accent)', fontSize: 13 }}>
            Review qualifying device categories →
          </a>
        </div>
      )}

      {/* EXCLUDED BY YOUR SETTINGS (owner 2026-10-19, §COMMCALC-21). The owner: "if home internet is
          not required to pay the multi month as defined inte h incentive struture it shoud not appear
          as not paid and create confusion for teh user". A non-payment somebody CHOSE is not a
          finding, so it leaves the amber list above — but the money stays on screen, stated plainly,
          because a figure nobody can see is how a wrong setting survives a year. The server decides
          which notices are decisions; this screen only reads `severity`. */}
      {calcNotices.filter(decidedNotice).length > 0 && (
        <div className="card" style={{ background: 'var(--surface2)', marginBottom: 24 }}>
          <div style={{ fontWeight: 600, marginBottom: 4, fontSize: 13 }}>Excluded by your settings</div>
          <ul style={{ margin: '0 0 6px 18px', padding: 0, fontSize: 13, color: 'var(--text3)', lineHeight: 1.6 }}>
            {calcNotices.filter(decidedNotice).map((n: CalcNotice, i: number) => (
              <li key={i}>{n.message}</li>
            ))}
          </ul>
          <a href="/commcalc/plan-installments#categories" style={{ color: 'var(--accent)', fontSize: 13 }}>
            Change which device categories qualify →
          </a>
        </div>
      )}

      {/* Calc refused / error banner — surfaces the R1 unconfigured-tenant guard with a fix link */}
      {calcError && (
        <div className="card" style={{ borderLeft: '4px solid var(--red)', background: 'var(--surface2)', marginBottom: 24 }}>
          <div style={{ fontWeight: 700, color: 'var(--red)', marginBottom: 6 }}>⚠ Incentive calculation refused — last good snapshot kept</div>
          <div style={{ fontSize: 13, color: 'var(--text2)', lineHeight: 1.6 }}>{calcError}</div>
          {/REFUSED|no commission source|plan mode/i.test(calcError) && (
            <div style={{ marginTop: 10, display: 'flex', gap: 12, alignItems: 'center' }}>
              <a href="/commcalc/commission-plans" className="btn btn-primary" style={{ textDecoration: 'none' }}>
                Configure Incentive Plans →
              </a>
              <a href="/commcalc/plan-installments" style={{ color: 'var(--accent)', fontSize: 13 }}>
                Multi-month schedules & pay settings
              </a>
            </div>
          )}
        </div>
      )}

      {/* Unpaid-activation warnings — a SUCCESSFUL calc that still left activations paying $0 */}
      {calcWarn && (
        <div className="card" style={{ borderLeft: '4px solid var(--amber)', background: 'var(--surface2)', marginBottom: 24 }}>
          <div style={{ fontWeight: 700, color: 'var(--c-fg-b45309)', marginBottom: 6 }}>
            ⚠ Calculated — but {calcWarn.counts?.unpaid_activations || 0} transaction(s) paid nothing
            {calcWarn.counts?.unassigned_reps ? ` and ${calcWarn.counts.unassigned_reps} seller(s) have no plan attached` : ''}
          </div>
          <div style={{ fontSize: 13, color: 'var(--text2)', lineHeight: 1.6 }}>
            These activations matched no Incentive-Plan rule and no multi-month schedule trigger, so no
            configured source pays them. That is usually a rule keyed on the wrong field (an item-description
            keyword instead of the tender / contract type), or a missing multi-month trigger.
          </div>
          <ul style={{ fontSize: 12, color: 'var(--text2)', margin: '8px 0 0', paddingLeft: 18, lineHeight: 1.7 }}>
            {(calcWarn.unpaid_activations || []).slice(0, 6).map((g: any, i: number) => (
              <li key={i}>
                <b>{g.rep}</b> · trans {g.trans_id} · {g.date} · {g.activations} activation(s) ·{' '}
                {(g.samples || []).map((s: any) => s.product).filter(Boolean).slice(0, 2).join(' | ') || '—'}
              </li>
            ))}
            {(calcWarn.unassigned_reps || []).slice(0, 3).map((u: any, i: number) => (
              <li key={`u${i}`}>{u.rep} — {u.reason}</li>
            ))}
          </ul>
          <div style={{ marginTop: 10, display: 'flex', gap: 12, alignItems: 'center' }}>
            <a href="/commcalc/commission-plans" style={{ color: 'var(--accent)', fontSize: 13 }}>Review Incentive Plans →</a>
            <a href="/commcalc/plan-installments" style={{ color: 'var(--accent)', fontSize: 13 }}>Multi-month schedules →</a>
            {/* a carrier surface (index §6m) — offered only to a viewer the server serves it to */}
            {!payoutRefused(permissions, '/commcalc/commission-explain') && (
              <a href="/commcalc/commission-explain" style={{ color: 'var(--accent)', fontSize: 13 }}>Explain a rep&apos;s pay →</a>
            )}
            <a href="/commcalc/accessory-cost-audit" style={{ color: 'var(--accent)', fontSize: 13 }}>Accessory cost audit →</a>
          </div>
        </div>
      )}

      {/* KPI tiles — bento layout: the payout headline reads as the hero, the counts support it. */}
      <div className="stat-grid" style={{ marginBottom: 24 }}>
        {KPI_CARDS.map(({ label, value, color, icon, hero, drills }) => (
          <StatTile key={label} label={label} value={value} icon={icon} accent={color} hero={hero}
            sub={<DrillTileLinks drills={drills} open={tileDrill.open} onToggle={tileDrill.toggle} />} />
        ))}
      </div>

      {/* ONE renderer for whichever figure is open — the rows that figure was folded from, each
          naming the stored month it was read out of. */}
      {tileDrill.panel && <DrillDownPanel panel={tileDrill.panel} extraColumns={DASH_DRILL_COLUMNS} />}

      {/* Tier Distribution + Top Reps */}
      <div style={{ display: 'grid', gridTemplateColumns: twoPaneColumns(280, narrow, 'start'), gap: 16, marginBottom: 24 }}>
        <div className="card">
          <div style={{ fontWeight: 600, marginBottom: 16 }}>{isBoost ? 'Tier Distribution' : 'Band Distribution'}</div>
          {/* ★ THE PLAN TENANT'S OWN BANDS (owner 2026-12-09, §COMMCALC-116) ★ This panel used to be
              prose saying only that KPI tiers do not apply — true, and useless. Every band number
              below is READ off the served block; the only arithmetic is the count and the bar width. */}
          {!isBoost && bandDist.map(l => (
            <div key={l.what} style={{ marginBottom: 14 }}>
              <div style={{ fontSize: 12, fontWeight: 600, color: 'var(--text2)', marginBottom: 6 }}>{l.what}</div>
              {Array.from({ length: l.of }, (_, i) => i + 1).map(t => (
                <div key={t} style={{ marginBottom: 8 }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 4 }}>
                    <span style={{ fontSize: 13, fontWeight: 600 }}>Tier {t} of {l.of}</span>
                    <span style={{ fontSize: 13, color: 'var(--text2)' }}>{l.counts[String(t)] || 0} reps</span>
                  </div>
                  <div style={{ background: 'var(--surface2)', borderRadius: 4, height: 8, overflow: 'hidden' }}>
                    <div style={{
                      background: 'var(--accent)', height: '100%', borderRadius: 4,
                      width: reps.length > 0 ? `${((l.counts[String(t)] || 0) / reps.length) * 100}%` : '0%',
                      transition: 'width 0.5s',
                    }} />
                  </div>
                </div>
              ))}
              {/* NOT folded into tier 1: an unmeasured rep is not on the bottom band, and a chart
                  that put them there would hide the data gap (§COMMCALC-87.4). */}
              {l.unmeasured > 0 && (
                <div style={{ fontSize: 12, color: 'var(--text3)' }}>
                  {l.unmeasured} rep{l.unmeasured === 1 ? '' : 's'} could not be measured against this
                  ladder, so no band applies and their pay was not scaled.
                </div>
              )}
            </div>
          ))}
          {!isBoost && !bandDist.length && (
            <div style={{ fontSize: 13, color: 'var(--text2)', lineHeight: 1.6 }}>
              No performance bands are configured on these reps&rsquo; commission plans, so nothing is
              being re-rated. Manage pay under{' '}
              <a href="/commcalc/payout-plans" style={{ color: 'var(--accent)' }}>Incentive Payout Plans</a>.
            </div>
          )}
          {isBoost && [{pct: 100, color: 'var(--c-fg-16a34a)'}, {pct: 75, color: 'var(--c-fg-d97706)'}, {pct: 50, color: 'var(--c-fg-dc2626)'}].map(({ pct, color }) => (
            <div key={pct} style={{ marginBottom: 12 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 4 }}>
                <span style={{ fontSize: 13, fontWeight: 600, color }}>{pct}% Tier</span>
                <span style={{ fontSize: 13, color: 'var(--text2)' }}>{tierCounts[pct] || 0} reps</span>
              </div>
              <div style={{ background: 'var(--surface2)', borderRadius: 4, height: 8, overflow: 'hidden' }}>
                <div style={{
                  background: color, height: '100%', borderRadius: 4,
                  width: reps.length > 0 ? `${((tierCounts[pct] || 0) / reps.length) * 100}%` : '0%',
                  transition: 'width 0.5s',
                }} />
              </div>
            </div>
          ))}
        </div>

        <div className="card" style={{ padding: 0 }}>
          <div style={{ padding: '16px 20px', fontWeight: 600, borderBottom: '1px solid var(--border)' }}>
            Top Earners
          </div>
          {loading ? (
            <div style={{ display: 'flex', justifyContent: 'center', padding: 40 }}>
              <div className="spinner" />
            </div>
          ) : (
            <div className="table-wrapper" style={{ border: 'none', borderRadius: 0 }}>
              <table>
                <thead>
                  <tr>
                    <th>Rep</th>
                    <th>Store</th>
                    <th>Tier</th>
                    <th>PA</th>
                    <th>BA</th>
                    <th>UA</th>
                    <th style={{ textAlign: 'right' }}>Payout</th>
                  </tr>
                </thead>
                <tbody>
                  {topReps.map((r, i) => (
                    <tr key={i}>
                      <td style={{ fontWeight: 500 }}>
                        {r.epay_salesperson}
                        <span style={{ display: 'block', marginTop: 2 }}>
                          <GoogleRatingChips list={googleFor((r as any).storeops_name || r.epay_salesperson)} compact />
                        </span>
                      </td>
                      <td style={{ color: 'var(--text3)', fontSize: 12 }}>
                        {r.store?.substring(0, 25)}{r.store?.length > 25 ? '…' : ''}
                      </td>
                      {/* ★ WHICH BANDS THIS REP IS ON (owner 2026-12-09, §COMMCALC-116) ★ The cell
                          used to read "100%" for a KPI tenant and the bare word "Plan" for every
                          other — which told a plan tenant's rep nothing at all. Both answers now
                          come from the ONE served block through `lib/tierDisplay`; this file holds
                          no threshold, no band number and no `tier * 100`. */}
                      <td title={tierOf(r).title}>
                        <span className={`badge ${badgeClass(tierOf(r).kind, r)}`}>
                          {tierOf(r).text}
                        </span>
                      </td>
                      <td>{r.premium_acts || 0}</td>
                      <td>{r.byod_acts || 0}</td>
                      <td>{r.upgrade_acts || 0}</td>
                      <td style={{ textAlign: 'right', fontWeight: 700, color: 'var(--accent)' }}>
                        {fmt(r.total_payout || 0)}
                      </td>
                    </tr>
                  ))}
                  {reps.length === 0 && !loading && (
                    <tr><td colSpan={7} style={{ textAlign: 'center', color: 'var(--text3)', padding: 32 }}>
                      No data — run calculation first
                    </td></tr>
                  )}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
