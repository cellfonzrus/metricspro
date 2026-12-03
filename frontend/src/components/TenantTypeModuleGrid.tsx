'use client'
// MODULES AND SUBMODULES BY KIND OF TENANT — the super admin's grid (index §CORE-65).
//
// OWNER (2026-12-03): *"add all modules and sthier submodules in tenant gates for super admin to
// choose which ones to allow which tenant by the type of tenant not by the name of the tenant, for
// example we have boost / total / verizon and ups , in superadmin it should be a part of teh tenant
// setup work flow which will check off which modules are assosictaed with what kind of tenant, if the
// tenant is ups then the designated ups module will be assigned , it will be very simliar to our
// roles module but for the tenants type rather than the emplioyees"*.
//
// THIS COMPONENT DECIDES NOTHING. Every module, every submodule, every tick's state and every reason
// comes from `lib/tenant-type-surface.ts`, the ONE home that folds the two grains the platform has
// always stored this in (`core.module_catalog.applies_to_vertical` and
// `core.tenant_vertical.nav_hidden`). It renders that tree and posts the two writers the platform
// already has. There is no new table, no new endpoint and no third grain.
//
// MOUNTED TWICE on purpose — Tenant Gates (where the owner asked for it) and Business Types (which
// has edited the same two rows since §35) — so that both screens show ONE answer. A second
// derivation in either of them is what `harness_tenant_type_surface.py` fails the build on.
//
// This file names no module, no page, no business type and no tenant (RULE TWO): the vocabulary all
// arrives from NAV and from the backend payload.
import { useCallback, useEffect, useMemo, useState } from 'react'
import { api } from '@/lib/client'
import { SetupNotice } from '@/lib/setupNotice'
import {
  moduleTree, moduleOn, submoduleState, togglePage, strandedBy, typeSummary,
  REASON_MODULE_OFF, REASON_PAGE_HIDDEN, REASON_NO_REGISTRY,
  type ModuleNode,
} from '@/lib/tenant-type-surface'

type Vertical = {
  key: string; label: string; is_default: boolean; uses_carriers: boolean
  nav_hidden: string[]; closing_hidden: string[]; sort_order: number; tenants?: number
}
type Module = { key: string; label: string; applies_to_vertical: string[] }
type Payload = {
  registry_ready: boolean; module_registry_ready?: boolean
  verticals: Vertical[]; modules: Module[]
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
const btn: React.CSSProperties = {
  padding: '5px 12px', fontSize: 13, borderRadius: 7, border: '1px solid var(--border)',
  cursor: 'pointer', background: 'var(--surface)',
}

/** Why a submodule tick is off, in words. The reason codes are the one home's; this only spells them. */
const WHY: Record<string, string> = {
  [REASON_MODULE_OFF]: 'its module is not given to this type',
  [REASON_PAGE_HIDDEN]: 'switched off for this type',
}

export default function TenantTypeModuleGrid({ typeKey, onPickType, compact }: {
  /** Show one business type only (the setup wizard's step passes the type it just picked). */
  typeKey?: string
  /** When given, the picker calls back instead of being local — so a host screen can own the choice. */
  onPickType?: (key: string) => void
  /** Counts and the module list only: the wizard's step, which is not an editor. */
  compact?: boolean
}) {
  const [data, setData] = useState<Payload | null>(null)
  const [picked, setPicked] = useState('')
  const [open, setOpen] = useState<Record<string, boolean>>({})
  const [busy, setBusy] = useState('')
  const [err, setErr] = useState('')
  const [msg, setMsg] = useState('')

  // Not `async`: a load that CAN setState synchronously is a cascading render and the lint gate
  // refuses it — the same .then/.catch shape /admin/tenant-gates itself uses.
  const load = useCallback(() => {
    api('/api/v1/core/verticals/admin')
      .then((r: Payload) => { setData(r); setErr('') })
      .catch((e: unknown) => setErr(emsg(e)))
  }, [])

  useEffect(() => { load() }, [load])

  // DERIVED, not stored: the host's choice wins, else what the super admin picked here, else the
  // platform's default type. Storing it would need an effect to keep it in step with `typeKey`, and a
  // setState in an effect is the cascading-render pattern the lint gate rejects.
  const pick = typeKey || picked
    || (data?.verticals.find(v => v.is_default)?.key ?? data?.verticals[0]?.key ?? '')

  const registryKeys = useMemo(() => (data?.modules || []).map(m => m.key), [data])
  // The registry is a REQUIRED argument: with nothing read, every module comes back unassignable and
  // says so, rather than the screen answering from a built-in list (CLAUDE.md 2026-10-30).
  const tree = useMemo(
    () => moduleTree(data?.module_registry_ready === false ? [] : registryKeys),
    [registryKeys, data?.module_registry_ready],
  )
  const scopes = useMemo(() => {
    const out: Record<string, string[]> = {}
    for (const m of data?.modules || []) out[m.key] = m.applies_to_vertical || []
    return out
  }, [data])
  const vertical = (data?.verticals || []).find(v => v.key === pick) || null
  const navHidden = useMemo(() => vertical?.nav_hidden || [], [vertical])
  const summary = useMemo(
    () => (tree.length ? typeSummary(tree, pick, scopes, navHidden) : null),
    [tree, pick, scopes, navHidden],
  )
  const stranded = useMemo(() => strandedBy(navHidden), [navHidden])

  const modOn = (m: ModuleNode) => moduleOn(m.registry_key || m.key, pick, scopes)

  async function setModule(m: ModuleNode, include: boolean) {
    if (!m.assignable || !m.registry_key || !pick) return
    setBusy(m.key); setErr(''); setMsg('')
    try {
      await api(`/api/v1/core/module-verticals/${encodeURIComponent(m.registry_key)}`,
                { method: 'PUT', body: JSON.stringify({ vertical: pick, include }) })
      setMsg(`${m.label} is now ${include ? 'given to' : 'kept from'} ${vertical?.label || pick}.`)
      load()
    } catch (e) { setErr(emsg(e)) } finally { setBusy('') }
  }

  async function setSubmodule(href: string, show: boolean) {
    if (!vertical) return
    const next = togglePage(navHidden, href, !show)
    setBusy(href); setErr(''); setMsg('')
    try {
      await api(`/api/v1/core/verticals/${encodeURIComponent(vertical.key)}`,
                { method: 'PUT', body: JSON.stringify({ nav_hidden: next }) })
      load()
    } catch (e) { setErr(emsg(e)) } finally { setBusy('') }
  }

  if (err && !data) return <div style={{ ...card, color: 'var(--red)' }}>Could not load: {err}</div>
  if (!data) return <div style={card}>Loading…</div>
  if (!data.registry_ready) {
    // No setup internals in rendered copy (the §19 setup-internals lock): the migration's name is a
    // platform fact and reaches the platform super admin through SetupNotice's detail, nowhere else.
    return (
      <div style={card}>
        {/* The house sentence alone, with no lead of our own: SETUP_NOTICE already says what the
            reader can DO about it, and a lead that restated the gap would be display copy naming an
            open setup gap with no way to act on it (harness_setup_fix §I). */}
        <SetupNotice detail="core.tenant_vertical" />
      </div>
    )
  }

  return (
    <div>
      <div style={{ ...card, display: 'flex', gap: 12, alignItems: 'center', flexWrap: 'wrap' }}>
        <label style={{ fontSize: 13, fontWeight: 600 }}>Kind of tenant</label>
        <select value={pick} disabled={!!typeKey}
                onChange={e => { setPicked(e.target.value); onPickType?.(e.target.value) }}
                style={{ padding: '6px 9px', fontSize: 13, border: '1px solid var(--border)', borderRadius: 7 }}>
          {(data.verticals || []).map(v => (
            <option key={v.key} value={v.key}>
              {v.label}{v.is_default ? ' (default)' : ''}{typeof v.tenants === 'number' ? ` — ${v.tenants} companies` : ''}
            </option>
          ))}
        </select>
        {summary && (
          <>
            <span style={pill}>{summary.modules_on} of {summary.modules_total} modules</span>
            <span style={pill}>{summary.submodules_on} of {summary.submodules_total} submodules</span>
            {summary.unassignable > 0 && (
              <span style={pill} title="These modules have no registry row, so no kind of tenant can include or exclude them.">
                {summary.unassignable} not assignable
              </span>
            )}
          </>
        )}
        {!compact && <button style={btn} onClick={() => load()}>Reload</button>}
      </div>

      {data.module_registry_ready === false && (
        <div style={{ ...card, borderColor: 'var(--amber)' }}>
          The module registry could not be read on this server, so <b>nothing is assignable by kind
          of tenant</b> and every module below says so. Nothing has fallen back to a built-in list.
        </div>
      )}

      {!!stranded.length && !compact && (
        <div style={{ ...card, borderColor: 'var(--amber)' }}>
          <b>{stranded.length} page{stranded.length === 1 ? '' : 's'} this type keeps would have no way in.</b>{' '}
          A page covered by a group&rsquo;s dashboard tile is reachable only through that dashboard, so
          switching the dashboard off strands it. Switch the group&rsquo;s dashboard back on, or switch
          these off too: {stranded.slice(0, 8).map(s => s.label).join(', ')}
          {stranded.length > 8 ? ', …' : ''}
        </div>
      )}

      {!!msg && <div style={{ ...card, borderColor: 'var(--accent)' }}>{msg}</div>}
      {!!err && <div style={{ ...card, color: 'var(--red)' }}>{err}</div>}

      <div style={card}>
        <div style={{ fontWeight: 700, marginBottom: 2 }}>
          What a {vertical?.label || 'company'} gets
        </div>
        <div style={{ fontSize: 12, color: 'var(--text3)', marginBottom: 10 }}>
          Tick a module to give this kind of tenant the module; open it to switch individual
          submodules off. A company is assigned all of this the moment its kind of tenant is set, so
          nothing here is per company — the per company exceptions stay on this screen&rsquo;s
          company view.
        </div>
        {tree.map(m => {
          const on = modOn(m)
          const subsOn = m.submodules.filter(s => submoduleState(s.href, m.registry_key || m.key, pick, scopes, navHidden).on).length
          return (
            <div key={m.key} style={{ borderTop: '1px solid var(--border)', padding: '7px 0' }}>
              <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
                <input type="checkbox" checked={on} disabled={!m.assignable || busy === m.key || !!compact}
                       title={m.assignable ? '' : m.why}
                       onChange={e => void setModule(m, e.target.checked)} />
                <span style={{ fontWeight: 600, fontSize: 13 }}>{m.label}</span>
                <span style={pill}>{subsOn} of {m.submodules.length} submodules</span>
                {!m.assignable && (
                  <span style={{ ...pill, borderColor: 'var(--amber)' }}
                        title={m.why}>
                    {m.why === REASON_NO_REGISTRY ? 'registry unread' : 'not assignable by type'}
                  </span>
                )}
                {!!m.submodules.length && !compact && (
                  <button style={{ ...btn, padding: '2px 8px', fontSize: 12 }}
                          onClick={() => setOpen(o => ({ ...o, [m.key]: !o[m.key] }))}>
                    {open[m.key] ? 'Hide' : 'Show'} submodules
                  </button>
                )}
              </div>
              {open[m.key] && !compact && (
                <div style={{ marginLeft: 26, marginTop: 6, display: 'grid',
                              gridTemplateColumns: 'repeat(auto-fill, minmax(290px, 1fr))', gap: 3 }}>
                  {m.submodules.map(s => {
                    const st = submoduleState(s.href, m.registry_key || m.key, pick, scopes, navHidden)
                    return (
                      <label key={s.href} style={{ fontSize: 12, display: 'flex', gap: 6, alignItems: 'center' }}
                             title={st.on ? s.href : `${s.href} — ${WHY[st.reason] || ''}`}>
                        <input type="checkbox" checked={st.on}
                               disabled={st.reason === REASON_MODULE_OFF || busy === s.href}
                               onChange={e => void setSubmodule(s.href, e.target.checked)} />
                        <span style={{ color: st.on ? 'var(--text)' : 'var(--text3)' }}>{s.label}</span>
                        {st.reason === REASON_MODULE_OFF && <span style={pill}>module off</span>}
                      </label>
                    )
                  })}
                </div>
              )}
            </div>
          )
        })}
      </div>
    </div>
  )
}
