'use client'
import { useState, useEffect, useMemo } from 'react'
import { api, apiDownload, ORG_ID } from '@/lib/client'
import { usePeriod } from '@/lib/period-context'
import { usePosTerm } from '@/lib/report-labels'
import EntityPicker from '@/components/EntityPicker'
import { rowStripe } from '@/lib/surface'
import { SetupNotice } from '@/lib/setupNotice'

const DEFAULTS = {
  upgrade_flat: 20, premium_flat: 5, byod_flat: 3, byod_extra_spiff: 0,
  trade_in_spiff: 20, acima_spiff: 25, acc_rate: 0.10, setup_fee_rate: 0.10,
  kpi_atu_target: 55, kpi_protect_target: 80, kpi_boostapp_target: 65,
  kpi_familyplan_target: 45, kpi_byod_target: 35, kpi_tmr3_target: 70, kpi_aal_target: 5,
  tier_100_min_kpis: 7, tier_75_min_kpis: 5, tier_75_pct: 0.75, tier_50_pct: 0.50,
  straight_line: false, acc_target_enabled: false, acc_target_pct: 0.10, custom_spiffs: [],
  achievement_bonuses: [],
}

const RATE_TYPE_LABELS: Record<string, string> = {
  pct_mrc: '% of MRC',
  flat: '$ Flat',
  tiered: 'Tiered',
}

const COMP_TYPE_OPTIONS = [
  'NAB','MI','SSLB','BRB','DUPGB','ISDFB','ATUMI','SIMCR','BYOD_SPIFF','TRADE_IN','PLUG',
]

function toApiPeriod(label: string): string {
  const months = ['January','February','March','April','May','June','July','August','September','October','November','December']
  const [mon, yr] = label.split(' ')
  const m = months.indexOf(mon) + 1
  return `${yr}-${String(m).padStart(2, '0')}`
}

// ── Rate-history display helpers (the 📄 Employee Handout tab's second module) ────────────────────
// Display only. Every VALUE they format is resolved on the server by `boost_terms.resolve_terms`, so
// nothing here decides what a period pays — these only decide how it reads.
function money(v: any): string {
  const n = Number(v || 0)
  return n % 1 ? `$${n.toFixed(2)}` : `$${n}`
}

function ratePct(v: any): string {
  const n = Number(v || 0) * 100
  return `${String(Number(n.toFixed(2)))}%`
}

// The server names what moved using the engine's own term keys; these are the words a manager reads.
// An unknown key falls back to itself rather than being dropped — a change nobody can see is worse
// than one named awkwardly (the same rule payout_structure.display_label follows).
const TERM_LABELS: Record<string, string> = {
  premium_flat: 'premium rate', byod_flat: 'BYOD rate', byod_extra: 'BYOD spiff',
  upgrade_flat: 'upgrade rate', trade_in_spiff: 'trade-in spiff', acima_spiff: 'Acima spiff',
  acc_rate: 'accessory rate', setup_rate: 'set-up fee rate', custom_spiffs: 'custom spiffs',
  acc_target_on: 'accessory target', acc_target_pct: 'accessory target %',
  straight: 'straight-line mode', t100: 'full-tier threshold', t75: '75% threshold',
  t75pct: '75% multiplier', t50pct: '50% multiplier',
}
function termLabel(k: string): string { return TERM_LABELS[k] || k }

function parsePromoPrice(sampleDesc: string): string {
  const m = sampleDesc.match(/\$(\d+(?:\.\d+)?)$/)
  return m ? `$${m[1]}` : '—'
}

// A rate field lives at MODULE SCOPE, and that is the whole point. Declared inside the page
// component it was a NEW function identity on every render, and React compares element types by
// REFERENCE — a different type UNMOUNTS the old subtree and MOUNTS a fresh one rather than updating
// it. So every keystroke destroyed the very <input> being typed into and the browser dropped focus
// with it: the owner's 2026-10-21 report ("only letter at a time is entered") on the marketing
// create form, the same defect in this screen. `cfg`/`setCfg` therefore arrive as props instead of
// being closed over. Locked by backend/harness_inner_component_inputs.py.
function Field({ label, value, onChange, prefix = '', suffix = '' }: {
  label: string; value: number | string; onChange: (v: number) => void
  prefix?: string; suffix?: string
}) {
  return (
    <div>
      <label style={{ display: 'block', fontSize: 11, fontWeight: 600, color: 'var(--text2)', marginBottom: 4, textTransform: 'uppercase', letterSpacing: '0.05em' }}>
        {label}
      </label>
      <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
        {prefix && <span style={{ color: 'var(--text3)', fontSize: 14 }}>{prefix}</span>}
        <input
          className="input"
          type="number"
          step="0.01"
          value={value}
          onChange={e => onChange(parseFloat(e.target.value) || 0)}
          style={{ width: 100 }}
        />
        {suffix && <span style={{ color: 'var(--text2)', fontSize: 13 }}>{suffix}</span>}
      </div>
    </div>
  )
}

export default function SettingsPage() {
  const { period } = usePeriod()
  const { pos } = usePosTerm()   // the tenant's POS name in copy (lib/report-labels.ts)
  const apiPeriod = toApiPeriod(period)

  const [cfg, setCfg] = useState<any>(DEFAULTS)
  // One setter for every rate field, so the module-scope Field needs neither cfg nor setCfg.
  const setField = (field: string) => (v: number) =>
    setCfg((c: Record<string, unknown>) => ({ ...c, [field]: v }))
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState(false)
  const [activeTab, setActiveTab] = useState<'rates'|'kpi'|'tier'|'gate'|'stores'|'comprates'|'topphones'|'handout'>('comprates')
  const [storeList, setStoreList] = useState<any[]>([])
  const [storeSaving, setStoreSaving] = useState<string | null>(null)
  const [markets, setMarkets] = useState<string[]>([])
  const [aliases, setAliases] = useState<any[]>([])
  const [newAlias, setNewAlias] = useState({ alias: '', store_code: '' })
  const [aliasSaving, setAliasSaving] = useState(false)

  // Boost comp rates state
  const [compRates, setCompRates] = useState<any[]>([])
  const [compLoading, setCompLoading] = useState(false)
  const [editingRate, setEditingRate] = useState<Record<number, string>>({})
  const [savingRate, setSavingRate] = useState<number | null>(null)
  const [showAddRate, setShowAddRate] = useState(false)
  const [newRate, setNewRate] = useState({
    comp_type: 'NAB', rate_type: 'pct_mrc', value: '', plan_category: 'phone',
    duration_months: '', effective_date: new Date().toISOString().slice(0,10), notes: ''
  })

  // Top phones state
  const [topSellers, setTopSellers] = useState<any[]>([])
  const [topLoading, setTopLoading] = useState(false)

  // ── EMPLOYEE HANDOUT tab (owner directive 2026-10-05) ───────────────────────────────────────────
  // TWO MODULES, deliberately separate. The PDF is the document you give an EMPLOYEE: the terms in
  // force, nothing else. The rate history is a MANAGEMENT view of how those terms have moved — the
  // owner's words: "keep how the commission has moved as a second module on that page so the pdf is
  // not the same, this pdf could also be used to share with employees". Keeping history out of the
  // handout is what makes the handout safe to share, so these never merge into one export.
  const [structureBusy, setStructureBusy] = useState(false)
  const [structureMsg, setStructureMsg] = useState('')
  const [history, setHistory] = useState<any[]>([])
  const [historyLoading, setHistoryLoading] = useState(false)
  // ── QUALIFICATION GATE tab (owner directive 2026-12-11, index §COMMCALC-120) ───────────────────
  // THE KPIs OFFERED HERE ARE THIS TENANT'S OWN, asked of the server — never a list written out in
  // the browser. A vocabulary a tenant declares is a required argument, never a default with house
  // words behind it (owner directive 2026-10-30), and `scored` is the PAY ENGINE's own resolution
  // (`router._kpi_defs`), so the gate can never name a metric the engine does not score.
  // The gate's two shapes, typed here so the editor cannot invent a field the server does not
  // read: a qualifier the tenant declares, and a metric the pay engine says it scores.
  type GateQualifier = { metric_key: string; op?: string; threshold?: number }
  type GateKpi = { metric_key: string; label?: string; target_default?: number | string | null }
  // AN ACHIEVEMENT AWARD (§COMMCALC-122): a flat sum for reaching a level on a measure, bounded by
  // its own months. `effective_to` is not optional polish — a declaration with no end keeps paying,
  // because payout_config rows carry forward into months nobody re-declares (§COMMCALC-109).
  type Award = { label?: string; metric_key?: string; op?: string; level?: number; amount?: number;
                 effective_from?: string; effective_to?: string }
  const [gateKpis, setGateKpis] = useState<GateKpi[]>([])
  const [awardsReady, setAwardsReady] = useState(true)
  const [gateKpisLoaded, setGateKpisLoaded] = useState(false)
  // 'exact' | 'inherited' | 'none' — which month's declaration the rates on screen are, per the server.
  const [inForce, setInForce] = useState('')
  const [declaredIn, setDeclaredIn] = useState('')

  useEffect(() => {
    api(`/api/v1/commcalc/stores?org_id=${ORG_ID}`)
      .then(setStoreList).catch(console.error)
    // WHERE THESE RATES CAME FROM (index §COMMCALC-109). The server answers with the row IN FORCE —
    // this month's own declaration, else the latest earlier one, carried forward — plus `_in_force` /
    // `_declared_in`. An inherited row is NEVER shown as if this month had declared it, and saving one
    // back is an explicit act (the button says so), never a silent copy of another month's rates.
    api(`/api/v1/commcalc/config/${encodeURIComponent(period)}?org_id=${ORG_ID}`)
      .then(data => {
        if (!data) return
        setInForce(String(data._in_force || ''))
        setDeclaredIn(String(data._declared_in || ''))
        setAwardsReady(data._awards_ready === true)
        // The provenance keys are prefixed with `_` and are not columns: dropped by name, so the
        // editor can never round-trip one back into the upsert (the server strips them too).
        const row = Object.fromEntries(Object.entries(data).filter(([k]) => !k.startsWith('_')))
        if (Object.keys(row).length > 0) setCfg({ ...DEFAULTS, ...row })
        else setCfg(DEFAULTS)
      })
      .catch(console.error)
      .finally(() => setLoading(false))
  }, [period])

  useEffect(() => {
    if (activeTab === 'comprates') loadCompRates()
    if (activeTab === 'topphones') loadTopSellers()
    if (activeTab === 'stores') { loadAliases(); loadMarkets() }
    if (activeTab === 'handout') loadHistory()
    if (activeTab === 'gate') loadGateKpis()
  }, [activeTab, period])

  // The metrics this tenant is scored on, for the gate's picker. A failure leaves the list EMPTY and
  // the tab says so — it never falls back to another tenant's KPI words.
  async function loadGateKpis() {
    try {
      // THE MONTH BEING EDITED is part of the question: a metric that starts in January is not
      // offered on a December declaration (§COMMCALC-119's start dates, resolved by the server).
      const d = await api(
        `/api/v1/commcalc/carrier-kpi-metrics?org_id=${ORG_ID}&period=${encodeURIComponent(period)}`)
      const scored: GateKpi[] = Array.isArray(d?.scored) ? (d.scored as GateKpi[]) : []
      setGateKpis(scored)
    } catch (e) { console.error(e) } finally { setGateKpisLoaded(true) }
  }

  // ── THE GATE'S QUALIFIERS — read and written as one config value ────────────────────────────────
  const gateRows: GateQualifier[] = Array.isArray(cfg.kpi_gate_metrics)
    ? (cfg.kpi_gate_metrics as GateQualifier[]) : []
  const gateRowFor = (key: string) => gateRows.find(r => r?.metric_key === key)
  function setGateRows(rows: GateQualifier[]) {
    setCfg((c: Record<string, unknown>) => ({ ...c, kpi_gate_metrics: rows }))
  }
  function toggleGateKpi(key: string, on: boolean) {
    setGateRows(on ? [...gateRows.filter(r => r?.metric_key !== key), { metric_key: key, op: 'gte' }]
                   : gateRows.filter(r => r?.metric_key !== key))
  }
  function setGateLevel(key: string, raw: string) {
    const n = raw.trim() === '' ? undefined : Number(raw)
    setGateRows(gateRows.map(r => r?.metric_key === key
      ? (n === undefined || Number.isNaN(n) ? { metric_key: key, op: r.op || 'gte' }
                                            : { ...r, metric_key: key, op: r.op || 'gte', threshold: n })
      : r))
  }

  // ── THE ACHIEVEMENT AWARDS — read and written as one config value ───────────────────────────────
  const awards: Award[] = Array.isArray(cfg.achievement_bonuses)
    ? (cfg.achievement_bonuses as Award[]) : []
  function setAwards(rows: Award[]) {
    setCfg((c: Record<string, unknown>) => ({ ...c, achievement_bonuses: rows }))
  }
  function setAward(i: number, patch: Partial<Award>) {
    setAwards(awards.map((a, n) => (n === i ? { ...a, ...patch } : a)))
  }
  function addAward() {
    // THE MONTH ON SCREEN IS THE DEFAULT WINDOW, both ends. A new award that silently had no end
    // would be a promise about every month that will ever be, which is the defect this screen exists
    // to make impossible to make by accident.
    setAwards([...awards, { metric_key: '', op: 'gte', effective_from: period, effective_to: period }])
  }
  function setAwardNumber(i: number, field: 'level' | 'amount', raw: string) {
    const n = raw.trim() === '' ? undefined : Number(raw)
    setAward(i, { [field]: (n === undefined || Number.isNaN(n)) ? undefined : n } as Partial<Award>)
  }

  // How the Boost terms have moved, period by period. The SERVER resolves each period's terms through
  // `boost_terms.resolve_terms` — the same one home the pay engine reads — and names what changed, so
  // the browser never re-derives a comparison the engine would answer differently.
  async function loadHistory() {
    setHistoryLoading(true)
    try {
      const d = await api(`/api/v1/commcalc/payout-terms/history?org_id=${ORG_ID}`)
      setHistory(d?.periods || [])
    } catch (e) { console.error(e) } finally { setHistoryLoading(false) }
  }

  // The employee-facing PDF. Server-rendered (payout_structure.render_pdf) from THIS tenant's real
  // configuration for the selected period — the endpoint picks the engine that actually pays this
  // tenant, so a Boost tenant gets the KPI-tier document and a plan tenant gets its plans.
  function downloadStructure() {
    setStructureBusy(true); setStructureMsg('')
    apiDownload(`/api/v1/commcalc/commission-plans/payout-structure?fmt=pdf&org_id=${ORG_ID}&period=${encodeURIComponent(period)}`)
      .then(() => setStructureMsg('✅ Downloaded'))
      .catch(e => setStructureMsg('❌ ' + (e?.message || e)))
      .finally(() => setStructureBusy(false))
  }

  // Existing markets = the pick-don't-type option list for the Store Markets editor (RULE THREE).
  // A failure here is non-fatal: marketOptions still falls back to the markets already on the rows.
  async function loadMarkets() {
    try {
      const d = await api(`/api/v1/commcalc/markets?org_id=${ORG_ID}`)
      setMarkets(Array.isArray(d?.markets) ? d.markets : [])
    } catch (e) { console.error(e) }
  }

  async function loadAliases() {
    try {
      const d = await api(`/api/v1/commcalc/store-aliases?org_id=${ORG_ID}`)
      setAliases(d.aliases || [])
    } catch (e) { console.error(e) }
  }
  async function addAlias() {
    const alias = newAlias.alias.trim(), store_code = newAlias.store_code.trim()
    if (!alias || !store_code) return
    setAliasSaving(true)
    try {
      await api(`/api/v1/commcalc/store-aliases?org_id=${ORG_ID}`, {
        method: 'POST', body: JSON.stringify({ alias, store_code }),
      })
      setNewAlias({ alias: '', store_code: '' })
      await loadAliases()
    } catch (e) { console.error(e) } finally { setAliasSaving(false) }
  }
  async function deleteAlias(id: string) {
    try {
      await api(`/api/v1/commcalc/store-aliases/${id}?org_id=${ORG_ID}`, { method: 'DELETE' })
      setAliases(list => list.filter(a => a.id !== id))
    } catch (e) { console.error(e) }
  }

  async function loadCompRates() {
    setCompLoading(true)
    try {
      const d = await api(`/api/v1/commcalc/comp-rates?org_id=${ORG_ID}`)
      setCompRates(d)
    } catch(e) { console.error(e) }
    setCompLoading(false)
  }

  async function loadTopSellers() {
    setTopLoading(true)
    try {
      const d = await api(`/api/v1/commcalc/top-sellers/${apiPeriod}?org_id=${ORG_ID}`)
      setTopSellers(d.top_sellers || [])
    } catch(e) { console.error(e) }
    setTopLoading(false)
  }

  async function saveRate(rate: any) {
    setSavingRate(rate.id)
    try {
      const newVal = parseFloat(editingRate[rate.id] ?? String(rate.value))
      const { id: _id, org_id: _org, ...rateClean } = rate
      await api(`/api/v1/commcalc/comp-rates?org_id=${ORG_ID}`, {
        method: 'POST',
        body: JSON.stringify({ ...rateClean, value: newVal })
      })
      setCompRates(prev => prev.map(r => r.id === rate.id ? { ...r, value: newVal } : r))
      setEditingRate(prev => { const n = {...prev}; delete n[rate.id]; return n })
    } catch(e: any) { alert(e.message) }
    setSavingRate(null)
  }

  async function deleteRate(id: number) {
    if (!confirm('Delete this comp rate?')) return
    try {
      await api(`/api/v1/commcalc/comp-rates/${id}`, { method: 'DELETE' })
      setCompRates(prev => prev.filter(r => r.id !== id))
    } catch(e: any) { alert(e.message) }
  }

  async function addRate() {
    try {
      await api(`/api/v1/commcalc/comp-rates?org_id=${ORG_ID}`, {
        method: 'POST',
        body: JSON.stringify({
          ...newRate,
          value: parseFloat(newRate.value as string) || 0,
          duration_months: newRate.duration_months ? parseInt(newRate.duration_months as string) : null,
        })
      })
      setShowAddRate(false)
      setNewRate({ comp_type: 'NAB', rate_type: 'pct_mrc', value: '', plan_category: 'phone', duration_months: '', effective_date: new Date().toISOString().slice(0,10), notes: '' })
      await loadCompRates()
    } catch(e: any) { alert(e.message) }
  }

  async function save() {
    setSaving(true)
    try {
      await api(`/api/v1/commcalc/config/${encodeURIComponent(period)}?org_id=${ORG_ID}`, {
        method: 'PUT', body: JSON.stringify(cfg),
      })
      await api(`/api/v1/commcalc/calculate/${encodeURIComponent(period)}?org_id=${ORG_ID}`, {
        method: 'POST',
      })
      setSaved(true)
      setTimeout(() => setSaved(false), 5000)
    } catch (e: any) { alert(e.message) }
    setSaving(false)
  }

  async function saveStoreMarket(storeId: string, market: string) {
    setStoreSaving(storeId)
    try {
      const row = await api(`/api/v1/commcalc/stores/${storeId}?org_id=${ORG_ID}`, {
        method: 'PUT', body: JSON.stringify({ market }),
      })
      // The server normalizes (trim + canonical casing of an existing market: "li" → "LI"), so show
      // what was actually STORED, not what was clicked. Falls back to the sent value if the row is thin.
      const saved = typeof row?.market === 'string' ? row.market : market
      setStoreList(list => list.map(s => s.id === storeId ? { ...s, market: saved } : s))
      if (saved) setMarkets(ms => ms.includes(saved) ? ms : [...ms, saved])
    } catch (e: any) { alert(e.message) }
    setStoreSaving(null)
  }

  // Options for the market picker: the org's existing markets (server, incl. the storeops roster)
  // UNIONed with whatever is already on the visible rows — so every row's current value is always a
  // real option (it renders as the selection, not as "no market") even before /markets is deployed.
  // Blanks excluded; an unassigned store is the picker's empty state, not an option.
  const marketOptions = useMemo(() => {
    const seen = new Set<string>()
    const out: { id: string; label: string }[] = []
    for (const raw of [...markets, ...storeList.map(s => String(s.market || ''))]) {
      const m = raw.trim()
      if (!m || seen.has(m)) continue
      seen.add(m)
      out.push({ id: m, label: m })
    }
    return out.sort((a, b) =>
      a.label.toLowerCase().localeCompare(b.label.toLowerCase()) || a.label.localeCompare(b.label))
  }, [markets, storeList])


  // Group comp rates by comp_type for display
  const groupedRates = compRates.reduce((acc, r) => {
    if (!acc[r.comp_type]) acc[r.comp_type] = []
    acc[r.comp_type].push(r)
    return acc
  }, {} as Record<string, any[]>)

  const tabs = [
    { key: 'comprates', label: '💰 Carrier Comp Rates' },
    { key: 'topphones', label: '📱 Top Phones' },
    { key: 'rates', label: '⚙️ Pay Settings' },
    { key: 'kpi', label: '🎯 KPI Targets' },
    { key: 'tier', label: '📊 Tier Structure' },
    { key: 'gate', label: '🚦 Gate & Awards' },
    { key: 'stores', label: '🏪 Stores & Markets' },
    { key: 'handout', label: '📄 Employee Handout' },
  ] as const

  return (
    <div>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: 24 }}>
        <div>
          <h1 style={{ fontSize: 22, fontWeight: 700, margin: 0 }}>Commission Settings</h1>
          <p className="pg-note" style={{ color: 'var(--text2)', fontSize: 14, margin: '4px 0 0' }}>
            {period} · Settings saved per period
          </p>
        </div>
        {['rates','kpi','tier','gate','stores'].includes(activeTab) && (
          <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
            {saved && <span style={{ color: 'var(--green)', fontSize: 13 }}>✅ Saved & recalculating…</span>}
            <button className="btn btn-primary" onClick={save} disabled={saving}>
              {saving ? '...' : (inForce === 'exact' ? '💾 Save Settings'
                                 : `💾 Declare these rates for ${period}`)}
            </button>
          </div>
        )}
      </div>

      {['rates','kpi','tier','gate'].includes(activeTab) && inForce === 'inherited' && (
        <div style={{ background: 'var(--c-bg-eff6ff)', border: '1px solid var(--c-bg-bfdbfe)', borderRadius: 10,
                      padding: '10px 16px', marginBottom: 16, fontSize: 13 }}>
          <strong>These rates were last changed in {declaredIn} and still apply.</strong>{' '}
          Nothing has been declared separately for {period}, so {period} is paid on {declaredIn}&apos;s
          rates — this is what the calculation uses. Change a figure and save to declare new rates for {period};
          until then nothing is stored under {period}.
        </div>
      )}
      {['rates','kpi','tier','gate'].includes(activeTab) && inForce === 'none' && !loading && (
        <div style={{ background: 'var(--c-bg-fefce8)', border: '1px solid var(--c-bg-fde047)', borderRadius: 10,
                      padding: '10px 16px', marginBottom: 16, fontSize: 13, color: 'var(--c-fg-92400e)' }}>
          <strong>No rates have ever been declared for this tenant.</strong> The figures below are the
          platform defaults, which is what a payout for {period} would be calculated on. Save to declare
          your own.
        </div>
      )}

      {/* Classification settings pointer — the accessory / box / bill-payment / contract-type definition
          lives in the Sales Report ⚙️ modal (kept there for easy access); it's permission-gated
          ('Classification settings'). Exposed here in the settings hub per owner directive 2026-07-18. */}
      <a href="/commcalc/sales-report" style={{ textDecoration: 'none' }}>
        <div className="card" style={{ marginBottom: 16, display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12, cursor: 'pointer' }}>
          <div>
            <div style={{ fontWeight: 600, fontSize: 14 }}>🏷️ Classification settings</div>
            <div style={{ fontSize: 12, color: 'var(--text2)', marginTop: 2 }}>
              Define what counts as an accessory, a device &ldquo;box&rdquo;, a bill payment, a device set-up fee, and how Contract Type maps to activation buckets. Opens on the Sales Report (⚙️ Classification settings). Requires the <b>Classification settings</b> permission to edit.
            </div>
          </div>
          <span style={{ color: 'var(--accent)', fontSize: 13, whiteSpace: 'nowrap' }}>Open →</span>
        </div>
      </a>

      {/* Tab switcher */}
      <div style={{ display: 'flex', gap: 4, marginBottom: 20, background: 'var(--surface2)', padding: 4, borderRadius: 10, width: 'fit-content', flexWrap: 'wrap' }}>
        {tabs.map(t => (
          <button key={t.key} onClick={() => setActiveTab(t.key)} className="btn" style={{
            background: activeTab === t.key ? 'var(--c-bg-ffffff)' : 'transparent',
            color: activeTab === t.key ? 'var(--accent)' : 'var(--text2)',
            boxShadow: activeTab === t.key ? '0 1px 3px rgba(0,0,0,0.1)' : 'none', fontSize: 13,
          }}>
            {t.label}
          </button>
        ))}
      </div>

      {/* ── BOOST COMP RATES TAB ── */}
      {activeTab === 'comprates' && (
        <div>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 16 }}>
            <p style={{ margin: 0, fontSize: 13, color: 'var(--text2)' }}>
              Carrier bounty/comp rates used by the discrepancy engine. Changes take effect on next run.
            </p>
            <button className="btn btn-primary" onClick={() => setShowAddRate(v => !v)} style={{ fontSize: 13 }}>
              {showAddRate ? '✕ Cancel' : '+ Add Rate'}
            </button>
          </div>

          {showAddRate && (
            <div className="card" style={{ marginBottom: 16, background: 'var(--c-bg-f0fdf4)', border: '1px solid var(--c-bg-86efac)' }}>
              <div style={{ fontWeight: 600, marginBottom: 12, fontSize: 14 }}>New Comp Rate</div>
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: 12, marginBottom: 12 }}>
                <div>
                  <label style={{ fontSize: 11, fontWeight: 600, color: 'var(--text2)', display: 'block', marginBottom: 4 }}>COMP TYPE</label>
                  <select className="input" value={newRate.comp_type} onChange={e => setNewRate(r => ({...r, comp_type: e.target.value}))}>
                    {COMP_TYPE_OPTIONS.map(t => <option key={t}>{t}</option>)}
                  </select>
                </div>
                <div>
                  <label style={{ fontSize: 11, fontWeight: 600, color: 'var(--text2)', display: 'block', marginBottom: 4 }}>RATE TYPE</label>
                  <select className="input" value={newRate.rate_type} onChange={e => setNewRate(r => ({...r, rate_type: e.target.value}))}>
                    <option value="pct_mrc">% of MRC</option>
                    <option value="flat">$ Flat</option>
                    <option value="tiered">Tiered</option>
                  </select>
                </div>
                <div>
                  <label style={{ fontSize: 11, fontWeight: 600, color: 'var(--text2)', display: 'block', marginBottom: 4 }}>VALUE</label>
                  <input className="input" type="number" step="0.001" placeholder={newRate.rate_type === 'pct_mrc' ? '0.20' : '2.50'} value={newRate.value} onChange={e => setNewRate(r => ({...r, value: e.target.value}))} />
                </div>
                <div>
                  <label style={{ fontSize: 11, fontWeight: 600, color: 'var(--text2)', display: 'block', marginBottom: 4 }}>PLAN CATEGORY</label>
                  <select className="input" value={newRate.plan_category} onChange={e => setNewRate(r => ({...r, plan_category: e.target.value}))}>
                    <option value="phone">phone</option>
                    <option value="tablet">tablet</option>
                    <option value="all">all</option>
                  </select>
                </div>
                <div>
                  <label style={{ fontSize: 11, fontWeight: 600, color: 'var(--text2)', display: 'block', marginBottom: 4 }}>DURATION (months)</label>
                  <input className="input" type="number" placeholder="6 or blank=ongoing" value={newRate.duration_months} onChange={e => setNewRate(r => ({...r, duration_months: e.target.value}))} />
                </div>
                <div>
                  <label style={{ fontSize: 11, fontWeight: 600, color: 'var(--text2)', display: 'block', marginBottom: 4 }}>EFFECTIVE DATE</label>
                  <input className="input" type="date" value={newRate.effective_date} onChange={e => setNewRate(r => ({...r, effective_date: e.target.value}))} />
                </div>
                <div style={{ gridColumn: 'span 2' }}>
                  <label style={{ fontSize: 11, fontWeight: 600, color: 'var(--text2)', display: 'block', marginBottom: 4 }}>NOTES</label>
                  <input className="input" style={{ width: '100%' }} placeholder="e.g. BR Phone M1-M6" value={newRate.notes} onChange={e => setNewRate(r => ({...r, notes: e.target.value}))} />
                </div>
              </div>
              <button className="btn btn-primary" onClick={addRate} style={{ fontSize: 13 }}>Save Rate</button>
            </div>
          )}

          {compLoading ? (
            <div style={{ textAlign: 'center', padding: 40, color: 'var(--text3)' }}>Loading…</div>
          ) : (
            <div className="card" style={{ padding: 0 }}>
              <table style={{ width: '100%', borderCollapse: 'collapse' }}>
                <thead>
                  <tr style={{ borderBottom: '1px solid var(--border)', background: 'var(--surface2)' }}>
                    {['Comp Type','Category','Rate Type','Value','Duration','Eff. Date','Notes',''].map(h => (
                      <th key={h} style={{ textAlign: 'left', padding: '10px 14px', fontSize: 11, fontWeight: 600, color: 'var(--text2)', textTransform: 'uppercase', letterSpacing: '0.05em' }}>{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {compRates.map((r, i) => {
                    const isEditing = editingRate[r.id] !== undefined
                    const displayVal = r.rate_type === 'pct_mrc'
                      ? `${(r.value * 100).toFixed(1)}%`
                      : `$${r.value.toFixed(2)}`
                    return (
                      <tr key={r.id} style={{ borderBottom: '1px solid var(--border)', background: rowStripe(i) }}>
                        <td style={{ padding: '10px 14px' }}>
                          <span style={{ fontWeight: 600, fontSize: 13, color: 'var(--accent)' }}>{r.comp_type}</span>
                        </td>
                        <td style={{ padding: '10px 14px', fontSize: 12, color: 'var(--text2)' }}>{r.plan_category}</td>
                        <td style={{ padding: '10px 14px', fontSize: 12, color: 'var(--text2)' }}>{RATE_TYPE_LABELS[r.rate_type] || r.rate_type}</td>
                        <td style={{ padding: '10px 14px' }}>
                          {isEditing ? (
                            <input
                              className="input"
                              type="number"
                              step="0.001"
                              style={{ width: 80 }}
                              value={editingRate[r.id]}
                              onChange={e => setEditingRate(prev => ({...prev, [r.id]: e.target.value}))}
                              autoFocus
                            />
                          ) : (
                            <span
                              style={{ fontWeight: 600, fontSize: 13, cursor: 'pointer', borderBottom: '1px dashed var(--border)' }}
                              onClick={() => setEditingRate(prev => ({...prev, [r.id]: String(r.value)}))}
                              title="Click to edit"
                            >
                              {displayVal}
                            </span>
                          )}
                        </td>
                        <td style={{ padding: '10px 14px', fontSize: 12, color: 'var(--text2)' }}>
                          {r.duration_months ? `${r.duration_months}mo` : 'Ongoing'}
                        </td>
                        <td style={{ padding: '10px 14px', fontSize: 12, color: 'var(--text2)' }}>{r.effective_date}</td>
                        <td style={{ padding: '10px 14px', fontSize: 12, color: 'var(--text3)', maxWidth: 180 }}>{r.notes}</td>
                        <td style={{ padding: '10px 14px' }}>
                          <div style={{ display: 'flex', gap: 6 }}>
                            {isEditing ? (
                              <button
                                className="btn btn-primary"
                                style={{ fontSize: 11, padding: '4px 10px' }}
                                onClick={() => saveRate(r)}
                                disabled={savingRate === r.id}
                              >
                                {savingRate === r.id ? '…' : 'Save'}
                              </button>
                            ) : null}
                            <button
                              className="btn"
                              style={{ fontSize: 11, padding: '4px 10px', color: 'var(--c-fg-dc2626)' }}
                              onClick={() => deleteRate(r.id)}
                            >
                              🗑
                            </button>
                          </div>
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}
          <p style={{ fontSize: 12, color: 'var(--text3)', marginTop: 10 }}>
            💡 Click any value to edit inline. Engine always picks the rate with the latest effective_date on or before the activation date.
          </p>
        </div>
      )}

      {/* ── TOP PHONES TAB ── */}
      {activeTab === 'topphones' && (
        <div>
          <p style={{ fontSize: 13, color: 'var(--text2)', marginBottom: 16 }}>
            Top-selling devices for <strong>{period}</strong> by activation volume. Promo price parsed from commission statement description.
          </p>

          {topLoading ? (
            <div style={{ textAlign: 'center', padding: 40, color: 'var(--text3)' }}>Loading…</div>
          ) : topSellers.length === 0 ? (
            <div className="card" style={{ textAlign: 'center', padding: 40, color: 'var(--text3)' }}>
              No sales data for {period}. Upload sales data first.
            </div>
          ) : (
            <div className="card" style={{ padding: 0 }}>
              <table style={{ width: '100%', borderCollapse: 'collapse' }}>
                <thead>
                  <tr style={{ borderBottom: '1px solid var(--border)', background: 'var(--surface2)' }}>
                    {['#','Model','Units Sold','Promo Price (from stmt)','Full Description'].map(h => (
                      <th key={h} style={{ textAlign: 'left', padding: '10px 14px', fontSize: 11, fontWeight: 600, color: 'var(--text2)', textTransform: 'uppercase', letterSpacing: '0.05em' }}>{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {topSellers.map((s, i) => {
                    const promoPrice = parsePromoPrice(s.sample_desc)
                    const isAccessory = s.model.toLowerCase().includes('protect') || s.model.toLowerCase().includes('applecare')
                    return (
                      <tr key={s.model} style={{ borderBottom: '1px solid var(--border)', background: rowStripe(i), opacity: isAccessory ? 0.6 : 1 }}>
                        <td style={{ padding: '12px 14px', fontWeight: 700, color: 'var(--text3)', fontSize: 14 }}>
                          {i + 1}
                        </td>
                        <td style={{ padding: '12px 14px' }}>
                          <div style={{ fontWeight: 600, fontSize: 13 }}>{s.model}</div>
                          {isAccessory && <div style={{ fontSize: 11, color: 'var(--text3)' }}>insurance/accessory — no rebate</div>}
                        </td>
                        <td style={{ padding: '12px 14px' }}>
                          <span style={{ fontWeight: 700, fontSize: 15, color: 'var(--accent)' }}>{s.units}</span>
                          <span style={{ fontSize: 12, color: 'var(--text3)', marginLeft: 4 }}>units</span>
                        </td>
                        <td style={{ padding: '12px 14px' }}>
                          <span style={{ fontWeight: 600, fontSize: 14, color: promoPrice === '—' ? 'var(--text3)' : 'var(--c-fg-059669)' }}>
                            {promoPrice}
                          </span>
                        </td>
                        <td style={{ padding: '12px 14px', fontSize: 12, color: 'var(--text3)', maxWidth: 300 }}>
                          {s.sample_desc}
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}

          <div style={{ marginTop: 16, background: 'var(--c-bg-fefce8)', border: '1px solid var(--c-bg-fde047)', borderRadius: 10, padding: '12px 16px', fontSize: 13, color: 'var(--c-fg-92400e)' }}>
            <strong>📋 Hotsheet upload coming soon.</strong> Once enabled, you&apos;ll set the official SRP and promo price per device here, and the discrepancy engine will flag any rebate paid at the wrong price.
          </div>
        </div>
      )}

      {/* ── ORIGINAL TABS ── */}
      {activeTab === 'rates' && (
        <div>
          <div style={{ background: 'var(--c-bg-fefce8)', border: '1px solid var(--c-bg-fde047)', borderRadius: 10, padding: '10px 16px', marginBottom: 20, fontSize: 13, color: 'var(--c-fg-92400e)' }}>
            💡 After saving, go to Dashboard and click <strong>Run Calculation</strong> to apply new rates.
          </div>
          <div className="card">
            <div style={{ fontWeight: 600, marginBottom: 16 }}>Per-Transaction Flat Rates</div>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 20 }}>
              <Field label="Premium Activation" value={cfg.premium_flat ?? ''} onChange={setField('premium_flat')} prefix="$" suffix="per act" />
              <Field label="BYOD Activation" value={cfg.byod_flat ?? ''} onChange={setField('byod_flat')} prefix="$" suffix="per act" />
              <Field label="Device Upgrade" value={cfg.upgrade_flat ?? ''} onChange={setField('upgrade_flat')} prefix="$" suffix="per act" />
              <Field label="Trade-In SPIFF" value={cfg.trade_in_spiff ?? ''} onChange={setField('trade_in_spiff')} prefix="$" suffix="per trade" />
              <Field label="ACIMA Financing SPIFF" value={cfg.acima_spiff ?? ''} onChange={setField('acima_spiff')} prefix="$" suffix="per txn" />
              <Field label="Additional BYOD SPIFF" value={cfg.byod_extra_spiff ?? ''} onChange={setField('byod_extra_spiff')} prefix="$" suffix="per act" />
            </div>
            <div style={{ fontWeight: 600, margin: '24px 0 16px' }}>GP-Based Rates</div>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 20 }}>
              <Field label="Accessories (Ondigo dept)" value={cfg.acc_rate ?? ''} onChange={setField('acc_rate')} suffix="= 10% of GP" />
              <Field label="Device Setup Fees" value={cfg.setup_fee_rate ?? ''} onChange={setField('setup_fee_rate')} suffix="= 10% of GP" />
            </div>
          </div>
        </div>
      )}

      {activeTab === 'kpi' && (
        <div className="card">
          <div style={{ fontWeight: 600, marginBottom: 16 }}>KPI Targets (minimum % to pass)</div>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 20 }}>
            <Field label="ATU %" value={cfg.kpi_atu_target ?? ''} onChange={setField('kpi_atu_target')} suffix="% target" />
            <Field label="Carrier Protect %" value={cfg.kpi_protect_target ?? ''} onChange={setField('kpi_protect_target')} suffix="% target" />
            <Field label="Carrier App %" value={cfg.kpi_boostapp_target ?? ''} onChange={setField('kpi_boostapp_target')} suffix="% target" />
            <Field label="Family Plan %" value={cfg.kpi_familyplan_target ?? ''} onChange={setField('kpi_familyplan_target')} suffix="% target" />
            <Field label="BYOD %" value={cfg.kpi_byod_target ?? ''} onChange={setField('kpi_byod_target')} suffix="% target" />
            <Field label="3MR %" value={cfg.kpi_tmr3_target ?? ''} onChange={setField('kpi_tmr3_target')} suffix="% target" />
            <Field label="AAL Conversion %" value={cfg.kpi_aal_target ?? ''} onChange={setField('kpi_aal_target')} suffix="% target" />
          </div>
        </div>
      )}

      {activeTab === 'tier' && (
        <div className="card">
          <div style={{ fontWeight: 600, marginBottom: 16 }}>Tier Structure</div>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, 1fr)', gap: 20 }}>
            <Field label="KPIs needed for 100% tier" value={cfg.tier_100_min_kpis ?? ''} onChange={setField('tier_100_min_kpis')} suffix="of 7 KPIs" />
            <Field label="KPIs needed for 75% tier" value={cfg.tier_75_min_kpis ?? ''} onChange={setField('tier_75_min_kpis')} suffix="of 7 KPIs" />
            <Field label="75% tier multiplier" value={cfg.tier_75_pct ?? ''} onChange={setField('tier_75_pct')} suffix="(0.75 = 75%)" />
            <Field label="50% tier multiplier" value={cfg.tier_50_pct ?? ''} onChange={setField('tier_50_pct')} suffix="(0.50 = 50%)" />
          </div>
          <div style={{ marginTop: 20 }}>
            <label style={{ display: 'flex', alignItems: 'center', gap: 8, cursor: 'pointer' }}>
              <input type="checkbox" checked={!!cfg.straight_line}
                onChange={e => setCfg((c: any) => ({ ...c, straight_line: e.target.checked }))} />
              <span style={{ fontSize: 14 }}>Straight-line mode (no tier multiplier — everyone pays 100%)</span>
            </label>
          </div>
        </div>
      )}

      {/* ── QUALIFICATION GATE TAB (owner directive 2026-12-11, index §COMMCALC-120) ──────────────
          "selected kpis to be achieved at a certain level to even qualify to get paid the commission,
          and once they qualify they will get their 50% 75% or 100%". OPTIONAL and OFF until switched
          on: with the switch off the tier structure above decides pay exactly as it always has. */}
      {activeTab === 'gate' && (
        <div style={{ display: 'grid', gap: 16 }}>
          <div className="card">
            <div style={{ fontWeight: 600, marginBottom: 6 }}>🚦 Qualification gate</div>
            <div style={{ fontSize: 13, color: 'var(--text2)', lineHeight: 1.55, marginBottom: 16 }}>
              Pick the measures an employee must reach before <b>any</b> commission is paid for the
              month. Reach them all and the tier structure decides their 50% / 75% / 100% exactly as it
              does today. Miss one and the month pays the figure below &mdash; nothing, unless you set
              otherwise. Off by default, and saved for <b>{period}</b> onwards until you change it.
            </div>
            <label style={{ display: 'flex', alignItems: 'center', gap: 8, cursor: 'pointer' }}>
              <input type="checkbox" checked={!!cfg.kpi_gate_enabled}
                onChange={e => setCfg((c: Record<string, unknown>) =>
                  ({ ...c, kpi_gate_enabled: e.target.checked }))} />
              <span style={{ fontSize: 14, fontWeight: 600 }}>
                Require the selected measures before commission is paid
              </span>
            </label>
          </div>

          <div className="card">
            <div style={{ fontWeight: 600, marginBottom: 6 }}>Which measures must be reached</div>
            <div style={{ fontSize: 12, color: 'var(--text2)', marginBottom: 12 }}>
              These are the measures <b>your</b> business is scored on. Leave a level blank to mean
              &ldquo;reach the target set for that measure on the KPI Targets tab&rdquo;.
            </div>
            {!gateKpisLoaded && <div style={{ fontSize: 13, color: 'var(--text2)' }}>Loading…</div>}
            {gateKpisLoaded && gateKpis.length === 0 && (
              <div style={{ fontSize: 13, color: 'var(--c-fg-92400e)' }}>
                No measures are defined for this business yet, so there is nothing to gate on. Define
                them under KPI Definitions first &mdash; until then the gate stays off and pay is
                unchanged.
              </div>
            )}
            {gateKpis.map(k => {
              const row = gateRowFor(k.metric_key)
              return (
                <div key={k.metric_key} style={{ display: 'flex', alignItems: 'center', gap: 12, padding: '8px 0',
                                                 borderBottom: '1px solid var(--border)' }}>
                  <label style={{ display: 'flex', alignItems: 'center', gap: 8, cursor: 'pointer', minWidth: 240 }}>
                    <input type="checkbox" checked={!!row}
                      onChange={e => toggleGateKpi(k.metric_key, e.target.checked)} />
                    <span style={{ fontSize: 14 }}>{k.label || k.metric_key}</span>
                  </label>
                  <input className="input" type="number" step="0.01" disabled={!row}
                    value={row && row.threshold !== undefined && row.threshold !== null ? row.threshold : ''}
                    placeholder={k.target_default ? `target ${k.target_default}` : 'target'}
                    onChange={e => setGateLevel(k.metric_key, e.target.value)}
                    style={{ width: 120 }} />
                  <span style={{ fontSize: 12, color: 'var(--text2)' }}>
                    {row ? 'must reach this level' : 'not required to qualify'}
                  </span>
                </div>
              )
            })}
          </div>

          <div className="card">
            <div style={{ fontWeight: 600, marginBottom: 16 }}>What a miss costs, and what counts as a miss</div>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, 1fr)', gap: 20 }}>
              <Field label="Paid when they do not qualify" value={cfg.kpi_gate_floor_pct ?? ''}
                onChange={setField('kpi_gate_floor_pct')} suffix="(0 = nothing, 0.50 = half)" />
              <div>
                <label style={{ display: 'block', fontSize: 11, fontWeight: 600, color: 'var(--text2)',
                                marginBottom: 4, textTransform: 'uppercase', letterSpacing: '0.05em' }}>
                  A measure with no figure for that employee
                </label>
                <select className="input" value={cfg.kpi_gate_unmeasured || 'block'}
                  onChange={e => setCfg((c: Record<string, unknown>) =>
                    ({ ...c, kpi_gate_unmeasured: e.target.value }))}
                  style={{ width: 260 }}>
                  <option value="block">Counts as a miss (recommended)</option>
                  <option value="skip">Is ignored for that employee</option>
                </select>
              </div>
            </div>
            <div style={{ fontSize: 12, color: 'var(--text2)', marginTop: 14, lineHeight: 1.55 }}>
              A measure nobody has a figure for is always reported as <b>not measured</b> rather than as
              a score of zero, whichever option you pick. If the gate is switched on but no measure is
              selected &mdash; or one is selected that this business does not score on &mdash; nobody is
              withheld anything: the month pays as usual and the unfinished setting is shown on the
              employee&rsquo;s own commission screen.
            </div>
          </div>

          {/* ── ACHIEVEMENT AWARDS (§COMMCALC-122) — a flat sum for reaching a level ─────────────── */}
          <div className="card">
            <div style={{ fontWeight: 600, marginBottom: 6 }}>🎯 Achievement awards</div>
            <div style={{ fontSize: 13, color: 'var(--text2)', lineHeight: 1.55, marginBottom: 14 }}>
              A one-off sum an employee earns for reaching a level on a measure &mdash; <i>reach 3
              trade-ins, earn $10</i>. Paid <b>once</b>, not per unit, and <b>on top of</b> the
              50% / 75% / 100% tier, so the figure you type is the figure they get. It is additional to
              any per-unit spiff on the Rates tab, which keeps paying as it does today.
            </div>
            {!awardsReady && (
              <div style={{ fontSize: 13, color: 'var(--text2)', lineHeight: 1.55 }}>
                An administrator has one setup step left before awards can be saved for this business.
                <SetupNotice detail="1161_achievement_bonus.sql" />
              </div>
            )}
            {awardsReady && (
              <>
                <div style={{ fontSize: 12, color: 'var(--text2)', marginBottom: 12, lineHeight: 1.55 }}>
                  <b>Set a last month.</b> Settings on this page carry forward into months you do not
                  re-open, so an award with no last month keeps being paid. For a one-month promotion,
                  put the same month in both boxes.
                </div>
                {awards.length === 0 && (
                  <div style={{ fontSize: 13, color: 'var(--text3)', marginBottom: 12 }}>
                    No awards declared. Nothing extra is paid.
                  </div>
                )}
                <div style={{ display: 'grid', gap: 12 }}>
                  {awards.map((a, i) => (
                    <div key={i} style={{ border: '1px solid var(--border)', borderRadius: 8, padding: 12 }}>
                      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10 }}>
                        <label style={{ fontSize: 12, color: 'var(--text2)' }}>
                          What it is called
                          <input className="input" value={a.label || ''}
                            placeholder="December trade-in spiff"
                            onChange={e => setAward(i, { label: e.target.value })} />
                        </label>
                        <label style={{ fontSize: 12, color: 'var(--text2)' }}>
                          Measured on
                          <select className="input" value={a.metric_key || ''}
                            onChange={e => setAward(i, { metric_key: e.target.value })}>
                            <option value="">Choose a measure…</option>
                            {gateKpis.map(k => (
                              <option key={k.metric_key} value={k.metric_key}>
                                {k.label || k.metric_key}
                              </option>
                            ))}
                          </select>
                        </label>
                        <label style={{ fontSize: 12, color: 'var(--text2)' }}>
                          Minimum to qualify
                          <input className="input" type="number" value={a.level ?? ''}
                            onChange={e => setAwardNumber(i, 'level', e.target.value)} />
                        </label>
                        <label style={{ fontSize: 12, color: 'var(--text2)' }}>
                          Amount paid once ($)
                          <input className="input" type="number" value={a.amount ?? ''}
                            onChange={e => setAwardNumber(i, 'amount', e.target.value)} />
                        </label>
                        <label style={{ fontSize: 12, color: 'var(--text2)' }}>
                          First month
                          <input className="input" value={a.effective_from || ''}
                            placeholder="December 2026"
                            onChange={e => setAward(i, { effective_from: e.target.value })} />
                        </label>
                        <label style={{ fontSize: 12, color: 'var(--text2)' }}>
                          Last month
                          <input className="input" value={a.effective_to || ''}
                            placeholder="December 2026"
                            onChange={e => setAward(i, { effective_to: e.target.value })} />
                        </label>
                      </div>
                      <div style={{ display: 'flex', justifyContent: 'space-between',
                                    alignItems: 'center', marginTop: 10 }}>
                        <span style={{ fontSize: 12, color: a.effective_to ? 'var(--text3)' : 'var(--warn, #b45309)' }}>
                          {a.effective_to
                            ? `Paid for ${a.effective_from || 'any month'} to ${a.effective_to}.`
                            : 'No last month — this award will keep being paid every month.'}
                        </span>
                        <button className="btn" style={{ fontSize: 12 }}
                          onClick={() => setAwards(awards.filter((_, n) => n !== i))}>
                          Remove
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
                <button className="btn" style={{ marginTop: 12 }} onClick={addAward}>
                  + Add an award
                </button>
                <div style={{ fontSize: 12, color: 'var(--text2)', marginTop: 14, lineHeight: 1.55 }}>
                  A measure nobody has a figure for pays nothing and is reported as <b>not measured</b>,
                  never as a score of zero. Where a measure already has a declared paying record &mdash;
                  trade-ins are counted at the till &mdash; the award is judged on that record, the same
                  one the per-unit spiff is paid from, not on the carrier&rsquo;s report.
                </div>
              </>
            )}
          </div>
        </div>
      )}

      {/* ── EMPLOYEE HANDOUT TAB — two modules, kept apart on purpose (see the state block above) ── */}
      {activeTab === 'handout' && (
        <div style={{ display: 'grid', gap: 16 }}>

          {/* MODULE 1 — the document you hand an employee. */}
          <div className="card">
            <div style={{ fontWeight: 600, marginBottom: 6 }}>📄 Employee Commission Structure</div>
            <div style={{ fontSize: 13, color: 'var(--text2)', lineHeight: 1.55 }}>
              A one-document explanation of how an employee is paid for <b>{period}</b>: what each
              activation, accessory, set-up fee, trade-in and lease earns, the measures they are scored
              on with their targets, and the tier that multiplies the total. Built on the server from
              this period&rsquo;s saved settings &mdash; the same numbers the pay run uses &mdash; so it
              cannot show a rate nobody is paid.
            </div>
            <div style={{ fontSize: 12, color: 'var(--text3)', marginTop: 8, lineHeight: 1.5 }}>
              Safe to share with staff: it states the terms in force and nothing about how they have
              changed. It is not a statement of earnings. Change a rate below and download again to
              reissue it.
            </div>
            <div style={{ display: 'flex', gap: 10, alignItems: 'center', marginTop: 14 }}>
              <button className="btn btn-primary" onClick={downloadStructure} disabled={structureBusy}>
                {structureBusy ? 'Preparing…' : '📄 Create PDF'}
              </button>
              {structureMsg && <span style={{ fontSize: 13, color: 'var(--text2)' }}>{structureMsg}</span>}
            </div>
          </div>

          {/* MODULE 2 — management view. Never folded into the PDF above. */}
          <div className="card" style={{ padding: 0 }}>
            <div style={{ padding: '14px 18px', borderBottom: '1px solid var(--border)' }}>
              <div style={{ fontWeight: 600 }}>📈 How the commission has moved</div>
              <div style={{ fontSize: 12, color: 'var(--text3)', marginTop: 3, lineHeight: 1.5 }}>
                Every period that has saved settings, newest first, with the rate in force and what
                changed from the period before it. Internal &mdash; this is not part of the employee PDF.
              </div>
            </div>
            {historyLoading && <div style={{ padding: 18, fontSize: 13, color: 'var(--text3)' }}>Loading…</div>}
            {!historyLoading && history.length === 0 && (
              <div style={{ padding: 18, fontSize: 13, color: 'var(--text3)' }}>
                No saved settings yet. The first period you save will appear here.
              </div>
            )}
            {!historyLoading && history.length > 0 && (
              <div style={{ overflowX: 'auto' }}>
                <table style={{ width: '100%', fontSize: 13 }}>
                  <thead>
                    <tr>
                      {['Period', 'Premium', 'BYOD', 'Upgrade', 'Trade-in', 'Acima', 'Accessories',
                        'Set-up fee', 'Full tier needs', 'Changed'].map(h => (
                        <th key={h} style={{ textAlign: 'left', padding: '8px 14px', fontSize: 12,
                                             color: 'var(--text3)', whiteSpace: 'nowrap' }}>{h}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {history.map(row => {
                      const t = row.terms || {}
                      const moved = (k: string) => (row.changed || []).includes(k)
                      const cell = (k: string, text: string) => (
                        <td style={{ padding: '8px 14px', whiteSpace: 'nowrap',
                                     fontWeight: moved(k) ? 700 : 400,
                                     color: moved(k) ? 'var(--accent)' : undefined }}>{text}</td>
                      )
                      return (
                        <tr key={row.period}>
                          <td style={{ padding: '8px 14px', fontWeight: 600, whiteSpace: 'nowrap' }}>{row.period}</td>
                          {cell('premium_flat', money(t.premium_flat))}
                          {cell('byod_flat', money(Number(t.byod_flat || 0) + Number(t.byod_extra || 0)))}
                          {cell('upgrade_flat', money(t.upgrade_flat))}
                          {cell('trade_in_spiff', money(t.trade_in_spiff))}
                          {cell('acima_spiff', money(t.acima_spiff))}
                          {cell('acc_rate', ratePct(t.acc_rate))}
                          {cell('setup_rate', ratePct(t.setup_rate))}
                          {cell('t100', `${t.t100} measures`)}
                          <td style={{ padding: '8px 14px', fontSize: 12, color: 'var(--text3)' }}>
                            {(row.changed || []).length === 0 ? 'no change' : (row.changed || []).map(termLabel).join(', ')}
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}

      {activeTab === 'stores' && (
        <div className="card" style={{ padding: 0 }}>
          <div style={{ padding: '14px 18px', borderBottom: '1px solid var(--border)', fontWeight: 600 }}>
            Store Markets — {storeList.length} stores
            <span style={{ fontWeight: 400, fontSize: 12, color: 'var(--text3)', marginLeft: 8 }}>
              · {marketOptions.length} market{marketOptions.length === 1 ? '' : 's'} set up
            </span>
          </div>
          <div style={{ padding: '10px 18px', fontSize: 12, color: 'var(--text3)' }}>
            Pick a market from the ones already set up — market filters across the app (asset ledger,
            reports, targets) match on the exact name, so a re-typed <em>“li”</em> vs <em>“LI”</em> silently
            splits a market in two. To add a genuinely new one, type it and choose <strong>➕ New market</strong>.
            Clear with ✕ to leave a store unassigned.
          </div>
          <table style={{ width: '100%' }}>
            <thead>
              <tr>
                <th style={{ textAlign: 'left', padding: '8px 18px' }}>Store</th>
                <th style={{ textAlign: 'left', padding: '8px 18px' }}>Code</th>
                <th style={{ textAlign: 'left', padding: '8px 18px' }}>Market</th>
              </tr>
            </thead>
            <tbody>
              {storeList.map(s => (
                <tr key={s.id}>
                  <td style={{ padding: '8px 18px', fontSize: 13 }}>{s.store_address}</td>
                  <td style={{ padding: '8px 18px', fontSize: 12, color: 'var(--text3)' }}>{s.store_code}</td>
                  <td style={{ padding: '8px 18px' }}>
                    <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                      {/* RULE THREE: pick an EXISTING market; a brand-new one is an explicit
                          "➕ New market" choice, never an accidental typo saved silently. ✕ clears
                          back to unassigned, which stays a legitimate state. */}
                      <EntityPicker
                        options={marketOptions}
                        value={(s.market || '').trim() || null}
                        onChange={id => saveStoreMarket(s.id, id || '')}
                        allowCreate
                        onCreate={v => { const m = v.trim(); if (m) saveStoreMarket(s.id, m) }}
                        createLabel={v => `New market: “${v.trim()}”`}
                        placeholder="— no market —"
                        ariaLabel={`Market for ${s.store_address || s.store_code || 'store'}`}
                        disabled={storeSaving === s.id}
                        width={200}
                      />
                      {storeSaving === s.id && <div className="spinner" style={{ width: 14, height: 14 }} />}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {activeTab === 'stores' && (
        <div className="card" style={{ padding: 0, marginTop: 20 }}>
          <div style={{ padding: '14px 18px', borderBottom: '1px solid var(--border)', fontWeight: 600 }}>
            Alternate store names ({aliases.length}) — sales-file aliases
          </div>
          <div style={{ padding: '10px 18px', fontSize: 12, color: 'var(--text3)' }}>
            When the {pos} daily-sales file spells a store differently than its mapping above
            (e.g. <em>“3 Palisade Ave Yonkers”</em> vs <em>“3 Palisade Ave”</em>), its Daily-Targets sales
            won’t attach and the store reads 0 achieved. Map that exact sales-file spelling to the store’s
            code here.
          </div>
          <table style={{ width: '100%' }}>
            <thead>
              <tr>
                <th style={{ textAlign: 'left', padding: '8px 18px' }}>Sales-file name</th>
                <th style={{ textAlign: 'left', padding: '8px 18px' }}>→ Store code</th>
                <th style={{ padding: '8px 18px' }}></th>
              </tr>
            </thead>
            <tbody>
              {aliases.map(a => (
                <tr key={a.id}>
                  <td style={{ padding: '8px 18px', fontSize: 13 }}>{a.alias}</td>
                  <td style={{ padding: '8px 18px', fontSize: 12, color: 'var(--text3)' }}>{a.store_code}</td>
                  <td style={{ padding: '8px 18px', textAlign: 'right' }}>
                    <button className="btn btn-secondary" style={{ padding: '3px 10px', fontSize: 12 }} onClick={() => deleteAlias(a.id)}>Remove</button>
                  </td>
                </tr>
              ))}
              <tr>
                <td style={{ padding: '8px 18px' }}>
                  <input className="input" style={{ width: '100%', maxWidth: 320 }} placeholder="exact name as in the sales file"
                    value={newAlias.alias} onChange={e => setNewAlias(n => ({ ...n, alias: e.target.value }))} />
                </td>
                <td style={{ padding: '8px 18px' }}>
                  <select className="input" value={newAlias.store_code} onChange={e => setNewAlias(n => ({ ...n, store_code: e.target.value }))}>
                    <option value="">— pick store —</option>
                    {storeList.map(s => <option key={s.id} value={s.store_code}>{s.store_code} · {s.store_address}</option>)}
                  </select>
                </td>
                <td style={{ padding: '8px 18px', textAlign: 'right' }}>
                  <button className="btn btn-primary" style={{ padding: '4px 12px', fontSize: 12 }}
                    disabled={aliasSaving || !newAlias.alias.trim() || !newAlias.store_code} onClick={addAlias}>
                    {aliasSaving ? 'Adding…' : 'Add alias'}
                  </button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
