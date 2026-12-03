'use client'
import { useState, useEffect } from 'react'
import { api, ORG_ID } from '@/lib/client'
import { usePeriod } from '@/lib/period-context'
import { SETUP_NOTICE } from '@/lib/setupNotice'
import { useTargetAxis, declaredCats } from '@/lib/target-axis'
import { rowStripe } from '@/lib/surface'
import GoalTypesLink from '@/components/commcalc/GoalTypesLink'

interface TargetRow {
  store_code: string
  address?: string
  market?: string
  // storeops.stores.is_active. NULLABLE — the universal convention here is `!== false` (NULL/absent
  // means active), never `=== true`, which would mislabel every store whose flag was never set.
  is_active?: boolean
  activations_monthly: number
  upgrades_monthly: number
  accessories_monthly: number
  byod_pct: number | null
  notes?: string | null
  // DECLARED-CATEGORY TARGETS, keyed by metric_key. They live in commcalc.target_line rows rather
  // than columns (mig 1074), because a tenant that sells drop-offs cannot be given a schema change
  // — RULE TWO. Loaded from the targets GET and saved by `PUT /targets/{period}/lines`.
  lines?: Record<string, number>
  // FINANCING (owner directive 2026-08-04: "assignable target for each store in target area").
  // Held on its OWN row in commcalc.financing_target and saved by its own endpoint, so this column can
  // never break the save of the four targets that were already here.
  financing_units?: number
  _financingReady?: boolean
  _seeded?: boolean
  _seed_basis?: Record<string, string>   // per-category: 'stretch' | 'carry' | 'new'
  _prior_period?: string
}

export default function TargetSettingsPage() {
  const { period } = usePeriod()
  // THE DECLARED HALF OF THE AXIS. Every category the admin added on Settings → Count Fields gets a
  // column here, so the page named "Target Settings" can actually set a target for the thing the
  // business sells. Empty for a tenant that declared nothing, which is why this page is unchanged
  // for every existing tenant.
  const { cats: axisCats, failed: axisFailed } = useTargetAxis(period)
  const declared = declaredCats(axisCats)
  // Active-carrier lens: name financing vendors generically for a dual-carrier tenant.
  const [rows, setRows] = useState<TargetRow[]>([])
  const [byodDefault, setByodDefault] = useState(35)
  // THE ROLL-FORWARD RULE IS ASKED, NOT SPELLED HERE (index §COMMCALC-84). This page used to say
  // "+10% (stretch)" in two places, which was a second copy of a rate that is now DECLARED per
  // tenant — and, after the 2026-11-25 change, a wrong description of the basis too (the stretch is
  // off what the store ACHIEVED, not off the goal it was set). The server sends the rule in force.
  const [rollPolicy, setRollPolicy] = useState<{ stretch_basis?: string, stretch_factor?: number } | null>(null)
  // "+10%" from a factor of 1.1, without inventing a rate when the server has not said.
  const stretchPct = rollPolicy?.stretch_factor != null
    ? `+${Math.round((Number(rollPolicy.stretch_factor) - 1) * 1000) / 10}%` : null
  const stretchOf = rollPolicy?.stretch_basis === 'target' ? 'the goal it was set' : 'what it achieved'
  const [loading, setLoading] = useState(true)
  const [savingCode, setSavingCode] = useState<string | null>(null)
  const [savedCode, setSavedCode] = useState<string | null>(null)
  const [search, setSearch] = useState('')
  const [market, setMarket] = useState('')
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [bulk, setBulk] = useState<any>({ activations_monthly: '', upgrades_monthly: '', accessories_monthly: '', byod_pct: '', financing_units: '' })
  const [savingAll, setSavingAll] = useState(false)
  const [bulkMsg, setBulkMsg] = useState('')
  const [rolling, setRolling] = useState(false)
  const [rollMsg, setRollMsg] = useState('')
  // Disabled stores are OFF this page by default (owner 2026-08-06). A store that already has a saved
  // target for the month still shows — flagged "(inactive)" — so a past month is never rewritten.
  const [showInactive, setShowInactive] = useState(false)

  useEffect(() => { load() }, [period, showInactive])

  async function load() {
    setLoading(true)
    try {
      const inc = showInactive ? '&include_inactive=1' : ''
      const d = await api(`/api/v1/commcalc/targets/${encodeURIComponent(period)}?org_id=${ORG_ID}${inc}`)
      // The financing target lives in its own table (migration 272). Fetched alongside and merged in;
      // if that migration has not been run the column simply renders as unavailable.
      const finByCode: Record<string, number> = {}
      let finReady = false
      try {
        const f = await api(`/api/v1/commcalc/financing/targets/${encodeURIComponent(period)}?org_id=${ORG_ID}${inc}`)
        finReady = !!f?.ready
        for (const t of (f?.targets || [])) finByCode[String(t.store_code).toUpperCase()] = Number(t.target_units) || 0
      } catch { finReady = false }
      setRows((d.targets || []).map((r: TargetRow) => ({
        ...r,
        financing_units: finByCode[String(r.store_code).toUpperCase()] ?? 0,
        _financingReady: finReady,
      })))
      setByodDefault(d.byod_pct_default ?? 35)
      setRollPolicy(d.rollforward_policy ?? null)
    } catch (e) { console.error(e) }
    setLoading(false)
  }

  function update(code: string, field: keyof TargetRow, value: number | string) {
    setRows(rs => rs.map(r => r.store_code === code ? { ...r, [field]: value } : r))
  }

  // A declared category's target lives on the row's `lines` map rather than in a column, so it gets
  // its own setter instead of `update`'s `keyof TargetRow` field name.
  function updateLine(code: string, key: string, value: number | '') {
    setRows(rs => rs.map(r => r.store_code === code
      ? { ...r, lines: { ...(r.lines || {}), [key]: (value === '' ? 0 : value) } }
      : r))
  }

  async function putTarget(row: TargetRow) {
    await api(`/api/v1/commcalc/targets/${encodeURIComponent(period)}?org_id=${ORG_ID}`, {
      method: 'PUT',
      body: JSON.stringify({
        store_code: row.store_code,
        activations_monthly: Number(row.activations_monthly) || 0,
        upgrades_monthly: Number(row.upgrades_monthly) || 0,
        accessories_monthly: Number(row.accessories_monthly) || 0,
        byod_pct: row.byod_pct === null || row.byod_pct === undefined || (row.byod_pct as any) === '' ? null : Number(row.byod_pct),
        notes: row.notes || null,
        // no updated_by: the server stamps the signed-in user (or NULL) — never the sentinel 'web' (index §19.34)
      }),
    })
  }

  // Saved separately from the four legacy targets, on purpose: a failure here must never lose the
  // activation/upgrade/accessory numbers the user just typed.
  async function putFinancing(row: TargetRow) {
    if (!row._financingReady) return
    await api(`/api/v1/commcalc/financing/targets/${encodeURIComponent(period)}?org_id=${ORG_ID}`, {
      method: 'PUT',
      body: JSON.stringify({
        store_code: row.store_code,
        target_units: Number(row.financing_units) || 0,
      }),
    })
  }

  // The declared categories for one store, on the route that owns them. Same permission and store
  // span as putTarget — it is literally the same backend gate — so this adds a write, not an access
  // path. A store with nothing declared makes no call at all.
  async function putLines(row: TargetRow) {
    if (!declared.length) return
    const lines: Record<string, number> = {}
    for (const c of declared) lines[c.key] = Number((row.lines || {})[c.key]) || 0
    await api(`/api/v1/commcalc/targets/${encodeURIComponent(period)}/lines?org_id=${ORG_ID}`, {
      method: 'PUT',
      body: JSON.stringify({ store_code: row.store_code, lines, grain: 'month' }),
    })
  }

  async function save(row: TargetRow) {
    setSavingCode(row.store_code)
    try {
      await putTarget(row)
      await putLines(row)
      await putFinancing(row)
      setRows(rs => rs.map(r => r.store_code === row.store_code ? { ...r, _seeded: false } : r))
      setSavedCode(row.store_code)
      setTimeout(() => setSavedCode(null), 3000)
    } catch (e: any) { alert(e.message) }
    setSavingCode(null)
  }

  // Persist the month-over-month carry-forward for this period: prior target carried forward, or
  // stretched where last month's target was hit — at THIS TENANT'S declared rate and basis, which
  // the server decides (index §COMMCALC-84), not a rate spelled here. overwrite=false → only fills
  // stores with no row yet.
  async function rollForward(overwrite: boolean) {
    if (overwrite && !confirm('Overwrite EVERY store for this month with last month’s carry-forward — including targets you edited by hand?')) return
    setRolling(true); setRollMsg('')
    try {
      const d = await api(`/api/v1/commcalc/targets/${encodeURIComponent(period)}/roll-forward?org_id=${ORG_ID}`, {
        method: 'POST', body: JSON.stringify({ overwrite }),
      })
      setRollMsg(`Rolled forward from ${d.prior_period}: saved ${d.written} store(s)${d.skipped ? `, skipped ${d.skipped}` : ''}.`)
      await load()
    } catch (e: any) { setRollMsg(e.message || 'Roll-forward failed') }
    setRolling(false)
  }

  function toggleSel(code: string) {
    setSelected(s => { const n = new Set(s); if (n.has(code)) n.delete(code); else n.add(code); return n })
  }
  function selectAllFiltered(on: boolean, codes: string[]) {
    setSelected(on ? new Set(codes) : new Set())
  }
  // Apply the common values (only the filled fields) to the chosen stores.
  function applyBulk(codes: string[]) {
    const targets = selected.size ? selected : new Set(codes)  // none selected → all filtered
    setRows(rs => rs.map(r => {
      if (!targets.has(r.store_code)) return r
      const u: any = { ...r }
      if (bulk.activations_monthly !== '') u.activations_monthly = Number(bulk.activations_monthly) || 0
      if (bulk.upgrades_monthly !== '') u.upgrades_monthly = Number(bulk.upgrades_monthly) || 0
      if (bulk.accessories_monthly !== '') u.accessories_monthly = Number(bulk.accessories_monthly) || 0
      if (bulk.byod_pct !== '') u.byod_pct = Number(bulk.byod_pct) || 0
      if (bulk.financing_units !== '') u.financing_units = Number(bulk.financing_units) || 0
      return u
    }))
    setBulkMsg(`Applied to ${targets.size} store(s). Review, then "Save selected".`)
  }
  async function saveSelected(codes: string[]) {
    const targetCodes = selected.size ? selected : new Set(codes)
    const toSave = rows.filter(r => targetCodes.has(r.store_code))
    if (!toSave.length) { setBulkMsg('No stores selected.'); return }
    setSavingAll(true); setBulkMsg('Saving…')
    let ok = 0, fail = 0
    // putLines IS CALLED HERE TOO (owner report 2026-11-14). The single-row Save wrote the declared
    // categories and this path did not, so the same number saved one way and vanished the other —
    // two save paths for one row, one of them writing a subset.
    for (const row of toSave) { try { await putTarget(row); await putLines(row); await putFinancing(row); ok++ } catch { fail++ } }
    setRows(rs => rs.map(r => targetCodes.has(r.store_code) ? { ...r, _seeded: false } : r))
    setSavingAll(false)
    setBulkMsg(`Saved ${ok} store(s)${fail ? ` · ${fail} failed` : ''}.`)
  }

  function byodCount(r: TargetRow): number {
    const pct = (r.byod_pct === null || r.byod_pct === undefined) ? byodDefault : Number(r.byod_pct)
    return Math.round((Number(r.activations_monthly) || 0) * pct / 100)
  }

  const th: React.CSSProperties = { textAlign: 'left', padding: '10px 14px', fontSize: 11, fontWeight: 600, color: 'var(--text2)', textTransform: 'uppercase', letterSpacing: '0.05em' }
  const td: React.CSSProperties = { padding: '8px 14px', fontSize: 13 }

  const markets = Array.from(new Set(rows.map(r => r.market).filter(Boolean))).sort() as string[]
  const filtered = rows.filter(r => (!market || r.market === market) &&
    (!search || `${r.address || ''} ${r.store_code} ${r.market || ''}`.toLowerCase().includes(search.toLowerCase())))
  const filteredCodes = filtered.map(r => r.store_code)

  return (
    <div>
      <div style={{ marginBottom: 24 }}>
        <h1 style={{ fontSize: 22, fontWeight: 700, margin: 0 }}>Target Settings</h1>
        <p className="pg-note" style={{ color: 'var(--text2)', fontSize: 14, margin: '4px 0 0' }}>
          {period} · Monthly targets per store. Set at the start of the month — the engine reverse-calculates
          per-day and per-rep targets from the StoreOps schedule.
        </p>
        <GoalTypesLink note="Missing a category you sell? The columns here are what this business declares." />
      </div>

      {/* A FAILED READ IS NOT AN ANSWER (§CORE-44). Without this line the page silently offers the
          four built-in categories and looks complete, which is how every declared category stayed
          un-targetable without anyone being told. */}
      {axisFailed && (
        <div className="card" style={{ padding: '10px 16px', marginBottom: 16, fontSize: 13, borderColor: 'var(--c-bg-bfdbfe)' }}>
          ⚠ <strong>Only the built-in categories are shown.</strong> The list of categories this
          business counts could not be loaded, so anything else you count has no column here yet.
          Reload the page; if it keeps saying this, the server could not be reached.
        </div>
      )}

      <div style={{ background: 'var(--c-bg-eff6ff)', border: '1px solid var(--c-bg-bfdbfe)', borderRadius: 10, padding: '10px 16px', marginBottom: 20, fontSize: 13, color: 'var(--c-fg-1e40af)' }}>
        💡 <strong>Activations</strong> = premium + BYOD acts (count). <strong>Upgrades</strong> = upgrade acts (count).
        <strong> Accessories</strong> = monthly GP ($, seeded from the store&apos;s StoreOps monthly target).
        <strong> BYOD %</strong> = share of activations expected to be BYOD (blank = KPI default {byodDefault}%).
        <strong> Financing</strong> = financed units per month (any vendor you map) — this is
        what the <a href="/commcalc/financing" style={{ textDecoration: 'underline' }}>Financing report</a>
        {' '}measures attainment against, monthly.
      </div>

      {/* Month-over-month carry-forward */}
      <div className="card" style={{ padding: '12px 16px', marginBottom: 16, display: 'flex', gap: 12, alignItems: 'center', flexWrap: 'wrap' }}>
        <div style={{ flex: 1, minWidth: 260, fontSize: 13, color: 'var(--text2)' }}>
          🔁 <strong>Carry forward month over month.</strong> Stores without a target for {period} are pre-filled from
          last month — a category the store <strong>hit</strong> becomes{' '}
          {stretchPct
            ? <><strong>{stretchPct} of {stretchOf}</strong></>
            : <strong>a stretch on what it achieved</strong>}, one it missed
          carries the same number forward. Click below to save these for all stores.
        </div>
        <button className="btn btn-primary" onClick={() => rollForward(false)} disabled={rolling}>
          {rolling ? 'Rolling…' : '🔁 Roll forward from last month'}
        </button>
        <button className="btn" onClick={() => rollForward(true)} disabled={rolling} title="Overwrites every store, including hand-edited targets">
          Overwrite all
        </button>
        {rollMsg && <span style={{ fontSize: 12, color: 'var(--text2)', flexBasis: '100%' }}>{rollMsg}</span>}
      </div>

      {/* Store filter + bulk apply */}
      {!loading && rows.length > 0 && (
        <div className="card" style={{ padding: 14, marginBottom: 16 }}>
          <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap', marginBottom: 10 }}>
            <span style={{ fontSize: 13, fontWeight: 600 }}>Filter:</span>
            <select className="input" value={market} onChange={e => setMarket(e.target.value)}>
              <option value="">All markets</option>
              {markets.map(m => <option key={m} value={m}>{m}</option>)}
            </select>
            <input className="input" placeholder="Search store…" value={search} onChange={e => setSearch(e.target.value)} style={{ width: 200 }} />
            <label style={{ fontSize: 12, color: 'var(--text2)', display: 'flex', alignItems: 'center', gap: 5 }}
              title="Closed stores are hidden so they never get a target set or carried into next month. Tick to see them.">
              <input type="checkbox" checked={showInactive} onChange={e => setShowInactive(e.target.checked)} />
              Show closed stores
            </label>
            <span style={{ fontSize: 12, color: 'var(--text3)' }}>{filtered.length} shown · {selected.size} selected</span>
          </div>
          <div style={{ borderTop: '1px solid var(--border)', paddingTop: 10, display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap' }}>
            <span style={{ fontSize: 13, fontWeight: 600 }}>Set common target →</span>
            <input className="input" type="number" placeholder="Acts/mo" value={bulk.activations_monthly} onChange={e => setBulk({ ...bulk, activations_monthly: e.target.value })} style={{ width: 90 }} />
            <input className="input" type="number" placeholder="Upg/mo" value={bulk.upgrades_monthly} onChange={e => setBulk({ ...bulk, upgrades_monthly: e.target.value })} style={{ width: 90 }} />
            <input className="input" type="number" placeholder="Acc $/mo" value={bulk.accessories_monthly} onChange={e => setBulk({ ...bulk, accessories_monthly: e.target.value })} style={{ width: 100 }} />
            <input className="input" type="number" placeholder="BYOD %" value={bulk.byod_pct} onChange={e => setBulk({ ...bulk, byod_pct: e.target.value })} style={{ width: 80 }} />
            <input className="input" type="number" placeholder="Financing/mo" value={bulk.financing_units} onChange={e => setBulk({ ...bulk, financing_units: e.target.value })} style={{ width: 110 }} />
            <button className="btn" onClick={() => applyBulk(filteredCodes)}>Apply to {selected.size || filtered.length}</button>
            <button className="btn btn-primary" onClick={() => saveSelected(filteredCodes)} disabled={savingAll}>{savingAll ? 'Saving…' : `💾 Save ${selected.size || filtered.length}`}</button>
            {bulkMsg && <span style={{ fontSize: 12, color: 'var(--text2)' }}>{bulkMsg}</span>}
          </div>
          <div style={{ fontSize: 11, color: 'var(--text3)', marginTop: 6 }}>Only filled boxes are applied. With none checked, Apply/Save hit all {filtered.length} filtered stores.</div>
        </div>
      )}

      {loading ? (
        <div style={{ textAlign: 'center', padding: 40, color: 'var(--text3)' }}>Loading…</div>
      ) : rows.length === 0 ? (
        <div className="card" style={{ textAlign: 'center', padding: 40, color: 'var(--text3)' }}>
          No stores found. Add stores in StoreOps first.
        </div>
      ) : (
        <div className="card" style={{ padding: 0, overflowX: 'auto' }}>
          <table style={{ width: '100%', borderCollapse: 'collapse', minWidth: 880 }}>
            <thead>
              <tr style={{ borderBottom: '1px solid var(--border)', background: 'var(--surface2)' }}>
                <th style={th}><input type="checkbox" checked={filtered.length > 0 && filtered.every(r => selected.has(r.store_code))} onChange={e => selectAllFiltered(e.target.checked, filteredCodes)} /></th>
                {['Store', 'Activations /mo', 'Upgrades /mo', 'Accessories $/mo', 'BYOD %', 'BYOD target',
                  // The admin's own label for each declared category, with its unit, inserted
                  // before Financing so the four built-ins keep the positions people know.
                  ...declared.map(c => `${c.label} ${c.unit === 'dollars' ? '$/mo' : '/mo'}`),
                  'Financing /mo', ''].map(h => (
                  <th key={h} style={th}>{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {filtered.map((r, i) => (
                <tr key={r.store_code} style={{ borderBottom: '1px solid var(--border)', background: rowStripe(i) }}>
                  <td style={td}><input type="checkbox" checked={selected.has(r.store_code)} onChange={() => toggleSel(r.store_code)} /></td>
                  <td style={td}>
                    <div style={{ fontWeight: 600 }}>{r.address || r.store_code}</div>
                    <div style={{ fontSize: 11, color: 'var(--text3)' }}>
                      {r.store_code}{r.market ? ` · ${r.market}` : ''}
                      {r.is_active === false && (
                        <span style={{ color: 'var(--c-fg-b91c1c)', marginLeft: 6, fontWeight: 600 }}
                          title="This store is switched off in StoreOps. Its past targets are kept so old months still read correctly, but it is not given a new target and is not carried into next month.">
                          · closed store
                        </span>
                      )}
                      {r._seeded && <span style={{ color: 'var(--c-fg-b45309)', marginLeft: 6 }}>· not yet saved</span>}
                      {r._seeded && r._seed_basis && (
                        Object.values(r._seed_basis).includes('stretch')
                          ? <span style={{ color: 'var(--green)', marginLeft: 6 }}>· 🔼 {stretchPct ? `${stretchPct} stretch` : 'stretch'} (hit {r._prior_period})</span>
                          : Object.values(r._seed_basis).includes('carry')
                            ? <span style={{ color: 'var(--text3)', marginLeft: 6 }}>· ↔ carried from {r._prior_period}</span>
                            : null
                      )}
                    </div>
                  </td>
                  <td style={td}>
                    <input className="input" type="number" min="0" style={{ width: 90 }}
                      value={r.activations_monthly ?? 0}
                      onChange={e => update(r.store_code, 'activations_monthly', parseFloat(e.target.value) || 0)} />
                  </td>
                  <td style={td}>
                    <input className="input" type="number" min="0" style={{ width: 90 }}
                      value={r.upgrades_monthly ?? 0}
                      onChange={e => update(r.store_code, 'upgrades_monthly', parseFloat(e.target.value) || 0)} />
                  </td>
                  <td style={td}>
                    <input className="input" type="number" min="0" step="0.01" style={{ width: 110 }}
                      value={r.accessories_monthly ?? 0}
                      onChange={e => update(r.store_code, 'accessories_monthly', parseFloat(e.target.value) || 0)} />
                  </td>
                  <td style={td}>
                    <input className="input" type="number" min="0" max="100" style={{ width: 70 }}
                      placeholder={String(byodDefault)}
                      value={r.byod_pct ?? ''}
                      onChange={e => update(r.store_code, 'byod_pct', e.target.value === '' ? ('' as any) : (parseFloat(e.target.value) || 0))} />
                  </td>
                  <td style={{ ...td, color: 'var(--text2)' }}>{byodCount(r)} acts</td>
                  {/* One cell per DECLARED category. Blank means no target, which is not the same
                      thing as a target of zero — so an untouched field is left blank rather than
                      being shown (and saved) as 0. */}
                  {declared.map(c => (
                    <td key={c.key} style={td}>
                      <input className="input" type="number" min="0"
                        step={c.unit === 'dollars' ? '0.01' : '1'}
                        style={{ width: c.unit === 'dollars' ? 110 : 90 }}
                        aria-label={`${r.address || r.store_code} — ${c.label}`}
                        value={(r.lines || {})[c.key] ?? ''}
                        onChange={e => updateLine(r.store_code, c.key,
                          e.target.value === '' ? '' : (parseFloat(e.target.value) || 0))} />
                    </td>
                  ))}
                  <td style={td}>
                    {r._financingReady === false ? (
                      <span style={{ fontSize: 11, color: 'var(--text3)' }} title={SETUP_NOTICE}>—</span>
                    ) : (
                      <input className="input" type="number" min="0" style={{ width: 90 }}
                        value={r.financing_units ?? 0}
                        onChange={e => update(r.store_code, 'financing_units', parseFloat(e.target.value) || 0)} />
                    )}
                  </td>
                  <td style={td}>
                    <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                      <button className="btn btn-primary" style={{ fontSize: 12, padding: '4px 12px' }}
                        onClick={() => save(r)} disabled={savingCode === r.store_code}>
                        {savingCode === r.store_code ? '…' : 'Save'}
                      </button>
                      {savedCode === r.store_code && <span style={{ color: 'var(--green)', fontSize: 12 }}>✅</span>}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
