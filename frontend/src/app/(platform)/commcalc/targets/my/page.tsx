'use client'
import { useState, useEffect } from 'react'
import { api, ORG_ID, fmt, fmtN, localToday } from '@/lib/client'
import { usePeriod } from '@/lib/period-context'
import { ExportButtons, ExportPayload } from '@/lib/export'
import { SendReportButton } from '@/lib/send-report'
import StandardFilterBar from '@/components/StandardFilterBar'
import { emptyStandardFilter, type StandardFilterValue } from '@/lib/standard-filters'
import AreaTargets from './_components/AreaTargets'
import ShelfAging from '@/components/ShelfAging'
import { LinkedText } from '@/components/ScreenLink'
import { useTargetAxis, BUILTIN_HINTS } from '@/lib/target-axis'
import DrillDownPanel, {
  DrillTileLinks, useDrillTile, type DrillExtraColumn, type DrillPanel, type DrillRow,
} from '@/components/DrillDownPanel'

// ── WHERE EACH FIGURE CAME FROM (§CORE-17.3m) ────────────────────────────────────────────────────
// Two sets of server-folded panels reach this screen, over two different grains: the rep's own
// ACHIEVED figures open to the DAYS they were summed over (`/calendar`'s `drilldown`), and the DM's
// area roll-up opens to the STORES it is the sum of (`/summary`'s `drilldown`, rendered inside
// AreaTargets). Neither is narrowed on the client: every filter here is a query parameter.
//
// NO DRILL for `Today's target` (composed from the schedule weighting plus yesterday's shortfall),
// `Pace` (a quotient), `Monthly target` for one scope (a leaf — one column of one settings row) or
// `Need` for one scope (that leaf minus this scope's own total, subtracted at the TOTAL).
const dtext = (r: DrillRow, field: string) => {
  const v = r.fields?.[field]
  return v == null || v === '' ? '' : String(v)
}
const DAY_DRILL_COLUMNS: DrillExtraColumn[] = [
  { header: 'Hours', get: r => dtext(r, 'hours') || '—', sortValue: r => Number(r.fields?.hours ?? -1) },
  { header: 'Day', get: r => dtext(r, 'day') || '—', sortValue: r => dtext(r, 'day') },
]

// THE CATEGORY LIST IS NOT HERE — see lib/target-axis. The four built-ins' hint text lives there
// too (BUILTIN_HINTS); a declared category has no hint, because the admin's own label IS the
// explanation.

function val(unit: string, n: number) {
  return unit === 'dollars' ? fmt(n || 0) : fmtN(n || 0, 1)
}

import { targetState } from '@/lib/target-state'
export default function MyTargetsPage() {
  const { period } = usePeriod()
  const { cats: CATS } = useTargetAxis(period)
  const [stores, setStores] = useState<any[]>([])
  const [storeCode, setStoreCode] = useState('')
  const [reps, setReps] = useState<string[]>([])
  const [rep, setRep] = useState('')
  // WHOSE NAME THIS SCREEN IS FOR — the server's answer, not a guess from `reps.length`.
  // Owner 2026-11-27: *"under my targets it should only shpow the name of the person whoc is logged
  // in not all reps"*. `locked_rep` is non-null only when the viewer is RESTRICTED and exactly one
  // name is theirs, so an admin (unrestricted) keeps the picker and a rep never sees one. Deciding
  // it here from the length of the list would turn into a picker again the moment a second spelling
  // of the same person reached the feed — which is exactly how this screen drifted the first time.
  const [lockedRep, setLockedRep] = useState<string | null>(null)
  // The lockout case, reported by the server rather than rendered as an empty page: we know who the
  // viewer is, somebody sold at this store, and none of those spellings folds to them.
  const [detail, setDetail] = useState<any>(null)
  const [actionItems, setActionItems] = useState<any[]>([])
  const [loading, setLoading] = useState(false)
  // AREA (DM) roll-up — additive keys on the SAME summary payload. `scope.is_multi_store` is the
  // server's answer to "does this viewer manage more than one store", derived from the RBAC span
  // keyset (scope_keyset), never guessed here from the length of a list.
  const [collective, setCollective] = useState<any>(null)
  const [scope, setScope] = useState<any>(null)
  // Server-side "configure X" hints (`setup_hint`), already on this payload and already rendered by
  // the Targets overview page — this page never read them, so a rep whose login has no store got a
  // silent empty picker with nothing to click. Same channel, same wording style, no new mechanism.
  const [setupHint, setSetupHint] = useState<string[]>([])
  const [filterOpts, setFilterOpts] = useState<any>({ stores: [], markets: [], reps: [] })
  const [sel, setSel] = useState<StandardFilterValue>(emptyStandardFilter())
  const [reload, setReload] = useState(0)
  // The AREA panels travel on the SAME summary payload as the collective they explain.
  const [areaPanels, setAreaPanels] = useState<Record<string, DrillPanel>>({})
  // The rep's own panels, over the days behind each achieved figure.
  const drill = useDrillTile((detail?.drilldown as Record<string, DrillPanel>) || {})

  // RULE FIVE: the core filters are applied SERVER-side, so the collective total, the drill-down and
  // the exports are one set of numbers by construction.
  const filterQS = [
    ...sel.stores.map(s => `&stores=${encodeURIComponent(s)}`),
    ...sel.markets.map(m => `&markets=${encodeURIComponent(m)}`),
    ...sel.reps.map(r => `&reps=${encodeURIComponent(r)}`),
  ].join('')

  // Load store list once per period (reused from the summary endpoint).
  useEffect(() => {
    // include_untargeted=1 so a rep's OWN store shows even before a monthly target is set; the endpoint
    // now substitutes a self-scoped rep's own store(s) for the empty manager keyset (My Targets visibility).
    api(`/api/v1/commcalc/targets/${encodeURIComponent(period)}/summary?org_id=${ORG_ID}&include_untargeted=1${filterQS}`)
      .then(d => {
        setStores(d.stores || [])
        setCollective(d.collective || null)
        setAreaPanels(d.drilldown || {})
        setScope(d.scope || null)
        setSetupHint(Array.isArray(d.setup_hint) ? d.setup_hint : [])
        if (d.filters) setFilterOpts(d.filters)
        if (d.stores?.length && !storeCode) setStoreCode(d.stores[0].store_code)
      }).catch(console.error)
  }, [period, filterQS, reload])

  // When a store is picked, pull its rep list (store-scope call returns reps[]).
  useEffect(() => {
    if (!storeCode) return
    setRep(''); setDetail(null)
    api(`/api/v1/commcalc/targets/${encodeURIComponent(period)}/calendar?scope=store&store_code=${encodeURIComponent(storeCode)}&org_id=${ORG_ID}`)
      .then(d => {
        setReps(d.reps || [])
        const locked = d.locked_rep || null
        setLockedRep(locked)
        // Locked: select it straight away. The viewer never had a choice to make, so asking them to
        // pick their own name out of a list of one is a step that exists only because this screen
        // predates sign-in.
        if (locked) setRep(locked)
      }).catch(console.error)
  }, [storeCode, period])

  useEffect(() => { if (storeCode && rep) loadRep() }, [rep])

  async function loadRep() {
    setLoading(true)
    try {
      const [d, ap] = await Promise.all([
        api(`/api/v1/commcalc/targets/${encodeURIComponent(period)}/calendar?scope=rep&store_code=${encodeURIComponent(storeCode)}&rep=${encodeURIComponent(rep)}&org_id=${ORG_ID}&today=${localToday()}`),
        api(`/api/v1/commcalc/targets/${encodeURIComponent(period)}/action-plan?store_code=${encodeURIComponent(storeCode)}&rep=${encodeURIComponent(rep)}&org_id=${ORG_ID}&today=${localToday()}`).catch(() => null),
      ])
      setDetail(d)
      // The endpoint emits each store's rep plans under `reps` (router: get_action_plan). This read
      // asked for `rep_plans`, which the response has never carried, so this page's action-item list
      // was ALWAYS empty — for a manager as well as a rep. Fixed 2026-10-05.
      const plans = (ap?.stores || []).flatMap((s: any) => s.reps || [])
      const mine = plans.find((p: any) => (p.rep || '').toUpperCase() === rep.toUpperCase())
      setActionItems(mine?.items || [])
    } catch (e) { console.error(e) }
    setLoading(false)
  }

  // Condensed per-rep export (Excel / PDF / Print) — all of a rep's daily targets on one sheet.
  function buildPayload(): ExportPayload {
    const rows: any[] = CATS.map(c => {
      const m = detail.categories?.[c.key] || {}
      return {
        category: c.label, today: val(m.unit, m.today_target), pace: val(m.unit, m.pace),
        need: val(m.unit, m.need), monthly: val(m.unit, m.monthly), achieved: val(m.unit, m.achieved_mtd),
      }
    })
    if (detail.conversion?.rep) {
      rows.push({
        category: 'Conversion (boxes ÷ bill-pay)',
        today: `${detail.conversion.rep.rate}%`, pace: `tgt ${detail.conversion.store.target}%`,
        need: detail.conversion.rep.below_store ? 'below store' : 'OK',
        monthly: `store ${detail.conversion.store.rate}%`,
        achieved: `${detail.conversion.rep.boxes} box / ${detail.conversion.rep.billpays} bp`,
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
    const sheets: any[] = [{ name: 'Daily Targets', columns: cols, rows }]
    if (actionItems.length) {
      sheets.push({
        name: 'Action Plan',
        columns: [
          { header: 'Priority', get: (r: any) => r.severity },
          { header: 'Focus', get: (r: any) => r.title },
          { header: 'Detail', get: (r: any) => r.detail },
        ],
        rows: actionItems,
      })
    }
    return {
      title: `Daily Targets — ${rep}`,
      subtitle: `${storeCode} · ${period} · as of ${detail.today}`,
      filename: `Daily-Targets-${rep.replace(/[^a-z0-9]+/gi, '-')}-${period.replace(/\s+/g, '-')}`,
      sheets,
    }
  }

  return (
    <div>
      <div style={{ marginBottom: 20 }}>
        <h1 style={{ fontSize: 22, fontWeight: 700, margin: 0 }}>My Targets</h1>
        <p className="pg-note" style={{ color: 'var(--text2)', fontSize: 14, margin: '4px 0 0' }}>
          {period} · Your daily goal, pace to finish, and what&apos;s left for the month.
        </p>
      </div>

      {/* THE SHELF — above the targets and OUTSIDE the "no store assigned" branch below, because the
          endpoint's span is evidence-based and answers for a rep whose login carries no store pin.
          Owner 2026-10-26: this is the screen a sales rep lands on, so this is where the selling
          deadline belongs. */}
      <ShelfAging />

      {/* AREA / DM VIEW — a collective target across every store assigned to this viewer, with the
          per-store drill-down (and, for whoever already holds the 'Target Settings' permission, the
          per-store assignment inputs). Shown only when the server says this viewer spans >1 store, so
          a single-store rep's page is byte-identical to before. */}
      {scope?.is_multi_store && collective && (
        <AreaTargets
          period={period}
          stores={stores}
          collective={collective}
          panels={areaPanels}
          scope={scope}
          onSaved={() => setReload(n => n + 1)}
          filterBar={
            <div style={{ marginBottom: 12 }}>
              <StandardFilterBar
                value={sel} onChange={setSel} show={{ period: false }}
                storeOptions={(filterOpts.stores || []).map((s: any) => ({ id: s.value, label: s.label }))}
                marketOptions={(filterOpts.markets || []).map((m: string) => ({ id: m, label: m }))}
                repOptions={(filterOpts.reps || []).map((r: string) => ({ id: r, label: r }))}
              />
            </div>
          }
        />
      )}

      {/* NO STORE ON THIS LOGIN. The server says it cannot place this rep in any store, so the picker
          below would be empty and every card blank with no explanation. Show the server's plain-English
          setup hint and stop — this is the visible half of the 2026-08-08 fix that stopped a store-less
          rep from being handed every store in the tenant. */}
      {scope?.no_store_assigned ? (
        <div className="card" style={{ padding: 28, maxWidth: 620 }}>
          <div style={{ fontWeight: 700, fontSize: 15, marginBottom: 8 }}>⚙️ No store for this period yet</div>
          {/* The server always sends its own wording; the branch below is the defensive fallback
              and must say the same thing, because visibility follows the schedule and the time
              clock rather than the login pin (§COMMCALC-121). */}
          <div style={{ fontSize: 13.5, color: 'var(--text2)', lineHeight: 1.55 }}>
            {setupHint.length > 0
              ? setupHint.map((h, i) => <div key={i} style={{ marginBottom: 6 }}><LinkedText text={h} /></div>)
              : <div>No store is assigned to you for this period, so there is nothing to show. Ask your manager to put you on the schedule.</div>}
          </div>
        </div>
      ) : (
      <>
      {setupHint.length > 0 && (
        <div style={{ background: 'var(--warning-bg, var(--c-bg-fff7ed))', border: '1px solid var(--warning, var(--c-bg-f59e0b))', borderRadius: 10, padding: '9px 12px', marginBottom: 14, fontSize: 12.5, color: 'var(--text2)' }}>
          {setupHint.map((h, i) => <div key={i}>⚙️ <LinkedText text={h} /></div>)}
        </div>
      )}

      {/* THE NOTICE THAT OUTLIVED ITS OWN PROMISE. It read: "Until logins are enabled, pick your
          store and name below. This view will be locked to you automatically once sign-in is live."
          Sign-in went live and nobody came back to close it, so the screen kept asking every viewer
          to choose a name out of the whole store's roster — which is what the owner reported on
          2026-11-27. It is replaced by the lock it promised, so it is gone rather than reworded. */}
      {/* THE SERVER'S OWN WORDS, not a paraphrase (index §CORE-103). This block used to carry its
          own copy of the lockout sentence, which the handler ALSO sends in `setup_hint` — so the
          screen printed the fact twice, and the copy here asserted a cause the platform has not
          established. Measured 2026-12-19: of the self logins that match none of the period's feed
          names, only about a third have any plausible near-spelling in it at all; the rest simply
          sold nothing that month and were being told their name was wrong. One wording, on the
          server, read by all three targets screens. The `rep_unmatched` FACT is still served on
          every targets payload for a page that needs to branch on it rather than show a sentence;
          this screen only needs the sentence, so it no longer keeps a flag of its own. */}

      <div style={{ display: 'flex', gap: 12, marginBottom: 20, flexWrap: 'wrap', alignItems: 'center' }}>
        <select className="input" value={storeCode} onChange={e => setStoreCode(e.target.value)} style={{ minWidth: 220 }}>
          {stores.map(s => <option key={s.store_code} value={s.store_code}>{s.address || s.store_code}</option>)}
        </select>
        {/* LOCKED: the name, not a dropdown of one. UNRESTRICTED (an admin, who has no targets of
            their own): the picker stays, because for them this screen is the only way to look at a
            person's day and the all-reps view lives on the Targets overview. */}
        {lockedRep ? (
          <div style={{ fontSize: 14, fontWeight: 700, padding: '7px 2px' }}>{lockedRep}</div>
        ) : (
          <select className="input" value={rep} onChange={e => setRep(e.target.value)} style={{ minWidth: 200 }}>
            <option value="">Select a name…</option>
            {reps.map(r => <option key={r} value={r}>{r}</option>)}
          </select>
        )}
        {/* The merge screen is an ADMIN page and is NOT granted to a confined employee, so offering
            it to a locked viewer is a link straight into `not_your_access` — the same dead end
            §CORE-33.4 found on the closing page's "← Dashboard". Shown only to whoever still has a
            picker, i.e. somebody unrestricted. */}
        {!lockedRep && (
          <a href="/commcalc/targets/rep-map" className="btn btn-secondary" style={{ textDecoration: 'none', fontSize: 12 }}>🔗 Merge duplicate reps</a>
        )}
      </div>

      {!rep ? (
        <div className="card" style={{ textAlign: 'center', padding: 40, color: 'var(--text3)' }}>
          {/* "your name" was right when everyone picked their own out of the list. A locked viewer
              never reaches this branch (their name is selected for them), so the only person who
              sees it is somebody unrestricted looking at a store — for whom it is somebody ELSE's
              targets. */}
          Select a name to see their targets.
        </div>
      ) : loading ? (
        <div style={{ textAlign: 'center', padding: 40, color: 'var(--text3)' }}>Loading…</div>
      ) : !detail ? null : (
        <>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12, flexWrap: 'wrap', marginBottom: 14 }}>
            <div style={{ fontSize: 13, color: 'var(--text2)' }}>
              <strong>{rep}</strong> · {fmtN(detail.scheduled_hours_total, 0)}h scheduled this month
              <DrillTileLinks drills={drill.dl('scheduled_hours', 'the days behind these hours')} open={drill.open} onToggle={drill.toggle} />{detail.rep_share != null ? ` · ${Math.round(detail.rep_share * 100)}% of store hours (your target share)` : ''} · today {detail.today}
            </div>
            <><ExportButtons payload={buildPayload} compact /><SendReportButton exportPayload={buildPayload} compact /></>
          </div>
          {/* A SHARE THAT COULD NOT BE MEASURED IS SAID OUT LOUD (§COMMCALC-89). This rep's goals
              come back blank rather than $0.00, because a target of zero reads as "you have no goal"
              instead of "nobody published your hours" — twelve of thirty-five LuxeLink reps were in
              that state in October, nine of whom sold boxes. The server's own words are rendered;
              this page composes no explanation of its own. */}
          {detail.rep_share_basis && detail.rep_share == null ? (
            <div style={{ border: '1px solid var(--amber)', borderRadius: 12, padding: '12px 14px',
                          marginBottom: 14, fontSize: 13 }}>
              <strong>No target could be set for you this month.</strong>
              <div style={{ marginTop: 4 }}>{detail.rep_share_basis.reason}</div>
            </div>
          ) : null}
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))', gap: 16 }}>
            {CATS.map(c => {
              const m = detail.categories?.[c.key]
              if (!m) return null
              return (
                <div key={c.key} className="card">
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', marginBottom: 12 }}>
                    <span style={{ fontWeight: 700, fontSize: 15 }}>{c.label}</span>
                    <span style={{ fontSize: 11, color: 'var(--text3)' }}>{BUILTIN_HINTS[c.key] || ''}</span>
                  </div>
                  <div style={{ textAlign: 'center', marginBottom: 14 }}>
                    <div style={{ fontSize: 11, color: 'var(--text2)', textTransform: 'uppercase', letterSpacing: '0.05em' }}>Today&apos;s Target</div>
                    <div style={{ fontSize: 32, fontWeight: 800, color: 'var(--accent)', lineHeight: 1.1 }}>{val(m.unit, m.today_target)}</div>
                  </div>
                  <div style={{ display: 'grid', gridTemplateColumns: '1fr auto', rowGap: 7, fontSize: 13, borderTop: '1px solid var(--border)', paddingTop: 10 }}>
                    <span style={{ color: 'var(--text2)' }}>Pace to finish /day</span>
                    <span style={{ fontWeight: 600 }}>{val(m.unit, m.pace)}</span>
                    <span style={{ color: 'var(--text2)' }}>Need to achieve</span>
                    <span style={{ fontWeight: 600, color: targetState(m.monthly, m.need).color }}>{val(m.unit, m.need)}</span>
                    <span style={{ color: 'var(--text2)' }}>Monthly target</span>
                    <span style={{ fontWeight: 600 }}>{val(m.unit, m.monthly)}</span>
                    <span style={{ color: 'var(--text2)' }}>Achieved so far</span>
                    <span style={{ fontWeight: 600 }}>
                      {val(m.unit, m.achieved_mtd)}
                      <DrillTileLinks drills={drill.dl(`achieved_${c.key}`, 'the days behind this')} open={drill.open} onToggle={drill.toggle} />
                    </span>
                    {c.key === 'accessories' && Number(m.setup_fee_mtd || 0) > 0 && (
                      <>
                        <span style={{ color: 'var(--text3)', fontSize: 11 }}>↳ incl. device set-up fee</span>
                        <span style={{ fontWeight: 600, fontSize: 11, color: 'var(--text3)' }}>{fmt(m.setup_fee_mtd)}</span>
                      </>
                    )}
                  </div>
                </div>
              )
            })}
          </div>

          {/* ONE panel open at a time, below the cards — the shared renderer (§CORE-17.3m). */}
          {drill.panel && (
            <div style={{ marginTop: 16 }}>
              <DrillDownPanel panel={drill.panel} extraColumns={DAY_DRILL_COLUMNS} />
            </div>
          )}

          {detail.conversion?.rep && (
            <div className="card" style={{ marginTop: 16 }}>
              <div style={{ fontWeight: 700, fontSize: 14, marginBottom: 10 }}>
                Conversion <span style={{ fontWeight: 400, color: 'var(--text3)', fontSize: 12 }}>· boxes ÷ bill-payments · target {detail.conversion.store.target}%</span>
              </div>
              <div style={{ display: 'flex', gap: 28, flexWrap: 'wrap' }}>
                {[['You', detail.conversion.rep], ['Store', detail.conversion.store]].map(([label, c]: any) => (
                  <div key={label}>
                    <div style={{ fontSize: 11, color: 'var(--text2)', textTransform: 'uppercase', letterSpacing: '0.05em' }}>{label}</div>
                    <div style={{ fontSize: 30, fontWeight: 800, lineHeight: 1.1, color: c.rate >= c.target ? 'var(--green)' : 'var(--c-fg-dc2626)' }}>{c.rate}%</div>
                    <div style={{ fontSize: 11, color: 'var(--text3)' }}>{c.boxes} boxes / {c.billpays} bill-pays</div>
                  </div>
                ))}
              </div>
              {detail.conversion.rep.below_store && (
                <div style={{ marginTop: 12, background: 'var(--c-bg-fef2f2)', border: '1px solid var(--c-bg-fecaca)', borderRadius: 8, padding: '8px 12px', fontSize: 13, color: 'var(--c-fg-b91c1c)' }}>
                  ⚠️ Your conversion ({detail.conversion.rep.rate}%) is below the store ({detail.conversion.store.rate}%). Convert more bill-pay/walk-in customers into box sales to pull it up.
                </div>
              )}
            </div>
          )}
          {actionItems.length > 0 && (
            <div className="card" style={{ marginTop: 16 }}>
              <div style={{ fontWeight: 700, fontSize: 14, marginBottom: 10 }}>📋 Action Plan</div>
              <div style={{ display: 'grid', gap: 8 }}>
                {actionItems.map((it, i) => {
                  const color = it.severity === 'critical' ? '#dc2626' : it.severity === 'warning' ? '#d97706' : '#2563eb'
                  return (
                    <div key={i} style={{ borderLeft: `4px solid ${color}`, background: 'var(--surface2)', borderRadius: 8, padding: '10px 12px' }}>
                      <div style={{ fontWeight: 600, fontSize: 13, color }}>{it.title}</div>
                      <div style={{ fontSize: 12, color: 'var(--text2)', marginTop: 2 }}>{it.detail}</div>
                    </div>
                  )
                })}
              </div>
            </div>
          )}
        </>
      )}
      </>
      )}
    </div>
  )
}
