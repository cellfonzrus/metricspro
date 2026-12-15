'use client'

import { useEffect, useState, useMemo } from 'react'
import { api, fmt, ORG_ID } from '@/lib/client'
import { usePeriod } from '@/lib/period-context'
import { usePosTerm } from '@/lib/report-labels'
import { useReportKinds } from '@/lib/report-kinds'
import ReportExportBar, { type ExportColumn } from '@/components/ReportExportBar'
import StandardFilterBar from '@/components/StandardFilterBar'
import { emptyStandardFilter, matchesStandardFilter, type StandardFilterValue } from '@/lib/standard-filters'
import { DAILY_FEED_ROUTE, dailyFeedLabel, salesReconEmptyState, salesReconTabs } from './copy'

type Row = {
  bucket: string; trans_id: string; store: string; salesperson: string; trans_date: string
  monthly_total: number | null; daily_total: number | null; delta: number
  monthly_lines: number; daily_lines: number
}
type StoreSummary = {
  store: string; missing_in_monthly: number; missing_in_daily: number
  amount_mismatch: number; delta_total: number
}
type Summary = {
  monthly_trans: number; daily_trans: number; monthly_lines: number; daily_lines: number
  monthly_total: number; daily_total: number; matched: number
  missing_in_monthly: number; missing_in_daily: number; amount_mismatch: number
  missing_in_monthly_total: number; missing_in_daily_total: number; mismatch_delta_total: number
}
// The comparability verdict (backend `sales_recon.comparability`, index §19.52). The page SHOWS the
// difference either way — it is a report — but it must say when that difference is explained by a side
// that has not arrived, or the headline reads as 11,233 leaks when the real finding is one missing file.
type Verdict = {
  verdict: 'comparable' | 'archive_not_due' | 'archive_not_loaded' | 'no_feed' | 'nothing_to_compare'
  reportable: boolean; archive_due: boolean; month_state: 'open' | 'closed' | 'unknown'
  reportable_buckets: string[]; reason: string | null
}
type Resp = { period: string; has_feed: boolean; comparable?: boolean; verdict?: Verdict
  summary: Summary; by_store: StoreSummary[]; rows: Row[] }

export default function SalesReconPage() {
  const { period } = usePeriod()
  // THE POS NAME (the tenant's term) + WHETHER A DAILY-FEED KIND EXISTS FOR IT (the registry) — the
  // two facts every sentence below is built from; neither is spelled here (owner 2026-09-20).
  const { pos, posDeclared } = usePosTerm()
  const kinds = useReportKinds()
  const dailyFeed = kinds.feedFor(DAILY_FEED_ROUTE)
  const TABS = useMemo(() => salesReconTabs(pos), [pos])
  const [data, setData] = useState<Resp | null>(null)
  const [loading, setLoading] = useState(false)
  const [err, setErr] = useState('')
  const [tab, setTab] = useState('missing_in_monthly')
  // THE STANDARD FILTERS (owner directive 2026-12-14 + the report rule). One store at a time became
  // many, the rep/person dimension this report has always carried became filterable, and the Manager
  // control arrives with them — a manager's pick resolves into both `stores` and `reps`, which is
  // exactly the pair this report's rows are keyed on.
  const [filt, setFilt] = useState<StandardFilterValue>(() => emptyStandardFilter())
  // Clicking a by-store row still drills to that store. It writes `storeKeys` beside `stores`
  // because the row's spelling IS the pick here — the bar's resolution must not be left stale.
  // A TAB CHANGE NO LONGER CLEARS THE FILTER. It used to, because a store with rows in one bucket
  // may have none in another and the old <select> gave no reason for the empty table; the shared bar
  // states every active filter and carries its own Clear, so silently dropping the reader's pick
  // (their manager pick included) would now contradict what the screen says.
  const pickStore = (st: string) => setFilt(f =>
    (f.stores.length === 1 && f.stores[0] === st)
      ? { ...f, stores: [], storeKeys: [] }
      : { ...f, stores: [st], storeKeys: [st] })
  const [search, setSearch] = useState('')
  const [dayFrom, setDayFrom] = useState('')
  const [dayTo, setDayTo] = useState('')
  const [syncing, setSyncing] = useState(false)
  const [syncMsg, setSyncMsg] = useState('')
  const [drillId, setDrillId] = useState('')
  const [drill, setDrill] = useState<any>(null)
  const [drillBusy, setDrillBusy] = useState(false)

  const openTxn = async (trans_id: string) => {
    setDrillId(trans_id); setDrill(null); setDrillBusy(true)
    try {
      setDrill(await api(`/api/v1/commcalc/sales-recon/transaction?period=${encodeURIComponent(period)}&trans_id=${encodeURIComponent(trans_id)}&org_id=${ORG_ID}`))
    } catch (e: any) { setErr(e.message || 'detail failed') } finally { setDrillBusy(false) }
  }

  const load = async () => {
    setLoading(true); setErr('')
    try {
      const r = await api(`/api/v1/commcalc/sales-recon?period=${encodeURIComponent(period)}&org_id=${ORG_ID}`)
      setData(r)
    } catch (e: any) { setErr(e.message || 'Failed to load') }
    finally { setLoading(false) }
  }
  useEffect(() => { load() }, [period])

  const flagAndNotify = async () => {
    setSyncing(true); setSyncMsg('')
    try {
      const r = await api(
        `/api/v1/commcalc/sales-recon/sync-flags?period=${encodeURIComponent(period)}&notify=true&org_id=${ORG_ID}`,
        { method: 'POST' })
      const n = r.notify
      const notifyTxt = r.notify_error ? ` · notify failed: ${r.notify_error}`
        : n ? (n.skipped ? ` · notify skipped (${n.skipped})` : ` · notified ${n.sent || 0} recipient(s)`)
        : ' · no leaks to notify'
      setSyncMsg(`Flagged ${r.flagged} finding(s): ${r.missing_in_monthly} leak(s), ${r.amount_mismatch} mismatch(es)${notifyTxt}. They now appear on the Flags page.`)
    } catch (e: any) { setSyncMsg(`Flag sync failed: ${e.message || e}`) }
    finally { setSyncing(false) }
  }

  const rows = useMemo(() => {
    if (!data) return []
    return data.rows.filter(r => {
      if (r.bucket !== tab) return false
      // The shared matcher: stores (resolved into every spelling of the ones ticked), the rep, and
      // the rule that a manager whose coverage this caller may not see empties the report.
      if (!matchesStandardFilter(r, filt, { store: x => x.store, rep: x => x.salesperson })) return false
      if (search) {
        const s = search.toLowerCase()
        if (!r.trans_id?.toLowerCase().includes(s) && !r.store?.toLowerCase().includes(s) &&
            !r.salesperson?.toLowerCase().includes(s)) return false
      }
      const d = (r.trans_date || '').slice(0, 10)
      if (dayFrom && d && d < dayFrom) return false
      if (dayTo && d && d > dayTo) return false
      return true
    })
  }, [data, tab, filt, search, dayFrom, dayTo])

  // Export the CURRENTLY-VISIBLE bucket rows (respects the active tab + all filters), plus a by-store sheet.
  const reconCols: ExportColumn[] = [
    { header: 'Trans ID', field: 'trans_id', get: (r: Row) => r.trans_id },
    { header: 'Store', field: 'store', role: 'store', get: (r: Row) => r.store },
    { header: 'Rep', field: 'salesperson', role: 'rep', get: (r: Row) => r.salesperson },
    { header: 'Date', field: 'trans_date', type: 'date', get: (r: Row) => r.trans_date },
    { header: 'Monthly', field: 'monthly_total', money: true, get: (r: Row) => r.monthly_total ?? 0 },
    { header: 'Daily', field: 'daily_total', money: true, get: (r: Row) => r.daily_total ?? 0 },
    { header: 'Delta', field: 'delta', money: true, get: (r: Row) => r.delta },
  ]
  const byStoreCols: ExportColumn[] = [
    { header: 'Store', field: 'store', role: 'store', get: (r: StoreSummary) => r.store },
    { header: 'Missing in Monthly', get: (r: StoreSummary) => r.missing_in_monthly },
    { header: 'Mismatch', get: (r: StoreSummary) => r.amount_mismatch },
    { header: 'Missing in Daily', get: (r: StoreSummary) => r.missing_in_daily },
    { header: 'Net Delta', money: true, get: (r: StoreSummary) => r.delta_total },
  ]

  const s = data?.summary
  const tabMeta = TABS.find(t => t.key === tab)!
  const empty = data ? salesReconEmptyState({ applies: dailyFeed.applies, hasFeed: !!data.has_feed, pos, posDeclared, period }) : null
  // A withheld verdict still allows flagging when it has a bucket to write (an open month's amount
  // mismatches) or a condition to raise (a closed month with no archive) — the button is only dead
  // when there is genuinely nothing to record.
  const verdict = data?.verdict
  const notComparable = !!verdict && verdict.reportable === false
  const canFlag = !!data?.has_feed && dailyFeed.applies !== 'not_defined'
    && (!verdict || verdict.reportable || verdict.verdict === 'archive_not_loaded'
        || (verdict.reportable_buckets || []).length > 0)
  const tabCount = (k: string) => (s ? (s as any)[k] as number : 0)
  const tabAmount =
    tab === 'missing_in_monthly' ? s?.missing_in_monthly_total
    : tab === 'missing_in_daily' ? s?.missing_in_daily_total
    : s?.mismatch_delta_total

  return (
    <div style={{ padding: 24, maxWidth: 1400, margin: '0 auto' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 16 }}>
        <div>
          <h1 style={{ fontSize: 24, fontWeight: 700, margin: 0 }}>Sales Feed Recon</h1>
          <p style={{ color: 'var(--c-fg-6b7280)', margin: '4px 0 0', fontSize: 14 }}>
            Monthly authoritative upload vs the daily {pos} feed — {period}
          </p>
        </div>
        <div style={{ display: 'flex', gap: 8 }}>
          <button onClick={flagAndNotify} disabled={syncing || loading || !canFlag}
            title={canFlag ? 'Write leaks/mismatches to the Flags page and notify the designated recipient' : 'No daily feed loaded yet — nothing to flag'}
            style={{ background: (syncing || !canFlag) ? 'var(--c-bg-9ca3af)' : 'var(--c-bg-b91c1c)', color: 'var(--c-fg-ffffff)', border: 'none', borderRadius: 8, padding: '10px 18px', fontWeight: 600, cursor: (syncing || loading || !canFlag) ? 'default' : 'pointer', fontSize: 14 }}>
            {syncing ? 'Flagging…' : 'Flag leaks & notify'}
          </button>
          <button onClick={load} disabled={loading}
            style={{ background: loading ? 'var(--c-bg-9ca3af)' : 'var(--c-bg-111827)', color: 'var(--c-fg-ffffff)', border: 'none', borderRadius: 8, padding: '10px 18px', fontWeight: 600, cursor: loading ? 'default' : 'pointer', fontSize: 14 }}>
            {loading ? 'Loading…' : 'Refresh'}
          </button>
        </div>
      </div>

      {err && <div style={{ background: 'var(--c-bg-fef2f2)', color: 'var(--c-fg-991b1b)', padding: 12, borderRadius: 8, marginBottom: 16, fontSize: 14 }}>{err}</div>}
      {syncMsg && <div style={{ background: 'var(--c-bg-eff6ff)', color: 'var(--c-fg-1e40af)', border: '1px solid var(--c-bg-bfdbfe)', padding: 12, borderRadius: 8, marginBottom: 16, fontSize: 14 }}>{syncMsg}</div>}

      {/* APPLIES? then LOADED? (copy.ts) — a POS with no daily-feed kind is told so, never invited to upload one. */}
      {empty && (
        <div role="status" data-empty-state={empty.kind}
          style={{ background: empty.kind === 'not_applicable' ? 'var(--c-bg-eff6ff)' : 'var(--c-bg-fffbeb)', border: `1px solid ${empty.kind === 'not_applicable' ? 'var(--c-bg-bfdbfe)' : 'var(--c-bg-fde68a)'}`,
            borderRadius: 8, padding: 12, marginBottom: 16, fontSize: 13, color: empty.kind === 'not_applicable' ? 'var(--c-fg-1e40af)' : 'var(--c-fg-92400e)' }}>
          {empty.text}
        </div>
      )}

      {/* THE PRECONDITION (index §19.52). The daily feed is the live record and the monthly file is an
          ARCHIVE: for the month in progress no archive is due, and for a closed month that never got
          one every feed transaction looks absent from it. Either way the difference below is explained
          by a side that has not arrived, so it is stated here rather than read as a leak count. */}
      {notComparable && verdict?.reason && (
        <div role="status" data-verdict={verdict.verdict}
          style={{ background: 'var(--c-bg-fffbeb)', border: '1px solid var(--c-bg-fde68a)', borderRadius: 8, padding: 12,
            marginBottom: 16, fontSize: 13, color: 'var(--c-fg-92400e)' }}>
          <strong>
            {verdict.verdict === 'archive_not_due'
              ? 'This month is still open — no monthly archive is due yet.'
              : verdict.verdict === 'archive_not_loaded'
              ? 'This month closed with no monthly archive loaded.'
              : 'These two sources cannot be compared for this period.'}
          </strong>{' '}
          {verdict.reason}
          {!(verdict.reportable_buckets || []).includes('missing_in_monthly') && (
            <> The <em>Missing in Monthly</em> count below is therefore not a leak count.</>
          )}
        </div>
      )}

      {/* Reconciliation totals */}
      <div style={{ display: 'flex', gap: 16, marginBottom: 20, flexWrap: 'wrap' }}>
        <div style={{ background: 'var(--c-bg-ffffff)', border: '1px solid var(--c-bg-e5e7eb)', borderRadius: 12, padding: 16, flex: 1, minWidth: 200 }}>
          <div style={{ fontSize: 13, color: 'var(--c-fg-6b7280)' }}>Monthly (authoritative)</div>
          <div style={{ fontSize: 24, fontWeight: 700 }}>{fmt(s?.monthly_total || 0)}</div>
          <div style={{ fontSize: 12, color: 'var(--c-fg-9ca3af)' }}>{s?.monthly_trans || 0} transactions · {s?.monthly_lines || 0} lines</div>
        </div>
        <div style={{ background: 'var(--c-bg-ffffff)', border: '1px solid var(--c-bg-e5e7eb)', borderRadius: 12, padding: 16, flex: 1, minWidth: 200 }}>
          <div style={{ fontSize: 13, color: 'var(--c-fg-6b7280)' }}>{dailyFeedLabel(pos)}</div>
          <div style={{ fontSize: 24, fontWeight: 700 }}>{fmt(s?.daily_total || 0)}</div>
          <div style={{ fontSize: 12, color: 'var(--c-fg-9ca3af)' }}>{s?.daily_trans || 0} transactions · {s?.daily_lines || 0} lines</div>
        </div>
        <div style={{ background: 'var(--c-bg-ffffff)', border: '1px solid var(--c-bg-e5e7eb)', borderRadius: 12, padding: 16, flex: 1, minWidth: 200 }}>
          <div style={{ fontSize: 13, color: 'var(--c-fg-6b7280)' }}>Matched transactions</div>
          <div style={{ fontSize: 24, fontWeight: 700, color: 'var(--c-fg-059669)' }}>{s?.matched || 0}</div>
          <div style={{ fontSize: 12, color: 'var(--c-fg-9ca3af)' }}>totals agree within $0.01</div>
        </div>
      </div>

      {/* Bucket tabs */}
      <div style={{ display: 'flex', gap: 8, marginBottom: 12, flexWrap: 'wrap' }}>
        {TABS.map(t => {
          const active = tab === t.key
          return (
            <button key={t.key} onClick={() => setTab(t.key)}
              style={{ padding: '8px 16px', borderRadius: 8, fontSize: 14, fontWeight: 600,
                border: active ? `2px solid ${t.color}` : '1px solid var(--c-bg-e5e7eb)',
                background: active ? `${t.color}10` : 'var(--c-bg-ffffff)', color: active ? t.color : 'var(--c-fg-374151)', cursor: 'pointer' }}>
              {t.label} <span style={{ opacity: 0.7 }}>({tabCount(t.key)})</span>
            </button>
          )
        })}
      </div>

      <div style={{ display: 'flex', gap: 16, marginBottom: 16 }}>
        <div style={{ background: 'var(--c-bg-ffffff)', border: '1px solid var(--c-bg-e5e7eb)', borderRadius: 12, padding: 16, flex: 1 }}>
          <div style={{ fontSize: 13, color: 'var(--c-fg-6b7280)' }}>{tabMeta.label} — value at stake</div>
          <div style={{ fontSize: 26, fontWeight: 700, color: tabMeta.color }}>{fmt(Math.abs(tabAmount || 0))}</div>
        </div>
        <div style={{ background: 'var(--c-bg-ffffff)', border: '1px solid var(--c-bg-e5e7eb)', borderRadius: 12, padding: 16, flex: 1 }}>
          <div style={{ fontSize: 13, color: 'var(--c-fg-6b7280)' }}>Transactions</div>
          <div style={{ fontSize: 26, fontWeight: 700 }}>{rows.length}</div>
        </div>
      </div>

      <div style={{ background: `${tabMeta.color}08`, border: `1px solid ${tabMeta.color}30`, borderRadius: 8, padding: 12, marginBottom: 16, fontSize: 13, color: 'var(--c-fg-374151)' }}>
        {tabMeta.blurb}
      </div>

      {/* Filters */}
      <div style={{ display: 'flex', gap: 8, marginBottom: 12, flexWrap: 'wrap' }}>
        {/* `period` is this page's own day range below. */}
        <StandardFilterBar value={filt} onChange={setFilt} show={{ period: false }}
                           periodMode="none" optionsUrl="/api/v1/core/filter-options" />
        <input placeholder="Search Trans ID / store / rep" value={search} onChange={e => setSearch(e.target.value)}
          style={{ padding: '8px 12px', borderRadius: 8, border: '1px solid var(--c-bg-e5e7eb)', fontSize: 14, flex: 1, minWidth: 180 }} />
        <label style={{ fontSize: 12, color: 'var(--c-fg-6b7280)', display: 'flex', alignItems: 'center', gap: 4 }}>From
          <input type="date" value={dayFrom} onChange={e => setDayFrom(e.target.value)}
            style={{ padding: '7px 10px', borderRadius: 8, border: '1px solid var(--c-bg-e5e7eb)', fontSize: 14 }} /></label>
        <label style={{ fontSize: 12, color: 'var(--c-fg-6b7280)', display: 'flex', alignItems: 'center', gap: 4 }}>To
          <input type="date" value={dayTo} onChange={e => setDayTo(e.target.value)}
            style={{ padding: '7px 10px', borderRadius: 8, border: '1px solid var(--c-bg-e5e7eb)', fontSize: 14 }} /></label>
        {(search || dayFrom || dayTo) && (
          <button onClick={() => { setSearch(''); setDayFrom(''); setDayTo('') }}
            style={{ padding: '8px 12px', borderRadius: 8, border: '1px solid var(--c-bg-e5e7eb)', background: 'var(--c-bg-ffffff)', cursor: 'pointer', fontSize: 14 }}>Clear</button>
        )}
        <div style={{ flex: 1 }} />
        {rows.length > 0 && (
          <ReportExportBar title={`Sales Recon — ${tabMeta.label} — ${period}`}
            filename={`sales_recon_${tab}_${String(period).replace(/\s+/g, '_')}`}
            sheets={[{ name: tabMeta.label.slice(0, 28), columns: reconCols, rows },
                     ...(data?.by_store?.length ? [{ name: 'By store', columns: byStoreCols, rows: data.by_store }] : [])]} />
        )}
      </div>

      {loading && <div style={{ color: 'var(--c-fg-6b7280)', padding: 20 }}>Loading…</div>}

      {!loading && data && (
        <>
          {data.by_store.length > 0 && (
            <div style={{ background: 'var(--c-bg-ffffff)', border: '1px solid var(--c-bg-e5e7eb)', borderRadius: 12, marginBottom: 20, overflow: 'hidden' }}>
              <div style={{ padding: '12px 16px', borderBottom: '1px solid var(--c-bg-e5e7eb)', fontWeight: 600, fontSize: 14 }}>By Store (click to filter)</div>
              <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 14 }}>
                <thead><tr style={{ background: 'var(--c-bg-f9fafb)', textAlign: 'left' }}>
                  <th style={{ padding: '8px 16px' }}>Store</th>
                  <th style={{ padding: '8px 16px', textAlign: 'right' }}>Missing in Monthly</th>
                  <th style={{ padding: '8px 16px', textAlign: 'right' }}>Mismatch</th>
                  <th style={{ padding: '8px 16px', textAlign: 'right' }}>Missing in Daily</th>
                  <th style={{ padding: '8px 16px', textAlign: 'right' }}>Net Δ</th>
                </tr></thead>
                <tbody>
                  {data.by_store.map(st => (
                    <tr key={st.store} onClick={() => pickStore(st.store)}
                      style={{ borderTop: '1px solid var(--c-bg-f3f4f6)', cursor: 'pointer', background: (filt.stores.length === 1 && filt.stores[0] === st.store) ? 'var(--c-bg-eff6ff)' : 'var(--c-bg-ffffff)' }}>
                      <td style={{ padding: '8px 16px', fontWeight: 500 }}>{st.store}</td>
                      <td style={{ padding: '8px 16px', textAlign: 'right', color: st.missing_in_monthly ? 'var(--c-fg-dc2626)' : 'var(--c-fg-9ca3af)' }}>{st.missing_in_monthly}</td>
                      <td style={{ padding: '8px 16px', textAlign: 'right', color: st.amount_mismatch ? 'var(--c-fg-d97706)' : 'var(--c-fg-9ca3af)' }}>{st.amount_mismatch}</td>
                      <td style={{ padding: '8px 16px', textAlign: 'right', color: st.missing_in_daily ? 'var(--c-fg-2563eb)' : 'var(--c-fg-9ca3af)' }}>{st.missing_in_daily}</td>
                      <td style={{ padding: '8px 16px', textAlign: 'right', fontWeight: 600 }}>{fmt(st.delta_total)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <div style={{ background: 'var(--c-bg-ffffff)', border: '1px solid var(--c-bg-e5e7eb)', borderRadius: 12, overflow: 'auto' }}>
            <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 13 }}>
              <thead><tr style={{ background: 'var(--c-bg-f9fafb)', textAlign: 'left', position: 'sticky', top: 0 }}>
                <th style={{ padding: '8px 12px' }}>Trans ID</th>
                <th style={{ padding: '8px 12px' }}>Store</th>
                <th style={{ padding: '8px 12px' }}>Rep</th>
                <th style={{ padding: '8px 12px' }}>Date</th>
                <th style={{ padding: '8px 12px', textAlign: 'right' }}>Monthly</th>
                <th style={{ padding: '8px 12px', textAlign: 'right' }}>Daily</th>
                <th style={{ padding: '8px 12px', textAlign: 'right' }}>Δ</th>
              </tr></thead>
              <tbody>
                {rows.slice(0, 500).map((r, i) => (
                  <tr key={`${r.trans_id}-${i}`} onClick={() => openTxn(r.trans_id)} title="Click to investigate the line items"
                    style={{ borderTop: '1px solid var(--c-bg-f3f4f6)', cursor: 'pointer' }}>
                    <td style={{ padding: '6px 12px', fontFamily: 'monospace', fontSize: 12, color: 'var(--c-fg-2563eb)' }}>{r.trans_id}</td>
                    <td style={{ padding: '6px 12px', maxWidth: 220, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{r.store}</td>
                    <td style={{ padding: '6px 12px' }}>{r.salesperson}</td>
                    <td style={{ padding: '6px 12px' }}>{r.trans_date}</td>
                    <td style={{ padding: '6px 12px', textAlign: 'right' }}>{r.monthly_total == null ? '—' : fmt(r.monthly_total)}</td>
                    <td style={{ padding: '6px 12px', textAlign: 'right' }}>{r.daily_total == null ? '—' : fmt(r.daily_total)}</td>
                    <td style={{ padding: '6px 12px', textAlign: 'right', fontWeight: 600, color: tabMeta.color }}>{fmt(r.delta)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {rows.length > 500 && (
              <div style={{ padding: 12, textAlign: 'center', color: 'var(--c-fg-6b7280)', fontSize: 13 }}>
                Showing first 500 of {rows.length}. Use filters to narrow.
              </div>
            )}
            {rows.length === 0 && (
              <div style={{ padding: 20, textAlign: 'center', color: 'var(--c-fg-6b7280)' }}>
                {data.has_feed ? 'No transactions in this bucket — clean.' : empty?.kind === 'not_applicable' ? `No daily feed is defined for ${pos}.` : 'No daily feed loaded yet.'}
              </div>
            )}
          </div>
        </>
      )}

      {(drillId) && (
        <div onClick={() => { setDrillId(''); setDrill(null) }} style={{ position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.45)',
          display: 'flex', alignItems: 'center', justifyContent: 'center', zIndex: 1000, padding: 16 }}>
          <div onClick={e => e.stopPropagation()} style={{ background: 'var(--c-bg-ffffff)', borderRadius: 12, maxWidth: 860, width: '100%', maxHeight: '85vh', overflowY: 'auto', padding: 18 }}>
            <div style={{ display: 'flex', alignItems: 'center', marginBottom: 10 }}>
              <div style={{ fontWeight: 700, fontSize: 16 }}>🔎 Transaction {drillId}</div>
              <span style={{ flex: 1 }} />
              <button onClick={() => { setDrillId(''); setDrill(null) }} style={{ padding: '4px 10px', borderRadius: 8, border: '1px solid var(--c-bg-e5e7eb)', background: 'var(--c-bg-ffffff)', cursor: 'pointer', fontSize: 13 }}>Close</button>
            </div>
            {drillBusy && <div style={{ color: 'var(--c-fg-6b7280)', padding: 20 }}>Loading line items…</div>}
            {drill && (
              <>
                <div style={{ display: 'flex', gap: 12, fontSize: 13, marginBottom: 12, flexWrap: 'wrap' }}>
                  <span><b>Monthly:</b> {fmt(drill.monthly_total)} {drill.in_monthly ? '' : '(not in monthly file)'}</span>
                  <span><b>Daily feed:</b> {fmt(drill.daily_total)} {drill.in_daily ? '' : '(not in daily feed)'}</span>
                  <span style={{ fontWeight: 700, color: Math.abs(drill.delta) > 0.01 ? 'var(--c-fg-dc2626)' : 'var(--c-fg-15803d)' }}>Δ {fmt(drill.delta)}</span>
                </div>
                <div style={{ display: 'flex', gap: 14, flexWrap: 'wrap' }}>
                  <ReconLines title="Monthly (authoritative file)" lines={drill.monthly} />
                  <ReconLines title={dailyFeedLabel(pos)} lines={drill.daily} />
                </div>
                <p style={{ fontSize: 12, color: 'var(--c-fg-6b7280)', marginTop: 10 }}>
                  Compare the two sides — a line present on one side only, a price change, or a void explains the discrepancy.
                </p>
              </>
            )}
          </div>
        </div>
      )}
    </div>
  )
}

function ReconLines({ title, lines }: { title: string; lines: any[] }) {
  return (
    <div style={{ flex: '1 1 360px', minWidth: 300, border: '1px solid var(--c-bg-e5e7eb)', borderRadius: 10, overflow: 'hidden' }}>
      <div style={{ padding: '8px 12px', fontWeight: 700, fontSize: 12, background: 'var(--c-bg-f9fafb)', borderBottom: '1px solid var(--c-bg-e5e7eb)' }}>{title} ({(lines || []).length})</div>
      {(!lines || lines.length === 0)
        ? <div style={{ padding: 14, color: 'var(--c-fg-9ca3af)', fontSize: 13 }}>No lines on this side.</div>
        : (
          <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
            <tbody>
              {lines.map((l: any, i: number) => (
                <tr key={i} style={{ borderTop: '1px solid var(--c-bg-f3f4f6)', opacity: l.voided ? 0.5 : 1 }}>
                  <td style={{ padding: '5px 10px' }}>
                    {l.product_desc || '—'}{l.voided && <span style={{ color: 'var(--c-fg-dc2626)' }}> (void)</span>}
                    {(l.department || l.contract_type) && <div style={{ fontSize: 10, color: 'var(--c-fg-9ca3af)' }}>{[l.contract_type, l.department].filter(Boolean).join(' · ')}</div>}
                  </td>
                  <td style={{ padding: '5px 10px', textAlign: 'right', fontWeight: 600, whiteSpace: 'nowrap' }}>{fmt(l.ext_price)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
    </div>
  )
}
