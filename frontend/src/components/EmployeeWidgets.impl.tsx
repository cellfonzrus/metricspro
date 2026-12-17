'use client'
import { fmt } from '@/lib/client'
import {
  ResponsiveContainer, AreaChart, Area, BarChart, Bar, XAxis, YAxis, Tooltip,
  CartesianGrid, Cell 
} from 'recharts'
// NO DEVICE-HISTORY LOOKUP HERE. Owner 2026-11-27: *"device history look up is not rwequired ont eh
// portal but the bar code resue is"*. It was mounted for every employee on the belief that mounting it
// was "safe" because the MONEY rows are gated server-side — but safety is not the test. The lookup
// asks `GET /commcalc/device-history`, which `core/rep_surface` does NOT grant a confined employee, so
// on the kiosk it was a search box that answers 403: a surface the gate refuses, offered anyway. The
// screen still exists for the roles that may run it, at `/commcalc/device-history`, which is its one
// home. Pinned by `harness_rep_surface.py` §A21 (index §CORE-33.4).
import { targetState } from '@/lib/target-state'
import { repKpiColumns, type KpiDefinitionSets } from '@/lib/kpi-columns'
import { useTargetAxis } from '@/lib/target-axis'
import ScreenLink from '@/components/ScreenLink'
import { kpiTierPct, tierBadge, tierBands, topTierBarPct, bandCountSentence, gateNote, gateWithheld, type RepTierStanding } from '@/lib/tierDisplay'

// Shared employee widget grid — rendered by BOTH the admin /employee dashboard (pick-anyone) and the
// self-service kiosk /portal (scoped to the signed-in employee). Pure presentation: the caller fetches
// `data` (/core/employee-dashboard), `coach` (/commcalc/coaching) and `repTargets`
// (/commcalc/targets/.../calendar) and passes them in. Widget visibility is driven by data.widgets.

const cell: React.CSSProperties = { padding: '7px 10px', borderBottom: '1px solid var(--border)', fontSize: 13 }
const fmtN = (n: any, d = 0) => (n == null ? '—' : Number(n).toLocaleString('en-US', { maximumFractionDigits: d }))
const shortPeriod = (p: string) => {
  const m = String(p || '').match(/^([A-Za-z]+)\s+(\d{4})$/)
  if (m) return `${m[1].slice(0, 3)} '${m[2].slice(2)}`
  const m2 = String(p || '').match(/^(\d{4})-(\d{2})$/)
  if (m2) { const mn = ['', 'Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'][+m2[2]]; return `${mn} '${m2[1].slice(2)}` }
  return p
}

// KPI keys for the report card (whole-number percents vs target).
// SEVEN — the same seven the pay engine tiers on (kpi_failing.BUILTIN_KPI_DEFS), in that order and
// with those defaults. `harness_kpi_registry_lock.py` fails the build if this list drifts from it.
//
// `boostapp` was missing here. The owner reported the count defect on 2026-09-24 ("what are the
// seven kpis, it shows only 6"); it was fixed on the KPI report and NOT on the rep's own card, so a
// rep scored out of seven kept reading their card as six — the sibling the design-fix rule says to
// find in the same change. It is measured at rep grain (rep_commissions.kpi_values), which is all
// this widget reads, so it renders like any other; a rep with no value still shows as "no data".
// THE REP'S OWN KPI BARS USED TO BE A LIST HERE — seven metrics with the house targets written out
// (`{ k: 'atu', label: 'ATU', t: 55 }`). Deleted 2026-12-17, §COMMCALC-135, and it is the SIBLING of
// the same defect on the KPI Metrics page: a tenant's eighth KPI was missing from a rep's own bars,
// and a tenant who had moved a target was shown the platform's number rather than their own.
//
// The set now comes from `GET /rep-tier-targets/{period}`.kpi_metrics — the read that is ALREADY
// scoped to the signed-in rep, so a rep's dashboard never asks an admin registry endpoint for it.

// Commission earning components (what was earned, and for what).
const COMP_LINES = [
  // `acts` marks the three BOOST flat-spiff legs. A plan-mode rep has no such legs — their activation
  // money comes from their Commission Plan's rules — so these three are hidden for them and replaced by
  // the single PLAN_LINE below. Showing "48 activations · $0.00" to somebody who WAS paid for those
  // activations is the itemisation defect this fix exists to end (owner 2026-09-17).
  { k: 'premium_comm', label: 'Premium activations', acts: 'premium_acts' },
  { k: 'upgrade_comm', label: 'Upgrades', acts: 'upgrade_acts' },
  { k: 'byod_comm', label: 'BYOD', acts: 'byod_acts' },
  // NOT "(GP)": this is a commission on accessory SALES (ext price x the plan/config rate), never on GP
  // — true on the Boost path too since 2026-06-17. The old label told every rep the wrong basis.
  { k: 'acc_comm', label: 'Accessories' },
  { k: 'setup_fee_comm', label: 'Setup fees' },
  { k: 'trade_in_comm', label: 'Trade-in', optional: true },
  { k: 'custom_comm', label: 'Custom', optional: true },
  { k: 'acima_comm', label: 'Acima', optional: true },
]

// The NAMED slices of a plan-mode subtotal. Anything left over is the plan's activation/rule money.
const PLAN_NAMED_SLICES = ['acc_comm', 'setup_fee_comm', 'trade_in_comm', 'custom_comm', 'acima_comm']

function Card({ title, icon, children, right }: any) {
  return (
    <div className="card" style={{ padding: 0, overflow: 'hidden', boxShadow: '0 1px 3px rgba(0,0,0,0.06)' }}>
      <div style={{ padding: '11px 16px', borderBottom: '1px solid var(--border)', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <div style={{ fontWeight: 700, fontSize: 14 }}>{icon} {title}</div>
        {right}
      </div>
      <div style={{ padding: 16 }}>{children}</div>
    </div>
  )
}

function Stat({ label, value, color }: { label: string; value: any; color?: string }) {
  return (
    <div>
      <div style={{ fontSize: 11, color: 'var(--text3)' }}>{label}</div>
      <div style={{ fontSize: 22, fontWeight: 700, color }}>{value}</div>
    </div>
  )
}

// horizontal progress bar (achieved vs target)
function Progress({ pct, color = 'var(--accent)' }: { pct: number; color?: string }) {
  const w = Math.max(0, Math.min(100, pct || 0))
  return (
    <div style={{ height: 7, background: 'var(--surface2)', borderRadius: 99, overflow: 'hidden', marginTop: 5 }}>
      <div style={{ width: `${w}%`, height: '100%', background: color, borderRadius: 99, transition: 'width .3s' }} />
    </div>
  )
}

// ONE SEND-BACK ROW, written out rather than `any`: `frontend/eslint_pending.txt` pins this file at
// 17 explicit-`any` findings and the register may only SHRINK, so a new widget may not add an 18th.
// `due_declared` is the field that keeps a house-derived deadline from reading as the portal's own.
type ReturnRow = {
  reference?: string | null
  imei?: string | null
  device_label?: string | null
  due_effective?: string | null
  due_state?: string | null
  due_declared?: boolean
}

export default function EmployeeWidgets({ data, coach, repTargets, tierStanding, kpiMetrics }:
  { data: any; coach: any; repTargets: any; tierStanding?: RepTierStanding | null
    // The tenant's declared KPI set, from the SAME rep-scoped read `tierStanding` comes from
    // (§COMMCALC-135). Absent → no bars rather than another tenant's seven: nothing declared means
    // nothing identified, and a surface must say so rather than fall back to house words.
    kpiMetrics?: KpiDefinitionSets }) {
  // The tenant's target axis for this period, so "My Targets" shows every category the rep is
  // actually measured on rather than the four sales ones.
  const { cats: targetCats } = useTargetAxis(String(data?.period || ''))
  const w = data?.widgets || {}
  const on = (k: string) => !!w[k]
  const c = data?.commission || null

  // commission trend (oldest→newest, last 8 periods)
  const trend = (data?.commission_tracking || []).slice(-8).map((r: any) => ({
    // `tier` here is a KPI SCORE or nothing at all — `kpiTierPct` returns null for a plan
    // tenant's 1.0 not-applicable rather than 100 (§COMMCALC-116).
    name: shortPeriod(r.period), payout: Number(r.total_payout || 0), tier: kpiTierPct(r),
  }))
  // ★ WHICH BANDS I AM ON, AND HOW FAR TO THE TOP (owner 2026-12-09, §COMMCALC-116) ★
  // `tierStanding` is this rep's own row from GET /rep-tier-targets/{period}, which self-scopes to
  // the caller. Every band number, payout, distance and bar width below is READ off it; this file
  // computes none of them. With no row served, `tierBadge` answers from the stored provenance alone
  // and gives a dash rather than the 100% the owner was shown.
  const myTier = tierBadge(tierStanding?.tier_display, c)
  const myBands = tierBands(tierStanding?.tier_display)
  // ★ WHY A MONTH PAID WHAT IT PAID, WHEN A QUALIFICATION GATE DECIDED IT (§COMMCALC-120) ★
  // A rep reading $0.00 with no reason is the bare zero the gate's one home exists to refuse, so the
  // server's own sentence is shown here rather than hidden in a tooltip. Composed nowhere in the
  // browser: `gateNote` reads what the pay engine wrote on the row.
  const myGate = gateNote(tierStanding?.tier_display)
  const myGateWithheld = gateWithheld(tierStanding?.tier_display)
  const reportCardPct = kpiTierPct({ tier: data?.report_card?.tier, tier_source: c?.tier_source })

  // kpi bars
  // The bars: the tenant's declared KPIs, each against its own bar. A metric with no target is shown
  // without one rather than against a bar of 0, which every value would "meet".
  const kpiData = repKpiColumns(kpiMetrics, {}).map(col => {
    const v = (c?.kpi_values || data?.report_card?.kpi_values || {})[col.key]
    const t = col.target
    return {
      name: col.label, value: v == null ? 0 : Number(v), target: t ?? 0,
      has: v != null, met: v != null && t != null && Number(v) >= t,
    }
  })

  return (
    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(340px, 1fr))', gap: 16, alignItems: 'start' }}>

      {on('phone_priority') && (data?.phone_priority?.length > 0) && (
        <Card title="Sell These Phones Today" icon="📱">
          <div style={{ fontSize: 12, color: 'var(--text3)', marginBottom: 8 }}>
            These are in the final stretch of their pay window — prioritize selling them so the store doesn&apos;t owe the vendor.
          </div>
          <table style={{ width: '100%', borderCollapse: 'collapse' }}>
            <tbody>
              {(data.phone_priority || []).map((p: any, i: number) => (
                <tr key={i}>
                  <td style={cell}>{p.device_model || '—'}</td>
                  <td style={{ ...cell, fontFamily: 'monospace', fontSize: 11 }}>{p.imei}</td>
                  <td style={{ ...cell, textAlign: 'right', color: 'var(--c-fg-d97706)', fontWeight: 600 }}>due {p.window_end || p.due_date || '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}

      {/* ── PHONES TO SEND BACK (owner ask 2026-12-07, index §COMMCALC-105) ────────────────────
          THE DEADLINE'S SOURCE IS ON EVERY ROW. "Due 11 Dec" that came from this company's own
          Friday cut-off is not the same promise as "due 11 Dec" the portal actually made, and a rep
          reading only the date cannot tell. The word beside it says which.

          AN EMPTY LIST IS NOT THE SAME AS AN UNREADABLE ONE. The card renders when there is
          anything to say — devices, or a reason there are none — so "nothing to send back" is never
          what a missing feed or an unset home store looks like. A zero that means "we could not
          look" is the one mistake this card must not make. */}
      {on('trade_in_returns') && data?.trade_in_returns
        && ((data.trade_in_returns.rows?.length > 0) || data.trade_in_returns.available === false) && (
        <Card title="Send These Phones Back" icon="📦"
          right={data.trade_in_returns.overdue > 0
            ? <span style={{ fontSize: 11, fontWeight: 700, color: 'var(--c-fg-b91c1c)' }}>
                {data.trade_in_returns.overdue} overdue
              </span>
            : undefined}>
          {data.trade_in_returns.available === false ? (
            <div style={{ fontSize: 12, color: 'var(--c-fg-b45309)' }}>
              {data.trade_in_returns.unavailable_reason
                || 'This list could not be read just now, so it is not a measurement.'}
            </div>
          ) : <>
            <div style={{ fontSize: 12, color: 'var(--text3)', marginBottom: 8 }}>
              Traded-in handsets your store still owes back. Ship the top one first — a device that
              misses its deadline is charged back to the store.
            </div>
            <table style={{ width: '100%', borderCollapse: 'collapse' }}>
              <tbody>
                {(data.trade_in_returns.rows || []).slice(0, 12).map((p: ReturnRow, i: number) => (
                  <tr key={p.reference || p.imei || i}>
                    <td style={cell}>{p.device_label || '—'}</td>
                    <td style={{ ...cell, fontFamily: 'monospace', fontSize: 11 }}>{p.imei || p.reference || ''}</td>
                    <td style={{ ...cell, textAlign: 'right', fontWeight: 600,
                      color: p.due_state === 'overdue' ? 'var(--c-fg-b91c1c)'
                        : p.due_state === 'due_today' ? 'var(--c-fg-d97706)' : 'var(--text)' }}>
                      {p.due_effective
                        ? <>due {p.due_effective}<div style={{ fontSize: 10, fontWeight: 400, color: 'var(--text3)' }}>
                            {p.due_declared ? 'the portal’s date' : 'our cut-off day'}
                          </div></>
                        : <>no deadline<div style={{ fontSize: 10, fontWeight: 400, color: 'var(--text3)' }}>
                            nothing to derive it from
                          </div></>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {/* NO LINK HERE, on purpose. This card is drawn for the person who has the devices, and
                the full report is scoped to market-and-above — so "see the full list" sent exactly
                the rep it was written for to a refusal. The soonest twelve are shown, the count is
                honest about the rest, and the next step names somebody who can actually act. */}
            {(data.trade_in_returns.rows || []).length > 12 && (
              <div style={{ fontSize: 11, color: 'var(--text3)', marginTop: 8 }}>
                and {(data.trade_in_returns.rows || []).length - 12} more, after these — the twelve
                with the nearest deadlines are shown first. Your manager can see the whole list.
              </div>
            )}
            {data.trade_in_returns.undated > 0 && (
              <div style={{ fontSize: 11, color: 'var(--text3)', marginTop: 8 }}>
                {data.trade_in_returns.undated} of these carry no due date and no trade-in date, so no
                deadline could be worked out for them. Ask your manager rather than guessing.
              </div>
            )}
          </>}
        </Card>
      )}

      {coach && (
        <Card title="Coaching — what's costing you" icon="🎓">
          <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginBottom: 10 }}>
            {(coach.kpis || []).map((kpi: any) => (
              <span key={kpi.kpi} style={{ fontSize: 11, padding: '3px 8px', borderRadius: 99, fontWeight: 600,
                background: kpi.met ? 'var(--c-bg-e6f7ec)' : 'var(--c-bg-fde8e8)', color: kpi.met ? 'var(--c-fg-16794a)' : 'var(--c-fg-b42318)' }}>
                {kpi.met ? '✓' : '✗'} {kpi.label} {kpi.actual}/{kpi.target}
              </span>
            ))}
          </div>
          {coach.tier < 1
            ? <div style={{ fontSize: 13 }}>💸 <b>{fmt(coach.at_risk)}</b> at risk — short on <b>{(coach.short_kpis || []).join(', ') || '—'}</b>{coach.need_for_full ? <> · hit <b>{coach.need_for_full}</b> more KPI(s) for full payout</> : null}.</div>
            : <div style={{ fontSize: 13, color: 'var(--green, var(--c-fg-16794a))' }}>✅ Full tier — all KPIs on target.</div>}
          {coach.chargeback_deducted > 0 && <div style={{ fontSize: 13, color: 'var(--c-fg-b42318)', marginTop: 4 }}>🔻 {fmt(coach.chargeback_deducted)} chargebacks deducted ({coach.chargeback_count}).</div>}
          <div style={{ fontSize: 13, color: 'var(--text2)', marginTop: 6 }}>On the table this period: <b style={{ color: coach.money_on_table > 0 ? 'var(--c-fg-b42318)' : 'inherit' }}>{fmt(coach.money_on_table)}</b></div>
          {(coach.coaching_notes || []).length > 0 && <ul style={{ margin: '6px 0 0', paddingLeft: 16, fontSize: 12, color: 'var(--text3)' }}>{coach.coaching_notes.map((n: string, i: number) => <li key={i}>{n}</li>)}</ul>}
        </Card>
      )}

      {/* ★ THE BADGE THE OWNER SAW READING "tier 100%" (2026-12-09, §COMMCALC-116) ★ It now
          carries the rep's real bands when the server composed them, the KPI score when that is
          what the stored tier is, and a dash — with the server's own sentence on hover — when
          there is no score to show. Never "100%" for a plan tenant. */}
      {on('commission') && (
        <Card title="Incentive Earned" icon="💰" right={c
          ? <span className="badge" style={{ fontSize: 11 }} title={myTier.title}>{myTier.text}</span>
          : null}>
          {c ? (
            <>
              <div style={{ textAlign: 'center', marginBottom: 12 }}>
                <div style={{ fontSize: 11, color: 'var(--text3)', textTransform: 'uppercase', letterSpacing: '.05em' }}>Your payout · {data.period}</div>
                <div style={{ fontSize: 34, fontWeight: 800, color: 'var(--accent)', lineHeight: 1.1 }}>{fmt(c.final_payout ?? c.total_payout ?? 0)}</div>
              </div>
              {myGate && (
                <div style={{ fontSize: 12, lineHeight: 1.5, marginBottom: 12, padding: '8px 10px', borderRadius: 8,
                              background: myGateWithheld ? 'var(--c-bg-fef2f2)' : 'var(--c-bg-fefce8)',
                              color: myGateWithheld ? 'var(--c-fg-b91c1c)' : 'var(--c-fg-92400e)' }}>
                  {myGate}
                </div>
              )}
              <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 13 }}>
                <tbody>
                  {COMP_LINES.map(line => {
                    const amt = Number(c[line.k] || 0)
                    if (line.optional && !amt) return null
                    // plan mode: the Boost flat-spiff legs do not exist, so don't print $0.00 next to
                    // a real activation count. The complement line below carries that money.
                    if (c.plan_name && line.acts) return null
                    const acts = line.acts ? c[line.acts] : null
                    return (
                      <tr key={line.k} style={{ borderTop: '1px solid var(--border)' }}>
                        <td style={{ padding: '5px 4px' }}>{line.label}{acts != null ? <span style={{ color: 'var(--text3)' }}> · {fmtN(acts)}</span> : null}</td>
                        <td style={{ padding: '5px 4px', textAlign: 'right', fontWeight: 600 }}>{fmt(amt)}</td>
                      </tr>
                    )
                  })}
                  {c.plan_name ? (() => {
                    // The activation / plan-rule slice, as the ARITHMETIC COMPLEMENT of the named
                    // slices. It is deliberately shown WITHOUT a count: the counts stored on this row
                    // come from a different classification than the one that paid, so a count here
                    // would read as a per-unit rate nobody is paid on.
                    const named = PLAN_NAMED_SLICES.reduce((t, k) => t + Number(c[k] || 0), 0)
                    const rest = Math.round((Number(c.subtotal || 0) - named) * 100) / 100
                    if (!rest) return null
                    return (
                      <tr style={{ borderTop: '1px solid var(--border)' }}>
                        <td style={{ padding: '5px 4px' }}>Activations &amp; plan rules
                          <span style={{ color: 'var(--text3)' }}> · {c.plan_name}</span></td>
                        <td style={{ padding: '5px 4px', textAlign: 'right', fontWeight: 600 }}>{fmt(rest)}</td>
                      </tr>
                    )
                  })() : null}
                  <tr style={{ borderTop: '2px solid var(--border)' }}>
                    <td style={{ padding: '6px 4px', color: 'var(--text2)' }}>Subtotal</td>
                    <td style={{ padding: '6px 4px', textAlign: 'right', fontWeight: 700 }}>{fmt(c.subtotal ?? 0)}</td>
                  </tr>
                  <tr>
                    <td style={{ padding: '4px 4px', color: 'var(--text2)' }}>× Tier{c.tier_source ? ` (${c.tier_source})` : ''}</td>
                    <td style={{ padding: '4px 4px', textAlign: 'right' }} title={myTier.title}>{myTier.text}</td>
                  </tr>
                  {Number(c.chargeback_deduction || 0) > 0 && (
                    <tr><td style={{ padding: '4px 4px', color: 'var(--c-fg-b42318)' }}>− Chargebacks</td><td style={{ padding: '4px 4px', textAlign: 'right', color: 'var(--c-fg-b42318)' }}>−{fmt(c.chargeback_deduction)}</td></tr>
                  )}
                  <tr style={{ borderTop: '1px solid var(--border)' }}>
                    <td style={{ padding: '6px 4px', fontWeight: 700 }}>Final payout</td>
                    <td style={{ padding: '6px 4px', textAlign: 'right', fontWeight: 800, color: 'var(--accent)' }}>{fmt(c.final_payout ?? c.total_payout ?? 0)}</td>
                  </tr>
                </tbody>
              </table>
            </>
          ) : <div style={{ color: 'var(--text3)', fontSize: 13 }}>No incentive for {data.period}.</div>}
        </Card>
      )}

      {on('commission_tracking') && trend.length > 0 && (
        <Card title="Payout Trend" icon="📈" right={<span style={{ fontSize: 11, color: 'var(--text3)' }}>last {trend.length} mo</span>}>
          <ResponsiveContainer width="100%" height={170}>
            <AreaChart data={trend} margin={{ top: 6, right: 6, left: -18, bottom: 0 }}>
              <defs><linearGradient id="payoutFill" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor="var(--c-bg-2e75b6)" stopOpacity={0.35} /><stop offset="100%" stopColor="var(--c-bg-2e75b6)" stopOpacity={0} />
              </linearGradient></defs>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" vertical={false} />
              <XAxis dataKey="name" tick={{ fontSize: 11 }} stroke="var(--text3)" />
              <YAxis tick={{ fontSize: 11 }} stroke="var(--text3)" tickFormatter={(v: number) => `$${v >= 1000 ? (v / 1000).toFixed(0) + 'k' : v}`} />
              <Tooltip formatter={(v: any) => fmt(Number(v))} labelStyle={{ fontSize: 12 }} contentStyle={{ fontSize: 12, borderRadius: 8 }} />
              <Area type="monotone" dataKey="payout" stroke="var(--c-fg-2e75b6)" strokeWidth={2} fill="url(#payoutFill)" />
            </AreaChart>
          </ResponsiveContainer>
        </Card>
      )}

      {/* ══ HOW FAR AM I FROM THE TOP TIER (owner 2026-12-09, §COMMCALC-116) ══════════════════
          *"the employee dashboard shoudl show them how far they are from reaching teh top tier"*.
          Every figure here is served: the band number and its denominator, what the band pays, the
          distance to the top band and the bar's own width (`to_top_pct`). A progress bar is the one
          thing a rep-facing surface is most tempted to work out for itself, and the moment two
          surfaces do it they disagree about what "nearly there" means — so it has one home, beside
          the band it is a share of. A rep the ladder could not measure is told the reason and given
          NO distance: nothing is estimated in place of a measurement (§COMMCALC-87.4). */}
      {myBands.length > 0 && (
        <Card title="Your tiers" icon="🪜" right={<span className="badge" style={{ fontSize: 11 }}>{myTier.text}</span>}>
          <div style={{ display: 'grid', gap: 14 }}>
            {myBands.map(b => (
              <div key={b.what}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', gap: 8 }}>
                  <span style={{ fontSize: 13, fontWeight: 600 }}>{b.what}</span>
                  <span style={{ fontSize: 12, color: 'var(--text3)' }}>
                    {b.tier !== null ? `Tier ${b.tier} of ${b.of}` : 'not measured'}
                  </span>
                </div>
                {b.measured && b.tier !== null ? (
                  <>
                    <div style={{ background: 'var(--surface2)', borderRadius: 4, height: 8, overflow: 'hidden', margin: '6px 0 4px' }}>
                      <div style={{
                        background: b.at_top ? 'var(--c-fg-16a34a)' : 'var(--accent)', height: '100%',
                        borderRadius: 4, width: `${topTierBarPct(b) ?? 0}%`, transition: 'width 0.5s',
                      }} />
                    </div>
                    {/* ★ THE COUNT FIRST, THE RATIO SECOND (owner directive 2026-12-14) ★
                        *"these targets should be shown in employee dashboards also"*, after *"how
                        does the productivity per hour calculated in terms of numbers for easy
                        understanding of sales reps rather than doing per hour"*. The ratio distance
                        used to be the whole sentence here, so a rep read "14.78 more to the top
                        tier" while `/my/targets` told the SAME rep "21 more boxes". The sentence is
                        the server's own `count_sentence` — nothing is composed, rounded or ceiled in
                        this file. It is absent, not zero, for a rep the ladder could not measure and
                        for one already on the top band. */}
                    {bandCountSentence(b)
                      ? <div style={{ fontSize: 12, color: 'var(--text)', fontWeight: 600, marginBottom: 2 }}>
                          🎯 {bandCountSentence(b)}
                        </div>
                      : null}
                    <div style={{ fontSize: 12, color: 'var(--text2)' }}>
                      {b.at_top
                        ? <>🏆 You are on the top tier{b.label ? <> — {b.label}</> : null}.</>
                        : <>
                            {b.to_top_ratio} more to the top tier
                            {b.top ? <> (tier {b.top.tier} of {b.of})</> : null}
                            {b.metric_label ? <>, measured in {b.metric_label.toLowerCase()}</> : null}.
                            {b.to_next_ratio !== null && b.next
                              ? <> Next tier {b.next.tier} is {b.to_next_ratio} away.</>
                              : null}
                          </>}
                    </div>
                  </>
                ) : (
                  <>
                    <div style={{ fontSize: 12, color: 'var(--text3)', marginTop: 4 }}>{b.message}</div>
                    {/* A rep MEASURED but under every declared band still gets their count: they
                        have a figure, so the target is real. A rep with no figure at all gets
                        nothing here, which is the §COMMCALC-87.4 refusal, not a 0. */}
                    {bandCountSentence(b)
                      ? <div style={{ fontSize: 12, color: 'var(--text2)', marginTop: 4 }}>🎯 {bandCountSentence(b)}</div>
                      : null}
                  </>
                )}
              </div>
            ))}
          </div>
        </Card>
      )}

      {/* THE KPI REPORT CARD. Its tier is a SCORE on a KPI-tiered tenant and a not-applicable
          everywhere else, so the badge falls back to the KPI count rather than to 100%. */}
      {on('report_card') && (
        <Card title="Report Card" icon="🏅" right={<span className="badge" style={{ fontSize: 11 }}>
          {reportCardPct !== null ? `${reportCardPct}% tier`
            : `${data.report_card.kpis_met ?? '—'}/${data.report_card.total_kpis ?? '—'} KPIs`}</span>}>
          <div style={{ display: 'flex', gap: 18, flexWrap: 'wrap', marginBottom: 12 }}>
            <Stat label="KPIs Met" value={`${data.report_card.kpis_met ?? '—'}/${data.report_card.total_kpis ?? '—'}`} />
            <Stat label="Incentive" value={fmt(data.report_card.commission_earned || 0)} />
            <Stat label="Flags" value={data.report_card.flags_count} color={data.report_card.flags_count ? 'var(--red)' : undefined} />
            <Stat label="Chargebacks" value={data.report_card.chargebacks_count} color={data.report_card.chargebacks_count ? 'var(--red)' : undefined} />
          </div>
          <div style={{ fontSize: 11, color: 'var(--text3)', marginBottom: 4 }}>KPIs vs target</div>
          <ResponsiveContainer width="100%" height={150}>
            <BarChart data={kpiData} margin={{ top: 4, right: 6, left: -22, bottom: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" vertical={false} />
              <XAxis dataKey="name" tick={{ fontSize: 10 }} stroke="var(--text3)" />
              <YAxis tick={{ fontSize: 10 }} stroke="var(--text3)" />
              <Tooltip formatter={(v: any, _n: any, p: any) => [`${Number(v).toFixed(1)}% (target ${p?.payload?.target}%)`, p?.payload?.name]} contentStyle={{ fontSize: 12, borderRadius: 8 }} />
              <Bar dataKey="value" radius={[3, 3, 0, 0]}>
                {kpiData.map((d, i) => <Cell key={i} fill={!d.has ? 'var(--c-fg-cbd5e1)' : d.met ? 'var(--c-fg-16a34a)' : 'var(--c-fg-dc2626)'} />)}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </Card>
      )}

      {on('targets') && (
        <Card title="My Targets" icon="🎯" right={repTargets?.scheduled_hours_total != null ? <span style={{ fontSize: 11, color: 'var(--text3)' }}>{fmtN(repTargets.scheduled_hours_total)}h sched</span> : null}>
          {repTargets?.categories ? (
            <div style={{ display: 'grid', gap: 12 }}>
              {/* The axis, not a list of four. A rep whose store declared a category sees it here
                  with the words the admin typed; the hook falls back to the built-ins, so this
                  renders identically for a tenant that declared nothing. */}
              {targetCats.map(({ key: k, label: lbl }) => {
                const m = repTargets.categories[k]; if (!m) return null
                const money = m.unit !== 'count'
                const v = (x: any) => x == null ? '—' : money ? fmt(x) : fmtN(x, 1)
                const pct = m.monthly ? (Number(m.achieved_mtd || 0) / Number(m.monthly)) * 100 : 0
                const ts = targetState(m.monthly, m.need)
                return (
                  <div key={k}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', fontSize: 13 }}>
                      <span style={{ fontWeight: 600 }}>{lbl}</span>
                      <span style={{ color: 'var(--text3)', fontSize: 12 }}>
                        today <b style={{ color: 'var(--accent)' }}>{v(m.today_target)}</b> · pace {v(m.pace)}
                      </span>
                    </div>
                    {/* A bar toward a goal that does not exist reads as "0% of the way there".
                        With no target it is drawn flat and neutral instead. */}
                    <Progress pct={ts.kind === 'met' || ts.kind === 'short' ? pct : 0}
                      color={ts.kind === 'met' ? '#16a34a' : ts.kind === 'short' ? 'var(--accent2, #2e75b6)' : 'var(--border)'} />
                    <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11, color: 'var(--text3)', marginTop: 3 }}>
                      <span>{v(m.achieved_mtd)} of {v(m.monthly)}</span>
                      {/* OWNER 2026-09-10: this read `need > 0 ? 'to go' : '✓ on track'`, so a rep
                          with NO TARGET (monthly 0 -> need 0) was told they were on track while
                          achieving nothing. The verdict now comes from the shared vocabulary, which
                          separates "no goal" from "goal met". */}
                      <span style={{ color: ts.color }}>{ts.kind === 'short' ? `${v(m.need)} to go` : ts.label}</span>
                    </div>
                  </div>
                )
              })}
              {repTargets.conversion?.rep && (
                <div style={{ borderTop: '1px solid var(--border)', paddingTop: 8, fontSize: 12, color: 'var(--text2)' }}>
                  Conversion: <b style={{ color: repTargets.conversion.rep.rate >= repTargets.conversion.store.target ? 'var(--green)' : 'var(--c-fg-dc2626)' }}>{repTargets.conversion.rep.rate}%</b>
                  {' '}vs store {repTargets.conversion.store.rate}% (target {repTargets.conversion.store.target}%)
                </div>
              )}
            </div>
          ) : (
            <div style={{ color: 'var(--text3)', fontSize: 13 }}>
              Targets unavailable — ask an admin to set your <b>home store</b> in <ScreenLink to="employees">Employees</ScreenLink> so your daily goals can be computed.
            </div>
          )}
        </Card>
      )}

      {/* ── HOURS WORKED — WHAT A CLOCK MEASURED, AND IT SAYS SO WHEN NOTHING DID ──────────────
          Owner, 2026-11-27: *"it shows hours worked as the same as the hours scheduled, it
          should show the atual hours worked"*, then *"fix the card now across the paltform"*.

          WHAT WAS HERE: `Actual` rendered `hours.actual_hours`, which the server computed as
          `actual_hours or scheduled_hours` over `storeops.shifts` with the punch table never read.
          `shifts.actual_hours` carries a figure on 7 of 7,740 live rows (index §14y), so the two
          Stats and the two bars were EQUAL BY CONSTRUCTION for every tenant — which is exactly what
          he was looking at. The server now answers from the punches (`payroll_evidence`), and this
          card's job is to never again present an unmeasured figure as a worked one.

          THREE NUMBERS, THREE MEANINGS, NEVER SUMMED: `actual_hours` is what was clocked,
          `unmeasured_hours` is the scheduled time nothing measured, `paid_hours` is what the org's
          declared basis owes. `state` and `sentence` are the server's words
          (`storeops/hours_worked_card`), so this screen cannot state a reason the API contradicts. */}
      {on('hours') && (
        <Card title={`Hours Worked${data.hours.window_label ? ` (${data.hours.window_label})` : ''}`} icon="⏱️">
          <div style={{ display: 'flex', gap: 18, flexWrap: 'wrap', marginBottom: 10 }}>
            {/* A REFUSED period publishes NO figure at all — not even the schedule. The coverage
                interlock means "we could not measure this period", which must never render as a
                number a reader could mistake for a finished one. */}
            {data.hours.state === 'refused' ? (
              <Stat label="Hours" value="not measured" />
            ) : (
              <>
                <Stat label="Scheduled" value={`${data.hours.scheduled_hours}h`} />
                {/* `actual_hours` is null when nothing was clocked. `${null}h` would print "nullh"
                    and `|| 0` would print "0h" — a measured zero, which is the OTHER lie (§14s: a
                    day that was measured at zero and a day nothing measured must not print the
                    same). So the Stat says what happened instead of showing a number. */}
                <Stat label="Actual (clocked)"
                      value={data.hours.actual_hours == null ? 'no punch recorded'
                                                             : `${data.hours.actual_hours}h`} />
                {data.hours.unmeasured_hours != null && data.hours.unmeasured_hours > 0 && (
                  <Stat label="Not clocked" value={`${data.hours.unmeasured_hours}h`} />
                )}
              </>
            )}
            {/* Pay visibility (mig 434): the server DELETES the pay keys for a caller who may not
                see pay (owner directive 2026-09-10). Absence of the key is the signal — rendering
                fmt(undefined) would print $0.00, i.e. "this person earns nothing", which is the
                exact lie strip-not-zero exists to prevent. The SAME reading now covers a refused
                period, where the server withholds `actual_pay` for the same reason. */}
            {data.hours.pay_rate != null && data.hours.actual_pay != null && (
              <Stat label={`Pay (${fmt(data.hours.pay_rate)}/hr)`} value={fmt(data.hours.actual_pay)} />
            )}
          </div>
          {/* THE SERVER'S OWN SENTENCE, always shown. It is the one place the reader is told which
              of the five states they are looking at, and it is never composed here. */}
          {data.hours.sentence && (
            <div style={{ fontSize: 12, color: data.hours.state === 'refused' ? 'var(--c-fg-dc2626)' : 'var(--text2)', marginBottom: 8 }}>
              {data.hours.sentence}
            </div>
          )}
          {/* WHY THESE HOURS — the reason beside the figure, the thing this card never had. */}
          {data.hours.hours_basis_reason && data.hours.state !== 'refused' && (
            <div style={{ fontSize: 11, color: 'var(--text3)', marginBottom: 8 }}>
              {data.hours.hours_basis_reason}
            </div>
          )}
          {/* THE BARS ARE DRAWN ONLY WHERE THERE IS A MEASUREMENT TO DRAW. The clocked bar stops at
              the measured height and the unmeasured remainder is drawn in the neutral border colour
              — the same device the targets card above uses for "no goal exists", rather than a
              coloured bar implying work nobody recorded. A refused or shift-less period gets no
              chart at all: an empty chart reads as zero. */}
          {data.hours.state !== 'refused' && data.hours.state !== 'no_shifts' && (
            <ResponsiveContainer width="100%" height={90}>
              <BarChart layout="vertical" data={[
                  { name: 'Scheduled', clocked: data.hours.scheduled_hours, gap: 0 },
                  { name: 'Actual', clocked: data.hours.actual_hours ?? 0, gap: data.hours.unmeasured_hours ?? 0 },
                ]} margin={{ top: 0, right: 10, left: 6, bottom: 0 }}>
                <XAxis type="number" hide /><YAxis type="category" dataKey="name" tick={{ fontSize: 11 }} stroke="var(--text3)" width={66} />
                <Tooltip formatter={(v: unknown, n: unknown) => [`${v}h`, n === 'gap' ? 'not clocked' : 'clocked']} contentStyle={{ fontSize: 12, borderRadius: 8 }} />
                <Bar dataKey="clocked" stackId="h" radius={[0, 0, 0, 0]} barSize={16}>
                  <Cell fill="var(--c-fg-94a3b8)" /><Cell fill="var(--c-fg-2e75b6)" />
                </Bar>
                <Bar dataKey="gap" stackId="h" radius={[0, 4, 4, 0]} barSize={16} fill="var(--border)" />
              </BarChart>
            </ResponsiveContainer>
          )}
        </Card>
      )}

      {on('schedule') && (
        <Card title="Upcoming Schedule (7 days)" icon="📅">
          {data.schedule.length ? (
            <table style={{ width: '100%', borderCollapse: 'collapse' }}>
              <tbody>{data.schedule.map((s: any) => (
                <tr key={s.id}><td style={cell}>{s.shift_date}</td><td style={cell}>{(s.start_time || '').slice(0, 5)}–{(s.end_time || '').slice(0, 5)}</td><td style={cell}>{s.store_code}</td><td style={{ ...cell, textAlign: 'right' }}>{s.scheduled_hours}h</td></tr>
              ))}</tbody>
            </table>
          ) : <div style={{ color: 'var(--text3)', fontSize: 13 }}>No shifts in the next 7 days.</div>}
        </Card>
      )}

      {on('timeoff') && (
        <Card title="Time Off" icon="🌴">
          <a href="/storeops/timeoff" className="btn btn-primary" style={{ textDecoration: 'none' }}>Request time off →</a>
        </Card>
      )}

      {on('flags') && (
        <Card title="Flags" icon="🚩" right={<span style={{ fontSize: 12, color: data.flags.length ? 'var(--red)' : 'var(--text3)' }}>{data.flags.length}</span>}>
          {data.flags.length ? (
            <div style={{ display: 'grid', gap: 8 }}>
              {data.flags.slice(0, 12).map((f: any, i: number) => {
                const sev = (f.severity || '').toLowerCase()
                const color = sev === 'critical' ? '#dc2626' : sev === 'warning' ? '#d97706' : '#2563eb'
                return (
                  <div key={i} style={{ borderLeft: `4px solid ${color}`, background: 'var(--surface2)', borderRadius: 8, padding: '8px 10px' }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', gap: 8 }}>
                      <span style={{ fontWeight: 600, fontSize: 12, color, textTransform: 'capitalize' }}>{(f.type_label || '').trim() || (f.flag_type || 'flag')}</span>
                      {f.amount != null && <span style={{ fontSize: 12, fontWeight: 600 }}>{fmt(Math.abs(f.amount))}</span>}
                    </div>
                    {f.description && <div style={{ fontSize: 12, color: 'var(--text2)', marginTop: 2 }}>{f.description}</div>}
                    <div style={{ fontSize: 11, color: 'var(--text3)', marginTop: 2 }}>
                      {[f.store_address, f.phone_model, f.mdn || f.imei, f.transaction_date].filter(Boolean).join(' · ') || sev}
                    </div>
                  </div>
                )
              })}
              {data.flags.length > 12 && <div style={{ fontSize: 12, color: 'var(--text3)', textAlign: 'center' }}>+{data.flags.length - 12} more</div>}
            </div>
          ) : <div style={{ color: 'var(--text3)', fontSize: 13 }}>No flags. 🎉</div>}
        </Card>
      )}

      {on('chargebacks') && (
        <Card title="Chargebacks" icon="↩️" right={<span style={{ fontSize: 12, color: data.chargebacks.length ? 'var(--red)' : 'var(--text3)' }}>{fmt(data.report_card.chargebacks_total || 0)}</span>}>
          {data.chargebacks.length ? (
            <div style={{ display: 'grid', gap: 8 }}>
              {data.chargebacks.slice(0, 12).map((cb: any, i: number) => (
                <div key={i} style={{ borderLeft: '4px solid var(--c-bg-dc2626)', background: 'var(--surface2)', borderRadius: 8, padding: '8px 10px' }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8 }}>
                    <span style={{ fontWeight: 600, fontSize: 12 }}>{cb.reason || cb.flag_type || 'Chargeback'}</span>
                    <span style={{ fontSize: 12, fontWeight: 600, color: 'var(--c-fg-dc2626)' }}>−{fmt(Math.abs(cb.amount || 0))}</span>
                  </div>
                  {cb.description && <div style={{ fontSize: 12, color: 'var(--text2)', marginTop: 2 }}>{cb.description}</div>}
                  {(cb.mdn || cb.imei) && <div style={{ fontSize: 11, color: 'var(--text3)', marginTop: 2 }}>{cb.mdn || cb.imei}</div>}
                </div>
              ))}
            </div>
          ) : <div style={{ color: 'var(--text3)', fontSize: 13 }}>No chargebacks. 🎉</div>}
        </Card>
      )}

    </div>
  )
}
