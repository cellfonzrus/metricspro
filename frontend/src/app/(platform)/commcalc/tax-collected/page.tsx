'use client'
import { useState, useEffect, Fragment } from 'react'
import { api, fmt, ORG_ID } from '@/lib/client'
import { usePeriod } from '@/lib/period-context'
import { ReportExportBar } from '@/components/ReportExportBar'
import StandardFilterBar from '@/components/StandardFilterBar'
import { emptyStandardFilter, filterRows, type StandardFilterValue } from '@/lib/standard-filters'
import SalesTaxRateLink from '@/components/SalesTaxRateLink'
import DrillDownPanel, {
  DrillTileLinks, useDrillTile, type DrillExtraColumn, type DrillPanel, type DrillRow,
} from '@/components/DrillDownPanel'
import { narrowPanel, agreesToTheCent } from '@/lib/drill-narrow'
import { rowStripe } from '@/lib/surface'

// WHERE EVERY FIGURE CAME FROM (index §CORE-17.3u). The server serves a panel per measured figure
// from commcalc/sales_outcome_drilldown.py, folded over the SAME store rows this page prints, plus
// one per tender bucket and one per store over that store's own DAY rows.
//
// THIS PAGE FOLDS ITS OWN TILES IN THE BROWSER, so every panel is NARROWED to the stores its store
// and market pickers leave on screen (lib/drill-narrow, index §CORE-17.3d) and each tile reads its
// number off its narrowed panel through the shared `agreesToTheCent` gate — the tile and its
// evidence are one fold by construction. ONE predicate narrows all three row shapes, because every
// row of every panel here carries its STORE in its row key. `harness_batch21_drilldown.py` §G fails
// the build if that stops being true, in both directions.
//
// WHAT GETS NO LINK, AND WHY. The effective tax rate is a rate (§CORE-17.3h) and the two figures it
// divides are the ones that open. NON-TAXABLE SALES has no panel at all: the server takes that
// company figure as a subtraction between two totals rather than folding it from these rows
// (§CORE-17.3k), the two it is the difference of both open, and the per-tender non-taxable figures —
// which the producer does fold per row — open from the tender table below.
const TAX_DRILL_COLUMNS: DrillExtraColumn[] = [
  { header: 'Market', get: (r: DrillRow) => String(r.fields?.market ?? '—'),
    sortValue: (r: DrillRow) => String(r.fields?.market ?? '') },
  { header: 'Taxable sales', get: (r: DrillRow) => String(r.fields?.['taxable sales'] ?? '—'),
    sortValue: (r: DrillRow) => Number(r.fields?.['taxable sales'] ?? 0) },
  { header: 'Non-taxable sales', get: (r: DrillRow) => String(r.fields?.['non-taxable sales'] ?? '—'),
    sortValue: (r: DrillRow) => Number(r.fields?.['non-taxable sales'] ?? 0) },
  { header: 'Return lines', get: (r: DrillRow) => String(r.fields?.['return lines'] ?? '—'),
    sortValue: (r: DrillRow) => Number(r.fields?.['return lines'] ?? 0) },
]

// Tax Collected — per-store drill-down with a date-range + store multi-select + market multi-select.
// Tax is sourced from the UNIFIED sales set (raw_sales ∪ daily_sales_feed deduped by trans_id) on the
// backend, so a feed-only tenant still gets a report. Store/market filters are RULE THREE pickers over the
// values that actually appear in the data (markets come from store_mapping). RULE FOUR exports honor the
// active filters (Excel/PDF via ExportButtons).

type Day = { date: string; tax: number; revenue: number; taxable_revenue: number
             untaxed_revenue: number; effective_rate: number }
type Bucket = { sales: number; taxable_revenue: number; untaxed_revenue: number; tax: number }
type Tender = Record<'cash' | 'card' | 'financing' | 'other' | 'mixed', Bucket>
type Store = { store: string; market: string; tax: number; revenue: number; taxable_revenue: number
               untaxed_revenue: number; effective_rate: number; tender: Tender; days: Day[] }
const TENDERS: { key: keyof Tender; label: string }[] = [
  { key: 'cash', label: 'Cash' }, { key: 'card', label: 'Credit / debit card' },
  { key: 'financing', label: 'Financing' }, { key: 'other', label: 'Other' },
  { key: 'mixed', label: 'Mixed tender' },
]

export default function TaxCollectedPage() {
  const { period, setPeriod, periods } = usePeriod()
  const [data, setData] = useState<any>(null)
  const [loading, setLoading] = useState(true)
  // THE STANDARD FILTERS, NOT A PAIR OF PRIVATE PICKERS (owner directive 2026-12-14 + the project's
  // report rule). The whole value lives in one piece of state — a page that rebuilds it per render
  // from the dimensions it reads itself drops every other dimension, the Manager pick included
  // (measured on /commcalc/gp the night §CORE-86 shipped).
  const [filt, setFilt] = useState<StandardFilterValue>(() => emptyStandardFilter())
  const [start, setStart] = useState('')
  const [end, setEnd] = useState('')
  // The dates the QUERY uses, debounced away from the ones the inputs show. A native <input type="date">
  // fires onChange on every segment you touch (month, then day, then year), so binding the fetch straight
  // to `start`/`end` meant a round trip per keystroke — see the note on `firstLoad` below for why that was
  // not merely wasteful (owner bug report 2026-09-07: "every time you pick the date it is refreshing itself").
  const [qStart, setQStart] = useState('')
  const [qEnd, setQEnd] = useState('')
  const [open, setOpen] = useState<Record<string, boolean>>({})
  // FIRST load blanks the page for a spinner; every later refetch keeps the previous rows on screen. The
  // filter bar is rendered OUTSIDE the loading branch (below) for the same reason: it is a control, not
  // content, and unmounting the date input the user is currently typing into is what made this unusable.
  const [firstLoad, setFirstLoad] = useState(true)

  // 600ms, and only ever a COMPLETE date. A half-typed value is not a range the user meant, and
  // refetching on it is what made the page feel like it was fighting the person entering the range.
  // The no-op guard stops the very first tick (both already '') from firing a duplicate fetch.
  useEffect(() => {
    const ok = (v: string) => v === '' || v.length === 10
    if (!ok(start) || !ok(end)) return
    if (start === qStart && end === qEnd) return
    const t = setTimeout(() => { setQStart(start); setQEnd(end) }, 600)
    return () => clearTimeout(t)
  }, [start, end, qStart, qEnd])

  useEffect(() => {
    setLoading(true)
    const qs = `org_id=${ORG_ID}&period=${encodeURIComponent(period)}`
      + (qStart ? `&start=${qStart}` : '') + (qEnd ? `&end=${qEnd}` : '')
    api(`/api/v1/commcalc/tax-collected?${qs}`)
      .then(setData).catch(e => setData({ error: e?.message || String(e) }))
      .finally(() => { setLoading(false); setFirstLoad(false) })
  }, [period, qStart, qEnd])

  const allStores: Store[] = data?.stores || []
  // ONE MATCHER, THE SHARED ONE. It carries the manager pick (resolved into stores/reps/markets),
  // the store pick resolved into every spelling of those stores, and the rule that a manager whose
  // coverage this caller may not see EMPTIES the report rather than widening it.
  const rows = filterRows(allStores, filt, { store: s => s.store, market: s => s.market || '' })
  const tax = rows.reduce((a, r) => a + (r.tax || 0), 0)
  const revenue = rows.reduce((a, r) => a + (r.revenue || 0), 0)
  // The rate is tax over the sales that WERE TAXED, not over every sale. Dividing by all sales gave
  // "2.23%" on the house org's August — no jurisdiction charges that — because 73% of the base was bill
  // payments and device set-up fees, both taxed $0.00 by construction (owner report 2026-09-07).
  const taxable = rows.reduce((a, r) => a + (r.taxable_revenue || 0), 0)
  // Non-taxable comes from the backend per row now (owner 2026-09-07: "segregate the sales from
  // taxable and non taxable sales") rather than being inferred by subtraction here.
  const untaxed = rows.reduce((a, r) => a + (r.untaxed_revenue ?? ((r.revenue || 0) - (r.taxable_revenue || 0))), 0)
  const effRate = taxable ? (100 * tax / taxable) : 0
  const tender = TENDERS.map(t => ({
    ...t,
    sales: rows.reduce((a, r) => a + (r.tender?.[t.key]?.sales || 0), 0),
    taxable: rows.reduce((a, r) => a + (r.tender?.[t.key]?.taxable_revenue || 0), 0),
    untaxed: rows.reduce((a, r) => a + (r.tender?.[t.key]?.untaxed_revenue || 0), 0),
    tax: rows.reduce((a, r) => a + (r.tender?.[t.key]?.tax || 0), 0),
  })).filter(t => t.sales || t.tax)
  // The window the SERVER actually read (it spans whole months for a cross-month range), not what the
  // inputs happen to show mid-edit.
  const rangeLabel = data?.window || (start || end ? `${start || '…'} → ${end || '…'}` : period)

  // THE PANELS, NARROWED TO THE STORES ON SCREEN — matched on the STORE in the row key the server
  // served with every drill row. The company rows are per store, the tender rows are per store, and
  // each store's own panel holds its DAY rows: all three carry `store`, so one predicate narrows
  // every one of them and a day row is never orphaned by a key it does not have.
  const taxPanels: Record<string, DrillPanel> = data?.drilldown || {}
  const shownStores = new Set(rows.map(r => r.store))
  const taxNarrowed: Record<string, DrillPanel> = {}
  Object.keys(taxPanels).forEach(k => {
    const p = narrowPanel(taxPanels[k], (r: DrillRow) => {
      const st = String(r.row_key?.store ?? '')
      return st === '' ? true : shownStores.has(st)
    })
    if (p) taxNarrowed[k] = p
  })
  // THIS PAGE'S OWN FOLD, per panel key — what the gate compares each panel against. A figure the
  // page does not fold is not in here and is simply not offered, rather than offered ungated.
  const folded: Record<string, number> = { tax, revenue, taxable_revenue: taxable }
  tender.forEach(t => {
    folded[`tender.${t.key}.sales`] = t.sales
    folded[`tender.${t.key}.taxable_revenue`] = t.taxable
    folded[`tender.${t.key}.untaxed_revenue`] = t.untaxed
    folded[`tender.${t.key}.tax`] = t.tax
  })
  rows.forEach(r => { folded[`store.${r.store}.tax`] = r.tax || 0 })
  // Each tile reads its number off its narrowed panel where the two agree to the cent, through the
  // SHARED gate, and keeps this page's own fold where they do not. A disagreement costs the drill
  // link, never the number.
  const taxTile = (k: string): number => {
    const n = folded[k] || 0
    return agreesToTheCent(taxNarrowed[k], n) ? Number(taxNarrowed[k]?.figure?.amount ?? n) : n
  }
  const taxDrill = useDrillTile(
    taxNarrowed, (k, p) => !(k in folded) || agreesToTheCent(p, folded[k] || 0))

  // RULE FOUR §3c: export the CURRENTLY-VISIBLE (filtered) rows to Excel/PDF/Print + Send (email/WhatsApp).
  const dayRows = rows.flatMap(s => s.days.map(d => ({ store: s.store, market: s.market, ...d })))
  const exportSheets = [
    { name: 'By store', rows, columns: [
      { header: 'Store', get: (r: any) => r.store },
      { header: 'Market', get: (r: any) => r.market || '' },
      { header: 'Tax collected', get: (r: any) => r.tax, money: true },
      { header: 'Total sales (pre-tax)', get: (r: any) => r.revenue, money: true },
      { header: 'Taxable sales', get: (r: any) => r.taxable_revenue, money: true },
      { header: 'Non-taxable sales', get: (r: any) => r.untaxed_revenue, money: true },
      { header: 'Effective rate %', get: (r: any) => r.effective_rate },
      { header: 'Cash sales', get: (r: any) => r.tender?.cash?.sales ?? 0, money: true },
      { header: 'Card sales', get: (r: any) => r.tender?.card?.sales ?? 0, money: true },
      { header: 'Financing sales', get: (r: any) => r.tender?.financing?.sales ?? 0, money: true },
    ] },
    { name: 'By store & day', rows: dayRows, columns: [
      { header: 'Store', get: (r: any) => r.store },
      { header: 'Market', get: (r: any) => r.market || '' },
      { header: 'Date', get: (r: any) => r.date },
      { header: 'Tax collected', get: (r: any) => r.tax, money: true },
      { header: 'Total sales (pre-tax)', get: (r: any) => r.revenue, money: true },
      { header: 'Taxable sales', get: (r: any) => r.taxable_revenue, money: true },
      { header: 'Non-taxable sales', get: (r: any) => r.untaxed_revenue, money: true },
      { header: 'Effective rate %', get: (r: any) => r.effective_rate },
      { header: 'Cash sales', get: (r: any) => r.tender?.cash?.sales ?? 0, money: true },
      { header: 'Card sales', get: (r: any) => r.tender?.card?.sales ?? 0, money: true },
      { header: 'Financing sales', get: (r: any) => r.tender?.financing?.sales ?? 0, money: true },
    ] },
  ]

  return (
    <div>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: 16, gap: 12, flexWrap: 'wrap' }}>
        <div>
          <h1 style={{ fontSize: 22, fontWeight: 700, margin: 0 }}>🧾 Tax Collected</h1>
          <p className="pg-note" style={{ color: 'var(--text2)', fontSize: 14, margin: '4px 0 0', maxWidth: 720 }}>
            Retail sales tax collected per store, from the unified sales transactions. Merchandise (ext
            price) is pre-tax; this is the tax on top the customer paid. Drill a store to its daily detail.
          </p>
        </div>
        <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
          {/* The rate on this page is OBSERVED (tax / taxable sales). When it is wrong the fix is a
              CONFIGURED rate, which lives in POS Settings -> Sales Tax — and there was no way to get
              there from here (owner report 2026-09-07). */}
          <SalesTaxRateLink />
          <select className="select" value={period} onChange={e => setPeriod(e.target.value)}>
            {periods.map(p => <option key={p} value={p}>{p}</option>)}
          </select>
          {allStores.length > 0 && (
            <ReportExportBar title="Tax Collected"
              subtitle={`${period}${(start || end) ? ` · ${rangeLabel}` : ''}`}
              filename={`tax-collected_${period.replace(/\s+/g, '-')}`} sheets={exportSheets} />
          )}
        </div>
      </div>

      {/* FILTER BAR — deliberately OUTSIDE the loading branch (owner bug report 2026-09-07: "every time
          you pick the date it is refreshing itself"). It used to live inside `{loading ? spinner : (...)}`,
          so changing a date set loading=true, which UNMOUNTED the very date input being typed into and
          remounted it when the fetch returned — the calendar popup closed and focus was lost on every
          segment. A control must not be a casualty of loading the content it controls. */}
      <div className="card" style={{ padding: '10px 14px', display: 'flex', gap: 12, alignItems: 'center', flexWrap: 'wrap', marginBottom: 12 }}>
        <label style={{ fontSize: 12, color: 'var(--text2)', display: 'flex', gap: 5, alignItems: 'center' }}>
          From <input type="date" className="select" value={start} onChange={e => setStart(e.target.value)} style={{ padding: '4px 6px' }} />
        </label>
        <label style={{ fontSize: 12, color: 'var(--text2)', display: 'flex', gap: 5, alignItems: 'center' }}>
          To <input type="date" className="select" value={end} onChange={e => setEnd(e.target.value)} style={{ padding: '4px 6px' }} />
        </label>
        {(start || end) && <button className="btn" style={{ fontSize: 12, padding: '4px 8px' }} onClick={() => { setStart(''); setEnd('') }}>Clear dates</button>}
        {/* `period` is this page's own month dropdown plus the date range above; `reps` because the
            report has no person column to narrow. The Manager control is the default. */}
        <StandardFilterBar value={filt} onChange={setFilt} show={{ period: false, reps: false }}
                           periodMode="none" optionsUrl="/api/v1/core/filter-options" />
        <span style={{ fontSize: 12, color: 'var(--text3)' }}>{rows.length} store(s)</span>
        {loading && !firstLoad && <span style={{ fontSize: 12, color: 'var(--text3)' }}>updating…</span>}
      </div>

      {firstLoad && loading ? (
        <div style={{ display: 'flex', justifyContent: 'center', padding: 60 }}><div className="spinner" /></div>
      ) : data?.error ? (
        <div className="card" style={{ padding: 16, color: 'var(--c-fg-b91c1c)' }}>Error: {data.error}</div>
      ) : (
        <>
          {data?.note && <div className="card" style={{ padding: 12, marginBottom: 14, fontSize: 13, color: 'var(--c-fg-92400e)', background: 'var(--c-bg-fffbeb)', borderLeft: '3px solid var(--c-bg-f59e0b)' }}>⚠️ {data.note}</div>}

          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(5,1fr)', gap: 12, marginBottom: 16 }}>
            <Stat label="Total tax collected" value={fmt(taxTile('tax'))} color="var(--accent)"
                  links={<DrillTileLinks drills={taxDrill.dl('tax', 'the stores behind this',
                    'tax_net', 'net of refunds')} open={taxDrill.open} onToggle={taxDrill.toggle} />} />
            <Stat label="Total sales (all)" value={fmt(taxTile('revenue'))}
                  links={<DrillTileLinks drills={taxDrill.dl('revenue', 'the stores behind this')}
                    open={taxDrill.open} onToggle={taxDrill.toggle} />} />
            <Stat label="Taxable sales" value={fmt(taxTile('taxable_revenue'))} color="var(--c-fg-16a34a)"
                  links={<DrillTileLinks drills={taxDrill.dl('taxable_revenue', 'the stores behind this')}
                    open={taxDrill.open} onToggle={taxDrill.toggle} />} />
            {/* NO LINK HERE ON PURPOSE: the server takes this company figure as a subtraction
                between two totals rather than folding it from these rows (§CORE-17.3k), and both
                totals it is the difference of open from the two tiles beside it. */}
            <Stat label="Non-taxable sales" value={fmt(untaxed)} color="var(--text2)" />
            {/* A RATE GETS NO PANEL (§CORE-17.3h) — the two figures it divides are the ones that do. */}
            <Stat label="Effective tax rate" value={`${effRate.toFixed(2)}%`} color="var(--c-fg-16a34a)" />
          </div>
          {!taxDrill.open?.startsWith('store.') && taxDrill.panel &&
            <DrillDownPanel panel={taxDrill.panel} extraColumns={TAX_DRILL_COLUMNS} />}
          <div style={{ fontSize: 12, color: 'var(--text3)', margin: '-6px 0 16px' }}>
            Rate is tax ÷ <strong>taxable</strong> sales. Taxable + non-taxable = total sales; a line counts
            as taxable when it actually carried tax, so bill payments, set-up fees and the like fall on the
            non-taxable side and never dilute the rate.
          </div>

          {tender.length > 0 && (
            <div className="card" style={{ padding: 0, overflow: 'auto', marginBottom: 16 }}>
              <table style={{ width: '100%', borderCollapse: 'collapse', minWidth: 660 }}>
                <thead><tr style={{ background: 'var(--surface2)', fontSize: 11, color: 'var(--text2)', textTransform: 'uppercase' }}>
                  <th style={{ textAlign: 'left', padding: '8px 12px' }}>How it was paid</th>
                  <th style={{ textAlign: 'right', padding: '8px 12px' }}>Sales</th>
                  <th style={{ textAlign: 'right', padding: '8px 12px' }}>Taxable</th>
                  <th style={{ textAlign: 'right', padding: '8px 12px' }}>Non-taxable</th>
                  <th style={{ textAlign: 'right', padding: '8px 12px' }}>Tax collected</th>
                </tr></thead>
                <tbody>
                  {tender.map(t => (
                    <tr key={t.key} style={{ borderTop: '1px solid var(--border)' }}>
                      <td style={{ padding: '8px 12px' }}>
                        {t.label}
                        {t.key === 'mixed' && <span style={{ fontSize: 11, color: 'var(--text3)' }}>
                          {' '}— one line, several tenders, no split recorded
                        </span>}
                      </td>
                      <td style={{ padding: '8px 12px', textAlign: 'right' }}>{fmt(t.sales)}</td>
                      <td style={{ padding: '8px 12px', textAlign: 'right' }}>{fmt(t.taxable)}</td>
                      <td style={{ padding: '8px 12px', textAlign: 'right', color: 'var(--text2)' }}>{fmt(t.untaxed)}</td>
                      <td style={{ padding: '8px 12px', textAlign: 'right', fontWeight: 600 }}>
                        {fmt(t.tax)}
                        <DrillTileLinks
                          drills={taxDrill.dl(`tender.${t.key}.tax`, 'the stores behind this',
                            `tender.${t.key}.sales`, 'its sales',
                            `tender.${t.key}.untaxed_revenue`, 'its non-taxable sales')}
                          open={taxDrill.open} onToggle={taxDrill.toggle} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {rows.length === 0 ? (
            <div className="card" style={{ padding: 24, textAlign: 'center', color: 'var(--text3)' }}>No tax data for {rangeLabel}.</div>
          ) : (
            <div className="card" style={{ padding: 0, overflow: 'auto' }}>
              <table style={{ width: '100%', borderCollapse: 'collapse', minWidth: 820 }}>
                <thead><tr style={{ background: 'var(--surface2)', fontSize: 11, color: 'var(--text2)', textTransform: 'uppercase' }}>
                  <th style={{ textAlign: 'left', padding: '8px 14px' }}>Store</th>
                  <th style={{ textAlign: 'left', padding: '8px 14px' }}>Market</th>
                  <th style={{ textAlign: 'right', padding: '8px 14px' }}>Tax collected</th>
                  <th style={{ textAlign: 'right', padding: '8px 14px' }}>Total sales</th>
                  <th style={{ textAlign: 'right', padding: '8px 14px' }}>Taxable</th>
                  <th style={{ textAlign: 'right', padding: '8px 14px' }}>Non-taxable</th>
                  <th style={{ textAlign: 'right', padding: '8px 14px' }}>Effective rate</th>
                </tr></thead>
                <tbody>
                  {rows.map((r, i) => {
                    const isOpen = !!open[r.store]
                    return (
                      <Fragment key={r.store}>
                        <tr onClick={() => setOpen(o => ({ ...o, [r.store]: !o[r.store] }))}
                            style={{ borderTop: '1px solid var(--border)', background: rowStripe(i), cursor: 'pointer' }}>
                          <td style={{ padding: '9px 14px', fontSize: 13, fontWeight: 500 }}>
                            <span style={{ color: 'var(--text3)', marginRight: 6 }}>{isOpen ? '▾' : '▸'}</span>{r.store}
                          </td>
                          <td style={{ padding: '9px 14px', fontSize: 13, color: 'var(--text2)' }}>{r.market || '—'}</td>
                          <td style={{ padding: '9px 14px', textAlign: 'right', fontSize: 13, fontWeight: 700 }}>
                            {fmt(r.tax)}
                            <DrillTileLinks drills={taxDrill.dl(`store.${r.store}.tax`, 'the days behind this')}
                              open={taxDrill.open} onToggle={taxDrill.toggle} />
                          </td>
                          <td style={{ padding: '9px 14px', textAlign: 'right', fontSize: 13 }}>{fmt(r.revenue)}</td>
                          <td style={{ padding: '9px 14px', textAlign: 'right', fontSize: 13, color: 'var(--c-fg-16a34a)' }}>{fmt(r.taxable_revenue)}</td>
                          <td style={{ padding: '9px 14px', textAlign: 'right', fontSize: 13, color: 'var(--text2)' }}>{fmt(r.untaxed_revenue)}</td>
                          <td style={{ padding: '9px 14px', textAlign: 'right', fontSize: 13, color: 'var(--text2)' }}>{r.effective_rate}%</td>
                        </tr>
                        {taxDrill.isOpen(`store.${r.store}.tax`) && taxDrill.panel && (
                          <tr><td colSpan={7} style={{ padding: '4px 14px 10px' }}>
                            <DrillDownPanel panel={taxDrill.panel} extraColumns={TAX_DRILL_COLUMNS} />
                          </td></tr>
                        )}
                        {isOpen && r.days.map(d => (
                          <tr key={r.store + d.date} style={{ borderTop: '1px solid var(--border)', background: 'var(--surface)' }}>
                            <td style={{ padding: '6px 14px 6px 34px', fontSize: 12, color: 'var(--text2)' }}>{d.date}</td>
                            <td />
                            <td style={{ padding: '6px 14px', textAlign: 'right', fontSize: 12 }}>{fmt(d.tax)}</td>
                            <td style={{ padding: '6px 14px', textAlign: 'right', fontSize: 12, color: 'var(--text3)' }}>{fmt(d.revenue)}</td>
                            <td style={{ padding: '6px 14px', textAlign: 'right', fontSize: 12, color: 'var(--text3)' }}>{fmt(d.taxable_revenue)}</td>
                            <td style={{ padding: '6px 14px', textAlign: 'right', fontSize: 12, color: 'var(--text3)' }}>{fmt(d.untaxed_revenue)}</td>
                            <td style={{ padding: '6px 14px', textAlign: 'right', fontSize: 12, color: 'var(--text3)' }}>{d.effective_rate}%</td>
                          </tr>
                        ))}
                      </Fragment>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </div>
  )
}

function Stat({ label, value, color, links }:
  { label: string; value: string; color?: string; links?: React.ReactNode }) {
  return <div className="card" style={{ padding: '14px 16px' }}>
    <div style={{ fontSize: 11, fontWeight: 600, color: 'var(--text2)', textTransform: 'uppercase', letterSpacing: '.05em' }}>{label}</div>
    <div style={{ fontSize: 20, fontWeight: 700, marginTop: 4, color: color || 'var(--text1)' }}>{value}</div>
    {links}
  </div>
}
