'use client'
import { Fragment, useEffect, useState } from 'react'
import { api, apiUpload, ORG_ID } from '@/lib/client'
import { useConnectors } from '@/lib/connectors'
import ShowsIn from '@/components/ShowsIn'
import type { ShowsIn as ShowsInPayload } from '@/lib/report-kinds'

// WHICH REPORTS THIS LOGIN PULLS, AND HOW — edited here, stored as config (index §COMMCALC-48).
//
// Nothing about a tenant's reports is in the code: the rows below ARE the declaration, read from and
// written to `data_source.portal_reports` + `portal_calibration` through
// GET/PUT /commcalc/data-sources/{id}/reports. The backend derives these rows from the two columns
// the pull already reads and derives them back on save, so what you see is what the pull will run.
//
// The connector this login is for is named as the REGISTRY names it (@/lib/connectors), never as the
// page that opened this modal happens to spell it — one connector wearing two names on two screens is
// the defect that hook exists to stop (harness_connector_scope_lock.py fails the build if a connector
// surface keeps its own list).
//
// "Read this page" asks the live session to look at the portal and SUGGEST each report's filters
// (§COMMCALC-39). It never overwrites a selector somebody has corrected — a capture is evidence about
// a page, not a decision about this tenant's configuration.

type Param = { selector: string; kind: string; value: string | null; label: string }
type Row = {
  key: string; label: string; nav: string[]; export: string
  // WHERE ITS ROWS LAND (§COMMCALC-85). Until 2026-11-26 this editor could not carry the field at
  // all and every save dropped it, so no report on the platform had one — and a report with no
  // landing is refused at ingest and offers no upload door on the download console. The choices
  // come from the backend (`landing_targets`), read off the connector's OWN landings.
  target?: string
  params: Param[]; line_map?: Record<string, string>
  // THE CONTROLS THE PULL PRESSES. Until 2026-11-04 this editor could save only `params`, while the
  // pull reads four facts per report — so a capture that correctly read a portal's Run and Export
  // buttons had nowhere to put them and the pull fell back to hunting for a button saying "Export",
  // "Download" or "CSV". A portal that spells its button anything else imported nothing while the
  // declaration looked complete.
  report_url?: string; run_selector?: string; export_selector?: string
  // HOW TO READ THE FILE once it is downloaded (§COMMCALC-77). Three facts about a tenant's own
  // export that nothing could declare, so no export could answer a declared category: which COLUMN
  // is which fact when two could be, whether a line states its own quantity or IS one, and which
  // SIGN is a sale. Every one is blank by default and blank means "nothing declared" — the parser
  // then reads exactly as it did before any of this existed.
  column_bindings?: Record<string, string>; unit_basis?: string; amount_sign?: string
  // WHICH OF THE EXPORT'S OWN COLUMNS HOLD MEASURES (§COMMCALC-07.7). A WIDE report — one row per
  // person with a column per figure — states no category per line, so the four bindings above can
  // never read it: there is no "what was sold" column to bind. These rows declare, per column of
  // YOUR export, that the column IS a measure and whether it holds money or a count. Empty means
  // nothing declared, and the file is then read the long way, exactly as before.
  metric_columns?: { column: string; measure?: string; label?: string }[]
  // IS THIS REPORT PULLED AT ALL (owner ask 2026-11-20: "pull the required reports"). Declared, not
  // derived — a tenant may keep fifteen reports mapped and want two of them fetched, and a report
  // mapped only so a hand-uploaded file can be read needs no address, no filters and no export
  // button. Absent means yes, which is what every declaration written before this field meant.
  pull?: boolean
  per_day?: boolean; problems?: string[]
}
type Loaded = {
  source_id: string; label: string; processor: string; portal_url: string
  reports: Row[]; param_kinds: string[]; date_tokens: string[]; exports: string[]
  control_fields?: string[]
  // The vocabularies the BACKEND serves, never a list typed here — a second list is how a screen
  // comes to offer a value the parser refuses (§COMMCALC-36's lesson, and RULE TWO).
  bindable_fields?: string[]
  unit_bases?: { value: string; label: string }[]
  amount_signs?: { value: string; label: string }[]
  measures?: { value: string; label: string }[]
  landing_targets?: string[]
}
type Saved = { reports: Row[]; count: number }
/** What delivering a file answers with. `delivered` is true only when rows actually LANDED — an
 *  empty parse is never a green tick, which is the same rule the scheduled pull reports by. */
type Landed = {
  report?: string; rows_parsed?: number; rows_ingested?: number; delivered?: boolean
  warnings?: string[]; unresolved?: { line?: string; store_label?: string; why?: string }[]
  unresolved_count?: number; error?: string
  /** WHERE THE DATA WENT — the landing table and its readers as ScreenLink keys, derived server-side
   *  by `landing_identity.shows_in_for_table` (owner 2026-12-02: *"a link where the data is uploaded
   *  should be given to the user after uploading"*). The same payload and the same component every
   *  other upload surface uses; no href and no consumers list is spelled on this page. */
  shows_in?: ShowsInPayload | null
}
/** What the §COMMCALC-39 capture answers with.
 *
 *  THE ROWS COME BACK ALREADY MERGED. This used to be a list of suggestions that this component
 *  folded into its own rows — a second copy of `report_declaration.merge_suggestion`, which is the
 *  declared home for that fold and had no caller. The two diverged where it mattered: a per-report
 *  result names its report `report` (the backend's convention for every per-report result), and the
 *  copy here matched on `key`, the spelling an editor ROW uses, so `find(x => x.key === row.key)`
 *  never matched and a capture of fourteen report pages added nothing while announcing it had read
 *  them. The merge now happens once, server-side, through `pos_report_sweep.spec_key`; this file
 *  displays what came back and never re-decides it.
 *
 *  `capture` is what each page actually said (§COMMCALC-44: an absence needs the right reason). */
type CaptureRow = {
  report?: string; label?: string | null; reached?: boolean; controls_seen?: number | null
  suggested?: number; added?: number; error?: string | null
  controls?: Record<string, boolean>
  unrecognised?: { label?: string | null; selector?: string | null; why?: string | null }[]
}
type Capture = {
  ok?: boolean; error?: string; reports?: Row[]; capture?: CaptureRow[]
  reached?: number; pages?: number; added?: number; declared?: number; note?: string
}

/** The message off a thrown value, without widening it to `any` first. */
function why(e: unknown): string {
  return e instanceof Error ? e.message : String(e)
}

/** The controls the pull presses, in the operator's words. The FIELD NAMES come from the backend
 *  (`control_fields` on GET /reports); these are only the words beside each one. */
const CONTROL_WORDS: [string, string][] = [
  ['report_url', 'page address'],
  ['run_selector', 'Run control'],
  ['export_selector', 'Export control'],
]

/** The facts a binding can name, in the operator's words. The FIELD NAMES come from the backend
 *  (`bindable_fields` on GET /reports) — these are only the words beside each one, and a field the
 *  backend serves without a word here still renders, under its own name, rather than vanishing. */
const BIND_WORDS: Record<string, string> = {
  business_date: 'the day',
  store_code: 'the store code',
  store_label: 'the store name',
  employee: 'who did it',
  line_label: 'what was sold',
  units: 'how many',
  amount: 'the money',
}

const BOX: React.CSSProperties = {
  width: '100%', padding: '4px 6px', fontSize: 12, border: '1px solid var(--border)',
  borderRadius: 6, background: 'var(--surface)', color: 'var(--text)',
}

export default function PortalReportEditor(
  { sourceId, label, processor, onClose }:
  { sourceId: string; label: string; processor?: string | null; onClose: () => void },
) {
  const connectors = useConnectors()
  const [meta, setMeta] = useState<Loaded | null>(null)
  const [rows, setRows] = useState<Row[]>([])
  const [busy, setBusy] = useState<string | null>(null)
  const [note, setNote] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [open, setOpen] = useState<string | null>(null)   // the key whose filters are expanded
  // What each report page said on the last capture — shown rather than summed away (§COMMCALC-44).
  const [capture, setCapture] = useState<CaptureRow[] | null>(null)
  // What delivering a file answered, per report key (§COMMCALC-77).
  const [landed, setLanded] = useState<Record<string, Landed>>({})

  // Every state write happens in the fetch's own CALLBACK, never in the effect body: a setState run
  // synchronously inside an effect cascades a render for nothing. `alive` drops a reply that arrives
  // after the modal has closed, so a slow read cannot write into an unmounted editor.
  useEffect(() => {
    let alive = true
    api(`/api/v1/commcalc/data-sources/${sourceId}/reports`)
      .then(r => { if (!alive) return; const d = r as Loaded; setErr(null); setMeta(d); setRows(d.reports || []) })
      .catch((e: unknown) => { if (alive) setErr(why(e)) })
    return () => { alive = false }
  }, [sourceId])

  function patch(i: number, next: Partial<Row>) {
    setRows(rs => rs.map((r, k) => (k === i ? { ...r, ...next } : r)))
  }
  function patchParam(i: number, j: number, next: Partial<Param>) {
    setRows(rs => rs.map((r, k) => (k === i
      ? { ...r, params: r.params.map((p, m) => (m === j ? { ...p, ...next } : p)) } : r)))
  }

  async function save() {
    setBusy('save'); setErr(null); setNote(null); setCapture(null)
    try {
      const r = await api(`/api/v1/commcalc/data-sources/${sourceId}/reports`,
        { method: 'PUT', body: JSON.stringify({ reports: rows }) }) as Saved
      setRows(r.reports || [])
      setNote(`Saved — this login now pulls ${r.count} report${r.count === 1 ? '' : 's'}.`)
    } catch (e: unknown) { setErr(why(e)) } finally { setBusy(null) }
  }

  // The capture runs on the live session, so it needs one to be open and signed in. What comes back
  // is this login's rows with every suggestion ALREADY folded in by the one function that knows how
  // (`report_declaration.merge_suggestion`, server-side) — nothing here re-merges, and nothing is
  // saved until Save. The rows on screen are sent along so an unsaved edit is merged into, not over.
  async function readPage() {
    setBusy('read'); setErr(null); setNote(null); setCapture(null)
    try {
      const r = await api(`/api/v1/commcalc/data-sources/${sourceId}/live-login/calibrate`,
        { method: 'POST', body: JSON.stringify({ reports: rows }) }) as Capture
      if (r?.ok === false) { setErr(r.error || 'The report pages could not be read.'); return }
      if (r.reports) setRows(r.reports)
      setCapture(r.capture || [])
      // WHAT THE CAPTURE FOUND IS THE SERVER'S ONE SENTENCE (§COMMCALC-128). This used to compose
      // its own counts in front of `r.note`, so "what did this capture find" had two homes — and the
      // pair read "Reached 0 of 0 report pages and added 0 filters. Nothing was saved, and no new
      // filter was found to add." for a login that simply declares no report yet. Only the server
      // holds the count that separates "read and found nothing" from "nothing was asked for".
      setNote(r.note || '')
    } catch (e: unknown) { setErr(why(e)) } finally { setBusy(null) }
  }

  // DELIVER THE FILE INSTEAD OF PULLING IT (§COMMCALC-77, the §COMMCALC-75 precedent). The same
  // ingest the scheduled pull uses, so a delivered file and a pulled one are indistinguishable
  // downstream and a re-upload restates a day rather than duplicating it. The declarations above are
  // what tell it how to READ the file, so this posts nothing that Save has not already stored.
  async function deliver(key: string, file: File) {
    setBusy('deliver:' + key); setErr(null); setNote(null)
    try {
      const form = new FormData()
      form.append('file', file)
      form.append('source_id', sourceId)
      form.append('report_key', key)
      const r = await apiUpload(`/api/v1/commcalc/pos-report/upload?org_id=${ORG_ID}`, form) as Landed
      setLanded(m => ({ ...m, [key]: r }))
    } catch (e: unknown) {
      setLanded(m => ({ ...m, [key]: { delivered: false, error: why(e) } }))
    } finally { setBusy(null) }
  }

  // the registry's own name for this connector — blank until the registry has loaded, and blank for a
  // login whose processor the registry does not carry, because a lookup that fails must not invent one
  const connectorName = connectors.byKey(processor || meta?.processor || '')?.label || null

  const kinds = meta?.param_kinds || ['fill', 'select', 'check', 'uncheck', 'click']
  const exports = meta?.exports || ['csv']
  const token = (meta?.date_tokens || ['{date}'])[0]

  return (
    <div style={{ position: 'fixed', inset: 0, background: 'rgba(0,0,0,.45)', zIndex: 70,
      display: 'flex', alignItems: 'flex-start', justifyContent: 'center', padding: 24, overflow: 'auto' }}>
      <div className="card" style={{ padding: 18, maxWidth: 1040, width: '100%' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 6 }}>
          <div style={{ fontWeight: 700, fontSize: 15 }}>
            📄 Reports this login pulls — <span style={{ fontWeight: 400 }}>{label}</span>
            {connectorName && <span style={{ fontWeight: 400, color: 'var(--text3)' }}> · {connectorName}</span>}
          </div>
          <span style={{ flex: 1 }} />
          <button className="btn btn-secondary" style={{ fontSize: 12 }} disabled={!!busy}
                  onClick={readPage}>{busy === 'read' ? 'Reading…' : '👁 Read this page'}</button>
          <button className="btn" style={{ fontSize: 12 }} disabled={!!busy} onClick={save}>
            {busy === 'save' ? 'Saving…' : '💾 Save'}
          </button>
          <button className="btn btn-secondary" style={{ fontSize: 12 }} onClick={onClose}>Close</button>
        </div>
        <div style={{ color: 'var(--text3)', fontSize: 12, marginBottom: 10 }}>
          Each row is one report on the portal. Nothing here is built into the software — add, change or
          remove rows and press Save, and the daily pull follows them. Use <code>{token}</code> as a date
          value and the report runs once per day.
        </div>

        {err && <div style={{ background: 'var(--c-bg-fef2f2)', color: 'var(--c-fg-991b1b)', borderRadius: 8, padding: '8px 10px',
          fontSize: 12, marginBottom: 10 }}>{err}</div>}
        {note && <div style={{ background: 'var(--c-bg-f0fdf4)', color: 'var(--c-fg-166534)', borderRadius: 8, padding: '8px 10px',
          fontSize: 12, marginBottom: 10 }}>{note}</div>}

        {/* WHAT EACH PAGE SAID. A capture that reached a page and found no filter, a capture that
            could not reach the page at all, and a capture that saw controls whose purpose the page
            does not state are three different answers — summing them to "read 14 pages" is the
            absence-with-no-reason §COMMCALC-44 names. Each line says which one happened, and the
            controls nobody could name are listed so a human can declare them by hand. */}
        {capture && capture.length > 0 && (
          <div style={{ border: '1px solid var(--border)', borderRadius: 8, padding: '8px 10px',
            fontSize: 12, marginBottom: 10 }}>
            <div style={{ fontWeight: 600, marginBottom: 4 }}>What each report page said</div>
            {capture.map((c, i) => (
              <div key={c.report || i} style={{ borderTop: i ? '1px solid var(--border)' : undefined, padding: '4px 0' }}>
                <span style={{ fontWeight: 600 }}>{c.label || c.report}</span>
                {' — '}
                {c.reached
                  ? <span>reached it{typeof c.controls_seen === 'number' ? `, ${c.controls_seen} control${c.controls_seen === 1 ? '' : 's'} on the page` : ''}
                      {`, ${c.suggested ?? 0} filter${(c.suggested ?? 0) === 1 ? '' : 's'} recognised, ${c.added ?? 0} added`}</span>
                  : <span style={{ color: 'var(--c-fg-991b1b)' }}>could not reach it</span>}
                {c.controls && (
                  <div style={{ color: 'var(--text3)' }}>
                    {CONTROL_WORDS.map(([f, word]) => (
                      <span key={f} style={{ marginRight: 10 }}>
                        {c.controls?.[f] ? '✓' : '✕'} {word}
                      </span>
                    ))}
                  </div>
                )}
                {c.error && <div style={{ color: 'var(--text3)' }}>{c.error}</div>}
                {(c.unrecognised || []).length > 0 && (
                  <div style={{ color: 'var(--text3)', marginTop: 2 }}>
                    Controls whose purpose this page does not state — declare them by hand if you need them:
                    <ul style={{ margin: '2px 0 0 16px' }}>
                      {(c.unrecognised || []).map((u, j) => (
                        <li key={j}><code style={{ fontFamily: 'monospace' }}>{u.selector}</code>
                          {u.label ? ` · ${u.label}` : ''}</li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>
            ))}
          </div>
        )}

        {!meta ? <div style={{ color: 'var(--text3)', fontSize: 13 }}>Loading…</div> : (
          <>
            <table style={{ width: '100%', borderCollapse: 'collapse' }}>
              {/* These cells LABEL the columns of a form; they are deliberately not a sortable
                  header row, and so not marked up as one (harness_table_sort_lock: "a DATA table has
                  a header row to click"). The row order here IS part of the configuration — it is the
                  order the pull runs the reports in — so offering a sort would present a tenant's
                  declaration as one view of it and lose what the order means. Nothing to sort. */}
              <tbody>
                <tr style={{ fontSize: 11, color: 'var(--text3)', textAlign: 'left' }}>
                  <td style={{ padding: '4px 6px', width: 46 }} title="Tick the reports the daily pull should fetch. An unticked report keeps everything you have mapped about it — it is simply not fetched, so it cannot fail.">Pull</td>
                  <td style={{ padding: '4px 6px' }}>Report name</td>
                  <td style={{ padding: '4px 6px' }}>Menu words that reach it</td>
                  <td style={{ padding: '4px 6px', width: 90 }}>Export</td>
                  <td style={{ padding: '4px 6px', width: 150 }}>Where its rows land</td>
                  <td style={{ padding: '4px 6px', width: 86 }}>Filters</td>
                  <td style={{ padding: '4px 6px', width: 78 }}>Per day</td>
                  <td style={{ padding: '4px 6px', width: 40 }} />
                </tr>
                {rows.map((r, i) => (
                  <Fragment key={r.key || i}>
                    <tr style={{ borderTop: '1px solid var(--border)', fontSize: 12 }}>
                      <td style={{ padding: '5px 6px', textAlign: 'center' }}>
                        <input type="checkbox" aria-label={'Pull ' + (r.label || r.key)}
                               checked={r.pull !== false}
                               onChange={e => patch(i, { pull: e.target.checked })} />
                      </td>
                      <td style={{ padding: '5px 6px' }}>
                        <input style={BOX} value={r.label}
                               onChange={e => patch(i, { label: e.target.value, key: r.key || e.target.value })} />
                        <div style={{ color: 'var(--text3)', fontSize: 10, marginTop: 2 }}>{r.key}</div>
                      </td>
                      <td style={{ padding: '5px 6px' }}>
                        <input style={BOX} value={(r.nav || []).join(' > ')} placeholder="Reporting > POS > Item Sales"
                               onChange={e => patch(i, { nav: e.target.value.split('>').map(w => w.trim()).filter(Boolean) })} />
                      </td>
                      <td style={{ padding: '5px 6px' }}>
                        <select style={BOX} value={r.export} onChange={e => patch(i, { export: e.target.value })}>
                          {exports.map(x => <option key={x} value={x}>{x}</option>)}
                        </select>
                      </td>
                      <td style={{ padding: '5px 6px' }}>
                        {(meta?.landing_targets || []).length ? (
                          <select style={BOX} value={r.target || ''}
                                  title="Which feed this report's rows are stored in. Nothing declared means they are not stored at all, and a file uploaded by hand has nowhere to go."
                                  onChange={e => patch(i, { target: e.target.value })}>
                            <option value="">— not declared —</option>
                            {(meta?.landing_targets || []).map(t => (
                              <option key={t} value={t}>{t}</option>
                            ))}
                          </select>
                        ) : (
                          <span style={{ color: 'var(--text3)', fontSize: 11 }}>
                            nothing on this connector lands a report yet
                          </span>
                        )}
                      </td>
                      <td style={{ padding: '5px 6px' }}>
                        <button className="btn btn-secondary" style={{ fontSize: 11, padding: '2px 7px' }}
                                onClick={() => setOpen(open === r.key ? null : r.key)}>
                          {(r.params || []).length} {open === r.key ? '▴' : '▾'}
                        </button>
                      </td>
                      <td style={{ padding: '5px 6px', color: 'var(--text3)' }}>{r.per_day ? 'yes' : 'no'}</td>
                      <td style={{ padding: '5px 6px', textAlign: 'right' }}>
                        <button className="btn btn-secondary" title="Remove this report"
                                style={{ fontSize: 11, padding: '2px 7px' }}
                                onClick={() => setRows(rs => rs.filter((_, k) => k !== i))}>✕</button>
                      </td>
                    </tr>
                    {(r.problems || []).length > 0 && (
                      <tr>
                        <td colSpan={7} style={{ padding: '0 6px 5px 6px', fontSize: 11, color: 'var(--c-fg-b45309)' }}>
                          {(r.problems || []).join(' · ')}
                        </td>
                      </tr>
                    )}
                    {open === r.key && (
                      <tr>
                        <td colSpan={7} style={{ padding: '0 6px 10px 6px' }}>
                          <div style={{ border: '1px solid var(--border)', borderRadius: 8, padding: 8 }}>
                            <div style={{ fontSize: 11, color: 'var(--text3)', marginBottom: 6 }}>
                              What must be set on this report&apos;s page before the export is pressed. A filter
                              that cannot be set stops the export rather than exporting the wrong figures.
                            </div>
                            {/* THE CONTROLS THE PULL PRESSES, and the address it may go to instead of
                                clicking menu words. These are read by the pull per report
                                (`run_selector`, `export_selector`, `report_url`) and were unreachable
                                from any screen until 2026-11-04, so a login could be fully declared
                                and still import nothing. Blank means "nothing declared", exactly as
                                before: the pull then guesses the export words and follows the menu. */}
                            <div style={{ display: 'flex', gap: 6, marginBottom: 8, flexWrap: 'wrap' }}>
                              <input style={{ ...BOX, flex: 3, fontFamily: 'monospace' }}
                                     value={r.report_url || ''}
                                     placeholder="Report page address (optional — tried before the menu words)"
                                     title="Paste the address of the page this report runs on. It is tried BEFORE the menu words, so on a portal whose reports all render on one page this is the only one of the two that identifies anything."
                                     onChange={e => patch(i, { report_url: e.target.value })} />
                              <input style={{ ...BOX, flex: 2, fontFamily: 'monospace' }}
                                     value={r.run_selector || ''}
                                     placeholder="Run control (#btnRun)"
                                     title="The control that makes the portal build the report. Leave blank only if the page needs no Run press — a portal that renders on Run exports the PREVIOUS run's figures without this."
                                     onChange={e => patch(i, { run_selector: e.target.value })} />
                              <input style={{ ...BOX, flex: 2, fontFamily: 'monospace' }}
                                     value={r.export_selector || ''}
                                     placeholder="Export control (#btnCsv)"
                                     title="The control that downloads the file. Blank means the pull hunts for a button saying Export, Download or CSV — if the portal spells it differently, nothing is imported."
                                     onChange={e => patch(i, { export_selector: e.target.value })} />
                            </div>

                            {/* HOW TO READ THE FILE (§COMMCALC-77). A synonym cannot answer "WHICH of
                                my two columns is the category" — only this tenant can — and nothing
                                could say whether a line states its own quantity or IS one, or which
                                SIGN is a sale. Every control here is BLANK by default, and blank
                                means nothing declared: the parser then reads exactly as it did
                                before any of this existed, so no live tenant's figures move. The
                                choices come from the backend (`bindable_fields`, `unit_bases`,
                                `amount_signs`), never from a list typed on this screen — a screen
                                offering a value the parser refuses is the second-list defect. */}
                            <div style={{ borderTop: '1px solid var(--border)', marginTop: 10, paddingTop: 8 }}>
                              <div style={{ fontSize: 11, color: 'var(--text3)', marginBottom: 6 }}>
                                How to read the file this report downloads. Leave anything blank that
                                your export does not need — blank means nothing declared, and the file
                                is read the house way.
                              </div>
                              <div style={{ display: 'flex', gap: 6, marginBottom: 8, flexWrap: 'wrap' }}>
                                {(meta?.bindable_fields || []).map(f => (
                                  <label key={f} style={{ fontSize: 11, color: 'var(--text3)', flex: '1 1 120px' }}>
                                    {BIND_WORDS[f] || f}
                                    <input style={{ ...BOX, marginTop: 2 }}
                                           value={(r.column_bindings || {})[f] || ''}
                                           placeholder="column heading"
                                           title={'Type the heading of the column in YOUR export that holds ' + (BIND_WORDS[f] || f) + '. A heading that names no column of the file identifies nothing — the import says so rather than falling back to a guess.'}
                                           onChange={e => {
                                             const next: Record<string, string> = { ...(r.column_bindings || {}) }
                                             if (e.target.value) next[f] = e.target.value
                                             else delete next[f]
                                             patch(i, { column_bindings: next })
                                           }} />
                                  </label>
                                ))}
                              </div>
                              <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                                <label style={{ fontSize: 11, color: 'var(--text3)', flex: '1 1 300px' }}>
                                  How many a line did
                                  <select style={{ ...BOX, marginTop: 2 }} value={r.unit_basis || ''}
                                          onChange={e => patch(i, { unit_basis: e.target.value })}>
                                    <option value="">Nothing declared — read the quantity column</option>
                                    {(meta?.unit_bases || []).map(u => (
                                      <option key={u.value} value={u.value}>{u.label}</option>
                                    ))}
                                  </select>
                                </label>
                                <label style={{ fontSize: 11, color: 'var(--text3)', flex: '1 1 300px' }}>
                                  Which sign is a sale
                                  <select style={{ ...BOX, marginTop: 2 }} value={r.amount_sign || ''}
                                          onChange={e => patch(i, { amount_sign: e.target.value })}>
                                    <option value="">Nothing declared — the amount as written</option>
                                    {(meta?.amount_signs || []).map(a => (
                                      <option key={a.value} value={a.value}>{a.label}</option>
                                    ))}
                                  </select>
                                </label>
                              </div>

                              {/* A WIDE EXPORT'S MEASURE COLUMNS (§COMMCALC-07.7). The bindings above
                                  answer "which column is which fact" for a LONG file — one row per
                                  thing sold. A KPI-shaped export is wide: one row per person, and a
                                  column per figure, so there is no category column to bind and the
                                  figures are in the HEADINGS. Declaring a column here says the
                                  column is a measure; `measure` says whether it holds money or a
                                  count, which nothing can infer — a heading reading "GP" is money
                                  and "Boxes" is a count, and guessing either misstates money. The
                                  choices come from the backend (`measures`), never a list typed
                                  here. No rows means nothing declared and the long reading stands. */}
                              <div style={{ borderTop: '1px dashed var(--border)', marginTop: 10, paddingTop: 8 }}>
                                <div style={{ fontSize: 11, color: 'var(--text3)', marginBottom: 6 }}>
                                  If this export is <strong>wide</strong> — one row per person with a
                                  column per figure — name those columns here instead. Each one needs
                                  to say whether it holds money or a count. Leave this empty for an
                                  ordinary export with one row per sale.
                                </div>
                                {(r.metric_columns || []).map((mc, j) => (
                                  <div key={j} style={{ display: 'flex', gap: 6, marginBottom: 4, alignItems: 'center' }}>
                                    <input style={{ ...BOX, flex: 2 }}
                                           value={mc.column || ''}
                                           placeholder="column heading in your export"
                                           title="Type the heading exactly as your export spells it. A heading that names no column of the file is reported rather than guessed at."
                                           onChange={e => {
                                             const next = (r.metric_columns || []).map(x => ({ ...x }))
                                             next[j].column = e.target.value
                                             patch(i, { metric_columns: next })
                                           }} />
                                    <select style={{ ...BOX, flex: 2 }} value={mc.measure || ''}
                                            title="What the numbers in this column ARE. Nothing declared means the category's own kind decides, and a category that holds both is refused rather than guessed."
                                            onChange={e => {
                                              const next = (r.metric_columns || []).map(x => ({ ...x }))
                                              next[j].measure = e.target.value
                                              patch(i, { metric_columns: next })
                                            }}>
                                      <option value="">Nothing declared — the category decides</option>
                                      {(meta?.measures || []).map(m => (
                                        <option key={m.value} value={m.value}>{m.label}</option>
                                      ))}
                                    </select>
                                    <input style={{ ...BOX, flex: 2 }}
                                           value={mc.label || ''}
                                           placeholder="counts as (optional)"
                                           title="The declared category this column counts as, when your export's heading is not what the category is called. Blank means the heading itself."
                                           onChange={e => {
                                             const next = (r.metric_columns || []).map(x => ({ ...x }))
                                             if (e.target.value) next[j].label = e.target.value
                                             else delete next[j].label
                                             patch(i, { metric_columns: next })
                                           }} />
                                    <button type="button" style={{ fontSize: 11, padding: '2px 6px' }}
                                            title="Stop reading this column as a measure"
                                            onClick={() => patch(i, {
                                              metric_columns: (r.metric_columns || []).filter((_, k) => k !== j),
                                            })}>Remove</button>
                                  </div>
                                ))}
                                <button type="button" style={{ fontSize: 11, padding: '2px 6px' }}
                                        onClick={() => patch(i, {
                                          metric_columns: [...(r.metric_columns || []), { column: '', measure: '' }],
                                        })}>Add a measure column</button>
                              </div>
                            </div>

                            {/* DELIVER THE FILE INSTEAD OF PULLING IT (§COMMCALC-77, precedent
                                §COMMCALC-75). It lands through the scheduled pull's OWN ingest, so a
                                delivered file and a pulled one are indistinguishable afterwards and
                                re-uploading a month restates those days rather than doubling them.
                                It reads the declarations as SAVED, not as typed, which is why the
                                line below says so. */}
                            <div style={{ borderTop: '1px solid var(--border)', marginTop: 10, paddingTop: 8 }}>
                              <div style={{ fontSize: 11, color: 'var(--text3)', marginBottom: 6 }}>
                                Or send the file yourself, if nobody is pulling it. It is read with the
                                declarations above <strong>as saved</strong> — press Save first if you
                                have just changed them. Sending the same month again restates those
                                days; it does not add them twice.
                              </div>
                              <input type="file" disabled={!!busy} style={{ fontSize: 12 }}
                                     accept=".csv,.tsv,.txt,.xlsx,.xls,.pdf"
                                     onChange={e => {
                                       const f = e.target.files?.[0]
                                       e.target.value = ''
                                       if (f) deliver(r.key, f)
                                     }} />
                              {busy === 'deliver:' + r.key && (
                                <span style={{ fontSize: 11, color: 'var(--text3)', marginLeft: 8 }}>Reading the file…</span>
                              )}
                              {landed[r.key] && (
                                <div style={{ marginTop: 6, fontSize: 11, borderRadius: 6, padding: '6px 8px',
                                  background: landed[r.key].delivered ? 'var(--c-bg-f0fdf4)' : 'var(--c-bg-fef2f2)',
                                  color: landed[r.key].delivered ? 'var(--c-fg-166534)' : 'var(--c-fg-991b1b)' }}>
                                  {/* An empty parse is NEVER a green tick: a file that read cleanly and
                                      landed nothing is the silent-zero this platform keeps catching. */}
                                  {landed[r.key].error
                                    ? landed[r.key].error
                                    : `Read ${landed[r.key].rows_parsed ?? 0} line${landed[r.key].rows_parsed === 1 ? '' : 's'}`
                                      + ` and landed ${landed[r.key].rows_ingested ?? 0}.`
                                      + (landed[r.key].unresolved_count
                                        ? ` ${landed[r.key].unresolved_count} line${landed[r.key].unresolved_count === 1 ? '' : 's'} matched no declared category and were left out.`
                                        : '')}
                                  {(landed[r.key].warnings || []).map((w, n) => (
                                    <div key={n} style={{ marginTop: 4 }}>{w}</div>
                                  ))}
                                  {(landed[r.key].unresolved || []).slice(0, 8).map((u, n) => (
                                    <div key={'u' + n} style={{ marginTop: 2, fontFamily: 'monospace' }}>
                                      {[u.line, u.store_label, u.why].filter(Boolean).join(' · ')}
                                    </div>
                                  ))}
                                  {/* WHERE TO GO AND LOOK AT IT. Shown only when rows actually LANDED:
                                      a link offered after an empty parse points at a page that will
                                      show nothing, which is the silent zero this platform keeps
                                      catching. The payload is the backend's; the link is ScreenLink's,
                                      self-gated by RBAC. */}
                                  {landed[r.key].delivered && !!landed[r.key].rows_ingested && (
                                    <ShowsIn info={landed[r.key].shows_in} lead="See it in"
                                             style={{ margin: '6px 0 0', color: 'inherit' }} />
                                  )}
                                </div>
                              )}
                            </div>

                            {(r.params || []).map((p, j) => (
                              <div key={j} style={{ display: 'flex', gap: 6, marginBottom: 5 }}>
                                <input style={{ ...BOX, flex: 2 }} value={p.label} placeholder="What it is (From date)"
                                       onChange={e => patchParam(i, j, { label: e.target.value })} />
                                <input style={{ ...BOX, flex: 2, fontFamily: 'monospace' }} value={p.selector}
                                       placeholder="#the-control-on-the-page"
                                       onChange={e => patchParam(i, j, { selector: e.target.value })} />
                                <select style={{ ...BOX, flex: 1 }} value={p.kind}
                                        onChange={e => patchParam(i, j, { kind: e.target.value })}>
                                  {kinds.map(k => <option key={k} value={k}>{k}</option>)}
                                </select>
                                <input style={{ ...BOX, flex: 2 }} value={p.value ?? ''} placeholder={token}
                                       onChange={e => patchParam(i, j, { value: e.target.value })} />
                                <button className="btn btn-secondary" style={{ fontSize: 11, padding: '2px 7px' }}
                                        onClick={() => patch(i, { params: r.params.filter((_, m) => m !== j) })}>✕</button>
                              </div>
                            ))}
                            <button className="btn btn-secondary" style={{ fontSize: 11, padding: '2px 8px' }}
                                    onClick={() => patch(i, { params: [...(r.params || []),
                                      { label: '', selector: '', kind: 'fill', value: '' }] })}>+ filter</button>
                          </div>
                        </td>
                      </tr>
                    )}
                  </Fragment>
                ))}
              </tbody>
            </table>
            {rows.length === 0 && (
              <div style={{ color: 'var(--text3)', fontSize: 12, padding: '10px 6px' }}>
                No report is declared on this login yet, so the daily pull has nothing to fetch. Add one
                below — or open the live login, sign in, and press Read this page.
              </div>
            )}
            <div style={{ marginTop: 10 }}>
              <button className="btn btn-secondary" style={{ fontSize: 12 }}
                      onClick={() => setRows(rs => [...rs, { key: '', label: '', nav: [], export: 'csv', params: [],
                        report_url: '', run_selector: '', export_selector: '' }])}>
                + Add a report
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  )
}
