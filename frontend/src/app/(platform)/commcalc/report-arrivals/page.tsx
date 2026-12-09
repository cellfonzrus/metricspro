'use client'
import { useEffect, useMemo, useState } from 'react'
import Link from 'next/link'
import { api, getActiveOrg } from '@/lib/client'
import { ExportColumn } from '@/lib/export'
import ReportShell from '@/components/ReportShell'
import StandardFilterBar from '@/components/StandardFilterBar'
import { emptyStandardFilter, filterRows, sortStandard, type StandardFilterValue, type SortRow } from '@/lib/standard-filters'

// REPORT ARRIVALS — "what came in, and can anybody see it" (index §COMMCALC-107).
//
// The owner, 2026-12-07: *"kpi reports are ingested in emails , how to see them in the portal , create a
// proper workflow ot see the new reports ingested and make them useful"*.
//
// THE PAGE RENDERS AND NEVER DECIDES. Every verdict on this screen — what a journal row meant, and
// whether a report reads what landed — is the backend's, from `commcalc/report_arrival.py`, which is
// the one home for both. In particular this page never calls an arrival healthy: a row whose figures
// reach no report is coloured as the problem it is, because the whole reason this screen exists is
// that three other surfaces showed a green tick over a feed nobody could read.
//
// THE STANDARD BAR carries the date window; stores, markets and people are deliberately switched OFF
// rather than rendered empty, because an arrival has no store and no person — the file arrived for the
// company. The look-back beside it is the SERVER's window (how far back the journal is read), and the
// bar's own period narrows what is on screen inside it; both are honest and they are labelled as such.

type Row = {
  at: string; door: string; door_label: string
  report_key: string; report_label: string; declared: boolean
  filename: string; table: string
  rows_in: number | null; rows_saved: number | null
  state: string; state_label: string; detail: string
  destination: string; destination_label: string
  view_href: string; view_label: string; advice: string
  fix_href: string; fix_label: string
}
type Payload = {
  ok: boolean; days: number; rows: Row[]
  states: Record<string, number>; state_labels: Record<string, string>
  destination_labels: Record<string, string>
  unreadable: number; unreadable_keys: string[]
  declared_reports: number; truncated: boolean
  problems: { read: string; error: string }[]
  freshness_href: string
}

const orgParam = () => { const o = getActiveOrg(); return o ? `&org_id=${encodeURIComponent(o)}` : '' }
const sel: React.CSSProperties = { padding: '5px 8px', borderRadius: 7, border: '1px solid var(--border)', fontSize: 13, background: 'var(--surface)' }

// The two destinations that mean "nobody can read this yet". Kept as one list so the banner, the
// row colour and the filter cannot disagree about which rows are the problem.
const UNREADABLE = ['captured_only', 'no_reader']

function day(at: string): string { return (at || '').slice(0, 10) }

function when(at: string): string {
  if (!at) return '—'
  const d = new Date(at)
  return isNaN(d.valueOf()) ? at : d.toLocaleString()
}

export default function ReportArrivalsPage() {
  const [data, setData] = useState<Payload | null>(null)
  const [loading, setLoading] = useState(true)
  const [days, setDays] = useState(14)
  const [filter, setFilter] = useState<StandardFilterValue>(emptyStandardFilter())
  const [door, setDoor] = useState('')
  const [onlyUnreadable, setOnlyUnreadable] = useState(false)

  // THE READ. `loading` is turned on by whatever CHANGES the window — never inside the effect,
  // where a synchronous setState cascades a second render before the request has even left.
  useEffect(() => {
    let live = true
    api(`/api/v1/commcalc/report-arrivals?days=${days}${orgParam()}`)
      .then((d: Payload) => { if (live) setData(d) })
      .catch((e: unknown) => { if (live) setData({
        ok: false, days, rows: [], states: {}, state_labels: {}, destination_labels: {},
        unreadable: 0, unreadable_keys: [], declared_reports: 0, truncated: false,
        problems: [{ read: 'report-arrivals', error: String((e as Error)?.message || e) }],
        freshness_href: '/admin/import-health',
      }) })
      .finally(() => { if (live) setLoading(false) })
    return () => { live = false }
  }, [days])
  const changeDays = (n: number) => { setLoading(true); setDays(n) }

  const all = useMemo(() => data?.rows || [], [data])
  const doors = useMemo(
    () => [...new Map(all.map(r => [r.door, r.door_label])).entries()].sort((a, b) => a[1].localeCompare(b[1])),
    [all])

  const SORT_FIELDS = useMemo(() => ([
    { field: 'When', label: 'When it arrived', kind: 'date' as const, get: (r: SortRow) => (r as unknown as Row).at },
    { field: 'Report', label: 'Report', kind: 'text' as const, get: (r: SortRow) => (r as unknown as Row).report_label },
    { field: 'Rows', label: 'Rows saved', kind: 'number' as const, get: (r: SortRow) => (r as unknown as Row).rows_saved ?? 0 },
  ]), [])

  const rows = useMemo(() => {
    // The bar's period narrows on the arrival's own DAY; there is no store, market or person to
    // narrow on, so no accessor is declared for them and the bar renders no control for them.
    let out = filterRows(all, filter, { date: (r: Row) => day(r.at) })
    if (door) out = out.filter(r => r.door === door)
    if (onlyUnreadable) out = out.filter(r => UNREADABLE.includes(r.destination))
    return sortStandard(out, filter, SORT_FIELDS)
  }, [all, filter, door, onlyUnreadable, SORT_FIELDS])

  const cols: ExportColumn[] = [
    { header: 'When', get: (r: Row) => when(r.at), type: 'date' as const, role: 'date' as const },
    { header: 'Door', get: (r: Row) => r.door_label },
    { header: 'Report', get: (r: Row) => r.report_label || r.report_key },
    { header: 'File', get: (r: Row) => r.filename || '—' },
    { header: 'Rows saved', type: 'number' as const, align: 'right' as const,
      get: (r: Row) => (r.rows_saved === null || r.rows_saved === undefined ? '—' : r.rows_saved) },
    { header: 'Arrival', get: (r: Row) => r.state_label },
    { header: 'Can it be read?', get: (r: Row) => r.destination_label },
    {
      header: 'Where to look', get: (r: Row) => (r.view_href ? (r.view_label || 'Open') : '—'),
      render: (r: Row) => (r.view_href
        ? <Link href={r.view_href} style={{ color: 'var(--accent)' }}>{r.view_label || 'Open'}</Link>
        : <span style={{ color: 'var(--text3)' }}>—</span>),
    },
    { header: 'What it says', get: (r: Row) => r.advice || r.detail || '' },
  ]

  const unreadableNow = rows.filter(r => UNREADABLE.includes(r.destination))

  return (
    <div style={{ padding: 20, display: 'flex', flexDirection: 'column', gap: 12 }}>
      <div>
        <h1 style={{ fontSize: 20, fontWeight: 700, margin: 0 }}>Report arrivals</h1>
        <p style={{ fontSize: 13, color: 'var(--text2)', marginTop: 4, maxWidth: 820 }}>
          Every report that arrived — by email, by FTP, by a portal pull or uploaded by hand — with
          what it landed and whether anything in the portal reads it. A file that arrives and reaches
          no report is the thing this screen exists to show you; whether a feed is <i>overdue</i> is
          answered on <Link href={data?.freshness_href || '/admin/import-health'} style={{ color: 'var(--accent)' }}>Import Health</Link>.
        </p>
      </div>

      <StandardFilterBar
        value={filter}
        onChange={setFilter}
        show={{ period: true, stores: false, markets: false, reps: false }}
        periodMode="range"
        sortFields={SORT_FIELDS}
        right={
          <>
            <label style={{ fontSize: 12, color: 'var(--text2)', display: 'flex', alignItems: 'center', gap: 6 }}>
              Read the journal back
              <select style={sel} value={days} onChange={e => changeDays(Number(e.target.value))}>
                {[2, 7, 14, 30, 60, 90].map(d => <option key={d} value={d}>{d} days</option>)}
              </select>
            </label>
            <label style={{ fontSize: 12, color: 'var(--text2)', display: 'flex', alignItems: 'center', gap: 6 }}>
              Door
              <select style={sel} value={door} onChange={e => setDoor(e.target.value)}>
                <option value="">All</option>
                {doors.map(([k, label]) => <option key={k} value={k}>{label}</option>)}
              </select>
            </label>
            <label style={{ fontSize: 12, color: 'var(--text2)', display: 'flex', alignItems: 'center', gap: 6 }}>
              <input type="checkbox" checked={onlyUnreadable} onChange={e => setOnlyUnreadable(e.target.checked)} />
              Only the ones nothing reads
            </label>
          </>
        }
      />

      {!loading && data && !data.ok && data.problems.length > 0 &&
        <div className="card" style={{ padding: 12, fontSize: 13, borderLeft: '3px solid var(--amber)' }}>
          Some of this could not be read, so the list below is incomplete — it is not a statement that
          nothing arrived. {data.problems.map(p => `${p.read}: ${p.error}`).join(' · ')}
        </div>}

      {!loading && data?.ok && unreadableNow.length > 0 &&
        <div className="card" style={{ padding: 12, fontSize: 13, borderLeft: '3px solid var(--amber)' }}>
          <b>{unreadableNow.length} arrival{unreadableNow.length === 1 ? '' : 's'} reached no report.</b>{' '}
          The file came in and the rows were stored, but nothing in the portal reads them yet
          {data.unreadable_keys.length ? ` (${data.unreadable_keys.join(', ')})` : ''}. Each row below
          says what is missing — usually mapping the sheet&apos;s columns to a dataset on{' '}
          <Link href="/commcalc/email-imports" style={{ color: 'var(--accent)' }}>Email Imports</Link>.
        </div>}

      {loading ? (
        <div style={{ display: 'flex', justifyContent: 'center', padding: 60 }}><div className="spinner" /></div>
      ) : all.length === 0 ? (
        <div className="card" style={{ textAlign: 'center', padding: 60, color: 'var(--text3)' }}>
          No report arrived in the last {data?.days ?? days} days. Widen the look-back, or check the
          mailbox and schedule on <Link href="/commcalc/email-imports" style={{ color: 'var(--accent)' }}>Email Imports</Link>.
        </div>
      ) : (
        <ReportShell
          title={`Report arrivals — last ${data?.days ?? days} days`}
          subtitle={`${rows.length} arrival${rows.length === 1 ? '' : 's'}${rows.length !== all.length ? ` of ${all.length}` : ''}${data?.truncated ? ' · the journal was read up to this screen’s row ceiling, so older arrivals in the window are not shown' : ''}`}
          filename={`report-arrivals-${(data?.days ?? days)}d`}
          columns={cols}
          rows={rows}
          stickyHeader
          defaultGroupBy="Report"
          collapsibleGroups
          groupPersistKey="report-arrivals:groupBy"
        />
      )}

      {!loading && all.length > 0 &&
        <div style={{ fontSize: 12, color: 'var(--text3)' }}>
          ℹ︎ Each row is one ingest, read from the platform’s single ingest journal — the same record
          every door writes, so a hand upload and a nightly sweep appear side by side. “Can it be
          read?” is measured, not assumed: <i>captured only</i> means the rows are stored as text and
          no report reads them, <i>no report reads this landing</i> is a landing zone measured to have
          no reader, and <i>not measured</i> means nobody has established where that table is shown —
          which is reported rather than guessed.
        </div>}
    </div>
  )
}
