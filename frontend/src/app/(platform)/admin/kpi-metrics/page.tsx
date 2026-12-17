'use client'
import { useCallback, useEffect, useMemo, useState } from 'react'
import { api, ORG_ID } from '@/lib/client'
import { useAuth } from '@/lib/auth-context'
import { SetupNotice } from '@/lib/setupNotice'
import { responsiveColumns, useNarrowViewport } from '@/lib/viewport'
import { kpiSetupStep } from '@/lib/kpi-columns'
import SetupNextSteps from '@/components/SetupNextSteps'

// KPI DEFINITIONS — the platform-wide registry (owner 2026-09-25: "create a KPI dashboard, which
// will be used platform wide, move the KPI from Boost in that right now and when other KPIs are
// defined they will be there as well").
//
// THE POINT OF THIS PAGE. Which KPIs a tenant has was, until now, a hardcoded list in the frontend:
// commcalc/kpi/page.tsx shipped six core metrics plus a literal EXTRA_METRICS of Zulu / TWP /
// Address Checks to EVERY tenant, whether or not they measure them. That is how a Boost-only estate
// ended up being asked to hand-enter two Total Wireless metrics. The registry
// (commcalc.carrier_kpi_metric, mig 060) already knew better — it lists seven for the house org and
// no Zulu at all — it was simply not what the screens read.
//
// So this page is the ONE place a KPI comes into existence, per org and optionally per carrier, and
// every KPI surface reads it. A metric that is not defined for a tenant does not render for that
// tenant: absence is the default, never a hidden row of zeros.
//
// VISIBILITY (owner, same message): "hidden unless they are defined, the admin can see but the other
// users cannot see unless KPIs are defined and a pathway to upload them is there." So: an admin can
// always open this page, including for an org with nothing defined yet — that is exactly when they
// need it — and the pathway is right here (add one, or paste a set). Everyone else only ever meets a
// KPI through the reports, and only once it exists here.
//
// RULE TWO: no carrier, tenant or product name appears in this file. metric_key, label and target
// are DATA the admin types. The seeded labels are already neutral ("App Attach %", not a brand).
//
// The backend is unchanged and pre-existing: GET/POST/DELETE /commcalc/carrier-kpi-metrics, which
// upsert on (org_id, carrier_id, metric_key). This page adds no endpoint and no migration.

type Metric = {
  id?: string
  org_id?: string
  carrier_id?: string
  metric_key: string
  label: string
  target_default?: number | string | null
  payout_config_col?: string | null
  sort?: number | null
  is_active?: boolean
  source_mode?: string | null
  effective_from?: string | null
  /** The column of the pulled report that fills this KPI (migration 1171, §COMMCALC-136). */
  feed_column?: string | null
  /** The server's answer to "does anything fill this", house map and mapping together. */
  auto_fed?: boolean
}

/** One entry of `GET /carrier-kpi-metrics`.mappable — a figure the imported report publishes. */
type MappableColumn = { key: string; label: string; group: string; kind: string; grain: string }

// The nil carrier = "this org's default set", the shape mig 060 seeds. A row against a real carrier
// id overrides the default for that carrier only.
const NIL_CARRIER = '00000000-0000-0000-0000-000000000000'

const card: React.CSSProperties = {
  border: '1px solid var(--border)', borderRadius: 10, padding: '14px 16px', background: 'var(--bg1)',
}
const cell: React.CSSProperties = { padding: '8px 10px', borderBottom: '1px solid var(--border)' }

/** A metric_key is referenced by reports, payout config and the incentive gate, so it is an
 *  identifier, not prose: lowercase, no spaces. Enforced here so a typo cannot create a second
 *  metric that looks like an existing one. */
function normalizeKey(s: string) {
  return (s || '').trim().toLowerCase().replace(/[^a-z0-9_]+/g, '_').replace(/^_+|_+$/g, '')
}

export default function KpiMetricsAdminPage() {
  const narrow = useNarrowViewport()   // §CORE-25 — a pinned pane stacks rather than starving its sibling on a phone
  const [rows, setRows] = useState<Metric[]>([])
  const [loading, setLoading] = useState(true)
  const [err, setErr] = useState('')
  const [msg, setMsg] = useState('')
  // The KPI just added, so the ONE setup panel (§CORE-99) can say what it still needs.
  const [addedKpi, setAddedKpi] = useState('')
  // The organisation defaults to the company you are ACTING AS (the tenant switcher), never the house
  // org: this used to start on ORG_ID, so a super admin standing in another tenant (e.g. a franchise
  // store) was shown — and would have written — the house org's KPIs. Harness: harness_acting_org_default.py.
  const { activeOrg, tenant, tenants } = useAuth()
  const actingOrg = activeOrg || tenant?.org_id || ORG_ID
  const [orgPick, setOrgPick] = useState<string>('')   // '' = follow the acting company
  const orgId = orgPick || actingOrg
  const [draft, setDraft] = useState<Metric>({ metric_key: '', label: '' })
  const [busy, setBusy] = useState(false)
  // The endpoint answers `ready: false` when migration 060 has not been applied — the registry table
  // is absent, so it returns an EMPTY list plus the built-in defaults. That is not the same fact as
  // "this tenant has defined no KPIs", and rendering them identically would be this page's own
  // silent zero: an admin would read a blank slate and start typing into a table that cannot store
  // anything. Tracked separately and said in words.
  const [ready, setReady] = useState(true)
  // CAN A START MONTH BE STORED (mig 1159)? A separate fact from `ready`, and for the same reason:
  // offering a field that cannot be saved is worse than not offering it. The server probes the column
  // and answers; an older server that does not send the flag is treated as unable, so the field is
  // hidden rather than typed into and lost.
  const [datedReady, setDatedReady] = useState(false)
  // CAN A MAPPING BE STORED YET (mig 1171)? Same reason as `datedReady`: a picker whose choice cannot
  // be saved is worse than no picker. An older server that does not send the flag is treated as
  // unable, so the column still SAYS what is missing — it just cannot offer the fix inline.
  const [feedReady, setFeedReady] = useState(false)
  // The figures the imported report publishes, from the backend's own catalog, so this screen can
  // never offer a column the report does not carry (§COMMCALC-60's property, §COMMCALC-136's use).
  const [mappable, setMappable] = useState<MappableColumn[]>([])

  // The fetch runs in the effect and sets state only in its callbacks; `load()` (Reload / after a save)
  // shows the spinner and bumps `tick` to re-run it. A late answer for a previous org is dropped.
  const [tick, setTick] = useState(0)
  useEffect(() => {
    let alive = true
    api(`/api/v1/commcalc/carrier-kpi-metrics?org_id=${encodeURIComponent(orgId)}`)
      .then((r: Metric[] | { metrics?: Metric[]; rows?: Metric[]; ready?: boolean; dated_ready?: boolean; feed_ready?: boolean; mappable?: MappableColumn[] } | null) => {
        if (!alive) return
        setErr('')
        setRows(Array.isArray(r) ? r : (r?.metrics || r?.rows || []))
        setReady(Array.isArray(r) ? true : r?.ready !== false)
        setDatedReady(!Array.isArray(r) && r?.dated_ready === true)
        setFeedReady(!Array.isArray(r) && r?.feed_ready === true)
        setMappable(Array.isArray(r) ? [] : (r?.mappable || []))
      })
      .catch((e: unknown) => { if (alive) setErr(e instanceof Error ? e.message : String(e)) })
      .finally(() => { if (alive) setLoading(false) })
    return () => { alive = false }
  }, [orgId, tick])
  const load = useCallback(() => { setLoading(true); setErr(''); setTick(t => t + 1) }, [])

  const sorted = useMemo(
    () => [...rows].sort((a, b) => (Number(a.sort) || 0) - (Number(b.sort) || 0) || a.metric_key.localeCompare(b.metric_key)),
    [rows])

  // Returns the saved row so an ADD can say what the new KPI still needs. An edit says nothing new:
  // the panel belongs to the thing that was just created (§CORE-99).
  async function save(m: Metric): Promise<{ id?: string } | null> {
    setBusy(true); setMsg(''); setErr('')
    try {
      const saved = (await api(`/api/v1/commcalc/carrier-kpi-metrics?org_id=${encodeURIComponent(orgId)}`, {
        method: 'POST', body: JSON.stringify(m),
      })) as { id?: string } | null
      setMsg(`Saved ${m.label || m.metric_key}.`)
      load()
      return saved
    } catch (e: unknown) { setErr(e instanceof Error ? e.message : String(e)); return null } finally { setBusy(false) }
  }

  async function addDraft() {
    const key = normalizeKey(draft.metric_key)
    if (!key) { setErr('A metric needs a key — the identifier the reports and payout config use.'); return }
    if (!draft.label.trim()) { setErr('A metric needs a label — what people read on the report.'); return }
    if (sorted.some(r => r.metric_key === key)) { setErr(`“${key}” is already defined for this organisation.`); return }
    const saved = await save({
      ...draft,
      metric_key: key,
      label: draft.label.trim(),
      carrier_id: NIL_CARRIER,
      sort: (sorted.reduce((n, r) => Math.max(n, Number(r.sort) || 0), 0) || 0) + 1,
      is_active: true,
    })
    if (saved?.id) setAddedKpi(String(saved.id))
    setDraft({ metric_key: '', label: '' })   // clears the start month with the rest of the draft
  }

  async function remove(m: Metric) {
    if (!m.id) return
    // Deleting a definition stops every surface showing that KPI for this org. It does NOT delete
    // any measured value — those live in kpi_actual / rep_commissions and are left untouched, so
    // re-adding the metric brings its history back into view.
    if (!confirm(`Remove “${m.label}” (${m.metric_key}) from this organisation's KPIs?\n\n`
      + `It will stop appearing on every KPI surface for this tenant. Measured values are NOT deleted — `
      + `re-adding the metric shows them again.`)) return
    setBusy(true); setErr(''); setMsg('')
    try {
      await api(`/api/v1/commcalc/carrier-kpi-metrics/${encodeURIComponent(m.id)}?org_id=${encodeURIComponent(orgId)}`,
        { method: 'DELETE' })
      setMsg(`Removed ${m.label}.`)
      load()
    } catch (e: unknown) { setErr(e instanceof Error ? e.message : String(e)) } finally { setBusy(false) }
  }

  return (
    <div style={{ padding: 24, maxWidth: 1200 }}>
      <h1 style={{ fontSize: 22, fontWeight: 700, margin: 0 }}>KPI Definitions</h1>
      <p style={{ color: 'var(--text2)', fontSize: 14, margin: '4px 0 0', maxWidth: 820 }}>
        Every KPI the platform knows about, per organisation. A KPI defined here appears on that
        tenant&rsquo;s KPI reports, rep scorecards and manual-entry grid; one that is not defined does
        not appear for them at all. This is the only place a KPI comes into existence.
      </p>

      <div style={{ ...card, marginTop: 14, background: 'var(--c-bg-f0f9ff)', borderColor: 'var(--c-bg-bae6fd)' }}>
        <strong style={{ fontSize: 13 }}>Why a tenant sees nothing here</strong>
        <div style={{ fontSize: 13, color: 'var(--text2)', marginTop: 4 }}>
          An organisation with no rows below measures no KPIs yet &mdash; that is a blank slate, not a
          fault, and its users simply see no KPI columns. Define them here and they appear. Nothing is
          shown to a tenant on the strength of another tenant&rsquo;s metrics.
        </div>
      </div>

      <div style={{ marginTop: 16, display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap' }}>
        <label style={{ fontSize: 13, color: 'var(--text2)' }}>Organisation</label>
        <select className="input" style={{ minWidth: 260, fontSize: 13 }}
                value={orgPick} onChange={e => { setLoading(true); setOrgPick(e.target.value) }}>
          <option value="">{(tenant?.name || 'This company') + ' (the company you are in)'}</option>
          {tenants.filter(t => t.org_id !== actingOrg).map(t => (
            <option key={t.org_id} value={t.org_id}>{t.name}</option>
          ))}
        </select>
        <span style={{ fontSize: 11, color: 'var(--text3)', fontFamily: 'monospace' }}>{orgId}</span>
        <button className="btn btn-secondary" onClick={load} disabled={loading}>Reload</button>
        <span style={{ fontSize: 12, color: 'var(--text3)' }}>
          {loading ? 'Loading…' : `${sorted.length} metric${sorted.length === 1 ? '' : 's'} defined`}
        </span>
      </div>

      {err && <div style={{ ...card, marginTop: 12, borderColor: 'var(--c-bg-fecaca)', background: 'var(--c-bg-fef2f2)', color: 'var(--c-fg-b91c1c)', fontSize: 13 }}>{err}</div>}
      {msg && <div style={{ ...card, marginTop: 12, borderColor: 'var(--c-bg-bbf7d0)', background: 'var(--c-bg-f0fdf4)', color: 'var(--c-fg-15803d)', fontSize: 13 }}>{msg}</div>}
      {/* §CORE-99 — THE owner's own example: a KPI saved here is measured from nothing until it is
          mapped to a column in the incoming data, and until 2026-12-17 the screen said so nowhere. */}
      {addedKpi ? <SetupNextSteps kind="kpi_metric" itemId={addedKpi}
        onDismiss={() => setAddedKpi('')} /> : null}

      {!loading && !ready && (
        <div style={{ ...card, marginTop: 16, borderColor: 'var(--c-bg-fed7aa)', background: 'var(--c-bg-fff7ed)', color: 'var(--c-fg-9a3412)', fontSize: 13 }}>
          <strong>Nothing can be saved here yet</strong> &mdash; this is not an organisation with no KPIs,
          it is a setting that is not switched on. <SetupNotice detail="060_carrier_kpi_metrics.sql" />
        </div>
      )}

      {!loading && ready && sorted.length === 0 && (
        <div style={{ ...card, marginTop: 16, textAlign: 'center', color: 'var(--text3)', padding: 40 }}>
          No KPIs are defined for this organisation yet. Add the first one below &mdash; its users will
          see it on their reports as soon as it exists.
        </div>
      )}

      {sorted.length > 0 && (
        <div className="table-wrapper" style={{ marginTop: 16 }}>
          <table>
            <thead>
              <tr>
                <th>Key</th><th>Label (what people read)</th>
                {/* WHERE THE NUMBER COMES FROM, and what is still missing (owner 2026-12-17,
                    §COMMCALC-136). Declaring a KPI used to end here, so a category could exist that
                    nothing could ever fill — silently, because a metric with no value reads no_data
                    and no_data is left out of the met-count rather than failing. */}
                <th>Where the figure comes from</th>
                <th style={{ textAlign: 'right' }}>Default target</th>
                <th>Per-period target column</th>
                {datedReady && <th>Scored from</th>}
                <th style={{ textAlign: 'right' }}>Order</th>
                <th>Active</th><th></th>
              </tr>
            </thead>
            <tbody>
              {sorted.map(m => (
                <tr key={m.id || m.metric_key}>
                  <td style={{ ...cell, fontFamily: 'monospace', fontSize: 12 }}>{m.metric_key}</td>
                  <td style={cell}>
                    <input className="input" defaultValue={m.label} style={{ maxWidth: 260 }}
                           onBlur={e => { const v = e.target.value.trim(); if (v && v !== m.label) save({ ...m, label: v }) }} />
                  </td>
                  <td style={cell}>
                    <SetupStepCell metric={m} mappable={mappable} feedReady={feedReady}
                                   onMap={col => save({ ...m, feed_column: col })} busy={busy} />
                  </td>
                  <td style={{ ...cell, textAlign: 'right' }}>
                    <input className="input" defaultValue={m.target_default ?? ''} style={{ width: 90, textAlign: 'right' }}
                           onBlur={e => { const v = e.target.value.trim(); if (v !== String(m.target_default ?? '')) save({ ...m, target_default: v === '' ? null : Number(v) }) }} />
                  </td>
                  <td style={{ ...cell, fontFamily: 'monospace', fontSize: 11, color: 'var(--text3)' }}>
                    {m.payout_config_col || <span style={{ fontStyle: 'italic' }}>uses the default target</span>}
                  </td>
                  {/* THE FIRST MONTH THIS KPI COUNTS. Blank = every month, including ones already
                      paid. A month typed here is stored as a period, and a month that cannot be read
                      is refused by the server rather than stored — so a KPI is never left with a start
                      nothing can compare against. */}
                  {datedReady && (
                    <td style={cell}>
                      <input className="input" defaultValue={m.effective_from ?? ''} placeholder="every month"
                             style={{ width: 130 }}
                             onBlur={e => { const v = e.target.value.trim(); if (v !== String(m.effective_from ?? '')) save({ ...m, effective_from: v }) }} />
                    </td>
                  )}
                  <td style={{ ...cell, textAlign: 'right' }}>
                    <input className="input" defaultValue={m.sort ?? ''} style={{ width: 64, textAlign: 'right' }}
                           onBlur={e => { const v = e.target.value.trim(); if (v !== String(m.sort ?? '')) save({ ...m, sort: v === '' ? null : Number(v) }) }} />
                  </td>
                  <td style={cell}>
                    <input type="checkbox" checked={m.is_active !== false}
                           onChange={e => save({ ...m, is_active: e.target.checked })} />
                  </td>
                  <td style={{ ...cell, textAlign: 'right' }}>
                    <button className="btn btn-secondary" style={{ fontSize: 12 }}
                            onClick={() => remove(m)} disabled={busy || !m.id}>Remove</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* THE PATHWAY. The owner asked that defining a KPI be possible from here, not only by running
          SQL — otherwise "hidden unless defined" just means permanently hidden. */}
      <div style={{ ...card, marginTop: 20 }}>
        <strong style={{ fontSize: 13 }}>Define a KPI for this organisation</strong>
        <div style={{ display: 'grid', gridTemplateColumns: responsiveColumns(datedReady ? '180px 1fr 140px 170px 220px' : '180px 1fr 140px 220px', narrow), gap: 12, marginTop: 10, alignItems: 'end' }}>
          <div>
            <div style={{ fontSize: 11, color: 'var(--text3)', marginBottom: 3 }}>Key (identifier)</div>
            <input className="input" value={draft.metric_key} placeholder="e.g. attach_rate"
                   onChange={e => setDraft(d => ({ ...d, metric_key: e.target.value }))} />
          </div>
          <div>
            <div style={{ fontSize: 11, color: 'var(--text3)', marginBottom: 3 }}>Label (what people read)</div>
            <input className="input" value={draft.label} placeholder="e.g. Attach Rate %"
                   onChange={e => setDraft(d => ({ ...d, label: e.target.value }))} />
          </div>
          <div>
            <div style={{ fontSize: 11, color: 'var(--text3)', marginBottom: 3 }}>Default target</div>
            <input className="input" value={String(draft.target_default ?? '')} placeholder="e.g. 65"
                   onChange={e => setDraft(d => ({ ...d, target_default: e.target.value }))} />
          </div>
          {datedReady && (
            <div>
              <div style={{ fontSize: 11, color: 'var(--text3)', marginBottom: 3 }}>Scored from (optional)</div>
              <input className="input" value={String(draft.effective_from ?? '')} placeholder="e.g. January 2027"
                     onChange={e => setDraft(d => ({ ...d, effective_from: e.target.value }))} />
            </div>
          )}
          <div>
            <button className="btn btn-primary" onClick={addDraft} disabled={busy}>Add KPI</button>
          </div>
        </div>
        {datedReady ? (
          <div style={{ fontSize: 12, color: 'var(--text3)', marginTop: 8 }}>
            <strong>Scored from</strong> is the first month a KPI counts. Leave it blank and it counts
            in every month, including months that have already been paid &mdash; commission is
            recalculated on demand, so a KPI added today would change an old month&rsquo;s score the
            next time it was recalculated. Name a month and nothing before it is touched.
          </div>
        ) : (
          <div style={{ fontSize: 12, color: 'var(--text3)', marginTop: 8 }}>
            A KPI added here counts in <strong>every</strong> month, including ones already paid. To be
            able to start a KPI from a chosen month instead, an administrator has one setup step left.{' '}
            <SetupNotice detail="1159_carrier_kpi_metric_effective_from.sql" />
          </div>
        )}
        <div style={{ fontSize: 12, color: 'var(--text3)', marginTop: 8 }}>
          The key is what reports, payout config and the incentive gate reference, so it is normalised
          to lowercase with underscores and must be unique for this organisation. The label is free
          text and can be changed at any time without touching anything that reads the key.
        </div>
      </div>
    </div>
  )
}


// ── WHERE THIS KPI'S FIGURE COMES FROM, AND WHAT IS STILL MISSING (owner 2026-12-17, §COMMCALC-136)
//
// OWNER DIRECTIVE, verbatim: *"if the system pull the trade in report then it shoudl ask teh user to
// map the new kpi added to data being pulled for the kpi so it is easy and we dont land in to the
// manual issue, if the manual option is there it is great but it does not let it enter any value,
// also for email it should give a link to set up the email import path - all new addtions should
// have a work flow assigned to"*.
//
// WHAT THIS CELL IS. The answer to "is this KPI finished", in one sentence, with the place to finish
// it. MEASURED, house org, 2026-12-17 16:42:35Z: a Trade-Ins KPI was declared here and filled nothing
// — the key the screen produced (`trade_in`, normalised from what was typed) is not the key the feed
// map carries, so no column matched, every rep read `no_data`, and because no_data is excluded from
// the met-count rather than failing, nothing anywhere complained. This cell makes that state
// impossible to miss and, where the report carries a suitable figure, fixable in one click.
//
// THE PICKER OFFERS THE BACKEND'S OWN CATALOG, so it can never name a column the read does not
// return, and it never offers an identity column (`rep_name` says WHICH person; a KPI mapped to it
// would score a name). The verdict itself is `kpiSetupStep`, shared and unit-tested, because the
// same question is asked on the KPI Metrics page and two answers would drift.
function SetupStepCell({ metric, mappable, feedReady, onMap, busy }: {
  metric: Metric
  mappable: MappableColumn[]
  feedReady: boolean
  onMap: (col: string) => void
  busy: boolean
}) {
  const step = kpiSetupStep(metric, mappable)
  const colour = step.state === 'fed' ? 'var(--text3)'
    : step.blocking ? 'var(--amber)' : 'var(--text2)'
  // Grouped by which report publishes the figure, in the catalog's own order, so a person picking
  // for a per-person KPI is not offered a store total by accident.
  const grains: { id: string; label: string }[] = [
    { id: 'rep', label: 'Per-person report' }, { id: 'store', label: 'Per-store report' },
  ]
  return (
    <div style={{ maxWidth: 300 }}>
      <div style={{ fontSize: 11.5, color: colour, lineHeight: 1.35 }}>{step.text}</div>
      {step.href && step.linkText && (
        <a href={step.href} style={{ fontSize: 11, color: 'var(--accent)' }}>{step.linkText} →</a>
      )}
      {/* The fix, inline, for the one state a mapping can fix. Offered when the KPI has no source and
          when a stale mapping must be repointed — not when something already fills it, where a picker
          would invite somebody to break a working KPI. */}
      {(step.state === 'needs_source' || step.state === 'mapping_unknown') && (
        feedReady ? (
          <select className="input" style={{ fontSize: 11, marginTop: 4, maxWidth: 290 }} disabled={busy}
                  value={metric.feed_column || ''} onChange={e => onMap(e.target.value)}>
            <option value="">Map to a figure on the imported report…</option>
            {grains.map(g => {
              const opts = mappable.filter(c => c.grain === g.id)
              if (opts.length === 0) return null
              return (
                <optgroup key={g.id} label={g.label}>
                  {opts.map(c => (
                    <option key={g.id + ':' + c.key} value={c.key}>
                      {c.label}{c.kind === 'rate' ? ' (%)' : ''}
                    </option>
                  ))}
                </optgroup>
              )
            })}
          </select>
        ) : (
          // SAY WHAT IS MISSING, never show a control that cannot save. The sentence names no
          // database internals: which migration to run is an administrator's business, not a
          // tenant's, and the API boundary already decides who hears that detail.
          <div style={{ fontSize: 11, color: 'var(--text3)', marginTop: 3 }}>
            Mapping a KPI to a report figure needs one setup step on this company before it can be
            saved here.
          </div>
        )
      )}
    </div>
  )
}
