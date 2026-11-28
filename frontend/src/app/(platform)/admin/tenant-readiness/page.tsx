'use client'
// Onboarding & Integrations (index §39.4) — the platform super admin's per-company board. Owner 2026-11-28:
// "for teh superadmin dashboard need to add what files will be uploaded by which kind of carrier then list all files
// to be check ed off what we upload, then it shoudl also have whinch integrations it will HAVE".
//
// THIS PAGE DECLARES NOTHING. Every row is served by GET /commcalc/setup-documents/tenants, which reads the three
// registries that already own these facts: which documents apply to a company (commcalc.report_kind, edited on
// Carrier Documents), whether each arrived (import_health's own verdict), and which integrations apply with their
// live state (commcalc.connector_registry + that company's own connector instance). No carrier, POS or vendor name
// is spelled here — labels come from the payload.
import { useCallback, useEffect, useMemo, useState } from 'react'
import { api } from '@/lib/client'
import { useAuth } from '@/lib/auth-context'
import { isPlatformAdmin } from '@/lib/rbac'
import { ReportShell } from '@/components/ReportShell'
import { FixItNotice, useFixGuide } from '@/lib/fix-it'
import type { ExportColumn } from '@/lib/export'

type DocRow = {
  key: string; label: string; what_in_it: string | null; required: boolean; carriers: string[]
  download_steps: string | null; download_url: string | null; source_hint: string | null
  upload_types: string[]; upload_path: string | null; landing: string | null
  upload_link: string
  cadence: string | null; scheduled: boolean; uploaded: boolean; last_uploaded_at: string | null
  state: string; skipped: boolean
}
type IntRow = {
  key: string; label: string; host: string | null; kind: string | null; registered: boolean
  applies_to_carrier: string[]; applies_to_pos: string[]; state: string; connected: boolean
  applies: boolean; why: string
  enabled: boolean; last_run_at: string | null; last_status: string | null; instance_label: string | null
}
type DocSummary = { applicable: number; required: number; arrived: number; required_arrived: number; missing_required: number; complete: boolean }
type IntSummary = { offered: number; connected: number; manual_only: number; pending: number; set_up_but_not_applicable: number }
type Card = {
  org_id: string; name: string; vertical: string | null; is_active: boolean
  declaration: { carriers: string[]; pos: string[]; pos_declared: boolean; reasons: string[] }
  documents: DocRow[]; document_summary: DocSummary
  integrations: IntRow[]; integration_summary: IntSummary
  notice: string | null; uses_carriers: boolean | null; setup_complete: boolean
}
type Payload = {
  tenants: Card[]; unreadable: { org_id: string; name: string | null; error: string }[]
  states: string[]; carrier_documents_path: string; migrations: string[]
}

const errText = (e: unknown) => (e instanceof Error ? e.message : String(e))
const card: React.CSSProperties = { border: '1px solid var(--border)', borderRadius: 10, padding: 14, background: 'var(--surface)', marginBottom: 12 }
const chip: React.CSSProperties = { fontSize: 11, padding: '2px 8px', borderRadius: 10, whiteSpace: 'nowrap', background: 'var(--surface2)', color: 'var(--text3)' }
const day = (s: string | null) => (s ? String(s).slice(0, 10) : '')
// A `download_url` is super-admin-entered and validated to http(s) by setup_router.clean_house_patch — but a row
// written straight into the database bypasses that validator, and this page is the only thing that turns it into a
// clickable href. So the scheme is checked HERE too: anything else renders as text, never as a link.
const webLink = (u: string): string => (/^https?:\/\//i.test(u || '') ? u : '')
const words = (xs: string[] | null | undefined) => (xs && xs.length ? xs.join(' / ') : '')

// The connected-state words the BACKEND uses, turned into something a person reads. The keys are the
// platform's own vocabulary (tenant_readiness.STATES) — the payload also serves the list, so a state
// this map has not met still renders as itself rather than as a blank.
const STATE_TEXT: Record<string, string> = {
  connected: '✓ connected',
  failing: '⚠ last run failed',
  awaiting_run: '· sign-in saved, no run yet',
  no_credentials: '· no sign-in saved',
  manual_only: '· uploaded by hand (nothing to automate)',
  not_set_up: '· not set up',
}
const stateText = (s: string) => STATE_TEXT[s] || s

function Pill({ good, warn, children }: { good?: boolean; warn?: boolean; children: React.ReactNode }) {
  const fg = good ? 'var(--green)' : warn ? 'var(--amber)' : 'var(--text3)'
  return <span style={{ ...chip, color: fg, background: good || warn ? `color-mix(in srgb, ${fg} 10%, var(--surface))` : 'var(--surface2)' }}>{children}</span>
}

export default function TenantReadiness() {
  const { user, loading } = useAuth()
  const platform = isPlatformAdmin(user)
  const [data, setData] = useState<Payload | null>(null)
  const [err, setErr] = useState('')
  const [tick, setTick] = useState(0)
  const [loaded, setLoaded] = useState(false)
  // A row reading "not set up" / "no sign-in saved" is the dead end §CORE-39 forbids, so the REMEDY
  // comes from the registry's own `connector_credentials` entry and is rendered as the server wrote
  // it. One notice for the table, because it is one gap however many rows show it — and no second
  // spelling of the steps lives here.
  const connectorFix = useFixGuide('connector_credentials', 'Onboarding & Integrations')
  const reload = useCallback(() => setTick(t => t + 1), [])

  // The fetch is STARTED in the effect and every setState happens in its callbacks — a state write in
  // the effect body itself is what `react-hooks/set-state-in-effect` fails the build over, and the
  // ratchet may only shrink, so it is not registered.
  useEffect(() => {
    if (!platform) return
    let alive = true
    api('/api/v1/commcalc/setup-documents/tenants')
      .then((d: Payload) => { if (alive) { setData(d); setErr('') } })
      .catch(e => { if (alive) setErr(errText(e)) })
      .finally(() => { if (alive) setLoaded(true) })
    return () => { alive = false }
  }, [platform, tick])

  // ONE ROW PER COMPANY AND DOCUMENT — the checklist the owner asked for, flattened so the shared report
  // frame gives it the standard filters, the export and the Send bar without this page writing any of them.
  const docRows = useMemo(() => (data?.tenants || []).flatMap(t => t.documents.map(d => ({
    company: t.name, org_id: t.org_id, carriers: words(t.declaration.carriers), vertical: t.vertical || '',
    document: d.label, required: d.required ? 'Required' : 'Optional',
    applies: words(d.carriers) || 'Every carrier',
    arrived: d.uploaded ? 'Yes' : 'No', last: day(d.last_uploaded_at),
    cadence: d.cadence || '', scheduled: d.scheduled ? 'Yes' : 'No',
    where: d.download_steps || d.source_hint || '', link: webLink(d.download_url || ''),
    uploadPath: d.upload_path || '', uploadLink: d.upload_link || '', state: d.state, skipped: d.skipped,
  }))), [data])

  const intRows = useMemo(() => (data?.tenants || []).flatMap(t => t.integrations.map(i => ({
    company: t.name, org_id: t.org_id,
    integration: i.label, host: i.host || '', channel: i.kind || '',
    applies: words(i.applies_to_carrier) || words(i.applies_to_pos) || 'Every company',
    known: i.registered ? 'Platform' : 'Set up by the company',
    declaredFor: i.applies ? 'Yes' : 'No — ' + (i.why || 'this company has not declared what it needs'),
    state: stateText(i.state), connected: i.connected ? 'Yes' : 'No',
    enabled: i.enabled ? 'On' : 'Off', last: day(i.last_run_at), lastStatus: i.last_status || '',
  }))), [data])

  // Show the remedy only when a row above is actually a dead end: a connector this company is
  // offered and has not connected. A manual-only source owes nothing, and nor does one that does not
  // apply, so neither one summons a notice about credentials.
  const gapShown = useMemo(() => (data?.tenants || []).some(t => t.integrations.some(
    i => i.applies !== false && (i.state === 'not_set_up' || i.state === 'no_credentials' || i.state === 'failing'))), [data])

  const docCols: ExportColumn[] = useMemo(() => [
    { header: 'Company', field: 'company', get: r => r.company, role: 'store' },
    { header: 'Document', field: 'document', get: r => r.document },
    { header: 'Required?', field: 'required', get: r => r.required },
    { header: 'Applies to', field: 'applies', get: r => r.applies },
    { header: 'Uploaded?', field: 'arrived', get: r => r.arrived,
      render: r => (r.arrived === 'Yes' ? <Pill good>✓ uploaded</Pill> : <Pill warn={r.required === 'Required'}>{r.required === 'Required' ? '⚠ missing' : '· not uploaded'}</Pill>) },
    { header: 'Last upload', field: 'last', type: 'date', get: r => r.last },
    { header: 'How often', field: 'cadence', get: r => r.cadence },
    { header: 'Reminder on?', field: 'scheduled', get: r => r.scheduled },
    // OWNER 2026-11-28: every expected report carries a link to upload it. The backend guarantees one for
    // every document (setup_documents.upload_link), so this column is never a dead end.
    { header: 'Upload it here', field: 'uploadLink', get: r => r.uploadLink,
      render: r => (r.uploadLink
        ? <a href={r.uploadLink} style={{ color: 'var(--link, var(--text2))' }}>Upload →</a>
        : <span style={{ color: 'var(--text3)' }}>—</span>) },
    { header: 'Where the company gets it', field: 'where', get: r => r.where,
      render: r => (r.link
        ? <a href={r.link} target="_blank" rel="noreferrer" style={{ color: 'var(--link, var(--text2))' }}>{r.where || r.link}</a>
        : <span>{r.where}</span>) },
  ], [])

  const intCols: ExportColumn[] = useMemo(() => [
    { header: 'Company', field: 'company', get: r => r.company, role: 'store' },
    { header: 'Integration', field: 'integration', get: r => r.integration },
    { header: 'Applies to', field: 'applies', get: r => r.applies },
    { header: 'Connected?', field: 'state', get: r => r.state,
      render: r => <Pill good={r.connected === 'Yes' && !r.state.startsWith('⚠')} warn={r.state.startsWith('⚠')}>{r.state}</Pill> },
    { header: 'Schedule', field: 'enabled', get: r => r.enabled },
    { header: 'Last run', field: 'last', type: 'date', get: r => r.last },
    { header: 'Last result', field: 'lastStatus', get: r => r.lastStatus },
    { header: 'How it reaches us', field: 'channel', get: r => r.channel },
    { header: 'Where it is declared', field: 'known', get: r => r.known },
    // A connector a company has running that its declaration does not justify is the one thing only this
    // board can see, so it is a column rather than a row that quietly disappears.
    { header: 'Declared for this company?', field: 'declaredFor', get: r => r.declaredFor,
      render: r => (r.declaredFor === 'Yes' ? <span>Yes</span> : <Pill warn>{r.declaredFor}</Pill>) },
  ], [])

  if (loading) return <div className="card" style={{ padding: 24 }}>Loading…</div>
  if (!platform) return <div className="card" style={{ padding: 24, maxWidth: 560 }}>This page is for the platform super admin.</div>

  return (
    <div>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', gap: 10, flexWrap: 'wrap' }}>
        <h1 style={{ fontSize: 22, fontWeight: 700, margin: 0 }}>🧾 Onboarding &amp; Integrations</h1>
        <button onClick={reload} style={{ padding: '6px 14px', fontSize: 13, borderRadius: 7, border: '1px solid var(--border)', cursor: 'pointer', background: 'var(--surface)' }}>↻ Refresh</button>
      </div>
      <p className="pg-note" style={{ color: 'var(--text2)', fontSize: 14, margin: '4px 0 14px', maxWidth: 860 }}>
        For every company: the files it is expected to upload — decided by the carrier, POS and business type
        <b> it has declared</b> — ticked off against what has actually arrived, and the integrations it will have with
        whether each one is connected. The list of files per carrier is edited on{' '}
        <a href={data?.carrier_documents_path || '/admin/carrier-documents'} style={{ color: 'var(--link, var(--text2))' }}>Carrier Documents</a>;
        this page only reports what that list, each company&apos;s declaration and the uploads add up to.
      </p>
      {err && <div style={{ color: 'var(--c-fg-b91c1c)', marginBottom: 10 }}>❌ {err}</div>}
      {!loaded && !data && <div style={card}>Loading every company…</div>}
      {data?.unreadable?.length ? (
        <div style={{ ...card, background: 'var(--c-bg-fffbeb)', borderColor: 'var(--c-bg-fcd34d)', fontSize: 13 }}>
          {data.unreadable.length} company could not be read, so it is left off rather than shown as complete:{' '}
          {data.unreadable.map(u => `${u.name || u.org_id} (${u.error})`).join('; ')}
        </div>
      ) : null}

      {/* One summary card per company — the "is this company set up" answer at a glance. */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))', gap: 12, marginBottom: 16 }}>
        {(data?.tenants || []).map(t => (
          <div key={t.org_id} style={card}>
            <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8, alignItems: 'baseline' }}>
              <div style={{ fontWeight: 700 }}>{t.name}</div>
              {t.document_summary.complete
                ? <Pill good>✓ files in</Pill>
                : <Pill warn>{t.document_summary.missing_required} required file{t.document_summary.missing_required === 1 ? '' : 's'} missing</Pill>}
            </div>
            <div style={{ fontSize: 12, color: 'var(--text3)', margin: '6px 0' }}>
              {t.declaration.carriers.length ? `Carrier: ${words(t.declaration.carriers)}` : 'No carrier declared'}
              {t.declaration.pos.length ? ` · POS: ${words(t.declaration.pos)}` : ''}
              {t.vertical ? ` · ${t.vertical}` : ''}
            </div>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
              <span style={chip}>{t.document_summary.arrived} of {t.document_summary.applicable} files uploaded</span>
              <span style={chip}>{t.integration_summary.connected} of {t.integration_summary.offered} integrations connected</span>
              {t.integration_summary.manual_only > 0 && <span style={chip}>{t.integration_summary.manual_only} uploaded by hand</span>}
              {t.integration_summary.set_up_but_not_applicable > 0 && <Pill warn>{t.integration_summary.set_up_but_not_applicable} set up but not declared for</Pill>}
            </div>
            {t.notice && <div style={{ fontSize: 12, color: 'var(--amber)', marginTop: 8 }}>{t.notice}</div>}
          </div>
        ))}
      </div>

      <ReportShell
        title="Files to upload, by company"
        subtitle="Every file each company is expected to upload because of what it declared, and whether it has arrived."
        notice={data && !docRows.length ? 'No company has a document declared for its carrier or business type yet. Add them on Carrier Documents.' : undefined}
        noticeTone="warn"
        filename="onboarding-files-by-company"
        columns={docCols}
        rows={docRows}
        defaultGroupBy="company"
        collapsibleGroups
        stickyHeader
      />
      <div style={{ height: 18 }} />
      <ReportShell
        title="Integrations, by company"
        subtitle="The integrations each company will have, from the connector registry, and whether each one is connected."
        filename="onboarding-integrations-by-company"
        columns={intCols}
        rows={intRows}
        defaultGroupBy="company"
        collapsibleGroups
        stickyHeader
      />
      {gapShown && (
        <div style={{ marginTop: 14, maxWidth: 620 }}>
          <FixItNotice fix={connectorFix} lead="Some of the rows above are not connected yet." />
        </div>
      )}
    </div>
  )
}
