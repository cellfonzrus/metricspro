'use client'
import { useCallback, useEffect, useMemo, useState } from 'react'
import { api } from '@/lib/client'
import BracketGrid from '@/components/commcalc/BracketGrid'
// The one home for "how does a person pick a date here": a bare `<input type="date">` opens its
// calendar only from the glyph at the right edge, so a click anywhere else makes the person type the
// date digit by digit. `prove_date_field` ratchets on that and caught this page.
import DateField from '@/components/DateField'
// Both tables here are data tables, so both sort. `harness_table_sort_lock` ratchets on that and
// caught this page; the backlog it checks against is SHRINK-ONLY, so the answer is to wire the hook,
// never to register a new page as pending debt.
import { SortableTh, useTableSort } from '@/components/SortableTh'

// THE BRACKET RULE AND GRID, DECLARED (index §COMMCALC-147).
//
// OWNER DIRECTIVE 2027-01-01: "the grid could be customizable with admin rights, but prefill now
// with current data".
//
// ★ THE COLUMNS ARE THE TENANT'S OWN WORDS AND THEY ARRIVE AS DATA. Not one metric, bracket, size
// band or carrier name is written in this file. `editor.columns` is what this organization declared
// a window rule for, computed by the server from its own rows — so a tenant measuring something
// this repository has never heard of gets a control for it, and no tenant is ever offered another
// tenant's vocabulary (owner directive 2026-10-30, the one place a house default is BANNED).
//
// ★ NOTHING DECLARED MEANS NO BAND FORM, IN WORDS. With no rule there is no metric a floor could be
// set against, so the band form is not shown and the server's own sentence is — a form offering
// columns nobody named would write floors the measurement never reads.
//
// ★ THE READ IS SCREEN 1's. This page calls the same endpoint the grid screen does rather than a
// read of its own: one question, one answer, and a column added later cannot reach only one of them.
//
// ★ THE LOCK, NOT THE BROWSER, IS WHAT KEEPS THIS HONEST. `may_declare` only decides what is
// rendered; every write is refused by the API for a caller without the grant, so hiding a button is
// a courtesy and never the control.

type Policy = {
  id?: string
  metric_key: string; sort_order: number | null
  replenishments_required: number; lookback_months: number; window_months: number
  min_activations: number; apply_offset_days: number
  counted_until?: string | null; measured_at: string | null
  effective_date?: string | null; notes?: string | null
  carrier_id?: string | null
}
type GridRow = {
  id?: string
  store_size_key: string; store_size_label?: string | null
  size_min_doors?: number | null; size_max_doors?: number | null
  bracket: string
  min_rate: Record<string, number | null> | null
  rung_pct: Record<string, number | null> | null
  ladder_total_pct?: number | null
  effective_date?: string | null; notes?: string | null
  carrier_id?: string | null
}
type Editor = {
  may_declare: boolean
  columns: string[]
  policy_fields: string[]
  grid_fields: string[]
  measured_at_options: string[]
  no_policy_note: string
  locked_note: string
}
type Payload = {
  org_id: string
  policies: Policy[]; grid: GridRow[]
  notice: string
  editor: Editor
}

const NO_EDITOR: Editor = {
  may_declare: false, columns: [], policy_fields: [], grid_fields: [],
  measured_at_options: [], no_policy_note: '', locked_note: '',
}
const EMPTY: Payload = { org_id: '', policies: [], grid: [], notice: '', editor: NO_EDITOR }

/** A percentage typed as 57 or as 0.57 is the same floor, and the one that is stored is a FRACTION.
 *  A carrier states these as percentages and a reader types what the statement says, so a value
 *  above one is read as a percentage. Below or equal to one it is already a fraction and is kept —
 *  which leaves exactly one ambiguous value, 1, and it is read as the fraction, because a band whose
 *  floor is every single line is a real declaration and a 1% floor is not. */
function asFraction(text: string): number | null {
  const t = (text || '').trim().replace('%', '')
  if (!t) return null
  const n = Number(t)
  if (!Number.isFinite(n)) return null
  return n > 1 ? n / 100 : n
}

function asPercentText(value: number | null | undefined): string {
  if (value === null || value === undefined) return ''
  return String(Math.round(value * 1000) / 10)
}

function num(text: string): number | null {
  const t = (text || '').trim()
  if (!t) return null
  const n = Number(t)
  return Number.isFinite(n) ? n : null
}

// The header padding the rest of this page's cells use, as an inline style: `SortableTh` takes the
// caller's own <th> styling through `style` so a retrofit is a tag swap, not a restyle.
const TH: React.CSSProperties = { padding: '8px 12px' }

export default function MrBracketSetupPage() {
  const [data, setData] = useState<Payload>(EMPTY)
  const [loading, setLoading] = useState(true)
  const [err, setErr] = useState('')
  const [saved, setSaved] = useState('')
  const [reloads, setReloads] = useState(0)

  // One draft per form. They start empty: a form pre-filled with a plausible-looking threshold is a
  // declaration nobody made, and this screen's whole job is that every number in it was typed.
  const [rule, setRule] = useState<Record<string, string>>({})
  const [band, setBand] = useState<Record<string, string>>({})
  const [floors, setFloors] = useState<Record<string, string>>({})

  useEffect(() => {
    let live = true
    api('/api/v1/commcalc/mr-bracket-grid')
      .then((r: Payload) => {
        if (!live) return
        setData({ ...EMPTY, ...(r || {}), editor: { ...NO_EDITOR, ...((r || {}).editor || {}) } })
        setErr('')
      })
      .catch((e: unknown) => {
        if (!live) return
        setErr(e instanceof Error ? e.message : String(e))
        setData(EMPTY)
      })
      .finally(() => { if (live) setLoading(false) })
    return () => { live = false }
  }, [reloads])

  const ed = data.editor
  const columns = ed.columns
  // ★ BOTH TABLES OPEN IN THE ORDER THE DECLARATION ITSELF PRODUCED, which is what `initial = null`
  // means to `useTableSort`. That matters more here than on most screens: the rules table's order IS
  // the fallback order the resolver tries the windows in, so the first row is the rule that decides
  // unless it has too few activations. A sort is something the reader asks for, never something this
  // page imposes on a sequence that carries meaning.
  const policyGet = useCallback((p: Policy, f: string) => {
    if (f === 'order') return p.sort_order ?? 0
    if (f === 'metric') return p.metric_key || ''
    if (f === 'replenishments') return p.replenishments_required ?? 0
    if (f === 'lookback') return p.lookback_months ?? 0
    if (f === 'window') return p.window_months ?? 0
    if (f === 'minimum') return p.min_activations ?? 0
    if (f === 'offset') return p.apply_offset_days ?? 0
    if (f === 'measured_at') return p.measured_at || ''
    return p.effective_date || ''
  }, [])
  const policySort = useTableSort(data.policies, policyGet)
  // The floor columns are the TENANT'S metrics, so the field name of a floor column is that metric's
  // own key and the getter reads it out of the row's declared floors — no column list of our own.
  const bandGet = useCallback((g: GridRow, f: string) => {
    if (f === 'size') return g.store_size_label || g.store_size_key || ''
    if (f === 'bracket') return g.bracket || ''
    if (f === 'from') return g.effective_date || ''
    const v = (g.min_rate || {})[f]
    return v === null || v === undefined ? null : v
  }, [])
  const bandSort = useTableSort(data.grid, bandGet)
  const sizes = useMemo(
    () => Array.from(new Set(data.grid.map(g => g.store_size_key).filter(Boolean))),
    [data.grid])

  async function send(path: string, body: unknown) {
    setErr(''); setSaved('')
    try {
      await api(path, { method: 'POST', body: JSON.stringify(body) })
      setSaved('Saved.')
      setReloads(n => n + 1)
      return true
    } catch (e: unknown) {
      setErr(e instanceof Error ? e.message : String(e))
      return false
    }
  }

  async function remove(path: string) {
    setErr(''); setSaved('')
    try {
      await api(path, { method: 'DELETE' })
      setSaved('Withdrawn.')
      setReloads(n => n + 1)
    } catch (e: unknown) {
      setErr(e instanceof Error ? e.message : String(e))
    }
  }

  async function saveRule() {
    const ok = await send('/api/v1/commcalc/mr-bracket-policy', {
      metric_key: (rule.metric_key || '').trim(),
      sort_order: num(rule.sort_order),
      replenishments_required: num(rule.replenishments_required),
      lookback_months: num(rule.lookback_months),
      window_months: num(rule.window_months),
      min_activations: num(rule.min_activations),
      apply_offset_days: num(rule.apply_offset_days),
      measured_at: rule.measured_at || null,
      effective_date: rule.effective_date || null,
      notes: rule.notes || null,
    })
    if (ok) setRule({})
  }

  async function saveBand() {
    const minRate: Record<string, number> = {}
    for (const c of columns) {
      const v = asFraction(floors[c] || '')
      if (v !== null) minRate[c] = v
    }
    const ok = await send('/api/v1/commcalc/mr-bracket-grid-row', {
      store_size_key: (band.store_size_key || '').trim(),
      store_size_label: band.store_size_label || null,
      size_min_doors: num(band.size_min_doors),
      size_max_doors: num(band.size_max_doors),
      bracket: (band.bracket || '').trim(),
      min_rate: minRate,
      rung_pct: {},
      ladder_total_pct: num(band.ladder_total_pct),
      effective_date: band.effective_date || null,
      notes: band.notes || null,
    })
    if (ok) { setBand({}); setFloors({}) }
  }

  const input = 'w-full rounded border border-gray-300 px-2 py-1 text-sm'
  const label = 'block text-xs font-medium text-gray-600 mb-1'

  return (
    <div className="p-6 space-y-6">
      <header className="space-y-1">
        <h1 className="text-xl font-semibold">Replenishment brackets — setup</h1>
        <p className="text-sm text-gray-600">
          The rule that says how a quarter is measured, and the bands it is measured against. Every
          screen in this workflow reads these two declarations and holds no threshold of its own.
        </p>
      </header>

      {err && <div className="rounded border border-red-300 bg-red-50 p-3 text-sm text-red-800">{err}</div>}
      {saved && <div className="rounded border border-green-300 bg-green-50 p-3 text-sm text-green-800">{saved}</div>}
      {loading && <div className="text-sm text-gray-500">Loading…</div>}

      {!loading && data.notice && (
        <div className="rounded border border-amber-300 bg-amber-50 p-4 text-sm text-amber-900">
          {data.notice}
        </div>
      )}

      {!loading && !ed.may_declare && ed.locked_note && (
        <div className="rounded border border-gray-300 bg-gray-50 p-4 text-sm text-gray-700">
          {ed.locked_note}
        </div>
      )}

      {!loading && data.grid.length > 0 && (
        <section className="space-y-2">
          <h2 className="text-sm font-semibold text-gray-700">What is declared today</h2>
          <BracketGrid rows={data.grid} />
        </section>
      )}

      {/* ── the rule ───────────────────────────────────────────────────────────────────────── */}
      {!loading && (
        <section className="space-y-3">
          <h2 className="text-sm font-semibold text-gray-700">
            The window rules, in the order they are tried
          </h2>
          <p className="text-xs text-gray-500">
            The order matters: the first rule whose window can be measured is the one that governs,
            and a rule below it is only reached when the one above has too few activations.
          </p>
          <div className="overflow-x-auto">
            <table className="min-w-full text-sm">
              <thead className="bg-gray-50 text-left text-xs uppercase text-gray-500">
                <tr>
                  <SortableTh field="order" sort={policySort.sort} onSort={policySort.toggle}
                    style={TH}>Order</SortableTh>
                  <SortableTh field="metric" sort={policySort.sort} onSort={policySort.toggle}
                    style={TH}>Measures</SortableTh>
                  <SortableTh field="replenishments" sort={policySort.sort} onSort={policySort.toggle}
                    style={TH}>Replenishments</SortableTh>
                  <SortableTh field="lookback" sort={policySort.sort} onSort={policySort.toggle}
                    style={TH}>Look-back (months)</SortableTh>
                  <SortableTh field="window" sort={policySort.sort} onSort={policySort.toggle}
                    style={TH}>Window (months)</SortableTh>
                  <SortableTh field="minimum" sort={policySort.sort} onSort={policySort.toggle}
                    style={TH}>Minimum activations</SortableTh>
                  <SortableTh field="offset" sort={policySort.sort} onSort={policySort.toggle}
                    style={TH}>Applies after (days)</SortableTh>
                  <SortableTh field="measured_at" sort={policySort.sort} onSort={policySort.toggle}
                    style={TH}>Measured at</SortableTh>
                  <SortableTh field="from" sort={policySort.sort} onSort={policySort.toggle}
                    style={TH}>From</SortableTh>
                  {ed.may_declare && <th className="px-3 py-2" />}
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100">
                {data.policies.length === 0 && (
                  <tr><td colSpan={10} className="px-3 py-3 text-gray-500">
                    {ed.no_policy_note || 'No window rule is declared yet.'}
                  </td></tr>
                )}
                {policySort.sorted.map((p, i) => (
                  <tr key={p.id || `${p.metric_key}-${i}`}>
                    <td className="px-3 py-2">{p.sort_order ?? '—'}</td>
                    <td className="px-3 py-2 font-medium">{p.metric_key}</td>
                    <td className="px-3 py-2">{p.replenishments_required}</td>
                    <td className="px-3 py-2">{p.lookback_months}</td>
                    <td className="px-3 py-2">{p.window_months}</td>
                    <td className="px-3 py-2">{p.min_activations}</td>
                    <td className="px-3 py-2">{p.apply_offset_days}</td>
                    <td className="px-3 py-2">{p.measured_at || '—'}</td>
                    <td className="px-3 py-2">{p.effective_date || '—'}</td>
                    {ed.may_declare && (
                      <td className="px-3 py-2 text-right">
                        <button
                          className="text-xs text-red-700 underline"
                          onClick={() => p.id && remove(`/api/v1/commcalc/mr-bracket-policy/${p.id}`)}
                        >Withdraw</button>
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {ed.may_declare && (
            <div className="rounded border border-gray-200 p-4 space-y-3">
              <h3 className="text-sm font-medium">Add a window rule</h3>
              <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
                <div>
                  <span className={label}>What it measures</span>
                  <input className={input} value={rule.metric_key || ''}
                    placeholder="the carrier&apos;s own name for it"
                    onChange={e => setRule({ ...rule, metric_key: e.target.value })} />
                </div>
                <div>
                  <span className={label}>Order tried</span>
                  <input className={input} inputMode="numeric" value={rule.sort_order || ''}
                    onChange={e => setRule({ ...rule, sort_order: e.target.value })} />
                </div>
                <div>
                  <span className={label}>Replenishments required</span>
                  <input className={input} inputMode="numeric" value={rule.replenishments_required || ''}
                    onChange={e => setRule({ ...rule, replenishments_required: e.target.value })} />
                </div>
                <div>
                  <span className={label}>Look-back (months)</span>
                  <input className={input} inputMode="numeric" value={rule.lookback_months || ''}
                    onChange={e => setRule({ ...rule, lookback_months: e.target.value })} />
                </div>
                <div>
                  <span className={label}>Window length (months)</span>
                  <input className={input} inputMode="numeric" value={rule.window_months || ''}
                    onChange={e => setRule({ ...rule, window_months: e.target.value })} />
                </div>
                <div>
                  <span className={label}>Minimum activations</span>
                  <input className={input} inputMode="numeric" value={rule.min_activations || ''}
                    onChange={e => setRule({ ...rule, min_activations: e.target.value })} />
                </div>
                <div>
                  <span className={label}>Applies after (days)</span>
                  <input className={input} inputMode="numeric" value={rule.apply_offset_days || ''}
                    onChange={e => setRule({ ...rule, apply_offset_days: e.target.value })} />
                </div>
                <div>
                  <span className={label}>Measured at</span>
                  <select className={input} value={rule.measured_at || ''}
                    onChange={e => setRule({ ...rule, measured_at: e.target.value })}>
                    <option value="">—</option>
                    {ed.measured_at_options.map(o => <option key={o} value={o}>{o}</option>)}
                  </select>
                </div>
                <div>
                  <span className={label}>Effective from</span>
                  <DateField className={input} aria-label="Rule effective from"
                    value={rule.effective_date || ''}
                    onChange={e => setRule({ ...rule, effective_date: e.target.value })} />
                </div>
                <div className="col-span-2 md:col-span-3">
                  <span className={label}>Notes</span>
                  <input className={input} value={rule.notes || ''}
                    onChange={e => setRule({ ...rule, notes: e.target.value })} />
                </div>
              </div>
              <button className="rounded bg-gray-900 px-3 py-1.5 text-sm text-white" onClick={saveRule}>
                Save the rule
              </button>
            </div>
          )}
        </section>
      )}

      {/* ── the bands ──────────────────────────────────────────────────────────────────────── */}
      {!loading && ed.may_declare && columns.length === 0 && (
        <div className="rounded border border-amber-300 bg-amber-50 p-4 text-sm text-amber-900">
          {ed.no_policy_note}
        </div>
      )}

      {!loading && ed.may_declare && columns.length > 0 && (
        <section className="space-y-3">
          <h2 className="text-sm font-semibold text-gray-700">Add a band</h2>
          <p className="text-xs text-gray-500">
            A floor is the lowest reading that still falls in this band. Type what the carrier&apos;s
            own statement says — 57 and 0.57 are read as the same floor. A metric left empty is not
            declared for this band, which is different from a floor of zero.
          </p>
          <div className="rounded border border-gray-200 p-4 space-y-3">
            <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
              <div>
                <span className={label}>Store-size band</span>
                <input className={input} list="mr-size-keys" value={band.store_size_key || ''}
                  onChange={e => setBand({ ...band, store_size_key: e.target.value })} />
                <datalist id="mr-size-keys">
                  {sizes.map(s => <option key={s} value={s} />)}
                </datalist>
              </div>
              <div>
                <span className={label}>Band name</span>
                <input className={input} value={band.bracket || ''}
                  placeholder="as the carrier names it"
                  onChange={e => setBand({ ...band, bracket: e.target.value })} />
              </div>
              <div>
                <span className={label}>Doors, from</span>
                <input className={input} inputMode="numeric" value={band.size_min_doors || ''}
                  onChange={e => setBand({ ...band, size_min_doors: e.target.value })} />
              </div>
              <div>
                <span className={label}>Doors, to</span>
                <input className={input} inputMode="numeric" value={band.size_max_doors || ''}
                  onChange={e => setBand({ ...band, size_max_doors: e.target.value })} />
              </div>
              {columns.map(c => (
                <div key={c}>
                  <span className={label}>{c} floor (%)</span>
                  <input className={input} inputMode="decimal" value={floors[c] || ''}
                    onChange={e => setFloors({ ...floors, [c]: e.target.value })} />
                </div>
              ))}
              <div>
                <span className={label}>Effective from</span>
                <DateField className={input} aria-label="Band effective from"
                  value={band.effective_date || ''}
                  onChange={e => setBand({ ...band, effective_date: e.target.value })} />
              </div>
              <div className="col-span-2 md:col-span-3">
                <span className={label}>Notes</span>
                <input className={input} value={band.notes || ''}
                  onChange={e => setBand({ ...band, notes: e.target.value })} />
              </div>
            </div>
            <button className="rounded bg-gray-900 px-3 py-1.5 text-sm text-white" onClick={saveBand}>
              Save the band
            </button>
          </div>
        </section>
      )}

      {!loading && data.grid.length > 0 && ed.may_declare && (
        <section className="space-y-2">
          <h2 className="text-sm font-semibold text-gray-700">Withdraw a band</h2>
          <div className="overflow-x-auto">
            <table className="min-w-full text-sm">
              <thead className="bg-gray-50 text-left text-xs uppercase text-gray-500">
                <tr>
                  <SortableTh field="size" sort={bandSort.sort} onSort={bandSort.toggle}
                    style={TH}>Store size</SortableTh>
                  <SortableTh field="bracket" sort={bandSort.sort} onSort={bandSort.toggle}
                    style={TH}>Band</SortableTh>
                  {columns.map(c => (
                    <SortableTh key={c} field={c} sort={bandSort.sort} onSort={bandSort.toggle}
                      style={TH}>{c} floor</SortableTh>
                  ))}
                  <SortableTh field="from" sort={bandSort.sort} onSort={bandSort.toggle}
                    style={TH}>From</SortableTh>
                  <th className="px-3 py-2" />
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100">
                {bandSort.sorted.map((g, i) => (
                  <tr key={g.id || `${g.store_size_key}-${g.bracket}-${i}`}>
                    <td className="px-3 py-2">{g.store_size_label || g.store_size_key}</td>
                    <td className="px-3 py-2 font-medium">{g.bracket}</td>
                    {columns.map(c => (
                      <td key={c} className="px-3 py-2">
                        {(g.min_rate || {})[c] === null || (g.min_rate || {})[c] === undefined
                          ? '—' : `${asPercentText((g.min_rate || {})[c])}%`}
                      </td>
                    ))}
                    <td className="px-3 py-2">{g.effective_date || '—'}</td>
                    <td className="px-3 py-2 text-right">
                      <button
                        className="text-xs text-red-700 underline"
                        onClick={() => g.id && remove(`/api/v1/commcalc/mr-bracket-grid-row/${g.id}`)}
                      >Withdraw</button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  )
}
