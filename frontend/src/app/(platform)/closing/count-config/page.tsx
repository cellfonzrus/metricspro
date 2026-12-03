'use client'
import { useState, useEffect, useCallback } from 'react'
import Link from 'next/link'
import { api } from '@/lib/client'
import { usePosTerm } from '@/lib/report-labels'

// Configurable closing-sheet activation-count fields (mig 501): choose the standard 3 fields
// (Upgrades / New Lines / Postpaid) OR define your own, mirroring /closing/tender-config (mig 111).
// Empty config → the app falls back to the built-in 3, so nothing changes until a tenant opts in.
// recon_class only buckets the count-mismatch FLAG shown on the DM verify view + the recon sheet —
// it never touches the cash/credit close gate (block/flag), which is a separate money-recon path.
const sel: React.CSSProperties = { padding: '6px 8px', borderRadius: 6, border: '1px solid var(--border)', fontSize: 13, background: 'var(--surface)' }
const cell: React.CSSProperties = { padding: '6px 8px', borderTop: '1px solid var(--border)', fontSize: 13 }
const reconClasses = (pos: string) => [
  ['activation', 'Activation (New/Postpaid)'],
  ['upgrade', 'Upgrade'],
  ['other', `Other (not compared to ${pos})`],
]

// is_active (index §29.9): a switched-off count stays listed here (so it can come back) but is gone from the
// closing form, the DM verify view and every recon.
// mig 1072: a category also declares HOW it is measured, WHO declares it and what a unit is worth.
// Those three facts are what let it be paid on — the incentive-rule editor reads this same registry
// through /closing/metric-catalog rather than carrying a category list of its own.
type Def = {
  field_key: string; label: string; recon_class: string; is_active: boolean; is_standard?: boolean
  value_kind: string; declared_by: string; unit_price: string; in_revenue: boolean | null
  // mig 1102 — what in the sales feed should agree with this category, so what the rep declares can
  // be checked against what the system captured (/closing/declared-vs-captured, index §CLOSING-02).
  feed_counterpart: string
  // mig 1144 — WHAT MEASURES THIS GOAL when the answer is not a rep typing it in. Blank is the
  // ordinary case and means the rep declares it, exactly as before. The choices come from the
  // server (`commcalc/goal_measure.measure_options`), never a list kept here.
  goal_measure: string
}
type RawDef = Partial<Def> & { field_key: string }
type ConfigResp = { defs?: RawDef[]; all_defs?: RawDef[]; standard?: RawDef[] }
// The vocabularies come from the server (closing/metric_catalog.py), never a copy kept here.
type Counterpart = { value: string; label: string }
type CatalogResp = {
  value_kinds?: string[]; declared_by?: string[]; counterpart_options?: Counterpart[]
  goal_measure_options?: Counterpart[]
}
const KIND_LABEL: Record<string, string> = {
  count: 'Count — a tally (drop-offs)',
  amount: 'Amount — a dollar figure (printing sales)',
  both: 'Both — a tally that carries its own dollars',
}
const WHO_LABEL: Record<string, string> = {
  store: 'The store — one figure for the day',
  employee: 'Each employee — a line per person',
}
const errText = (e: unknown) => (e instanceof Error ? e.message : String(e))

function slug(s: string) { return (s || '').toLowerCase().trim().replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, '') }

export default function CountConfigPage() {
  const { pos } = usePosTerm()   // the tenant's POS name in copy (lib/report-labels.ts)
  const RECON_CLASSES = reconClasses(pos)
  const [defs, setDefs] = useState<Def[]>([])
  const [valueKinds, setValueKinds] = useState<string[]>([])
  const [declaredBy, setDeclaredBy] = useState<string[]>([])
  const [counterparts, setCounterparts] = useState<Counterpart[]>([])
  const [measures, setMeasures] = useState<Counterpart[]>([])
  const [msg, setMsg] = useState('')
  const [busy, setBusy] = useState(false)

  const load = useCallback(() => {
    api('/api/v1/closing/count-config').then((d: ConfigResp | null) => {
      const saved = d?.all_defs?.length ? d.all_defs : d?.defs   // the editor sees switched-off counts too
      const dfs: Def[] = (saved?.length ? saved : d?.standard || []).map((x: RawDef) => ({
        field_key: x.field_key, label: x.label || x.field_key, recon_class: x.recon_class || 'other',
        is_active: x.is_active !== false, is_standard: !!x.is_standard,
        value_kind: (x as { value_kind?: string }).value_kind || 'count',
        declared_by: (x as { declared_by?: string }).declared_by || 'store',
        unit_price: (x as { unit_price?: number | null }).unit_price == null
          ? '' : String((x as { unit_price?: number }).unit_price),
        in_revenue: (x as { in_revenue?: boolean | null }).in_revenue ?? null,
        feed_counterpart: (x as { feed_counterpart?: string | null }).feed_counterpart || '',
        goal_measure: (x as { goal_measure?: string | null }).goal_measure || '',
      }))
      setDefs(dfs)
    }).catch((e: unknown) => setMsg('❌ ' + errText(e)))
    api('/api/v1/closing/metric-catalog?include_inactive=1').then((d: CatalogResp | null) => {
      setValueKinds(d?.value_kinds || [])
      setDeclaredBy(d?.declared_by || [])
      // Offered by the server from the tenant's own registries — never a list kept here.
      setCounterparts(d?.counterpart_options || [])
      setMeasures(d?.goal_measure_options || [])
    }).catch(() => { /* pre-migration: the selects fall back to what is already on the row */ })
  }, [])
  useEffect(() => { load() }, [load])

  const setDef = (i: number, patch: Partial<Def>) => setDefs(ds => ds.map((d, j) => j === i ? { ...d, ...patch } : d))
  const addDef = () => setDefs(ds => [...ds, {
    field_key: '', label: '', recon_class: 'other', is_active: true,
    value_kind: 'count', declared_by: 'store', unit_price: '', in_revenue: null,
    feed_counterpart: '', goal_measure: '',
  }])
  const delDef = (i: number) => setDefs(ds => ds.filter((_, j) => j !== i))
  const move = (i: number, dir: -1 | 1) => setDefs(ds => {
    const j = i + dir; if (j < 0 || j >= ds.length) return ds
    const n = [...ds];[n[i], n[j]] = [n[j], n[i]]; return n
  })

  async function seedStandard() {
    setBusy(true)
    try { await api('/api/v1/closing/count-config/seed-standard', { method: 'POST' }); load(); setMsg('✅ Seeded the 3 standard count fields.') }
    catch (e: unknown) { setMsg('❌ ' + errText(e)) }
    setBusy(false)
  }

  async function saveAll() {
    const cleanDefs = defs.map((d, i) => ({
      ...d, field_key: d.field_key || slug(d.label), sort_order: i,
      unit_price: d.unit_price === '' ? null : Number(d.unit_price),
      feed_counterpart: d.feed_counterpart || null,
      goal_measure: d.goal_measure || null,
    })).filter(d => d.field_key)
    setBusy(true)
    try {
      const r = (await api('/api/v1/closing/count-config', { method: 'PUT', body: JSON.stringify({ defs: cleanDefs }) })) as { defs?: number } | null
      setMsg(`✅ Saved ${r?.defs ?? cleanDefs.length} count field(s).`); load()
    } catch (e: unknown) { setMsg('❌ ' + errText(e)) }
    setBusy(false)
  }

  return (
    <div>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', flexWrap: 'wrap', gap: 8, marginBottom: 6 }}>
        <div>
          <h1 style={{ fontSize: 22, fontWeight: 700, margin: 0 }}>🎯 Goal &amp; Count-Field Types</h1>
          <p className="pg-note" style={{ color: 'var(--text2)', fontSize: 14, margin: '4px 0 0' }}>
            Define the activation-count fields on your daily closing sheet — the built-in 3 (Upgrades / New Lines / Postpaid), or your own.
            Recon class drives which {pos} count (activations vs upgrades) a field is compared against; it&apos;s a flag only, never part of the cash/credit close gate.
            Leave it unconfigured to use the built-in 3.
          </p>
          <p className="pg-note" style={{ color: 'var(--text2)', fontSize: 13, margin: '6px 0 0' }}>
            Whatever you add here becomes available to pay on AND to set a goal for. Say how it is
            measured, who declares it and what a unit is worth, and it shows up on the closing sheet,
            in the{' '}
            <Link href="/commcalc/incentive-rules" style={{ textDecoration: 'underline' }}>incentive rules</Link>,
            on{' '}
            <Link href="/commcalc/targets/settings" style={{ textDecoration: 'underline' }}>Target Settings</Link>{' '}
            and on{' '}
            <Link href="/commcalc/targets" style={{ textDecoration: 'underline' }}>Targets &amp; Coaching</Link>{' '}
            with no further setup.
          </p>
          <p className="pg-note" style={{ color: 'var(--text2)', fontSize: 13, margin: '6px 0 0' }}>
            <strong>A goal nobody has to type in.</strong> Set <em>Measured by</em> and we count it
            from your own sales feed — pick <em>Tablets</em> and every tablet sale is counted against
            the goal, with nothing for a rep to enter at closing. Leave it blank and the figure is
            whatever the rep declares, exactly as before.
          </p>
        </div>
        <Link href="/closing" className="btn btn-secondary" style={{ fontSize: 13 }}>← Dashboard</Link>
      </div>

      <div style={{ position: 'sticky', top: 0, zIndex: 5, background: 'var(--bg)', padding: '10px 0', display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap', borderBottom: '1px solid var(--border)' }}>
        <button className="btn btn-primary" disabled={busy} style={{ fontSize: 13 }} onClick={saveAll}>💾 Save configuration</button>
        <button className="btn btn-secondary" disabled={busy} style={{ fontSize: 13 }} onClick={seedStandard}>Reset to standard 3</button>
        {msg && <span style={{ fontSize: 13 }}>{msg}</span>}
      </div>

      <div className="card table-wrapper" style={{ marginTop: 16, padding: 0 }}>
        <table style={{ width: '100%', borderCollapse: 'collapse' }}>
          <thead><tr style={{ background: 'var(--surface2)' }}>
            {['', 'Active', 'Label (on the sheet)', 'Key', 'Measured in', 'Measured by', 'Declared by', '$ per unit', 'Counts as revenue', 'Check against', 'Recon class', ''].map(h =>
              <th key={h} style={{ textAlign: 'left', padding: '8px', fontSize: 11, fontWeight: 600, color: 'var(--text2)' }}>{h}</th>)}
          </tr></thead>
          <tbody>
            {defs.map((d, i) => (
              <tr key={i}>
                <td style={{ ...cell, whiteSpace: 'nowrap' }}>
                  <button className="btn btn-secondary" style={{ fontSize: 11, padding: '1px 6px' }} onClick={() => move(i, -1)}>↑</button>
                  <button className="btn btn-secondary" style={{ fontSize: 11, padding: '1px 6px', marginLeft: 2 }} onClick={() => move(i, 1)}>↓</button>
                </td>
                <td style={cell}><input type="checkbox" checked={d.is_active} title="Untick to switch this count off — it disappears from the closing form and every reconciliation"
                  onChange={e => setDef(i, { is_active: e.target.checked })} /></td>
                <td style={{ ...cell, opacity: d.is_active ? 1 : 0.55 }}><input style={{ ...sel, width: '100%' }} value={d.label} placeholder="e.g. Port-In" onChange={e => setDef(i, { label: e.target.value })} />
                  {!d.is_active && <div style={{ fontSize: 10, color: 'var(--text3)' }}>switched off — not shown anywhere</div>}</td>
                <td style={cell}><input style={{ ...sel, width: 150 }} value={d.field_key} placeholder={slug(d.label) || 'auto'} disabled={!!d.is_standard} onChange={e => setDef(i, { field_key: slug(e.target.value) })} />
                  {d.is_standard && <div style={{ fontSize: 10, color: 'var(--text3)' }}>standard</div>}</td>
                <td style={cell}>
                  <select style={sel} value={d.value_kind} onChange={e => setDef(i, { value_kind: e.target.value })}>
                    {(valueKinds.length ? valueKinds : [d.value_kind]).map(v =>
                      <option key={v} value={v}>{KIND_LABEL[v] || v}</option>)}
                  </select>
                </td>
                <td style={cell}>
                  {/* mig 1144. Blank is the ordinary case: the rep declares it, exactly as before.
                      A named measure means the SALES FEED answers and nothing is typed — the two are
                      never added together, because one figure must have one authority. The choices
                      are the platform's own device classes, offered by the server. */}
                  <select style={sel} value={d.goal_measure}
                    title="What counts this goal. Blank = a rep types it at closing. Pick a device class and we count the sales from your own feed instead."
                    onChange={e => setDef(i, { goal_measure: e.target.value })}>
                    <option value="">A rep declares it at closing</option>
                    {measures.map(m => <option key={m.value} value={m.value}>{m.label}</option>)}
                    {!!d.goal_measure && !measures.some(m => m.value === d.goal_measure) &&
                      <option value={d.goal_measure}>{d.goal_measure} (no longer offered)</option>}
                  </select>
                  {!!d.goal_measure &&
                    <div style={{ fontSize: 10, color: 'var(--text3)' }}>
                      counted from the sales feed — a typed figure is ignored
                    </div>}
                </td>
                <td style={cell}>
                  <select style={sel} value={d.declared_by} disabled={!!d.goal_measure}
                    onChange={e => setDef(i, { declared_by: e.target.value })}>
                    {(declaredBy.length ? declaredBy : [d.declared_by]).map(v =>
                      <option key={v} value={v}>{WHO_LABEL[v] || v}</option>)}
                  </select>
                  {d.declared_by === 'employee' && !d.goal_measure &&
                    <div style={{ fontSize: 10, color: 'var(--text3)' }}>each person enters their own</div>}
                </td>
                <td style={cell}>
                  <input style={{ ...sel, width: 90 }} value={d.unit_price} inputMode="decimal"
                    placeholder={d.value_kind === 'amount' ? 'n/a' : '0.00'}
                    disabled={d.value_kind === 'amount'}
                    title="What one unit earns, so a counted category can join gross revenue without the rep typing a dollar figure"
                    onChange={e => setDef(i, { unit_price: e.target.value })} />
                </td>
                <td style={cell}>
                  <select style={sel} value={d.in_revenue === null ? 'auto' : d.in_revenue ? 'yes' : 'no'}
                    title="Does this category's money count as the day's gross revenue"
                    onChange={e => setDef(i, { in_revenue: e.target.value === 'auto' ? null : e.target.value === 'yes' })}>
                    <option value="auto">Automatic</option>
                    <option value="yes">Yes — it is a sale</option>
                    <option value="no">No — track the volume only</option>
                  </select>
                </td>
                <td style={cell}>
                  {/* mig 1102. Blank is the ordinary case and is not an omission: a mailbox rental
                      has no answer in a sales feed, and comparing it against zero would invent a
                      finding. The choices come from the server's own registries. */}
                  <select style={sel} value={d.feed_counterpart}
                    title="What in the sales feed should agree with this category, so a rep's declaration can be checked against what the system captured"
                    onChange={e => setDef(i, { feed_counterpart: e.target.value })}>
                    <option value="">Not checked against the feed</option>
                    {counterparts.map(c => <option key={c.value} value={c.value}>{c.label}</option>)}
                    {!!d.feed_counterpart && !counterparts.some(c => c.value === d.feed_counterpart) &&
                      <option value={d.feed_counterpart}>{d.feed_counterpart} (no longer offered)</option>}
                  </select>
                  {d.feed_counterpart.startsWith('recon_class:') && d.declared_by === 'employee' &&
                    <div style={{ fontSize: 10, color: 'var(--text3)' }}>
                      the feed answers this per store, not per person — it will report as pending
                    </div>}
                </td>
                <td style={cell}>
                  <select style={sel} value={d.recon_class} onChange={e => setDef(i, { recon_class: e.target.value })}>
                    {RECON_CLASSES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                  </select>
                </td>
                <td style={cell}><button className="btn btn-secondary" style={{ fontSize: 12 }} onClick={() => delDef(i)}>✕</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <button className="btn btn-secondary" style={{ fontSize: 13, marginTop: 8 }} onClick={addDef}>＋ Add count field</button>
    </div>
  )
}
