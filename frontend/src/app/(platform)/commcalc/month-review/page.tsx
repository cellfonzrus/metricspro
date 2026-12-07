'use client'
import { useCallback, useEffect, useMemo, useState } from 'react'
import { api, apiDownload, getActiveOrg } from '@/lib/client'
import StandardFilterBar from '@/components/StandardFilterBar'
import { emptyStandardFilter, type StandardFilterValue } from '@/lib/standard-filters'
import ReportExportBar from '@/components/ReportExportBar'
import DrillDownPanel from '@/components/DrillDownPanel'
import { SortableTh, useTableSort } from '@/components/SortableTh'
import {
  ABSENT, changeText, drillFor, drillRefusal, monthHeading, monthReviewCell, monthReviewSheets,
  storeRows, totalCell, type MonthReviewPack, type ScreenRow,
} from '@/lib/month-review'

// MONTH REVIEW — every store, four months side by side, with each store's own profit and loss, and
// the same pack as an on-demand PDF (owner ask 2026-12-07, index §COMMCALC-103).
//
// Owner, verbatim: *"i need this month over momnth pdf in the management dashboard as an on demand
// pdf in the same format"* and *"also need the p&l for each store for teh last 4 months"*. The PDF
// this page downloads is drawn SERVER-side from the same pack the table shows
// (`month_review.pdf_payload` → `notify/render.build_pack_pdf`), so the screen and the file can
// never tell two stories — the defect the Weekly Review's deck was rebuilt to avoid.
//
// THIS PAGE RENDERS AND NEVER COMPUTES. Every figure is the server's
// (`commcalc/month_review.py`, which quotes `sales_comparison.tally` for the sale half and
// `account.statement_engine.profit_by_store` for the profit half). In particular this screen never
// fills a blank with a 0: a blank means nobody could measure it, and the cell's title says why in
// the server's own words — a store that was not trading yet, a month whose classification fields
// were mostly blank, or a statement that could not be read.
//
// ACCESS: the SAME gate as the Weekly Performance Review (`_require_weekly_review`), because it is
// the same kind of pack — per-store money for management. The mirror that decides what is OFFERED
// is `canOpenWeeklyReview` in rbac.ts, through REVIEW_GATED; hiding a tile is not access control,
// so a typed URL lands on the refusal below.
//
// STANDARD FILTERS (RULE FIVE §3d): the month, the markets and the stores — all three bind the
// READ on the server, not the display, which is what `markets=Atlantis` returning an empty pack
// proves in `tests/integration/test_month_review_endpoint.py`.

const orgParam = () => { const o = getActiveOrg(); return o ? `&org_id=${encodeURIComponent(o)}` : '' }

const card: React.CSSProperties = { padding: '14px 16px', marginBottom: 12 }
const th: React.CSSProperties = { textAlign: 'right', padding: '6px 10px', fontSize: 11,
                                  color: 'var(--text3)', whiteSpace: 'nowrap' }
const td: React.CSSProperties = { textAlign: 'right', padding: '6px 10px', fontSize: 13,
                                  whiteSpace: 'nowrap' }
const tabBtn = (on: boolean): React.CSSProperties => ({
  padding: '5px 11px', borderRadius: 8, fontSize: 12, cursor: 'pointer',
  border: `1px solid ${on ? 'var(--accent)' : 'var(--border)'}`,
  background: on ? 'var(--surface2)' : 'var(--surface)', fontWeight: on ? 700 : 400,
})

/** One metric's table: every store down the side, every month across the top. */
function MetricTable({ pack, metricKey }: { pack: MonthReviewPack; metricKey: string }) {
  const rows = useMemo(() => storeRows(pack, metricKey), [pack, metricKey])
  // CLICK A HEADER TO SORT (owner directive 2026-08-10, "for all reports"), through the ONE hook
  // and the ONE accessor. No sort state of this page's own: the harness fails the build on one,
  // and rightly — a second implementation is a second set of comparison rules. With no sort chosen
  // the rows keep the SERVER's order (market, then store), so the screen and the PDF list the
  // estate the same way until a reader asks for something else.
  const cellOf = useCallback(
    (r: ScreenRow, field: string) => monthReviewCell(r, field, pack.months || []),
    [pack.months])
  const { sorted, sort, toggle } = useTableSort(rows, cellOf)
  // WHICH MONTH'S TOTAL IS OPEN. A drill-down is a second look at a figure already on the screen,
  // so it opens in place and closes by clicking the same number again.
  const [openMonth, setOpenMonth] = useState('')
  const metric = pack.metrics.find(m => m.key === metricKey)
  if (!metric) return null
  const openPanel = openMonth ? drillFor(pack, openMonth, metricKey) : null
  const refused = drillRefusal(pack, metricKey)
  return (
    <div className="card" style={{ ...card, overflowX: 'auto' }}>
      <div style={{ fontWeight: 700, fontSize: 14, marginBottom: 2 }}>{metric.label}</div>
      <div style={{ fontSize: 11, color: 'var(--text3)', marginBottom: 8 }}>
        {metric.source === 'pl'
          ? 'From each store’s own profit and loss statement.'
          : 'From the sale feed, through the Sales Comparison’s own categories.'}
      </div>
      <table style={{ width: '100%', borderCollapse: 'collapse' }}>
        <thead>
          <tr style={{ borderBottom: '1px solid var(--border)' }}>
            <SortableTh field="store" sort={sort} onSort={toggle}
                        style={{ ...th, textAlign: 'left' }}>Store</SortableTh>
            {pack.months.map(m => (
              <SortableTh key={m} field={m} sort={sort} onSort={toggle} style={th}>
                {monthHeading(m)}
              </SortableTh>
            ))}
            <SortableTh field="change" sort={sort} onSort={toggle} style={th}>Change</SortableTh>
          </tr>
        </thead>
        <tbody>
          {sorted.map(r => (
            <tr key={r.store_key} style={{ borderBottom: '1px solid var(--border)' }}>
              <td style={{ ...td, textAlign: 'left' }}>
                {r.label}
                {r.market && (
                  <span style={{ fontSize: 11, color: 'var(--text3)', marginLeft: 6 }}>
                    {r.market}
                  </span>
                )}
              </td>
              {r.cells.map((c, i) => (
                // THE REASON IS THE TITLE, not a footnote: a dash with no explanation is the
                // blank this pack exists to replace.
                <td key={pack.months[i]} style={{ ...td,
                      color: c.value === null ? 'var(--text3)' : 'var(--text)' }}
                    title={c.note || undefined}>
                  {c.text}
                </td>
              ))}
              <td style={{ ...td, fontWeight: 600 }}>{r.change}</td>
            </tr>
          ))}
          <tr style={{ borderTop: '2px solid var(--border)', fontWeight: 700 }}>
            <td style={{ ...td, textAlign: 'left' }}>All stores in this scope</td>
            {pack.months.map(m => {
              const c = totalCell(pack, m, metricKey)
              const panel = drillFor(pack, m, metricKey)
              return <td key={m} style={{ ...td, color: c.value === null ? 'var(--text3)' : 'var(--text)' }}
                         title={c.note || (panel ? 'Open the store rows behind this figure' : undefined)}>
                {panel
                  ? <button type="button"
                            onClick={() => setOpenMonth(openMonth === m ? '' : m)}
                            style={{ background: 'none', border: 'none', padding: 0, font: 'inherit',
                                     color: 'var(--accent)', cursor: 'pointer',
                                     textDecoration: 'underline dotted' }}>
                      {c.text}
                    </button>
                  : c.text}
              </td>
            })}
            <td style={td}>{changeText(pack.totals?.change?.[metricKey], metric.kind)}</td>
          </tr>
        </tbody>
      </table>
      {/* THE ROWS BEHIND THE FIGURE, through the ONE shared renderer — never a shape of this
          page's own (§CORE-17). The tie-out it prints is the server's, including when the rows do
          NOT add up: a drill-down that averaged a disagreement away would look like proof. */}
      {openPanel && <div style={{ marginTop: 10 }}><DrillDownPanel panel={openPanel} /></div>}
      {/* A FIGURE THIS REPORT CANNOT HONESTLY EXPLAIN SAYS SO, in the server's own words, rather
          than offering a link to rows it never read. */}
      {refused && (
        <div style={{ marginTop: 8, fontSize: 11, color: 'var(--text3)' }}>{refused}</div>
      )}
    </div>
  )
}

export default function MonthReviewPage() {
  const [filt, setFilt] = useState<StandardFilterValue>(emptyStandardFilter())
  const [months, setMonths] = useState(4)
  const [withPl, setWithPl] = useState(true)
  const [pack, setPack] = useState<MonthReviewPack | null>(null)
  const [err, setErr] = useState('')
  const [loading, setLoading] = useState(true)
  const [downloading, setDownloading] = useState(false)
  const [refresh, setRefresh] = useState(0)
  const [tab, setTab] = useState<'sales' | 'pl'>('sales')

  // ONE dependency value per filter: an array literal would be a new object every render and the
  // effect would fetch forever.
  const marketKey = (filt.markets || []).join(',')
  const storeKey = (filt.stores || []).join(',')
  const period = (filt.periodTo || filt.period || '').slice(0, 7)

  const query = useCallback(() => {
    const q = new URLSearchParams({ months: String(months), with_pl: withPl ? 'true' : 'false' })
    if (period) q.set('period', period)
    if (marketKey) q.set('markets', marketKey)
    if (storeKey) q.set('stores', storeKey)
    return q.toString()
  }, [months, withPl, period, marketKey, storeKey])

  useEffect(() => {
    let live = true
    api(`/api/v1/commcalc/month-review?${query()}${orgParam()}`)
      .then((d: MonthReviewPack) => { if (live) { setPack(d); setErr(''); setLoading(false) } })
      .catch((e: unknown) => {
        if (live) {
          setPack(null)
          setErr(e instanceof Error ? e.message : String(e))
          setLoading(false)
        }
      })
    return () => { live = false }
  }, [query, refresh])

  // THE PDF IS A FILE, so it is fetched as bytes and handed to the browser. `apiDownload` is the
  // platform's one door onto a server-rendered file: the same auth, the same org scoping and the
  // same dead-session handling as every other fetch on the page.
  const downloadPdf = useCallback(() => {
    setDownloading(true); setErr('')
    apiDownload(`/api/v1/commcalc/month-review/pdf?${query()}${orgParam()}`)
      .catch((e: unknown) => setErr(e instanceof Error ? e.message : String(e)))
      .finally(() => setDownloading(false))
  }, [query])

  const sheets = useMemo(() => monthReviewSheets(pack), [pack])
  const shown = useMemo(
    () => (pack?.metrics || []).filter(m => m.source === tab).map(m => m.key),
    [pack, tab])
  const uncomparable = useMemo(
    () => (pack?.months || []).filter(m => pack?.coverage?.classification?.[m]?.comparable === false),
    [pack])

  return (
    <div style={{ padding: 20, maxWidth: 1180, margin: '0 auto' }}>
      <h1 style={{ fontSize: 20, fontWeight: 700, marginBottom: 4 }}>📓 Month Review</h1>
      <div style={{ fontSize: 13, color: 'var(--text2)', marginBottom: 8 }}>
        Every store, month over month, with each store&rsquo;s own profit and loss &mdash; and the
        same pack as a PDF on demand.
      </div>
      {pack && !pack.error && (
        <div style={{ fontSize: 12, color: 'var(--text3)', marginBottom: 10 }}>
          <b>{pack.company}</b> &middot; {pack.scope_label || 'All stores'} &middot;{' '}
          {(pack.months || []).map(monthHeading).join(' · ')}
        </div>
      )}

      <StandardFilterBar
        value={filt} onChange={setFilt} periodMode="range"
        show={{ period: true, stores: true, markets: true, reps: false }}
        optionsUrl="/api/v1/core/filter-options"
        right={
          <>
            <label style={{ fontSize: 12, color: 'var(--text2)' }}>
              Months{' '}
              <select value={months} onChange={e => setMonths(Number(e.target.value))}
                      style={{ fontSize: 12 }}>
                {[2, 3, 4, 6, 12].map(n => <option key={n} value={n}>{n}</option>)}
              </select>
            </label>
            {/* THE PROFIT HALF IS A MINUTE OF WORK on a large estate (one statement per month), so
                it can be left off for a quick sales read. The pack then SAYS it was not asked for
                rather than showing zeros. */}
            <label style={{ fontSize: 12, color: 'var(--text2)' }}>
              <input type="checkbox" checked={withPl}
                     onChange={e => setWithPl(e.target.checked)} /> Profit &amp; loss
            </label>
            <button className="btn btn-secondary" onClick={() => setRefresh(n => n + 1)}
                    disabled={loading}>
              &#8635; Refresh
            </button>
            {pack && !pack.error && (
              <button className="btn" onClick={downloadPdf} disabled={downloading}>
                {downloading ? 'Building…' : '⬇ Download PDF'}
              </button>
            )}
            {pack && !pack.error && (
              <ReportExportBar
                title={`Month Review — ${pack.company || ''}`}
                subtitle={'A month nobody could measure is blank, never 0, and the reason travels '
                  + 'with it.'}
                filename={`month_review_${pack.latest || ''}`}
                sheets={sheets}
              />
            )}
          </>
        }
      />

      {err && (
        <div className="card" style={{ ...card, marginTop: 14, background: 'var(--c-bg-fef3c7)',
                                       color: 'var(--c-fg-92400e)' }}>
          {err.toLowerCase().includes('administrator') || err.toLowerCase().includes('market')
            ? <>This report is restricted to administrators and to managers at market level or
                wider, who see the markets they are assigned to manage. {err}</>
            : <>The review could not be loaded. {err}</>}
        </div>
      )}

      {loading && !pack && <div style={{ marginTop: 16, color: 'var(--text2)' }}>Loading&hellip;</div>}

      {pack && !pack.error && !!(pack.stores || []).length && (
        <>
          {/* WHAT WAS NOT MEASURABLE, said once at the top rather than only in a cell's title. */}
          {!!uncomparable.length && (
            <div className="card" style={{ ...card, marginTop: 14, fontSize: 12,
                                           color: 'var(--text2)' }}>
              ℹ︎ {pack.coverage?.classification_note
                || `The classified counts for ${uncomparable.map(monthHeading).join(', ')} are not `
                   + 'comparable with the other months, so they are withheld rather than shown.'}
            </div>
          )}
          {/* A STORE WITH BOOKS AND NO SALES, measured live on LuxeLink NY 2026-12-07: two
              store_mapping rows for one store split its statement money, and the row with no
              sales reads as a store that stopped selling. Reported, never merged — the repair is
              a mapping row the owner owns. */}
          {!!pack.coverage?.books_only_note && (
            <div className="card" style={{ ...card, fontSize: 12, color: 'var(--text2)' }}>
              ⚠︎ {pack.coverage.books_only_note}
            </div>
          )}
          {pack.coverage?.device_vocabulary?.declared === false && (
            <div className="card" style={{ ...card, fontSize: 12, color: 'var(--text2)' }}>
              ⚠︎ This company has not declared which POS departments are device departments, so no
              device count can be trusted here. Declare them in the company&rsquo;s setup and the
              counts will fill in.
            </div>
          )}

          <div style={{ display: 'flex', gap: 8, margin: '16px 0 12px' }}>
            <button style={tabBtn(tab === 'sales')} onClick={() => setTab('sales')}>
              Sales &amp; accessories
            </button>
            <button style={tabBtn(tab === 'pl')} onClick={() => setTab('pl')}>
              Profit &amp; loss
            </button>
          </div>

          {tab === 'pl' && !withPl && (
            <div className="card" style={{ ...card, fontSize: 12, color: 'var(--text2)' }}>
              The profit and loss was not asked for on this run. Tick <b>Profit &amp; loss</b> above
              and refresh to read each store&rsquo;s statement.
            </div>
          )}

          {shown.map(k => <MetricTable key={k} pack={pack} metricKey={k} />)}

          <div style={{ fontSize: 11, color: 'var(--text3)', marginTop: 10 }}>
            {(pack.stores || []).length} store(s) in this scope. A cell showing {ABSENT} is one
            nobody could measure &mdash; hover it for the reason. Figures are read from the reports
            that own them; this page adds nothing to them.
          </div>
        </>
      )}

      {pack && !pack.error && !loading && !(pack.stores || []).length && (
        <div className="card" style={{ ...card, marginTop: 14, color: 'var(--text2)' }}>
          No store in this scope traded in {(pack.months || []).map(monthHeading).join(', ')}, and
          none carries a statement row. Widen the filters, or check that the month&rsquo;s sales
          file has been uploaded.
        </div>
      )}
    </div>
  )
}
