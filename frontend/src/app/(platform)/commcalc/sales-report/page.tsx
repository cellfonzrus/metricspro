'use client'

// PLAIN-ENGLISH COPY for the bill-payment fee policy, keyed by the server's own vocabulary. The
// VALUES are never spelled here as a list — they arrive in `billpay_fee_policies` — and an unknown
// key falls back to the raw value, so a value a later release adds still renders rather than
// disappearing from the radio group. `FEE_POLICY_CHARGED_VALUE` is the one key this page has to
// recognise, because the "what is it called" field is only worth showing when there IS a fee.
const FEE_POLICY_CHARGED_VALUE = 'yes'
const FEE_POLICY_COPY: Record<string, string> = {
  yes: 'Yes — we charge a fee',
  no: 'No — we charge no fee',
  unknown: 'Not answered yet',
}
const FEE_POLICY_NOTE: Record<string, string> = {
  yes: 'A day with bill payments and no fee line will be reported as missing sales data, not as a store shortfall.',
  no: 'Days with no fee line are treated as correct, so these stores are measured on their own takings.',
  unknown: 'Until this is answered, days with bill payments and no fee line are not assessed and no store is asked about them.',
}
import { useState, useEffect, useCallback, useMemo } from 'react'
import Link from 'next/link'
import { api, fmt, getActiveOrg, localToday } from '@/lib/client'
import { ExportColumn } from '@/lib/export'
import ReportShell from '@/components/ReportShell'
import NarrativeBanner from '@/components/NarrativeBanner'
import ReportExportBar from '@/components/ReportExportBar'
import { MultiSelect } from '@/lib/multiselect'
import EntityPicker from '@/components/EntityPicker'
import { optionsFromRows } from '@/lib/standard-filters'
import { WhereAreMyRowsButton } from '../_lib/UploadTracePanel'
import { useActiveCarrier } from '@/lib/auth-context'
import { usePosTerm } from '@/lib/report-labels'
import ScreenLink from '@/components/ScreenLink'
import { sourceLabel } from '@/lib/sourceLabels'
import { rowStripe } from '@/lib/surface'
import { boxGateValueOptions } from '@/lib/box-gate-values'

// Targeted super-admin org-resolution mitigation (see NEEDS CORE): the sales-report reads carry NO org_id
// in the URL, so for a super-admin (whom the tenant middleware does NOT rewrite) the backend defaults to
// the HOUSE org and the tenant's data looks empty. Appending the active tenant fixes THIS page until the
// universal client.ts fix lands. Harmless for normal users (the middleware overrides org_id to their own
// membership regardless) and a no-op when no tenant is selected.
const orgParam = () => { const o = getActiveOrg(); return o ? `&org_id=${encodeURIComponent(o)}` : '' }

// The sales actually done across all stores, from the imported Sales Transaction Details
// (raw_sales, falling back to the daily email feed). One row per store + rep + day; ReportShell
// adds the rep/store/date/month filters, add-your-own filter, group-by, export and send.
const sel: React.CSSProperties = { padding: '5px 8px', borderRadius: 7, border: '1px solid var(--border)', fontSize: 13, background: 'var(--surface)' }

function thisMonth() { return new Date().toISOString().slice(0, 7) }

// Contract-type map is keyed by a CANONICAL lowercased contract-type so a re-cased POS label
// ("PREPAID NEW" vs a saved "Prepaid New") still resolves (Gate-1 f3). Normalizing on load + save also
// dedupes any pre-existing case-variant keys deterministically: entries are folded in sorted-key order, so
// the lexicographically-greatest original-case key's bucket wins (stable regardless of object order).
function normalizeCtMap(raw: Record<string, string>): Record<string, string> {
  const out: Record<string, string> = {}
  for (const k of Object.keys(raw || {}).sort()) {
    const lk = String(k).trim().toLowerCase()
    if (lk && raw[k]) out[lk] = raw[k]
  }
  return out
}
// Case-insensitive membership + toggle for the bill-payment picker (backend matches case-insensitively;
// keep the UI consistent + never store case-variant duplicates).
const hasCI = (arr: string[], v: string) => arr.some(x => x.toLowerCase() === v.toLowerCase())
const toggleCI = (arr: string[], v: string) => hasCI(arr, v) ? arr.filter(x => x.toLowerCase() !== v.toLowerCase()) : [...arr, v]

// PLAIN LANGUAGE for the platform's own gate keys (§COMMCALC-114). The KEYS come from the server's
// allowlist — never spelled here — so this map only supplies wording; an unmapped key renders as
// itself rather than disappearing from the picker.
const BOX_FIELD_LABELS: Record<string, string> = {
  department: 'Department', category: 'Category', product_desc: 'Product description',
  catalog_category: 'Catalog category', sku: 'SKU',
}
const BOX_OP_LABELS: Record<string, string> = {
  equals: 'is exactly', contains: 'contains', word: 'contains the word', in: 'is one of',
}

// The measured-fit payload of GET /commcalc/box-gate-fit (§COMMCALC-113). `matched: null` means
// UNMEASURABLE — no rows in the window — which is NOT a fit of zero, and the two must stay
// distinguishable in the type as well as on the screen.
type BoxFit = {
  rows?: number
  matched?: number | null
  message?: string
  by_value?: Record<string, number | null>
  unmatched_examples?: { value: string; lines: number }[]
  gate_refused?: string
  error?: string
}

export default function SalesReportPage() {
  const { pos } = usePosTerm()   // the tenant's POS name in copy (lib/report-labels.ts)
  // Active-carrier lens: department/bill-payment help copy is neutralized (no carrier names) for a
  // dual-carrier tenant AND for any non-Boost tenant. Boost-branded default wording ("Boost XP",
  // "Boost RTR") is shown ONLY to a single-carrier Boost tenant (showBoost), so a non-Boost store
  // never sees Boost language.
  const { multi, isBoost } = useActiveCarrier()
  const showBoost = !multi && isBoost
  const [period, setPeriod] = useState(thisMonth())
  const [data, setData] = useState<any>(null)
  const [loading, setLoading] = useState(true)
  const [drill, setDrill] = useState<any>(null)          // the clicked (store, rep, day) cell
  const [detail, setDetail] = useState<any>(null)        // its transactions
  const [drillBusy, setDrillBusy] = useState(false)
  const [openTxn, setOpenTxn] = useState<Record<string, boolean>>({})
  const [diag, setDiag] = useState<any>(null)            // data diagnostics for this period
  const [diagBusy, setDiagBusy] = useState(false)
  const [accOpen, setAccOpen] = useState(false)          // accessory-settings modal
  const [accFields, setAccFields] = useState<any>(null)  // distinct departments/categories + current config
  // d=accessory depts · c=accessory categories · p=accessory product-keywords · a=ACIMA tenders ·
  // box=device-unit "box" departments (mig 218) · setup=device set-up-fee keywords (mig 217) ·
  // billpay=bill-payment product/item values for the conversion metric (mig 214).
  const [accSel, setAccSel] = useState<{ d: string[]; c: string[]; p: string[]; a: string[]; box: string[]; setup: string[]; billpay: string[] }>({ d: [], c: [], p: [], a: [], box: [], setup: [], billpay: [] })
  // THE BILL-PAYMENT SERVICE FEE, both halves (owner ask 2026-10-03). `feePolicy` is this company's
  // DECLARED answer to "do you charge one?" and `feeDescs` is what its fee line is called. The
  // allowed policy values come from the server (`billpay_fee_policies`) — this page never spells
  // them, so the one home stays the only place that vocabulary exists.
  const [feePolicy, setFeePolicy] = useState('')
  const [feePolicyOpts, setFeePolicyOpts] = useState<string[]>([])
  const [feePolicyDefault, setFeePolicyDefault] = useState('')
  const [feeDescs, setFeeDescs] = useState<string[]>([])
  const [feeDescInput, setFeeDescInput] = useState('')
  const [accMsg, setAccMsg] = useState('')
  const [kwInput, setKwInput] = useState('')
  const [setupInput, setSetupInput] = useState('')
  const [ctMap, setCtMap] = useState<Record<string, string>>({})   // contract_type -> activation bucket (mig 213); keyed lowercased (f3)
  const [accCanEdit, setAccCanEdit] = useState(true)               // caller may edit Classification settings ('classification' perm)
  const [boxBuckets, setBoxBuckets] = useState<string[]>([])       // box_count_buckets (mig 231); UI toggles only 'byod', other members preserved
  // §COMMCALC-114 — WHICH sale-line field the box values are matched on, and HOW. The platform's own
  // allowlists arrive from the server (never spelled here), so the browser cannot offer a field the
  // backend would refuse. `boxFit` is the MEASURED fit of the mapping being edited: a declaration's
  // presence used to stand in for evidence it worked, and for one company it was a copy of another's
  // words matching 0 of 57,153 rows while every screen reported 'declared'.
  const [boxGate, setBoxGate] = useState<{ field: string; op: string }>({ field: 'department', op: 'equals' })
  const [boxGateOpts, setBoxGateOpts] = useState<{ fields: string[]; ops: string[] }>({ fields: [], ops: [] })
  const [boxFit, setBoxFit] = useState<BoxFit | null>(null)
  const [boxFitBusy, setBoxFitBusy] = useState(false)
  // The values offered to tick follow the CHOSEN FIELD, through the ONE home (§CORE-110). Offering
  // department values while matching on the category path would hand the operator a list that cannot
  // match — which is the shape of the original defect, just moved into the browser. The lists only
  // arrive when the settings modal fetches them, so `accFields` is null on every render before that:
  // the one home ANSWERS that absence with an empty list instead of being dereferenced through it.
  const boxGateValues = useMemo<string[]>(
    () => boxGateValueOptions(boxGate.field, accFields),
    [boxGate.field, accFields])
  const [catOn, setCatOn] = useState(false)                        // catalog-driven accessory classification (mig 231)
  const [gpOn, setGpOn] = useState(false)                          // GP-report adoption of these rules (mig 250)
  const [catCats, setCatCats] = useState<string[]>([])             // which catalog categories = accessory
  const [catOpts, setCatOpts] = useState<string[]>([])             // distinct catalog categories (pick-don't-type)
  const [selMarkets, setSelMarkets] = useState<string[]>([])   // multi-select market filter
  const [selStores, setSelStores] = useState<string[]>([])     // multi-select store filter
  const [selReps, setSelReps] = useState<string[]>([])         // RULE FIVE rep(s) multi (pick-don't-type)
  const [unmOpen, setUnmOpen] = useState(false)                // "see the unmatched transactions" viewer
  const [unm, setUnm] = useState<any>(null)                    // the unmatched blank-ct activation candidates
  const [unmBusy, setUnmBusy] = useState(false)

  // SEE THE UNMATCHED TRANSACTIONS (2026-08-14): the banner counts them; this lists the ACTUAL ones behind
  // it (department / category / product) so the owner knows exactly what blank-CT activation rule to write.
  // Read-only; reuses the SAME classifier the report banner uses (single source of truth).
  function openUnmatched() {
    setUnmOpen(true); setUnm(null); setUnmBusy(true)
    api(`/api/v1/commcalc/sales-report/classification-unmatched?period=${encodeURIComponent(period)}${orgParam()}`)
      .then(setUnm).catch(e => setUnm({ error: String(e?.message || e), by_line: [], transactions: [] }))
      .finally(() => setUnmBusy(false))
  }

  function openDiag() {
    setDiag({}); setDiagBusy(true)
    api(`/api/v1/commcalc/sales-diagnostics?period=${encodeURIComponent(period)}${orgParam()}`)
      .then(setDiag).catch(e => setDiag({ error: String(e?.message || e) }))
      .finally(() => setDiagBusy(false))
  }
  function openAccCfg() {
    setAccOpen(true); setAccFields(null); setAccMsg(''); setKwInput(''); setSetupInput('')
    // Owner 2026-08-26: the accessory departments must NOT be hard-coded — they are an OPTION pulled from the
    // the POS "Sales by Product" report (that is where 'Accessories' / 'C2Wireless' live, not the sales upload).
    // Fetch that report's observed departments alongside the sales-field distincts and MERGE them into the
    // Department pick-list, so the tenant ticks them here and they save to the SAME accessory-config the
    // Sales Report + the Sales-by-Product resolver both read. Non-fatal: if the report isn't present the
    // sales-field departments still show.
    const _pq = orgParam() ? `?${orgParam().slice(1)}` : ''
    // The fee policy and vocabulary are READ FROM THE CONFIG ENDPOINT, which resolves both through
    // their own one homes, instead of being re-resolved into /sales-fields. Non-fatal: pre-migration
    // it answers the defaults, and the rest of the modal still opens.
    Promise.all([
      api(`/api/v1/commcalc/sales-fields?period=${encodeURIComponent(period)}${orgParam()}`),
      api(`/api/v1/commcalc/product-sales-departments/${encodeURIComponent(period)}${_pq}`).catch(() => null),
      api(`/api/v1/commcalc/accessory-config${orgParam() ? `?${orgParam().slice(1)}` : ''}`).catch(() => null),
    ]).then(([f, pd, cfg]: any[]) => {
      // Union the Sales-by-Product departments into f.departments (dedup, case-insensitive), keeping the
      // sales-field order first so nothing that showed before moves.
      const extra = ((pd && pd.departments) || []).map((d: any) => d.department).filter(Boolean)
      if (extra.length) {
        const have = new Set((f.departments || []).map((s: string) => String(s).toLowerCase()))
        f.departments = [...(f.departments || []), ...extra.filter((d: string) => !have.has(String(d).toLowerCase()))]
      }
      setAccFields(f)
      setAccSel({ d: f.accessory_departments || [], c: f.accessory_categories || [], p: f.accessory_product_keywords || [],
        a: f.acima_tenders || [], box: f.box_departments || [], setup: f.setup_fee_keywords || [], billpay: f.billpay_products || [] })
      setCtMap(normalizeCtMap(f.contract_type_map || {}))
      setAccCanEdit(f.can_edit !== false)
      setBoxBuckets(Array.isArray(f.box_count_buckets) ? f.box_count_buckets : [])
      // WHICH FIELD this company's box values are matched on (§COMMCALC-114). A company whose
      // devices are named in a '>>' category path cannot be described by a department list at all,
      // and before this existed its box count read zero with nothing on screen to explain it.
      setBoxGate({ field: String(cfg?.box_gate_field || 'department'),
                   op: String(cfg?.box_gate_op || 'equals') })
      setBoxGateOpts({ fields: Array.isArray(cfg?.box_gate_fields) ? cfg.box_gate_fields : [],
                       ops: Array.isArray(cfg?.box_gate_ops) ? cfg.box_gate_ops : [] })
      setCatOn(!!f.catalog_classify_enabled)
      setGpOn(!!f.apply_to_gp)
      setCatCats(f.catalog_accessory_categories || [])
      setCatOpts(f.catalog_categories || [])
      setFeePolicy(String((cfg && cfg.billpay_fee_charged) || ''))
      setFeePolicyOpts(Array.isArray(cfg?.billpay_fee_policies) ? cfg.billpay_fee_policies : [])
      setFeePolicyDefault(String((cfg && cfg.billpay_fee_policy_default) || ''))
      setFeeDescs(Array.isArray(cfg?.billpay_fee_product_desc) ? cfg.billpay_fee_product_desc : [])
      setFeeDescInput('')
    }).catch(e => setAccMsg('❌ ' + (e?.message || e)))
  }
  // MEASURE THE FIT of the mapping as it stands in the editor, against this company's OWN rows
  // (§COMMCALC-114). This is the check that was missing: every surface asked "is there a
  // declaration?" and none asked "does it match anything?", so a company whose values were a copy
  // of another company's POS labels reported `declared` and counted zero devices for weeks.
  async function checkBoxFit() {
    setBoxFitBusy(true); setBoxFit(null)
    try {
      const q = new URLSearchParams({ field: boxGate.field, op: boxGate.op, values: accSel.box.join(',') })
      if (period) q.set('period', period)
      setBoxFit(await api('/api/v1/commcalc/box-gate-fit?' + q.toString()))
    } catch (e: unknown) {
      setBoxFit({ error: e instanceof Error ? e.message : String(e) })
    } finally { setBoxFitBusy(false) }
  }

  async function saveAccCfg() {
    setAccMsg('Saving…')
    // fold any half-typed keyword in either box into its list before saving
    const extra = kwInput.split(',').map(s => s.trim()).filter(Boolean)
    const kws = Array.from(new Set([...accSel.p, ...extra]))
    const setupExtra = setupInput.split(',').map(s => s.trim()).filter(Boolean)
    const setupKws = Array.from(new Set([...accSel.setup, ...setupExtra]))
    try {
      await api('/api/v1/commcalc/accessory-config', { method: 'PUT', body: JSON.stringify({
        departments: accSel.d, categories: accSel.c, product_keywords: kws, acima_tenders: accSel.a,
        box_departments: accSel.box, setup_fee_keywords: setupKws, contract_type_map: ctMap,
        // Sent only when the server offered the allowlist, so a pre-migration backend is never
        // asked to store a column it does not have (§COMMCALC-114).
        ...(boxGateOpts.fields.length ? { box_gate_field: boxGate.field, box_gate_op: boxGate.op } : {}),
        billpay_products: accSel.billpay,
        // Sent only when the server offered the vocabulary, so a pre-migration backend is never
        // asked to store a value it has no column for.
        ...(feePolicyOpts.length ? { billpay_fee_charged: feePolicy || feePolicyDefault } : {}),
        billpay_fee_product_desc: Array.from(new Set([...feeDescs,
          ...feeDescInput.split(',').map(x => x.trim()).filter(Boolean)])),
        box_count_buckets: boxBuckets,
        catalog_classify_enabled: catOn, catalog_accessory_categories: catCats,
        apply_to_gp: gpOn }) })
      setAccMsg('✅ Saved.'); setAccOpen(false); load()
    } catch (e: any) { setAccMsg('❌ ' + (e?.message || e)) }
  }
  const toggle = (arr: string[], v: string) => arr.includes(v) ? arr.filter(x => x !== v) : [...arr, v]

  function openDrill(r: any) {
    setDrill(r); setDetail(null); setOpenTxn({}); setDrillBusy(true)
    const qs = new URLSearchParams({ period, store: r.store || '', salesperson: r.salesperson || '', date: r.trans_date || '' })
    api(`/api/v1/commcalc/sales-report/detail?${qs.toString()}${orgParam()}`)
      .then(setDetail).catch(e => setDetail({ transactions: [], error: String(e?.message || e) }))
      .finally(() => setDrillBusy(false))
  }

  const load = useCallback(() => {
    setLoading(true)
    api(`/api/v1/commcalc/sales-report?period=${encodeURIComponent(period)}${orgParam()}`)
      .then(setData).catch(e => setData({ rows: [], totals: {}, error: String(e?.message || e) }))
      .finally(() => setLoading(false))
  }, [period])
  useEffect(() => { load() }, [load])

  const rows: any[] = data?.rows || []
  const marketOpts: string[] = data?.markets || []
  const storeOpts: string[] = data?.stores || []
  // RULE FIVE rep(s) picker — options straight from the already-org-scoped rows (pick-don't-type §3b).
  const repOpts = useMemo(() => optionsFromRows(rows, { rep: (r: any) => r.salesperson }).reps, [rows])
  // Apply the multi-select market/store/rep filters in-memory (AND-composed); ReportShell's own By-rep
  // column dropdown still works, now narrowed to this filtered set.
  const fRows = rows.filter(r =>
    (selMarkets.length === 0 || selMarkets.includes(r.market)) &&
    (selStores.length === 0 || selStores.includes(r.store)) &&
    (selReps.length === 0 || selReps.includes(r.salesperson)))
  const filtered = selMarkets.length > 0 || selStores.length > 0 || selReps.length > 0
  // NARRATIVE BANNER (owner 2026-08-29). Deterministic "this period vs the same days last month" summary,
  // computed server-side over the SAME sales aggregation. The Sales Report's market/store/rep filters are
  // applied CLIENT-SIDE, so the org-wide banner is SUPPRESSED whenever a filter is active — it would
  // otherwise describe the whole org while the table shows a slice.
  const narrativeUrl = useMemo(() => (
    (!period || filtered) ? null
      : `/api/v1/commcalc/sales-report/narrative?period=${encodeURIComponent(period)}&today=${localToday()}${orgParam()}`
  ), [period, filtered])
  // Tiles reflect the current filter (fall back to the backend period totals when nothing is filtered).
  const sum = (k: string) => fRows.reduce((s, r) => s + (Number(r[k]) || 0), 0)
  const t = filtered
    ? { revenue: sum('revenue'), gp: sum('gp'), accessory_rev: sum('accessory_rev'),
        txns: sum('txns'), activations: sum('activations'), byod: sum('byod'), upgrades: sum('upgrades'),
        swaps: sum('swaps') }
    : (data?.totals || {})
  // Distinct months available across both sales tables (for the picker).
  const months = Array.from(new Set((data?.periods || []).map((p: string) => {
    const s = String(p)
    if (/^\d{4}-\d{2}/.test(s)) return s.slice(0, 7)
    const d = new Date(s + ' 1'); return isNaN(d.getTime()) ? null : `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`
  }).filter(Boolean))).sort().reverse() as string[]

  const cols: ExportColumn[] = [
    { header: 'Store', get: r => r.store, role: 'store' },
    { header: 'Market', get: r => r.market || '—' },
    { header: 'Rep', get: r => r.salesperson, role: 'rep' },
    { header: 'Date', get: r => r.trans_date, type: 'date' },
    { header: 'Txns', get: r => r.txns, align: 'right' },
    { header: 'Activations', get: r => r.activations, align: 'right' },
    { header: 'BYOD', get: r => r.byod, align: 'right' },
    { header: 'Upgrades', get: r => r.upgrades, align: 'right' },
    { header: 'Swaps', get: r => r.swaps, align: 'right' },
    { header: 'Accessory $', get: r => r.accessory_rev, money: true },
    { header: 'Revenue $', get: r => r.revenue, money: true },
    { header: 'GP $', get: r => r.gp, money: true },
  ]

  // Drill-down export (RULE FOUR): one row per transaction LINE — what the modal shows. `Device` = the
  // phone sold on that transaction (repeated per line for a flat export), `Product` = the item on the line
  // (the phone itself on a device line; the accessory/feature on the others), plus SKU where present.
  const detailCols: ExportColumn[] = [
    { header: 'Trans ID', get: r => r.trans_id },
    { header: 'Date', get: r => r.trans_date, type: 'date' },
    { header: 'Customer', get: r => r.customer || '' },
    { header: 'Device', get: r => r.device || '' },
    { header: 'Department', get: r => r.department || '' },
    { header: 'Category', get: r => r.category || '' },
    { header: 'Contract', get: r => r.contract_type || '' },
    { header: 'Product', get: r => r.product || '' },
    { header: 'SKU', get: r => r.sku || '' },
    { header: 'MDN', get: r => r.mdn || '' },
    { header: 'Serial', get: r => r.serial || '' },
    { header: 'Price', get: r => r.ext_price, money: true },
    { header: 'GP', get: r => r.gp, money: true },
  ]
  const detailRows: any[] = (detail?.transactions || []).flatMap((t: any) =>
    (t.lines || []).map((l: any) => ({
      trans_id: t.trans_id, trans_date: t.trans_date, customer: t.customer, device: t.device,
      department: l.department, category: l.category, contract_type: l.contract_type,
      product: l.product, sku: l.sku, mdn: l.mdn, serial: l.serial, ext_price: l.ext_price, gp: l.gp,
    })))

  const Tile = ({ label, value }: { label: string; value: string }) => (
    <div className="card" style={{ padding: '12px 16px', minWidth: 120 }}>
      <div style={{ fontSize: 11, color: 'var(--text3)', textTransform: 'uppercase', fontWeight: 600 }}>{label}</div>
      <div style={{ fontSize: 20, fontWeight: 700, marginTop: 2 }}>{value}</div>
    </div>
  )

  return (
    <div>
      <div style={{ marginBottom: 14 }}>
        <h1 style={{ fontSize: 22, fontWeight: 700, margin: 0 }}>🧾 Sales Report</h1>
        <p className="pg-note" style={{ color: 'var(--text2)', fontSize: 14, margin: '4px 0 0' }}>
          Sales done across all stores, from the imported Sales Transaction Details. Filter by rep, store, date or
          month, add your own filter, group by any column, then export or send to a rep.
        </p>
      </div>

      <div style={{ display: 'flex', gap: 10, alignItems: 'center', marginBottom: 14, flexWrap: 'wrap' }}>
        <label style={{ fontSize: 12, color: 'var(--text2)' }}>Month{' '}
          {months.length > 0
            ? <select style={sel} value={period.length === 7 ? period : ''} onChange={e => setPeriod(e.target.value)}>
                {months.map(m => <option key={m} value={m}>{m}</option>)}
                {!months.includes(period) && <option value={period}>{period}</option>}
              </select>
            : <input type="month" style={sel} value={period.length === 7 ? period : thisMonth()} onChange={e => setPeriod(e.target.value)} />}
        </label>
        {marketOpts.length > 0 && <MultiSelect allLabel="All markets" width={150} value={selMarkets} options={marketOpts} onChange={setSelMarkets} />}
        {storeOpts.length > 0 && <MultiSelect allLabel="All stores" width={150} value={selStores} options={storeOpts} onChange={setSelStores} searchable />}
        {repOpts.length > 0 && <EntityPicker multi options={repOpts} value={selReps} onChange={setSelReps} placeholder="Reps…" width={180} ariaLabel="Filter by rep" />}
        {filtered && <button className="btn btn-secondary" style={{ fontSize: 12 }} onClick={() => { setSelMarkets([]); setSelStores([]); setSelReps([]) }}>Clear filters</button>}
        <button className="btn btn-secondary" style={{ fontSize: 12 }} onClick={openDiag}>🔍 Data diagnostics</button>
        <button className="btn btn-secondary" style={{ fontSize: 12 }} onClick={openAccCfg}>⚙️ Classification settings</button>
        <WhereAreMyRowsButton period={period} />
        {data?.source === 'daily_sales_feed' && <span style={{ fontSize: 11, color: 'var(--c-fg-b45309)' }}>source: daily email feed (not yet promoted into the monthly sales upload — enable ‘auto’ on Connectors)</span>}
      </div>

      {/* NARRATIVE BANNER — plain-English "how sales are tracking vs last month" above the grid.
          Deterministic (same aggregation as the report); hidden while a client-side filter narrows the table. */}
      <NarrativeBanner url={narrativeUrl} />

      {/* PROMINENT error banner (was a tiny inline span that read as "no data"). A read failure now says so. */}
      {data?.error && (
        <div className="card" style={{ padding: '12px 16px', marginBottom: 14, background: 'var(--c-bg-fee2e2)', color: 'var(--c-fg-991b1b)', fontSize: 13 }}>
          <b>❌ Sales Report could not read this month.</b> {data.error}
          <div style={{ marginTop: 6 }}><WhereAreMyRowsButton period={period} /></div>
        </div>
      )}

      {/* TRANSPARENCY LINE (owner's debug-first mandate): exactly which source(s) this read used, how many
          rows each side holds, and — critically — which ORG it read from (a super-admin viewing a tenant
          whose reads default to the HOUSE org sees the mismatch here instead of a silent blank page). */}
      {data?.source_meta && (
        <div style={{ fontSize: 12, color: 'var(--text2)', marginBottom: 14, display: 'flex', gap: 10, flexWrap: 'wrap', alignItems: 'center' }}>
          <span style={{ background: 'var(--surface2)', borderRadius: 8, padding: '4px 10px' }}>
            Reading <b>{sourceLabel(data.source_meta.primary === 'daily_sales_feed' ? 'daily_sales_feed' : 'raw_sales')}</b>
            {' '}({data.shown_rows ?? 0} rows shown · feed {data.feed_rows ?? 0} · monthly upload {data.raw_rows ?? 0})
            {(data.filled_days || []).length > 0 && <> · pulled <b>{(data.filled_days || []).length}</b> extra day(s) from the monthly sales upload that the feed didn’t have</>}
            {(data.source_meta.completeness_rows ?? 0) > 0 && <> · recovered <b>{data.source_meta.completeness_rows}</b> sale line(s) present in the monthly sales upload that the feed missed on a shared store-day</>}
          </span>
          {data.org_id && <span style={{ color: 'var(--text3)' }}>org <code style={{ fontSize: 11 }}>{String(data.org_id).slice(0, 8)}…</code></span>}
        </div>
      )}

      {/* SOURCE OF TRUTH (mig 923): activations/BYOD/upgrades on this report come from the Activation Details
          basis (matches Exec MTD + the POS figure), not the sales feed. Shown only when that basis is active. */}
      {data?.activation_source?.active && (
        <div style={{ fontSize: 12.5, background: 'var(--c-bg-ecfdf5)', color: 'var(--c-fg-065f46)', border: '1px solid var(--c-bg-6ee7b7)',
                      borderRadius: 8, padding: '8px 12px', marginBottom: 14 }}>
          ✓ Activations, BYOD and Upgrades on this report come from the <b>Activation Details</b> basis of truth
          (matches Executive MTD &amp; the {pos} figure). Other columns come from the sales feed.{' '}
          <Link href="/commcalc/activations" style={{ color: 'var(--c-fg-065f46)', fontWeight: 700, textDecoration: 'underline' }}>
            Activations report &amp; reconciliation →
          </Link>
        </div>
      )}

      {/* Activation-classification VISIBILITY (mig 213/224): a tenant whose activations read 0 sees exactly
          WHY (blank / unrecognized contract types) and where to map them — never a silent 0 again. */}
      {data?.classification_gaps?.note && (
        <div style={{ fontSize: 12.5, background: 'var(--warn-bg, var(--c-bg-fff6e5))', color: 'var(--warn-fg, var(--c-fg-7a5200))',
                      border: '1px solid var(--warn-border, var(--c-bg-f0d28a))', borderRadius: 8, padding: '8px 12px', marginBottom: 14 }}>
          ⚠️ {data.classification_gaps.note}
          {(data.classification_gaps.rescued_by_rules ?? 0) > 0 &&
            <> · <b>{data.classification_gaps.rescued_by_rules}</b> blank-contract-type transaction(s) already classified by your activation rules.</>}
          {/* Never a silent suppression: say how many blank-contract-type transactions were left OUT of the
              count because they could not have been activations (bill-payment / accessory-only receipts). */}
          {(data.classification_gaps.blank_ct_non_activation ?? 0) > 0 &&
            <> · <b>{data.classification_gaps.blank_ct_non_activation}</b> further blank-contract-type transaction(s) are
              bill-payment or accessory-only and are correctly <i>not</i> counted as activations.</>}
          {/* SEE THE UNMATCHED TRANSACTIONS: the count alone leaves the owner guessing what rule to write —
              this lists the actual unmatched transactions with the fields an activation rule matches on. */}
          {(data.classification_gaps.blank_ct_unrecovered ?? 0) > 0 && (
            <div style={{ marginTop: 6 }}>
              <button className="btn btn-secondary" style={{ fontSize: 12, padding: '2px 10px' }} onClick={openUnmatched}>
                🔎 See the {data.classification_gaps.blank_ct_unrecovered} unmatched transaction(s)
              </button>
            </div>
          )}
        </div>
      )}

      <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', marginBottom: 18 }}>
        <Tile label="Revenue" value={fmt(t.revenue || 0)} />
        <Tile label="Gross Profit" value={fmt(t.gp || 0)} />
        <Tile label="Accessory $" value={fmt(t.accessory_rev || 0)} />
        <Tile label="Transactions" value={String(t.txns || 0)} />
        <Tile label="Activations" value={String(t.activations || 0)} />
        <Tile label="BYOD" value={String(t.byod || 0)} />
        <Tile label="Upgrades" value={String(t.upgrades || 0)} />
        <Tile label="Swaps" value={String(t.swaps || 0)} />
      </div>

      {loading ? (
        <div style={{ display: 'flex', justifyContent: 'center', padding: 60 }}><div className="spinner" /></div>
      ) : fRows.length === 0 ? (
        <div className="card" style={{ textAlign: 'center', padding: 60, color: 'var(--text3)' }}>
          {filtered
            ? <>No sales match the selected market/store/rep filter for {period}. <span style={{ color: 'var(--accent)', cursor: 'pointer' }} onClick={() => { setSelMarkets([]); setSelStores([]); setSelReps([]) }}>Clear filters</span>.</>
            : <>No sales for {period}. Sales come from the imported Sales Transaction Details — check the month, or that the daily feed / monthly upload has loaded on the Imports pages.</>}
        </div>
      ) : (
        <ReportShell
          title={`Sales Report — ${period}`}
          subtitle={`${filtered ? `${fRows.length} filtered rows` : 'All stores'} · from Sales Transaction Details`}
          filename={`sales-report-${period.replace(/\s+/g, '-')}`}
          columns={cols}
          rows={fRows}
          totals
          stickyHeader
          pinFirst
          defaultGroupBy="Store"
          collapsibleGroups
          defaultCollapsed
          groupPersistKey="sales-report:groupBy"
          onRowClick={openDrill}
        />
      )}

      {!loading && fRows.length > 0 && <div style={{ fontSize: 12, color: 'var(--text3)', marginTop: 6 }}>💡 Click any row to see the individual transactions behind it.</div>}

      {/* Transaction drill-down */}
      {drill && (
        <div onClick={() => setDrill(null)} style={{ position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.45)', zIndex: 1000, display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 16 }}>
          <div onClick={e => e.stopPropagation()} className="card" style={{ background: 'var(--surface)', borderRadius: 12, padding: 20, width: 'min(820px,97vw)',  overflowY: 'auto' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 12, marginBottom: 8 }}>
              <div>
                <div style={{ fontSize: 16, fontWeight: 700 }}>{drill.store} · {drill.salesperson}</div>
                <div style={{ fontSize: 12, color: 'var(--text3)' }}>{drill.trans_date} · {detail?.txn_count ?? drill.txns} transaction{(detail?.txn_count ?? drill.txns) === 1 ? '' : 's'}</div>
              </div>
              <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                {/* RULE FOUR: the drill-down line detail (incl. the phone sold + SKU) exports — what you see is what exports. */}
                {detailRows.length > 0 && (
                  <ReportExportBar
                    title={`Sales detail — ${drill.store} · ${drill.salesperson}`}
                    subtitle={`${drill.trans_date} · ${detail?.txn_count ?? 0} transaction${(detail?.txn_count ?? 0) === 1 ? '' : 's'}`}
                    filename={`sales-detail-${(drill.store || '').replace(/\s+/g, '-')}-${drill.trans_date || period}`}
                    columns={detailCols}
                    rows={detailRows}
                  />
                )}
                <button className="btn btn-secondary" style={{ padding: '2px 10px' }} onClick={() => setDrill(null)}>✕</button>
              </div>
            </div>
            {drillBusy ? (
              <div style={{ padding: 40, textAlign: 'center', color: 'var(--text3)' }}>Loading transactions…</div>
            ) : detail?.error ? (
              <div style={{ padding: 20, color: 'var(--c-fg-dc2626)', fontSize: 13 }}>❌ {detail.error}</div>
            ) : (detail?.transactions || []).length === 0 ? (
              <div style={{ padding: 20, color: 'var(--text3)', fontSize: 13 }}>No transaction detail found for this cell.</div>
            ) : (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                {detail.transactions.map((t: any) => {
                  const open = !!openTxn[t.trans_id]
                  return (
                    <div key={t.trans_id} className="card" style={{ padding: 0, border: '1px solid var(--border)', borderRadius: 8 }}>
                      <div onClick={() => setOpenTxn(o => ({ ...o, [t.trans_id]: !o[t.trans_id] }))}
                        style={{ display: 'flex', gap: 10, alignItems: 'center', padding: '9px 12px', cursor: 'pointer', flexWrap: 'wrap' }}>
                        <span style={{ color: 'var(--text3)', width: 12 }}>{open ? '▾' : '▸'}</span>
                        <span style={{ fontFamily: 'monospace', fontSize: 12 }}>#{t.trans_id}</span>
                        {t.customer && <span style={{ fontSize: 12, color: 'var(--text2)' }}>{t.customer}</span>}
                        {/* Which phone was sold — visible without expanding (owner request 2026-07-17). */}
                        {t.device && <span style={{ fontSize: 12, fontWeight: 600, color: 'var(--text)' }}>📱 {t.device}</span>}
                        <span style={{ fontSize: 11, color: 'var(--text3)' }}>{t.line_count} line{t.line_count === 1 ? '' : 's'}</span>
                        <div style={{ flex: 1 }} />
                        <span style={{ fontSize: 12, color: 'var(--text3)' }}>GP {fmt(t.gp)}</span>
                        <span style={{ fontSize: 14, fontWeight: 700 }}>{fmt(t.total)}</span>
                      </div>
                      {open && (
                        <div style={{ borderTop: '1px solid var(--border)' }}>
                          <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
                            <thead><tr style={{ background: 'var(--surface2)' }}>
                              {['Department', 'Category', 'Contract', 'Product', 'MDN', 'Serial', 'Price', 'GP'].map(h =>
                                <th key={h} style={{ textAlign: h === 'Price' || h === 'GP' ? 'right' : 'left', padding: '5px 8px', fontSize: 10, fontWeight: 600, color: 'var(--text2)' }}>{h}</th>)}
                            </tr></thead>
                            <tbody>
                              {t.lines.map((l: any, i: number) => (
                                <tr key={i} style={{ borderTop: '1px solid var(--border)' }}>
                                  <td style={{ padding: '5px 8px' }}>{l.department || '—'}</td>
                                  <td style={{ padding: '5px 8px' }}>{l.category || '—'}</td>
                                  <td style={{ padding: '5px 8px' }}>{l.contract_type || '—'}</td>
                                  <td style={{ padding: '5px 8px', fontWeight: l.is_device ? 600 : 400 }}>{l.is_device ? '📱 ' : ''}{l.product || '—'}{l.sku ? <span style={{ color: 'var(--text3)', fontWeight: 400 }}> · {l.sku}</span> : ''}</td>
                                  <td style={{ padding: '5px 8px' }}>{l.mdn || '—'}</td>
                                  <td style={{ padding: '5px 8px', fontFamily: 'monospace', fontSize: 11 }}>{l.serial || '—'}</td>
                                  <td style={{ padding: '5px 8px', textAlign: 'right' }}>{fmt(l.ext_price)}</td>
                                  <td style={{ padding: '5px 8px', textAlign: 'right' }}>{fmt(l.gp)}</td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      )}
                    </div>
                  )
                })}
              </div>
            )}
          </div>
        </div>
      )}

      {/* Data diagnostics — what the sales tables actually hold for this month */}
      {diag && (
        <div onClick={() => setDiag(null)} style={{ position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.45)', zIndex: 1000, display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 16 }}>
          <div onClick={e => e.stopPropagation()} className="card" style={{ background: 'var(--surface)', borderRadius: 12, padding: 20, width: 'min(880px,97vw)', maxHeight: '88vh', overflowY: 'auto' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
              <div style={{ fontSize: 16, fontWeight: 700 }}>🔍 Data diagnostics · {period}</div>
              <button className="btn btn-secondary" style={{ padding: '2px 10px' }} onClick={() => setDiag(null)}>✕</button>
            </div>
            <p style={{ fontSize: 12, color: 'var(--text3)', margin: '0 0 12px' }}>
              What the sales tables actually hold for this month — so a wrong tile can be traced to an unrecognized Contract Type or a missing month. Screenshot this to me if numbers still look off.
            </p>
            {diagBusy ? (
              <div style={{ padding: 40, textAlign: 'center', color: 'var(--text3)' }}>Loading…</div>
            ) : diag.error ? (
              <div style={{ padding: 20, color: 'var(--c-fg-dc2626)', fontSize: 13 }}>❌ {diag.error}</div>
            ) : (
              <>
                <div style={{ fontSize: 13, marginBottom: 12, display: 'flex', gap: 16, flexWrap: 'wrap' }}>
                  <span>Computed totals: <b>{diag.computed_actuals_totals?.activations ?? 0}</b> act · <b>{diag.computed_actuals_totals?.byod ?? 0}</b> byod · <b>{diag.computed_actuals_totals?.upgrades ?? 0}</b> upg · <b>{fmt(diag.computed_actuals_totals?.accessory_gp || 0)}</b> acc GP</span>
                  <span style={{ color: 'var(--text3)' }}>open month: {String(diag.open_month)}</span>
                </div>
                {['daily_sales_feed', 'raw_sales'].map(tbl => {
                  const d = diag[tbl] || {}
                  const dist = (obj: any) => Object.entries(obj || {}).sort((a: any, b: any) => b[1] - a[1])
                  return (
                    <div key={tbl} style={{ marginBottom: 16 }}>
                      <div style={{ fontWeight: 700, fontSize: 13, marginBottom: 4 }}>{tbl} <span style={{ fontWeight: 400, color: 'var(--text3)' }}>· {d.rows ?? 0} rows{d.periods ? ` · periods: ${Object.keys(d.periods).join(', ') || '—'}` : ''}</span></div>
                      {d.error ? <div style={{ fontSize: 12, color: 'var(--c-fg-dc2626)' }}>{d.error}</div> : (
                        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
                          {[['Contract Types', d.contract_types], ['Departments', d.departments], ['Categories', d.categories], ['Products (non-phone lines = accessories live here)', d.products_on_nonphone_lines]].map(([lbl, obj]: any) => (
                            <div key={lbl}>
                              <div style={{ fontSize: 11, fontWeight: 600, color: 'var(--text2)', marginBottom: 2 }}>{lbl}</div>
                              <div style={{ maxHeight: 200, overflowY: 'auto', border: '1px solid var(--border)', borderRadius: 6, fontSize: 12 }}>
                                {dist(obj).length === 0 ? <div style={{ padding: 8, color: 'var(--text3)' }}>—</div> : dist(obj).map(([k, v]: any) => (
                                  <div key={k} style={{ display: 'flex', justifyContent: 'space-between', padding: '3px 8px', borderTop: '1px solid var(--border)' }}>
                                    <span>{k}</span><span style={{ color: 'var(--text3)' }}>{v}</span>
                                  </div>
                                ))}
                              </div>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  )
                })}
              </>
            )}
          </div>
        </div>
      )}

      {/* SEE THE UNMATCHED TRANSACTIONS — the actual blank-contract-type activation candidates behind the
          banner count, so the owner can read off exactly which department/category/product to write a
          blank-CT activation rule for. Read-only; the SAME classifier the banner uses. */}
      {unmOpen && (
        <div onClick={() => setUnmOpen(false)} style={{ position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.45)', zIndex: 1000, display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 16 }}>
          <div onClick={e => e.stopPropagation()} className="card" style={{ background: 'var(--surface)', borderRadius: 12, padding: 20, width: 'min(860px,97vw)',  overflowY: 'auto' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
              <div style={{ fontSize: 16, fontWeight: 700 }}>🔎 Unmatched activation candidates</div>
              <button className="btn btn-secondary" style={{ padding: '2px 10px' }} onClick={() => setUnmOpen(false)}>✕</button>
            </div>
            <p style={{ fontSize: 12, color: 'var(--text3)', margin: '0 0 12px' }}>
              These are the blank-contract-type transactions that <b>could</b> be activations (they have a real sale line, not just a bill payment or accessory) but no <b>Contract type → activation bucket</b> map entry and no <b>blank-contract-type activation rule</b> matched — so they currently count as <b>0</b> activations. Find the <b>Department / Category / Product</b> pattern that identifies a real activation below, then add a blank-contract-type activation rule for it (e.g. <i>Department contains</i> <code>BrandedHandset</code> <i>and</i> <code>Rtr</code> → <b>Activation</b>). Read-only; nothing here changes a number until you add the rule.
            </p>
            {!unm ? (
              <div style={{ padding: 30, textAlign: 'center', color: 'var(--text3)' }}>{unmBusy ? 'Loading…' : ' '}</div>
            ) : unm.error ? (
              <div style={{ background: 'var(--c-bg-fef2f2)', border: '1px solid var(--c-bg-fecaca)', borderRadius: 8, padding: '8px 12px', fontSize: 12, color: 'var(--c-fg-991b1b)' }}>❌ {unm.error}</div>
            ) : (unm.by_line || []).length === 0 ? (
              <div style={{ padding: 20, textAlign: 'center', color: 'var(--text3)', fontSize: 13 }}>No unmatched activation candidates for this period — nothing to map. ✅</div>
            ) : (
              <>
                <div style={{ fontSize: 12, color: 'var(--text3)', marginBottom: 8 }}>
                  <b>{unm.counts?.blank_ct_unrecovered ?? 0}</b> unmatched transaction(s) · grouped by the fields a rule matches on (most frequent first). The counts here reconcile with the report banner.
                </div>
                <div style={{  border: '1px solid var(--border)', borderRadius: 8 }}>
                  <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12.5 }}>
                    <thead>
                      <tr style={{ background: 'var(--surface2)', textAlign: 'left' }}>
                        {['Store', 'Department', 'Category', 'Product', 'Txns', 'Lines'].map(h => (
                          <th key={h} style={{ padding: '6px 10px', whiteSpace: 'nowrap', borderBottom: '1px solid var(--border)' }}>{h}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {(unm.by_line || []).map((r: any, i: number) => (
                        <tr key={i} style={{ borderTop: '1px solid var(--border)', background: rowStripe(i) }}>
                          <td style={{ padding: '5px 10px', whiteSpace: 'nowrap' }}>{r.store || '—'}</td>
                          <td style={{ padding: '5px 10px' }}><code style={{ fontSize: 11 }}>{r.department || '(blank)'}</code></td>
                          <td style={{ padding: '5px 10px' }}><code style={{ fontSize: 11 }}>{r.category || '(blank)'}</code></td>
                          <td style={{ padding: '5px 10px' }}>{r.product_desc || '(blank)'}</td>
                          <td style={{ padding: '5px 10px', textAlign: 'right' }}>{r.transactions}</td>
                          <td style={{ padding: '5px 10px', textAlign: 'right', color: 'var(--text3)' }}>{r.lines}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                {(unm.transactions || []).length > 0 && (
                  <details style={{ marginTop: 12 }}>
                    <summary style={{ cursor: 'pointer', fontSize: 12, fontWeight: 600 }}>Show individual transactions ({(unm.transactions || []).length})</summary>
                    <div style={{ marginTop: 8, maxHeight: 260, overflowY: 'auto', display: 'flex', flexDirection: 'column', gap: 8 }}>
                      {(unm.transactions || []).map((t: any) => (
                        <div key={t.trans_id} style={{ border: '1px solid var(--border)', borderRadius: 8, padding: '6px 10px' }}>
                          <div style={{ fontSize: 12, fontWeight: 600 }}>{t.store || '—'} · {t.trans_date || ''} · <span style={{ color: 'var(--text3)', fontWeight: 400 }}>txn {t.trans_id}</span></div>
                          <div style={{ marginTop: 3, display: 'flex', flexDirection: 'column', gap: 2 }}>
                            {(t.lines || []).map((l: any, j: number) => (
                              <div key={j} style={{ fontSize: 11.5, color: 'var(--text2)' }}>
                                <code style={{ fontSize: 11 }}>{l.department || '(blank)'}</code> / <code style={{ fontSize: 11 }}>{l.category || '(blank)'}</code> — {l.product_desc || '(blank)'}
                              </div>
                            ))}
                          </div>
                        </div>
                      ))}
                    </div>
                  </details>
                )}
                <div style={{ fontSize: 11.5, color: 'var(--text3)', marginTop: 12, paddingTop: 10, borderTop: '1px solid var(--border)' }}>
                  Note: tender type is not shown — the Sales Report reads a projection without it, and activation rules match on Department / Category / Product / Transaction type (the columns above).
                </div>
              </>
            )}
          </div>
        </div>
      )}

      {/* Accessory settings — configure which departments/categories count as accessory sales */}
      {accOpen && (
        <div onClick={() => setAccOpen(false)} style={{ position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.45)', zIndex: 1000, display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 16 }}>
          <div onClick={e => e.stopPropagation()} className="card" style={{ background: 'var(--surface)', borderRadius: 12, padding: 20, width: 'min(720px,97vw)', maxHeight: '88vh', overflowY: 'auto' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
              <div style={{ fontSize: 16, fontWeight: 700 }}>⚙️ Classification settings</div>
              <button className="btn btn-secondary" style={{ padding: '2px 10px' }} onClick={() => setAccOpen(false)}>✕</button>
            </div>
            <p style={{ fontSize: 12, color: 'var(--text3)', margin: '0 0 12px' }}>
              Works with <b>any POS</b> — these lists are the actual <b>Department / product-type</b> and <b>Category</b> values found in your uploaded sales data. Tick which ones are accessory sales (a line counts if its department OR category is ticked). This drives the Accessory$ here, the Action-Plan accessory target, and — after a recalc — commission accessory pay. If the values below look wrong/empty because your POS uses different column names, map your file&apos;s columns to ours first in <a href="/commcalc/column-mapping" style={{ color: 'var(--accent)' }}>Column Mapping</a>. Leave everything unticked to fall back to the default department <code>Ondigo</code>.
            </p>
            {!accFields ? (
              <div style={{ padding: 30, textAlign: 'center', color: 'var(--text3)' }}>{accMsg || 'Loading…'}</div>
            ) : (
              <>
                {!accCanEdit && (
                  <div style={{ background: 'var(--c-bg-fef9c3)', border: '1px solid var(--c-bg-fde047)', borderRadius: 8, padding: '8px 12px', fontSize: 12, color: 'var(--c-fg-92400e)', marginBottom: 10 }}>
                    🔒 Read-only. Editing Classification settings requires the <b>Classification settings</b> permission — ask an administrator to grant it (<ScreenLink to="roles_access">Roles &amp; Access</ScreenLink> &rarr; settings permissions).
                  </div>
                )}
                <div style={{ pointerEvents: accCanEdit ? 'auto' : 'none', opacity: accCanEdit ? 1 : 0.6 }}>
                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 14 }}>
                  {([['Department / product-type', 'd', accFields.departments], ['Category', 'c', accFields.categories]] as const).map(([lbl, keyName, list]: any) => (
                    <div key={lbl}>
                      <div style={{ fontSize: 12, fontWeight: 700, marginBottom: 4 }}>{lbl} <span style={{ fontWeight: 400, color: 'var(--text3)' }}>({(list || []).length})</span></div>
                      <div style={{ maxHeight: 320, overflowY: 'auto', border: '1px solid var(--border)', borderRadius: 8, padding: 8 }}>
                        {(list || []).length === 0 ? <div style={{ fontSize: 12, color: 'var(--text3)' }}>none in this period</div> : (list || []).map((v: string) => (
                          <label key={v} style={{ display: 'flex', gap: 6, alignItems: 'center', fontSize: 13, padding: '2px 0' }}>
                            <input type="checkbox" checked={(accSel as any)[keyName].includes(v)}
                              onChange={() => setAccSel(s => ({ ...s, [keyName]: toggle((s as any)[keyName], v) }))} />
                            {v}
                          </label>
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
                {/* Product-keyword matching — for feeds (like the POS daily feed) with NO Department/Category */}
                <div style={{ marginTop: 14 }}>
                  <div style={{ fontSize: 12, fontWeight: 700, marginBottom: 4 }}>Product name contains… <span style={{ fontWeight: 400, color: 'var(--text3)' }}>(use when Department/Category are blank — a non-phone line is an accessory if its product description contains any of these)</span></div>
                  <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginBottom: 6 }}>
                    {accSel.p.map(k => (
                      <span key={k} style={{ display: 'inline-flex', gap: 4, alignItems: 'center', background: 'var(--surface2)', borderRadius: 12, padding: '2px 8px', fontSize: 12 }}>
                        {k}<span style={{ cursor: 'pointer', color: 'var(--c-fg-dc2626)', fontWeight: 700 }} onClick={() => setAccSel(s => ({ ...s, p: s.p.filter(x => x !== k) }))}>✕</span>
                      </span>
                    ))}
                    {accSel.p.length === 0 && <span style={{ fontSize: 12, color: 'var(--text3)' }}>none</span>}
                  </div>
                  <input style={{ ...sel, width: '100%' }} placeholder="e.g. case, screen, protector, charger, cable (comma-separated) — Enter to add"
                    value={kwInput} onChange={e => setKwInput(e.target.value)}
                    onKeyDown={e => { if (e.key === 'Enter') { const xs = kwInput.split(',').map(s => s.trim()).filter(Boolean); setAccSel(s => ({ ...s, p: Array.from(new Set([...s.p, ...xs])) })); setKwInput('') } }} />
                  {(accFields.products || []).length > 0 && (
                    <div style={{ marginTop: 6 }}>
                      <div style={{ fontSize: 11, color: 'var(--text3)', marginBottom: 3 }}>Products seen on non-phone lines (click to add as a keyword):</div>
                      <div style={{ maxHeight: 120, overflowY: 'auto', display: 'flex', gap: 5, flexWrap: 'wrap' }}>
                        {(accFields.products || []).slice(0, 40).map((p: string) => (
                          <span key={p} style={{ cursor: 'pointer', background: 'var(--surface)', border: '1px solid var(--border)', borderRadius: 10, padding: '2px 7px', fontSize: 11 }}
                            onClick={() => setAccSel(s => ({ ...s, p: s.p.includes(p) ? s.p : [...s.p, p] }))}>{p}</span>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
                {/* ACIMA lease tender — which Tender Type = an ACIMA/financing lease (spiff = # txns × rate) */}
                <div style={{ marginTop: 14, paddingTop: 12, borderTop: '1px solid var(--border)' }}>
                  <div style={{ fontSize: 12, fontWeight: 700, marginBottom: 4 }}>ACIMA lease tender <span style={{ fontWeight: 400, color: 'var(--text3)' }}>(tick the Tender Type(s) that = an ACIMA/financing lease — the spiff pays per such transaction; leave empty for the old &lsquo;acima&rsquo; default)</span></div>
                  <div style={{ maxHeight: 150, overflowY: 'auto', border: '1px solid var(--border)', borderRadius: 8, padding: 8 }}>
                    {(accFields.tenders || []).length === 0 ? <div style={{ fontSize: 12, color: 'var(--text3)' }}>no tender types in this period</div> : (accFields.tenders || []).map((t: string) => (
                      <label key={t} style={{ display: 'flex', gap: 6, alignItems: 'center', fontSize: 13, padding: '2px 0' }}>
                        <input type="checkbox" checked={accSel.a.includes(t)}
                          onChange={() => setAccSel(s => ({ ...s, a: s.a.includes(t) ? s.a.filter(x => x !== t) : [...s.a, t] }))} />
                        {t}
                      </label>
                    ))}
                  </div>
                </div>
                {/* BOX (device-unit) departments — drives the box count on Productivity/Ranking/Review,
                    Daily-Targets conversion, and the Sales-Report box count. Tick the POS Departments that
                    are a device "box". Multi-carrier orgs (e.g. Total Wireless IN the house org) must tick
                    the NON-Boost device departments too, or those device sales don't count as boxes. */}
                <div style={{ marginTop: 14, paddingTop: 12, borderTop: '1px solid var(--border)' }}>
                  <div style={{ fontSize: 12, fontWeight: 700, marginBottom: 4 }}>Box (device-unit) departments <span style={{ fontWeight: 400, color: 'var(--text3)' }}>(which Department values count as a device &ldquo;box&rdquo; — for productivity boxes/hr, stack ranking, review &amp; conversion. Default = the {showBoost ? 'Boost XP' : 'built-in device'} departments; a multi-carrier org must ALSO tick its other device departments.)</span></div>
                  {/* WHICH FIELD these values are matched on (§COMMCALC-114). Offered only when the
                      server sent its allowlist, so a pre-migration backend is never shown a control
                      whose value it cannot store. The field matters because a company whose feed is
                      a carrier price sheet carries ONE department value on every row and names its
                      devices in a '>>' category path — a department list cannot describe it at all,
                      and it read zero devices in silence until this control existed. */}
                  {boxGateOpts.fields.length > 0 && (
                    <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap', marginBottom: 8 }}>
                      <span style={{ fontSize: 12, color: 'var(--text3)' }}>Match on</span>
                      <select value={boxGate.field} disabled={!accCanEdit}
                        onChange={e => { setBoxGate(g => ({ ...g, field: e.target.value })); setAccSel(s => ({ ...s, box: [] })); setBoxFit(null) }}
                        style={{ fontSize: 13, padding: '3px 6px' }}>
                        {boxGateOpts.fields.map(f => <option key={f} value={f}>{BOX_FIELD_LABELS[f] || f}</option>)}
                      </select>
                      <select value={boxGate.op} disabled={!accCanEdit}
                        onChange={e => { setBoxGate(g => ({ ...g, op: e.target.value })); setBoxFit(null) }}
                        style={{ fontSize: 13, padding: '3px 6px' }}>
                        {boxGateOpts.ops.map(o => <option key={o} value={o}>{BOX_OP_LABELS[o] || o}</option>)}
                      </select>
                      <button type="button" onClick={checkBoxFit} disabled={boxFitBusy}
                        style={{ fontSize: 12, padding: '3px 10px' }}>
                        {boxFitBusy ? 'Checking…' : 'Check this against my sales'}
                      </button>
                    </div>
                  )}
                  {/* THE MEASURED FIT. Presence of a mapping is not evidence that it works, so the
                      answer is shown in the editor BEFORE the save, with the values actually present
                      in the feed when nothing matched. */}
                  {boxFit && (
                    <div style={{ fontSize: 12, marginBottom: 8, padding: '6px 8px', borderRadius: 6,
                      border: '1px solid var(--border)',
                      color: (boxFit.error || boxFit.matched === 0) ? 'var(--accent)' : 'var(--text2)' }}>
                      {boxFit.error ? <>Could not check this: {boxFit.error}</> : <>
                        <div>{boxFit.message}</div>
                        {(boxFit.unmatched_examples || []).length > 0 && (
                          <div style={{ marginTop: 4, color: 'var(--text3)' }}>
                            Present in your feed instead: {(boxFit.unmatched_examples || [])
                              .map(u => `${u.value} (${u.lines.toLocaleString()})`).join(' · ')}
                          </div>
                        )}
                        {boxFit.gate_refused ? <div style={{ marginTop: 4 }}>{boxFit.gate_refused}</div> : null}
                      </>}
                    </div>
                  )}
                  <div style={{ maxHeight: 200, overflowY: 'auto', border: '1px solid var(--border)', borderRadius: 8, padding: 8 }}>
                    {boxGateValues.length === 0 ? <div style={{ fontSize: 12, color: 'var(--text3)' }}>no {BOX_FIELD_LABELS[boxGate.field] || boxGate.field} values in this period</div> : boxGateValues.map((v: string) => (
                      <label key={v} style={{ display: 'flex', gap: 6, alignItems: 'center', fontSize: 13, padding: '2px 0' }}>
                        <input type="checkbox" checked={accSel.box.includes(v)}
                          onChange={() => { setAccSel(s => ({ ...s, box: toggle(s.box, v) })); setBoxFit(null) }} />
                        {v}
                      </label>
                    ))}
                  </div>
                  {/* A 'contains' mapping is a SUBSTRING of a path, which is rarely a whole observed
                      value, so the operator must be able to type one. Pick-don't-type stays the
                      default above; this is the escape hatch the path shape requires. */}
                  {boxGate.op !== 'equals' && (
                    <div style={{ marginTop: 6 }}>
                      <input placeholder="…or type the part of the value to match on, comma-separated"
                        disabled={!accCanEdit}
                        defaultValue={accSel.box.join(', ')}
                        onBlur={e => { setAccSel(s => ({ ...s, box: e.target.value.split(',').map(x => x.trim()).filter(Boolean) })); setBoxFit(null) }}
                        style={{ width: '100%', fontSize: 13, padding: '4px 6px' }} />
                    </div>
                  )}
                </div>
                {/* BILL-PAYMENT items — which product/item values count as a bill payment (walk-in recharge)
                    for the Daily-Targets CONVERSION metric (boxes ÷ bill-payments). Pick from the OBSERVED
                    product descriptions in the sales data (RULE THREE — matched EXACTLY, not typed). Leave
                    empty to fall back to the built-in Boost defaults (Boost RTR / Xfinity Prepaid Refill).
                    DISPLAY only — drives conversion, never a payout. */}
                <div style={{ marginTop: 14, paddingTop: 12, borderTop: '1px solid var(--border)' }}>
                  <div style={{ fontSize: 12, fontWeight: 700, marginBottom: 4 }}>Bill-payment items <span style={{ fontWeight: 400, color: 'var(--text3)' }}>(tick the product/item values that = a bill payment / walk-in recharge — drives the Daily-Targets conversion rate, boxes &divide; bill-payments. Leave empty to use the {showBoost ? 'built-in Boost defaults' : 'built-in defaults'}. Display only, no pay change.)</span></div>
                  <div style={{ fontSize: 11, marginBottom: 4, color: accSel.billpay.length === 0 ? 'var(--accent)' : 'var(--text3)' }}>
                    {accSel.billpay.length === 0
                      ? (showBoost
                          ? <>Currently using <b>Boost defaults</b> (product name contains &ldquo;Boost RTR&rdquo; or &ldquo;Xfinity Prepaid Refill&rdquo;).</>
                          : <>Currently using <b>built-in defaults</b>.</>)
                      : <><b>{accSel.billpay.length}</b> item(s) active — only these count as bill payments.</>}
                  </div>
                  <div style={{ maxHeight: 200, overflowY: 'auto', border: '1px solid var(--border)', borderRadius: 8, padding: 8 }}>
                    {(() => {
                      const opts = Array.from(new Set([...(accFields.billpay_product_options || []), ...accSel.billpay]))
                      return opts.length === 0
                        ? <div style={{ fontSize: 12, color: 'var(--text3)' }}>no products in this period</div>
                        : opts.map((v: string) => (
                          <label key={v} style={{ display: 'flex', gap: 6, alignItems: 'center', fontSize: 13, padding: '2px 0' }}>
                            <input type="checkbox" checked={hasCI(accSel.billpay, v)}
                              onChange={() => setAccSel(s => ({ ...s, billpay: toggleCI(s.billpay, v) }))} />
                            {v}
                          </label>
                        ))
                    })()}
                  </div>
                </div>
                {/* THE BILL-PAYMENT SERVICE FEE (owner ask 2026-10-03) — two settings, because they
                    answer two different questions and the second one is the one the comparison
                    depends on. "Do you charge a fee?" is DECLARED here rather than guessed from the
                    data: a day with bill payments and no fee line means the figures are right if
                    this company charges none, means the sales feed is incomplete if it does, and
                    cannot be judged either way until somebody says. While it is unanswered no store
                    is asked about those days — which is why one company's fee wording can never
                    become another company's blanket shortfall. Changes no arithmetic and no pay. */}
                <div style={{ marginTop: 14, paddingTop: 12, borderTop: '1px solid var(--border)' }}>
                  <div style={{ fontSize: 12, fontWeight: 700, marginBottom: 4 }}>Bill-payment service fee <span style={{ fontWeight: 400, color: 'var(--text3)' }}>(does this company charge customers a fee on a bill payment? The cash declaration check compares what reps declared against the sales data, and it needs this answer to read a day with no fee line correctly. No pay change.)</span></div>
                  {feePolicyOpts.length === 0
                    ? <div style={{ fontSize: 12, color: 'var(--text3)' }}>not available yet on this server</div>
                    : <>
                        <div style={{ display: 'flex', gap: 14, flexWrap: 'wrap', marginBottom: 6 }}>
                          {feePolicyOpts.map((v: string) => (
                            <label key={v} style={{ display: 'flex', gap: 6, alignItems: 'center', fontSize: 13 }}>
                              <input type="radio" name="billpay_fee_charged" checked={(feePolicy || feePolicyDefault) === v}
                                disabled={!accCanEdit} onChange={() => setFeePolicy(v)} />
                              {FEE_POLICY_COPY[v] || v}
                            </label>
                          ))}
                        </div>
                        <div style={{ fontSize: 11, color: (feePolicy || feePolicyDefault) === feePolicyDefault ? 'var(--accent)' : 'var(--text3)' }}>
                          {FEE_POLICY_NOTE[feePolicy || feePolicyDefault] || ''}
                        </div>
                        {/* What the fee line is CALLED here, and only asked for when there is one to
                            name. Empty means "use the standard wording", which follows a change to
                            it — not "none", which is the setting above. */}
                        {(feePolicy || feePolicyDefault) === FEE_POLICY_CHARGED_VALUE && (
                          <div style={{ marginTop: 10 }}>
                            <div style={{ fontSize: 12, fontWeight: 700, marginBottom: 4 }}>What the fee line is called <span style={{ fontWeight: 400, color: 'var(--text3)' }}>(the wording that appears on the sales data for the fee, e.g. the words in its product description. Separate several with commas. Leave empty to use the standard wording.)</span></div>
                            <input className="input" style={{ fontSize: 13, width: '100%' }} disabled={!accCanEdit}
                              value={feeDescInput} placeholder={feeDescs.length ? feeDescs.join(', ') : 'using the standard wording'}
                              onChange={e => setFeeDescInput(e.target.value)} />
                            {feeDescs.length > 0 && (
                              <div style={{ fontSize: 11, color: 'var(--text3)', marginTop: 4 }}>
                                Currently: <b>{feeDescs.join(', ')}</b>.{' '}
                                <button className="btn btn-secondary" style={{ fontSize: 11, padding: '1px 6px' }} disabled={!accCanEdit}
                                  onClick={() => { setFeeDescs([]); setFeeDescInput('') }}>use the standard wording</button>
                              </div>
                            )}
                          </div>
                        )}
                      </>}
                </div>
                {/* CONTRACT TYPE -> activation bucket — map the tenant's OBSERVED Contract Type values to
                    the activation buckets so a Total/non-Boost POS whose labels differ from the built-in
                    keyword set still counts activations/upgrades/BYOD on the Sales Report, Exec MTD & Daily
                    Targets. 'Auto' = built-in classifier; 'Not an activation' excludes a label. DISPLAY only. */}
                <div style={{ marginTop: 14, paddingTop: 12, borderTop: '1px solid var(--border)' }}>
                  <div style={{ fontSize: 12, fontWeight: 700, marginBottom: 4 }}>Contract type &rarr; activation bucket <span style={{ fontWeight: 400, color: 'var(--text3)' }}>(map each Contract Type value your POS uses to an activation bucket &mdash; for tenants whose labels differ from the built-in Activation / Port-In / Upgrade / BYOD set. &ldquo;Auto&rdquo; uses the built-in classifier; &ldquo;Not an activation&rdquo; excludes a label. Drives the Sales Report, Executive MTD &amp; Daily-Targets activation / upgrade counts &mdash; display only, no pay change.)</span></div>
                  <div style={{ maxHeight: 240, overflowY: 'auto', border: '1px solid var(--border)', borderRadius: 8, padding: 8 }}>
                    {(() => {
                      // Case-insensitive keys (f3): each row's select reads/writes ctMap[<lowercased label>].
                      // Rows = the period's observed contract types PLUS any ORPHANED mapped keys (mapped
                      // labels no longer present in the observed values) so they stay visible + un-mappable.
                      const obs: string[] = accFields.contract_types || []
                      const obsLower = new Set(obs.map(v => v.trim().toLowerCase()))
                      const orphans = Object.keys(ctMap).filter(k => !obsLower.has(k))
                      const rows = [
                        ...obs.map(v => ({ label: v, key: v.trim().toLowerCase(), orphan: false })),
                        ...orphans.map(k => ({ label: k, key: k, orphan: true })),
                      ]
                      if (rows.length === 0) return <div style={{ fontSize: 12, color: 'var(--text3)' }}>no contract types in this period</div>
                      return rows.map(r => (
                        <div key={r.key} style={{ display: 'flex', gap: 8, alignItems: 'center', justifyContent: 'space-between', fontSize: 13, padding: '3px 0' }}>
                          <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }} title={r.label}>
                            {r.label}{r.orphan && <span style={{ color: 'var(--text3)', fontSize: 11 }}> (mapped · not in this period)</span>}
                          </span>
                          <select style={{ ...sel, width: 190, flex: 'none' }} value={ctMap[r.key] || ''}
                            onChange={e => setCtMap(m => { const n = { ...m }; if (e.target.value) n[r.key] = e.target.value; else delete n[r.key]; return n })}>
                            <option value="">Auto (built-in)</option>
                            <option value="premium">Activation</option>
                            <option value="upgrade">Upgrade</option>
                            <option value="byod">BYOD</option>
                            <option value="none">Not an activation</option>
                          </select>
                        </div>
                      ))
                    })()}
                  </div>
                </div>
                {/* Device SET-UP FEE keywords — product-desc substrings counted toward the accessory TARGET
                    (reported separately). Default 'Device Setup Charge'. */}
                <div style={{ marginTop: 14 }}>
                  <div style={{ fontSize: 12, fontWeight: 700, marginBottom: 4 }}>Device set-up fee — product name contains… <span style={{ fontWeight: 400, color: 'var(--text3)' }}>(these lines count toward the accessory TARGET and are reported separately; default <code>Device Setup Charge</code>)</span></div>
                  <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginBottom: 6 }}>
                    {accSel.setup.map(k => (
                      <span key={k} style={{ display: 'inline-flex', gap: 4, alignItems: 'center', background: 'var(--surface2)', borderRadius: 12, padding: '2px 8px', fontSize: 12 }}>
                        {k}<span style={{ cursor: 'pointer', color: 'var(--c-fg-dc2626)', fontWeight: 700 }} onClick={() => setAccSel(s => ({ ...s, setup: s.setup.filter(x => x !== k) }))}>✕</span>
                      </span>
                    ))}
                    {accSel.setup.length === 0 && <span style={{ fontSize: 12, color: 'var(--text3)' }}>none</span>}
                  </div>
                  <input style={{ ...sel, width: '100%' }} placeholder="e.g. Device Setup Charge, Set Up Fee (comma-separated) — Enter to add"
                    value={setupInput} onChange={e => setSetupInput(e.target.value)}
                    onKeyDown={e => { if (e.key === 'Enter') { const xs = setupInput.split(',').map(s => s.trim()).filter(Boolean); setAccSel(s => ({ ...s, setup: Array.from(new Set([...s.setup, ...xs])) })); setSetupInput('') } }} />
                  {(accFields.products || []).length > 0 && (
                    <div style={{ marginTop: 6 }}>
                      <div style={{ fontSize: 11, color: 'var(--text3)', marginBottom: 3 }}>Products seen on non-phone lines (click to add):</div>
                      <div style={{ maxHeight: 90, overflowY: 'auto', display: 'flex', gap: 5, flexWrap: 'wrap' }}>
                        {(accFields.products || []).slice(0, 40).map((p: string) => (
                          <span key={p} style={{ cursor: 'pointer', background: 'var(--surface)', border: '1px solid var(--border)', borderRadius: 10, padding: '2px 7px', fontSize: 11 }}
                            onClick={() => setAccSel(s => ({ ...s, setup: s.setup.includes(p) ? s.setup : [...s.setup, p] }))}>{p}</span>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
                {/* BYOD → total boxes (mig 231). Owner 2026-07-24: the customer-phone / BYOD activation must
                    count toward "total boxes sold". Adds each BYOD transaction to the box count across the
                    Sales-Report box count, Daily-Targets conversion + attainment, and Productivity/Review. */}
                <div style={{ marginTop: 14, paddingTop: 12, borderTop: '1px solid var(--border)' }}>
                  <label style={{ display: 'flex', gap: 8, alignItems: 'center', fontSize: 13, fontWeight: 700 }}>
                    <input type="checkbox" checked={boxBuckets.includes('byod')}
                      onChange={() => setBoxBuckets(b => b.includes('byod') ? b.filter(x => x !== 'byod') : [...b, 'byod'])} />
                    Count BYOD / customer-phone toward total boxes sold
                  </label>
                  <div style={{ fontSize: 11, color: 'var(--text3)', marginTop: 4 }}>
                    A BYOD activation (customer brings their own phone) has no device box, so it isn&apos;t counted as a &ldquo;box&rdquo; by default. Tick this to count each BYOD activation as one box — it flows to the box count everywhere (Daily Targets, Productivity, stack ranking). Requires BYOD to be classified (Contract-type &rarr; activation bucket, or blank-CT activation rules). <b>Money-adjacent</b> only if a plan pays on box targets — re-run Calculate to apply.
                  </div>
                </div>
                {/* GP-report adoption (mig 250): the GP page's Acc GP / Phone Sales buckets classify through
                    THESE rules instead of the department-only Boost defaults. Off = legacy, byte-identical. */}
                <div style={{ marginTop: 14, paddingTop: 12, borderTop: '1px solid var(--border)' }}>
                  <label style={{ display: 'flex', gap: 8, alignItems: 'center', fontSize: 13, fontWeight: 700 }}>
                    <input type="checkbox" checked={gpOn} onChange={e => setGpOn(e.target.checked)} />
                    Use these rules for the Gross-Profit report buckets
                  </label>
                  <div style={{ fontSize: 11, color: 'var(--text3)', margin: '4px 0 8px' }}>
                    When on, the <a href="/commcalc/gp" style={{ color: 'var(--accent)' }}>GP report</a> counts a line in the accessory column (<b>Acc Sales</b>) using the accessory rules above (department, category, keyword, catalog) and as <b>Phone Sales</b> using the box departments — instead of the built-in default department labels. Turn this on when your POS departments don&apos;t match the built-in names (e.g. a feed where the same department holds both phones and accessories). Display-only: rep pay never reads it.
                  </div>
                </div>
                {/* CATALOG-driven accessory classification (migs 230/231). A product-catalog upload's category
                    labels a product as an accessory even when the sales line's own department/category are
                    blank. Additive — never removes a legacy accessory. */}
                <div style={{ marginTop: 14, paddingTop: 12, borderTop: '1px solid var(--border)' }}>
                  <label style={{ display: 'flex', gap: 8, alignItems: 'center', fontSize: 13, fontWeight: 700 }}>
                    <input type="checkbox" checked={catOn} onChange={e => setCatOn(e.target.checked)} />
                    Use the product catalog to classify accessories
                  </label>
                  <div style={{ fontSize: 11, color: 'var(--text3)', margin: '4px 0 8px' }}>
                    When on, a sale line whose product matches a catalog row carrying an accessory category counts as accessory sales (in addition to the department/category/keyword rules above). Upload the catalog under <a href="/commcalc/upload" style={{ color: 'var(--accent)' }}>Data Imports → Product Catalog</a>; recategorize items at <a href="/commcalc/catalog" style={{ color: 'var(--accent)' }}>Catalog Categories</a>. <b>Money-adjacent</b>: widens accessory revenue/target and (via an Incentive Plan rule keyed on <code>accessory</code>) accessory pay — re-run Calculate to apply.
                  </div>
                  {catOn && (
                    <div>
                      <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 4 }}>Catalog categories that count as accessory <span style={{ fontWeight: 400, color: 'var(--text3)' }}>(default: <code>Accessories</code>)</span></div>
                      <div style={{ maxHeight: 160, overflowY: 'auto', border: '1px solid var(--border)', borderRadius: 8, padding: 8 }}>
                        {(Array.from(new Set([...(catOpts || []), ...catCats]))).length === 0
                          ? <div style={{ fontSize: 12, color: 'var(--text3)' }}>no catalog uploaded yet — upload one first</div>
                          : Array.from(new Set([...(catOpts || []), ...catCats])).sort().map((v: string) => (
                            <label key={v} style={{ display: 'flex', gap: 6, alignItems: 'center', fontSize: 13, padding: '2px 0' }}>
                              <input type="checkbox" checked={catCats.includes(v)}
                                onChange={() => setCatCats(cs => cs.includes(v) ? cs.filter(x => x !== v) : [...cs, v])} />
                              {v}
                            </label>
                          ))}
                      </div>
                    </div>
                  )}
                </div>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: 12, gap: 8 }}>
                  <span style={{ fontSize: 12, color: accMsg.startsWith('❌') ? 'var(--c-fg-dc2626)' : 'var(--text3)' }}>{accMsg}</span>
                  <div style={{ display: 'flex', gap: 8 }}>
                    <button className="btn btn-secondary" style={{ fontSize: 13 }} disabled={!accCanEdit} onClick={() => { setAccSel({ d: [], c: [], p: [], a: [], box: [], setup: [], billpay: [] }); setKwInput(''); setSetupInput('') }}>Clear all</button>
                    <button className="btn btn-primary" style={{ fontSize: 13 }} disabled={!accCanEdit} onClick={saveAccCfg}>Save</button>
                  </div>
                </div>
                </div>
              </>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
