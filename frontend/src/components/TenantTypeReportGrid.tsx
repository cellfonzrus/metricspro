'use client'
// REPORTS AND UPLOADS BY KIND OF TENANT — carriers as columns, categories as the row's own tick (§CORE-69).
//
// OWNER (2026-12-04): *"in teh super admin when setting up teh tenants individually for the specifica
// carrier, we should have perminssions liekwe set up 2 categories as wireless and ups it shoudl also
// have verizon , boost cricket, total and whatever the user adds to allow them the reports or uploads
// they need or even reporting , make it like we did for roles / config and ups and wireless"*.
//
// THIS COMPONENT DECIDES NOTHING, and it adds no mechanism. Which reports and uploads a kind of tenant
// gets has had one home since mig 1010/1022 — `commcalc.report_kind.applies_to_carrier` and
// `.applies_to_vertical`, read by `report_kinds.applies` / `carrier-scope.kindApplies` and projected by
// `setup_documents.applicable_documents` (§COMMCALC-98). Every tick's state here is
// `tenant-type-surface.reportCellState`, every write is `toggleScope`, and the write goes to the ONE
// writer that already exists (`PUT /commcalc/report-kinds/house/{key}`, the one Carrier Documents uses).
// No new table, no new endpoint, no second scope.
//
// WHAT CHANGES is only that a carrier is now a SUBJECT on the screen the kind of tenant is decided on.
// Before this, the same scope was reachable only as a comma-separated TEXT FIELD on another screen, one
// report at a time — so the answer existed and could not be read off the grid.
//
// This file names no carrier, no report and no business type (RULE TWO): the columns are the carriers
// the companies declare and the rows are the registry's own.
import { useCallback, useEffect, useMemo, useState } from 'react'
import { api } from '@/lib/client'
import { SetupNotice } from '@/lib/setupNotice'
import { rosterIsActive } from '@/lib/roster-visibility'
import { useTableSort, SortableTh } from '@/components/SortableTh'
import {
  carrierSubjects, reportCellState, toggleScope, collapseTurnsGeneric,
  REASON_OTHER_CARRIER, REASON_OTHER_TYPE,
  type CarrierSubject,
} from '@/lib/tenant-type-surface'

type Kind = {
  key: string; label: string; landing: string; is_active: boolean; required?: boolean
  applies_to_carrier: string[]; applies_to_vertical: string[]; applies_to_pos: string[]
}
type Payload = {
  kinds: Kind[]
  /** The carriers the companies declare — the grid's columns. Absent on a server without the field. */
  carriers?: { code: string | null; name: string | null }[]
  setup_ready: boolean
}

const emsg = (e: unknown) => (e as Error)?.message || String(e)
const card: React.CSSProperties = {
  border: '1px solid var(--border)', borderRadius: 10, padding: 14,
  background: 'var(--surface)', marginBottom: 14,
}
const pill: React.CSSProperties = {
  fontSize: 11, padding: '1px 7px', borderRadius: 999, border: '1px solid var(--border)',
  color: 'var(--text3)', whiteSpace: 'nowrap',
}
const th: React.CSSProperties = {
  fontSize: 11, color: 'var(--text3)', textAlign: 'center', padding: '4px 6px', whiteSpace: 'nowrap',
}
const td: React.CSSProperties = { textAlign: 'center', padding: '3px 6px' }

// STABLE (module scope), per useTableSort's contract — a fresh closure re-runs the memo every render.
// Only the row's own columns are comparable; a carrier column is a checkbox with nothing to compare,
// which is what SortableTh's `disabled` is for.
function kindCell(k: Kind, field: string) {
  if (field === 'required') return k.required ? 1 : 0
  if (field === 'landing') return k.landing
  return k.label
}

/** Why a tick is off, in words. The reason codes are the one home's; this only spells them. */
const WHY: Record<string, string> = {
  [REASON_OTHER_CARRIER]: 'kept for other carriers only',
  [REASON_OTHER_TYPE]: 'kept for another kind of tenant',
}

export default function TenantTypeReportGrid({ typeKey, typeLabel, typeKeys }: {
  /** The business type the rows are answered for — the grid's current pick. */
  typeKey: string
  typeLabel?: string
  /** Every business type key, so a scope that comes to cover them all collapses back to "every type". */
  typeKeys: readonly string[]
}) {
  const [data, setData] = useState<Payload | null>(null)
  const [busy, setBusy] = useState('')
  const [err, setErr] = useState('')
  const [msg, setMsg] = useState('')

  const load = useCallback(() => {
    api('/api/v1/commcalc/report-kinds/house')
      .then((r: Payload) => { setData(r); setErr('') })
      .catch((e: unknown) => setErr(emsg(e)))
  }, [])

  useEffect(() => { load() }, [load])

  // One reading of an `is_active` flag (§CORE-45) — absent means active, and the string "false" the
  // wire can carry means inactive. The registry is not a roster; the question is the same.
  const kinds = useMemo(() => (data?.kinds || []).filter(k => rosterIsActive(k)), [data])
  // The owner's 2026-08-10 directive — "sort function by clicking on the header for all reports" —
  // through the ONE comparison home (`lib/table-sort`), never a comparator of this screen's own.
  const { sorted, sort, toggle } = useTableSort(kinds, kindCell)
  // The carrier columns are DERIVED in the one home from the two places carriers are already named —
  // what the companies declare and what the registry rows are scoped to. A server that does not send
  // the declared rows yields the registry's own carriers alone, never a built-in list.
  const carriers: CarrierSubject[] = useMemo(
    () => carrierSubjects(kinds, data?.carriers || []), [kinds, data?.carriers],
  )
  const carrierKeys = useMemo(() => carriers.map(c => c.key), [carriers])

  async function save(k: Kind, patch: Partial<Kind>, said: string) {
    setBusy(k.key); setErr(''); setMsg('')
    try {
      await api(`/api/v1/commcalc/report-kinds/house/${encodeURIComponent(k.key)}`,
                { method: 'PUT', body: JSON.stringify(patch) })
      setMsg(said)
      load()
    } catch (e) { setErr(emsg(e)) } finally { setBusy('') }
  }

  function setCarrier(k: Kind, carrier: CarrierSubject, include: boolean) {
    const next = toggleScope(k.applies_to_carrier, carrier.key, include, carrierKeys)
    const generic = include && collapseTurnsGeneric(k, carrier.key, carrierKeys)
    void save(k, { applies_to_carrier: next },
      generic
        ? `${k.label} now goes to every carrier — which also means it is no longer offered to a kind of `
          + `tenant that runs no carrier at all.`
        : `${k.label} is now ${include ? 'asked of' : 'kept from'} ${carrier.label}.`)
  }

  function setType(k: Kind, include: boolean) {
    const next = toggleScope(k.applies_to_vertical, typeKey, include, typeKeys)
    void save(k, { applies_to_vertical: next },
      `${k.label} is now ${include ? 'asked of' : 'kept from'} ${typeLabel || typeKey}.`)
  }

  if (err && !data) return <div style={{ ...card, color: 'var(--red)' }}>Could not load: {err}</div>
  if (!data) return <div style={card}>Loading reports and uploads…</div>
  if (!data.setup_ready && !kinds.length) {
    return <div style={card}><SetupNotice detail="commcalc.report_kind" /></div>
  }

  return (
    <div style={card}>
      <div style={{ fontWeight: 700, marginBottom: 2 }}>
        Reports and uploads a {typeLabel || 'company'} is asked for
      </div>
      <div style={{ fontSize: 12, color: 'var(--text3)', marginBottom: 10 }}>
        The left tick is this kind of tenant; each carrier has its own column. A company inherits
        whatever its kind of tenant and its carrier are ticked for, so nothing here is per company.
        A report ticked for no carrier at all goes to every carrier.
      </div>

      {!!msg && <div style={{ ...card, borderColor: 'var(--accent)', marginBottom: 10 }}>{msg}</div>}
      {!!err && <div style={{ ...card, color: 'var(--red)', marginBottom: 10 }}>{err}</div>}

      {!carriers.length && (
        <div style={{ ...card, borderColor: 'var(--amber)', marginBottom: 10 }}>
          <b>No carrier is declared anywhere yet</b>, so there is no carrier to tick. A carrier added to
          any company becomes a column here by itself — nothing has fallen back to a built-in list.
        </div>
      )}

      <div style={{ overflowX: 'auto' }}>
        <table style={{ borderCollapse: 'collapse', width: '100%', fontSize: 13 }}>
          <thead>
            <tr>
              <SortableTh field="label" sort={sort} onSort={toggle} style={{ ...th, textAlign: 'left' }}>
                Report or upload
              </SortableTh>
              <th style={th} title="Whether this kind of tenant is asked for it at all.">
                {typeLabel || 'This kind'}
              </th>
              {carriers.map(c => (
                <th key={c.key} style={th}
                    title={c.declared_by
                      ? `${c.declared_by} compan${c.declared_by === 1 ? 'y' : 'ies'} declare this carrier.`
                      : 'No company declares this carrier yet; a report is still scoped to it.'}>
                  {c.label}
                  {!c.declared_by && <span style={{ ...pill, marginLeft: 4 }}>unused</span>}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {sorted.map(k => {
              const everyCarrier = !(k.applies_to_carrier || []).filter(Boolean).length
              const everyType = !(k.applies_to_vertical || []).filter(Boolean).length
              const typeOn = reportCellState(k, typeKey, '').reason !== REASON_OTHER_TYPE
              return (
                <tr key={k.key} style={{ borderTop: '1px solid var(--border)' }}>
                  <td style={{ padding: '4px 6px' }}>
                    <span style={{ fontWeight: 600 }}>{k.label}</span>
                    {k.required && <span style={{ ...pill, marginLeft: 6 }}>required</span>}
                    {everyCarrier && <span style={{ ...pill, marginLeft: 6 }}>every carrier</span>}
                  </td>
                  <td style={td}>
                    <input type="checkbox" checked={typeOn} disabled={busy === k.key}
                           title={everyType ? 'Asked of every kind of tenant.' : ''}
                           onChange={e => setType(k, e.target.checked)} />
                  </td>
                  {carriers.map(c => {
                    const st = reportCellState(k, typeKey, c.key)
                    const carrierOn = st.reason !== REASON_OTHER_CARRIER
                    return (
                      <td key={c.key} style={td}
                          title={st.on ? '' : WHY[st.reason] || ''}>
                        <input type="checkbox" checked={carrierOn} disabled={busy === k.key}
                               onChange={e => setCarrier(k, c, e.target.checked)} />
                      </td>
                    )
                  })}
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </div>
  )
}
