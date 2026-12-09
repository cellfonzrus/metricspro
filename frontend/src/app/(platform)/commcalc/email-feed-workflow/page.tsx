'use client'
// GETTING A REPORT EMAILED IN AND MEASURED — the guided, resumable workflow (index §COMMCALC-07.8).
//
// The owner, 2026-12-03: *"give me the steps how i can do this myself in metrics pro rather than youy
// setting it for me , - then make these steps as a work flow in metrics pro in the integrations and
// uploads unless it is already there since there are a lot of confusion in that module"*.
//
// WHY THE MODULE IS CONFUSING, AND WHAT THIS PAGE DOES ABOUT IT. Integrations & Uploads is laid out
// by MECHANISM — the mailbox on one screen, the filename rules on another, the column map on a
// third, the measured categories in a different module entirely — so somebody who wants one report
// measured has to know which six screens to visit and in what order, and nothing anywhere says how
// far they got. This board's subject is ONE REPORT, which is what they are actually trying to
// achieve, and every row carries where it picks up.
//
// THIS PAGE DECIDES NOTHING. Every status word, every lamp, every "pick up here" comes from
// GET /commcalc/email-feed-workflow, which derives them in ONE place (core/guided_workflow) shared
// with the three storeops workflows. The page words no status of its own.
//
// AND IT WRITES NOTHING. Each step carries the address of the screen that already does that work —
// Email Imports, the count-field editor, the daily incentive screen — so this is a map and a set of
// doors, never a second place to declare a mailbox or a column.
//
// NO STORE OR MARKET FILTER, ON PURPOSE (the house report rule). A report declaration belongs to a
// SOURCE, not to a store: the same emailed export covers every store it carries, and offering a
// store filter here would imply a per-store setup that does not exist. The filter this board does
// need — which status — is served by the server, and the Send/export bar is here as standard.
import { useCallback, useEffect, useMemo, useState } from 'react'
import Link from 'next/link'
import { SortableTh, useTableSort } from '@/components/SortableTh'
import { hrefForStep } from '@/lib/workflow-step'
import { api } from '@/lib/client'
import { ExportButtons, type ExportColumn, type ExportPayload } from '@/lib/export'
import { SendReportButton } from '@/lib/send-report'
// A reader never meets a table name: the one home for a data source's plain words (§19.38).
import { sourceLabel } from '@/lib/sourceLabels'

type Step = {
  key: string
  title: string
  why: string
  required: boolean
  screen: string
  status: string
  label: string
  needs_input: string[]
  blocked_by: string[]
  detail: Record<string, unknown>
}
// `href` is the screen PLUS which step it is (index §CORE-54), so arriving there offers Back and
// Next. `screen` stays for any reader that wants the bare page.
type StepDecl = { key: string; title: string; why: string; required: boolean; screen: string; href?: string }
type StatusDecl = { key: string; label: string }
type ReportRow = {
  source_id: string
  source_label: string
  report_key: string
  report_label: string
  status: string
  label: string
  resume: string | null
  resume_title: string
  progress?: { total: number; done: number; required_total: number; required_done: number }
  blocking: string[]
  steps: Step[]
  pull?: boolean
  target?: string
  refused?: string
}
type Stuck = { key: string; title: string; count: number }
type Board = {
  ready: boolean
  declared: {
    categories: number
    metric_authority: string
    metric_authority_label: string
    metric_authority_declared: boolean
    metric_authority_unavailable: boolean
  }
  mailboxes: number
  mailbox_probe: string
  sources: number
  steps: StepDecl[]
  statuses: StatusDecl[]
  summary: { total: number; by_status: Record<string, number>; finished: number; open: number; stuck_at: Stuck[] }
  rows: ReportRow[]
  // `detail` is the failed read's own words, trimmed by `core/guided_workflow.read_failed` — a list
  // that said "APIError" and nothing else took a database read to diagnose (§STOREOPS-16.2).
  blockers: { table: string; reason: string; detail?: string | null }[]
}

/** WHAT EACH COLUMN SORTS ON. `Steps done` sorts on the COUNT, not the rendered "3 of 7", so 10
 *  does not fall between 1 and 2; a report whose progress was never computed sorts as -1, because
 *  never-computed is not none. */
const reportCell = (r: ReportRow, f: string): string | number | boolean =>
  f === 'report' ? r.report_label
  : f === 'source' ? r.source_label
  : f === 'status' ? r.label
  : f === 'resume_title' ? r.resume_title
  : f === 'done' ? (r.progress ? r.progress.done : -1)
  : ''

// The lamp colour per status. The WORDS come from the server; only the colour is the page's, and
// each is a theme token so it reads in both themes (frontend/prove_theme_tokens.mjs).
const DOT: Record<string, string> = {
  not_started: 'var(--text2)',
  in_progress: 'var(--c-bg-d97706)',
  needs_input: 'var(--c-bg-dc2626)',
  skipped: 'var(--text2)',
  done: 'var(--c-bg-059669)',
}

function errText(e: unknown): string {
  if (e instanceof Error) return e.message
  return String(e)
}

const card: React.CSSProperties = {
  background: 'var(--surface)', border: '1px solid var(--border)', borderRadius: 12, padding: 14,
}
const chip: React.CSSProperties = {
  fontSize: 11, padding: '2px 8px', borderRadius: 999, border: '1px solid var(--border)',
  color: 'var(--text2)', whiteSpace: 'nowrap',
}
const th: React.CSSProperties = {
  textAlign: 'left', fontSize: 12, color: 'var(--text2)', fontWeight: 600, padding: '8px 10px',
  borderBottom: '1px solid var(--border)',
}
const td: React.CSSProperties = { fontSize: 13, padding: '8px 10px', verticalAlign: 'top' }
const btn: React.CSSProperties = {
  padding: '5px 10px', borderRadius: 7, border: '1px solid var(--border)', fontSize: 12,
  cursor: 'pointer', background: 'var(--surface)', color: 'var(--text)',
}

function Dot({ status }: { status: string }) {
  return (
    <span aria-hidden style={{
      display: 'inline-block', width: 9, height: 9, borderRadius: 999,
      background: DOT[status] || 'var(--text2)', marginRight: 6,
    }} />
  )
}

export default function EmailFeedWorkflowPage() {
  const [data, setData] = useState<Board | null>(null)
  const [msg, setMsg] = useState('')
  const [busy, setBusy] = useState(true)
  const [status, setStatus] = useState('')
  const [open, setOpen] = useState<string>('')

  // The SERVER filters, so what is on screen is what exports.
  const url = useMemo(() => {
    const q = new URLSearchParams()
    if (status) q.set('status', status)
    const qs = q.toString()
    return '/api/v1/commcalc/email-feed-workflow' + (qs ? `?${qs}` : '')
  }, [status])

  // NO setState IN THE EFFECT BODY: the request starts there and every state change happens in a
  // callback, so a filter change cannot cascade renders (react-hooks/set-state-in-effect).
  const load = useCallback(() => api(url)
    .then((r: unknown) => { setData(r as Board); setMsg('') })
    .catch((e: unknown) => setMsg('❌ ' + errText(e)))
    .finally(() => setBusy(false)), [url])

  useEffect(() => { void load() }, [load])
  const reload = useCallback(() => { setBusy(true); void load() }, [load])

  const rows = useMemo(() => data?.rows || [], [data])
  const ps = useTableSort(rows, reportCell)
  const steps = useMemo(() => data?.steps || [], [data])
  const stepTitle = useMemo(() => {
    const m: Record<string, string> = {}
    for (const s of steps) m[s.key] = s.title
    return m
  }, [steps])

  const columns: ExportColumn[] = useMemo(() => {
    const base: ExportColumn[] = [
      { header: 'Report', field: 'report', get: (r: ReportRow) => r.report_label },
      { header: 'Comes from', field: 'source', get: (r: ReportRow) => r.source_label },
      { header: 'Setup', field: 'status', get: (r: ReportRow) => r.label },
      { header: 'Picks up at', field: 'resume_title', get: (r: ReportRow) => r.resume_title },
      {
        header: 'Steps done', field: 'done', type: 'number', agg: 'none',
        get: (r: ReportRow) => (r.progress ? `${r.progress.done} of ${r.progress.total}` : ''),
      },
    ]
    for (const s of steps) {
      base.push({
        header: s.title, field: `step_${s.key}`,
        get: (r: ReportRow) => r.steps.find(x => x.key === s.key)?.label || '',
      })
    }
    base.push({
      header: 'Waiting on', field: 'needs',
      get: (r: ReportRow) => r.steps.flatMap(x => x.needs_input).join('; '),
    })
    return base
  }, [steps])

  const payload = useCallback((): ExportPayload => ({
    title: 'Reports expected by email — where each one is',
    subtitle: data ? `${data.summary.finished} of ${data.summary.total} fully set up` : '',
    filename: 'emailed-report-workflow',
    sheets: [{ name: 'Emailed reports', columns, rows }],
  }), [columns, rows, data])

  const rowId = (r: ReportRow) => `${r.source_id}::${r.report_key}`

  return (
    <div style={{ padding: 18, maxWidth: 1200, margin: '0 auto' }}>
      <div style={{ display: 'flex', gap: 10, alignItems: 'baseline', flexWrap: 'wrap' }}>
        <h1 style={{ fontSize: 22, margin: 0 }}>Getting a report emailed in</h1>
        <span style={{ fontSize: 13, color: 'var(--text2)' }}>
          Seven steps per report, from the inbox to the daily figures. Leave it half-done and come
          back — nothing is lost, because every step reads the real setup.
        </span>
      </div>

      <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap', margin: '14px 0 0' }}>
        <select style={{ ...btn, cursor: 'pointer' }} value={status} aria-label="Setup status"
          onChange={e => setStatus(e.target.value)}>
          <option value="">Every report</option>
          {(data?.statuses || []).map(s => (
            <option key={s.key} value={s.key}>{s.label}</option>
          ))}
        </select>
        <ExportButtons payload={payload} compact csv />
        <SendReportButton exportPayload={payload} compact
          title="Reports expected by email — where each one is" />
        <button style={btn} onClick={reload} disabled={busy}>{busy ? 'Loading…' : '↻ Refresh'}</button>
      </div>

      {msg && <div style={{ ...card, borderColor: 'var(--c-bg-dc2626)', marginTop: 12 }}>{msg}</div>}

      {data && !data.ready && data.blockers.length > 0 && (
        <div style={{ ...card, marginTop: 12 }}>
          <strong>Some of this could not be read, so the board may be incomplete.</strong>
          <ul style={{ margin: '6px 0 0 18px', fontSize: 13, color: 'var(--text2)' }}>
            {data.blockers.map((b, i) => (
              <li key={i}>
                <strong>{sourceLabel(b.table) || 'a data source'}</strong> — {b.reason}
                {b.detail && <span style={{ opacity: 0.8 }}> · {b.detail}</span>}
              </li>
            ))}
          </ul>
        </div>
      )}

      {/* NOTHING DECLARED IS SAID IN WORDS, never left as an empty table — which is the whole
          complaint this flow answers. Each sentence names the step that fixes it and links to it. */}
      {data && data.declared.categories === 0 && (
        <div style={{ ...card, marginTop: 12 }}>
          <strong>This company has not said what it wants measured yet.</strong>
          <div style={{ fontSize: 13, color: 'var(--text2)', marginTop: 4 }}>
            Until it does, a report line has nothing to count as, and a whole report is refused
            rather than counted against somebody else&rsquo;s words.{' '}
            {steps.find(s => s.key === 'categories') && (
              <Link href={hrefForStep(steps, 'categories', steps.find(s => s.key === 'categories')!.screen)}>
                Declare your categories
              </Link>
            )}
          </div>
        </div>
      )}

      {data && data.sources === 0 && (
        <div style={{ ...card, marginTop: 12 }}>
          <strong>No report is declared for this company yet, so there is nothing to track here.</strong>
          <div style={{ fontSize: 13, color: 'var(--text2)', marginTop: 4 }}>
            Start at step {steps.length > 1 ? 2 : 1}: add the source the report comes from and name
            the report on it. Then this board will follow it.{' '}
            {steps.find(s => s.key === 'source') && (
              <Link href={hrefForStep(steps, 'source', steps.find(s => s.key === 'source')!.screen)}>
                Go to Email Imports
              </Link>
            )}
          </div>
        </div>
      )}

      {/* THE SUMMARY — how many reports are fully set up, and the step they are getting stuck at. */}
      {data && data.summary.total > 0 && (
        <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', margin: '14px 0' }}>
          <div style={{ ...card, minWidth: 160 }}>
            <div style={{ fontSize: 11, color: 'var(--text2)' }}>Reports fully set up</div>
            <div style={{ fontSize: 22, fontWeight: 700 }}>
              {data.summary.finished}<span style={{ fontSize: 13, color: 'var(--text2)' }}> of {data.summary.total}</span>
            </div>
          </div>
          {data.statuses.filter(s => (data.summary.by_status[s.key] || 0) > 0 && s.key !== 'done').map(s => (
            <div key={s.key} style={{ ...card, minWidth: 150 }}>
              <div style={{ fontSize: 11, color: 'var(--text2)' }}><Dot status={s.key} />{s.label}</div>
              <div style={{ fontSize: 22, fontWeight: 700 }}>{data.summary.by_status[s.key]}</div>
            </div>
          ))}
          {data.summary.stuck_at.length > 0 && (
            <div style={{ ...card, minWidth: 220 }}>
              <div style={{ fontSize: 11, color: 'var(--text2)' }}>Most reports are stopping at</div>
              <div style={{ fontSize: 15, fontWeight: 600, marginTop: 2 }}>
                {data.summary.stuck_at[0].title}
              </div>
              <div style={{ fontSize: 12, color: 'var(--text2)' }}>
                {data.summary.stuck_at[0].count} {data.summary.stuck_at[0].count === 1 ? 'report' : 'reports'}
              </div>
            </div>
          )}
          <div style={{ ...card, minWidth: 220 }}>
            <div style={{ fontSize: 11, color: 'var(--text2)' }}>The daily figures read</div>
            <div style={{ fontSize: 15, fontWeight: 600, marginTop: 2 }}>
              {data.declared.metric_authority_label}
            </div>
            <div style={{ fontSize: 12, color: 'var(--text2)' }}>
              {data.declared.metric_authority_unavailable
                ? 'this company has not been able to choose yet'
                : data.declared.metric_authority_declared ? 'declared by this company'
                  : 'nothing declared, so the reps’ own figures still decide'}
            </div>
          </div>
        </div>
      )}

      {/* THE STEPS, named once so a new person can read the shape of the job before starting. */}
      {steps.length > 0 && (
        <div style={{ ...card, marginBottom: 14 }}>
          <div style={{ fontSize: 12, color: 'var(--text2)', marginBottom: 8 }}>
            The seven steps — in the order they can be done
          </div>
          <ol style={{ margin: 0, paddingLeft: 20, display: 'grid', gap: 4 }}>
            {steps.map(s => (
              <li key={s.key} style={{ fontSize: 13 }}>
                <Link href={hrefForStep(steps, s.key, s.screen)}>{s.title}</Link>
                {!s.required && <span style={{ ...chip, marginLeft: 6 }}>optional</span>}
                <span style={{ color: 'var(--text2)' }}> — {s.why}</span>
              </li>
            ))}
          </ol>
        </div>
      )}

      {/* THE BOARD. One row per declared report; click to open its rail. */}
      <div style={{ ...card, padding: 0, overflowX: 'auto' }}>
        <table style={{ width: '100%', borderCollapse: 'collapse', minWidth: 760 }}>
          <thead>
            <tr>
              <SortableTh field="report" sort={ps.sort} onSort={ps.toggle} style={th}>Report</SortableTh>
              <SortableTh field="source" sort={ps.sort} onSort={ps.toggle} style={th}>Comes from</SortableTh>
              <SortableTh field="status" sort={ps.sort} onSort={ps.toggle} style={th}>Setup</SortableTh>
              <SortableTh field="resume_title" sort={ps.sort} onSort={ps.toggle} style={th}>Picks up at</SortableTh>
              <SortableTh field="done" sort={ps.sort} onSort={ps.toggle} style={th}>Steps done</SortableTh>
              <th style={th} />
            </tr>
          </thead>
          <tbody>
            {rows.length === 0 && !busy && (
              <tr><td style={{ ...td, color: 'var(--text2)' }} colSpan={6}>
                No report matches this filter.
              </td></tr>
            )}
            {ps.sorted.map(r => {
              const id = rowId(r)
              const isOpen = open === id
              return (
                <tr key={id} style={{ borderTop: '1px solid var(--border)' }}>
                  <td style={td}>
                    <div style={{ fontWeight: 600 }}>
                      {r.report_label}
                      {r.pull === false && <span style={{ ...chip, marginLeft: 6 }}>not pulled</span>}
                    </div>
                    <div style={{ fontSize: 11, color: 'var(--text2)' }}>{r.report_key}</div>
                  </td>
                  <td style={td}>{r.source_label}</td>
                  <td style={td}><Dot status={r.status} />{r.label}</td>
                  <td style={td}>
                    {r.resume_title || <span style={{ color: 'var(--text2)' }}>Nothing left</span>}
                  </td>
                  <td style={td}>{r.progress ? `${r.progress.done} of ${r.progress.total}` : '—'}</td>
                  <td style={{ ...td, textAlign: 'right' }}>
                    <button style={btn} onClick={() => setOpen(isOpen ? '' : id)}>
                      {isOpen ? 'Hide steps' : 'Open steps'}
                    </button>
                  </td>
                </tr>
              )
            })}
            {ps.sorted.map(r => open === rowId(r) && (
              <tr key={`${rowId(r)}-rail`}>
                <td style={{ ...td, background: 'var(--bg)' }} colSpan={6}>
                  {r.refused && <div style={{ fontSize: 13, marginBottom: 8 }}>{r.refused}</div>}
                  <div style={{ display: 'grid', gap: 8 }}>
                    {r.steps.map((s, i) => (
                      <div key={s.key} style={{
                        display: 'flex', gap: 10, alignItems: 'flex-start',
                        opacity: s.blocked_by.length ? 0.6 : 1,
                      }}>
                        <div style={{ fontSize: 12, color: 'var(--text2)', width: 18, flex: '0 0 auto' }}>
                          {i + 1}.
                        </div>
                        <div style={{ flex: 1, minWidth: 0 }}>
                          <div style={{ fontSize: 13, fontWeight: 600 }}>
                            <Dot status={s.status} />{s.title}
                            <span style={{ ...chip, marginLeft: 8 }}>{s.label}</span>
                            {r.resume === s.key && <span style={{ ...chip, marginLeft: 6 }}>pick up here</span>}
                            {!s.required && <span style={{ ...chip, marginLeft: 6 }}>optional</span>}
                          </div>
                          <div style={{ fontSize: 12, color: 'var(--text2)' }}>{s.why}</div>
                          {s.blocked_by.length > 0 && (
                            <div style={{ fontSize: 12, color: 'var(--text2)' }}>
                              Waiting on: {s.blocked_by.map(b => stepTitle[b] || b).join(', ')}
                            </div>
                          )}
                          {s.needs_input.length > 0 && (
                            <ul style={{ margin: '4px 0 0 16px', fontSize: 12 }}>
                              {s.needs_input.map((n, j) => <li key={j}>{n}</li>)}
                            </ul>
                          )}
                          {/* THE FIGURES THEMSELVES, where the step has them: a count and how old
                              it is, because "connected" over a feed that stopped a fortnight ago is
                              the one thing a green tick must never hide. */}
                          {typeof s.detail?.rows === 'number' && (s.detail.rows as number) > 0 && (
                            <div style={{ fontSize: 12, color: 'var(--text2)', marginTop: 4 }}>
                              {s.detail.rows as number} figures landed, most recently{' '}
                              {String(s.detail.last_date || 'an unknown day')}
                              {typeof s.detail.last_seen_days === 'number'
                                && ` (${s.detail.last_seen_days as number} day${s.detail.last_seen_days === 1 ? '' : 's'} ago)`}.
                            </div>
                          )}
                          {typeof s.detail?.declared_columns === 'number' && (
                            <div style={{ fontSize: 12, color: 'var(--text2)', marginTop: 2 }}>
                              {s.detail.declared_columns as number} column
                              {s.detail.declared_columns === 1 ? '' : 's'} declared as a measure
                              {s.detail.header_seen === false && ' — not yet checked against a real file'}.
                            </div>
                          )}
                          {typeof s.detail?.last_status === 'string' && s.detail.last_status && (
                            <div style={{ fontSize: 12, color: 'var(--text2)', marginTop: 2 }}>
                              The last fetch said: {s.detail.last_status as string}
                            </div>
                          )}
                        </div>
                        <Link href={hrefForStep(steps, s.key, s.screen)} style={{ ...btn, textDecoration: 'none', flex: '0 0 auto' }}>
                          Go →
                        </Link>
                      </div>
                    ))}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
