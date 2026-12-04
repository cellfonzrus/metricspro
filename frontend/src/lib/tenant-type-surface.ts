// THE ONE ANSWER to "which modules and submodules does a tenant of THIS TYPE get?" (index §CORE-65).
//
// OWNER (2026-12-03), verbatim: *"add all modules and sthier submodules in tenant gates for super admin
// to choose which ones to allow which tenant by the type of tenant not by the name of the tenant, for
// example we have boost / total / verizon and ups , in superadmin it should be a part of teh tenant
// setup work flow which will check off which modules are assosictaed with what kind of tenant, if the
// tenant is ups then the designated ups module will be assigned , it will be very simliar to our roles
// module but for the tenants type rather than the emplioyees"*.
//
// NOT A NEW MECHANISM — the duplicate check, stated (CLAUDE.md build gate). The question already had
// two homes and this module adds no third:
//   · the MODULE grain — `core.module_catalog.applies_to_vertical` (mig 1020), read by
//     `core/verticals.module_applies` / `hidden_modules`, written by `PUT /core/module-verticals/{key}`.
//   · the PAGE (submodule) grain — `core.tenant_vertical.nav_hidden` (mig 1020/1024), read by
//     `core/verticals.href_hidden` (TS mirror `rbac.hrefHiddenByVertical`), written by
//     `PUT /core/verticals/{key}`.
// Both are kept. This module FOLDS them into one state per page and enumerates the tree, so the screen
// a human decides on shows the same answer the gates give.
//
// THE CLASS IT FIXES (CLAUDE.md "a fix is a DESIGN fix"). The gates fold both grains; the super admin's
// EDITOR folded neither. `/admin/business-types` rendered a page's tick from the page grain alone and
// its module ticks from the module grain alone, as two unrelated lists — so every page of a module the
// type excludes read as SHOWN while the sidebar hid it. Measured against the live rows on 2026-12-03:
// 10 pages on `ups_store` (vip, marketing) and 5 on `wireless_retail` (franchise_ops, royalty). One
// question with two answers, and the screen the decision is made on held the wrong one.
//
// ONE FACT, ONE HOME, DEREFERENCED — nothing below is restated:
//   · the module list        → `rbac.grantableModules()` (itself derived from NAV)
//   · a module's pages       → NAV, through `rbac.TENANT_NAV`
//   · NAV key ↔ registry key → `rbac.MODULE_ALIASES` (the map `moduleHiddenByVertical` already asks)
//   · "does this list hide this page" → `rbac.hrefHiddenByVertical` (the mirror of the backend reader)
//   · "is this page left with no door" → `tile-hubs.tileOnlySkipped` + `groupHubItem` (§CORE-06.5)
// This file names no module key, no page, no business type and no tenant (RULE TWO).
//
// THE REGISTRY IS A REQUIRED ARGUMENT, never a house default (CLAUDE.md 2026-10-30: *"a vocabulary a
// tenant declares is a REQUIRED argument, never a default with house words behind it"*). `moduleTree`
// takes the module registry the platform actually holds; a caller that has not read it gets a tree in
// which NOTHING is assignable and the reason said out loud, never a silent fall back to a built-in
// list. Zero is a plausible-looking answer, which is why this class hides.
import { grantableModules, TENANT_NAV, hrefHiddenByVertical, MODULE_ALIASES, carrierCode } from '@/lib/rbac'
import { groupHubItem, tileOnlySkipped } from '@/lib/tile-hubs'
import { scopedTo, genericWireless } from '@/lib/carrier-scope'

// ── the vocabulary a surface prints ──────────────────────────────────────────────────────────────
export const REASON_ON = 'on'
export const REASON_MODULE_OFF = 'module_off'
export const REASON_OTHER_CARRIER = 'other_carrier'
export const REASON_OTHER_TYPE = 'other_type'
export const REASON_PAGE_HIDDEN = 'page_hidden'
export const REASONS = [REASON_ON, REASON_MODULE_OFF, REASON_PAGE_HIDDEN] as const

/** Why a module cannot be scoped to a business type at all. The two are different facts and a surface
 *  must be able to tell them apart: nothing declared, versus declared and this module absent. */
export const REASON_NO_REGISTRY = 'the module registry could not be read — nothing can be assigned'
// Business words, not infrastructure: a rendered reason may not name a schema, table or host
// (§19.38 infra-names lock). Which table holds the registry is in index §CORE-65, where it belongs.
export const REASON_NOT_IN_REGISTRY =
  'the platform\u2019s module registry does not hold this module, so it cannot be given to a kind of business'
export const REASON_ASSIGNABLE = ''

export type Submodule = { href: string; label: string; group: string; tileOnly: boolean }
export type ModuleNode = {
  key: string                 // the key NAV gates on
  label: string               // the human label (rbac.MODULE_LABELS, via grantableModules)
  registry_key: string | null // the core.module_catalog key, once the alias is resolved
  assignable: boolean
  why: string
  submodules: Submodule[]
}
export type PageState = { on: boolean; reason: string }
export type ModuleScopes = Record<string, string[] | undefined>

/** Every page in the tenant menu, once, with the module it is gated by. A page listed under two groups
 *  belongs to its FIRST occurrence — the same rule the menu editor and the role editor already use. */
const PAGES: { module: string; href: string; label: string; group: string; tileOnly: boolean }[] = (() => {
  const seen = new Set<string>()
  const out: { module: string; href: string; label: string; group: string; tileOnly: boolean }[] = []
  for (const g of TENANT_NAV) for (const it of g.items) {
    if (seen.has(it.href)) continue
    seen.add(it.href)
    out.push({ module: it.module, href: it.href, label: it.label, group: g.group, tileOnly: !!it.tileOnly })
  }
  return out
})()

/** Every tenant page, for a caller that needs the flat list (the editors' "N hidden" count). */
export function pageCatalog(): readonly { module: string; href: string; label: string; group: string; tileOnly: boolean }[] {
  return PAGES
}

/** The registry key a NAV module key means, or null when the registry does not hold it.
 *  `MODULE_ALIASES` is bidirectional, so this asks it in both directions and spells neither key. */
function registryKeyFor(navKey: string, registryKeys: readonly string[]): string | null {
  if (registryKeys.includes(navKey)) return navKey
  const alias = MODULE_ALIASES[navKey]
  return alias && registryKeys.includes(alias) ? alias : null
}

/**
 * THE TREE: every module NAV gates on, in the Roles screen's order, each with its own pages.
 *
 * `registryKeys` is REQUIRED (see the header): the module keys the platform's registry actually holds,
 * as the backend payload reports them. An empty list means the registry could not be read, and every
 * module then comes back `assignable: false` with `REASON_NO_REGISTRY` — never a built-in substitute.
 */
export function moduleTree(registryKeys: readonly string[]): ModuleNode[] {
  if (!Array.isArray(registryKeys)) {
    throw new TypeError('moduleTree(registryKeys): the module registry is a required argument')
  }
  const byModule = new Map<string, Submodule[]>()
  for (const p of PAGES) {
    const list = byModule.get(p.module) || []
    list.push({ href: p.href, label: p.label, group: p.group, tileOnly: p.tileOnly })
    byModule.set(p.module, list)
  }
  return grantableModules().map(m => {
    const rk = registryKeys.length ? registryKeyFor(m.key, registryKeys) : null
    return {
      key: m.key,
      label: m.label,
      registry_key: rk,
      assignable: !!rk,
      why: rk ? REASON_ASSIGNABLE : (registryKeys.length ? REASON_NOT_IN_REGISTRY : REASON_NO_REGISTRY),
      submodules: byModule.get(m.key) || [],
    }
  })
}

/** Does this module go to EVERY business type? One spelling of "an empty scope is every type", so a
 *  surface that wants to SAY it does not restate the rule `moduleOn` decides by. PURE. */
export function givenToEveryType(scope: readonly string[] | undefined): boolean {
  return !(scope || []).filter(Boolean).length
}

/** Is this module included for this business type? An empty / absent scope is EVERY type — the
 *  `module_applies` rule, asked of the scopes the payload carries. */
export function moduleOn(moduleKey: string, typeKey: string, scopes: ModuleScopes): boolean {
  const scope = (scopes?.[moduleKey] || []).filter(Boolean)
  if (!scope.length) {
    const alias = MODULE_ALIASES[moduleKey]
    const aliased = (alias ? scopes?.[alias] : undefined)?.filter(Boolean) || []
    if (!aliased.length) return true
    return aliased.includes(typeKey)
  }
  return scope.includes(typeKey)
}

/**
 * THE FOLD — one state for one page of one business type, answering BOTH grains in the order the
 * gates answer them: the module decides first (a module a type does not have hides every page of it,
 * whatever `nav_hidden` says), then the page's own entry.
 */
export function submoduleState(href: string, moduleKey: string, typeKey: string,
                               scopes: ModuleScopes, navHidden: readonly string[] | undefined): PageState {
  if (!moduleOn(moduleKey, typeKey, scopes)) return { on: false, reason: REASON_MODULE_OFF }
  if (hrefHiddenByVertical(href, navHidden as string[] | undefined)) {
    return { on: false, reason: REASON_PAGE_HIDDEN }
  }
  return { on: true, reason: REASON_ON }
}

/**
 * Toggle ONE page in a business type's hidden list.
 *
 * A page this writes is always an EXACT entry (`href$`), because a bare entry hides the page AND
 * everything under it — the §CORE-06.5 over-reach, where one intended hide swept six pages nobody
 * named, Target Settings among them. Un-hiding a page that a SUBTREE entry covers removes that entry
 * and re-adds exact entries for the other pages it covered, so no other page changes state as a side
 * effect. PURE.
 *
 * THE BUG THIS CARRIES A FIX FOR, measured 2026-12-03. The version of this function that shipped
 * private to `/admin/business-types` stripped the bare entry `href` FIRST and only then looked for
 * covering entries — so the one covering entry that is most likely to exist, the bare entry naming
 * the page itself, was never expanded and its whole subtree was un-hidden silently. Live `ups_store`
 * holds 5 such bare entries sweeping 7 child pages (`/commcalc/exec` → `/mtd`, `/commcalc/vip` →
 * `/paygo` + `/sweep`, `/commcalc/epay` → `/sweep`, `/commcalc/dlar` → `/sweep`,
 * `/commcalc/asset/charges` → `/rma`), so un-ticking Executive Summary on that screen handed a
 * franchise store the pages the hide-list was written to keep from it. The covering set is now taken
 * from the list AS GIVEN, before anything is stripped.
 */
export function togglePage(hidden: readonly string[], href: string, hide: boolean): string[] {
  const exact = href + '$'
  const covering = (hidden || []).filter(h => !h.endsWith('$') && hrefHiddenByVertical(href, [h]))
  let next = (hidden || []).filter(h => h !== exact && h !== href)
  if (hide) return hrefHiddenByVertical(href, next) ? [...next] : [...next, exact].sort()
  for (const c of covering) {
    next = next.filter(h => h !== c)
    for (const p of PAGES) if (p.href !== href && hrefHiddenByVertical(p.href, [c])) next.push(p.href + '$')
  }
  return Array.from(new Set(next)).sort()
}

/** Toggle one page by its own module too: hiding a page whose module is off is a no-op on the page
 *  grain, and a surface should say so rather than writing an entry that changes nothing visible. */
export function pageWriteIsMoot(moduleKey: string, typeKey: string, scopes: ModuleScopes): boolean {
  return !moduleOn(moduleKey, typeKey, scopes)
}

/**
 * The pages a hidden list would leave with NO DOOR (§CORE-06.5): a `tileOnly` row is skipped by the
 * sidebar only while its group's hub is there, so hiding a hub strands every surviving page in that
 * group. Dereferences `tileOnlySkipped` — the shipped rule — rather than restating it, and reports
 * the pages the list deliberately LEFT VISIBLE. PURE.
 */
export function strandedBy(navHidden: readonly string[] | undefined): Submodule[] {
  const out: Submodule[] = []
  for (const g of TENANT_NAV) {
    const visible = g.items.filter(it => !hrefHiddenByVertical(it.href, navHidden as string[] | undefined))
    if (!visible.length) continue                 // the whole group is hidden: nothing is stranded
    const hub = groupHubItem(g.items)
    const hubVisible = !!hub && visible.some(it => it.href === hub.href)
    const rows = visible.filter(it => !tileOnlySkipped(it, g.group, g.items, visible, false))
    if (rows.length) continue                     // the group renders, so every tiled page sits on a door
    if (hubVisible) continue
    for (const it of visible) out.push({ href: it.href, label: it.label, group: g.group, tileOnly: !!it.tileOnly })
  }
  return out
}

/** What the surface prints at a glance, folded from the tree itself — never counted again by a page. */
export function typeSummary(tree: readonly ModuleNode[], typeKey: string, scopes: ModuleScopes,
                            navHidden: readonly string[] | undefined) {
  let modules_on = 0, submodules_on = 0, submodules_total = 0, unassignable = 0
  for (const m of tree) {
    if (!m.assignable) unassignable += 1
    if (moduleOn(m.key, typeKey, scopes)) modules_on += 1
    for (const s of m.submodules) {
      submodules_total += 1
      if (submoduleState(s.href, m.key, typeKey, scopes, navHidden).on) submodules_on += 1
    }
  }
  return {
    modules_on, modules_off: tree.length - modules_on, modules_total: tree.length,
    submodules_on, submodules_off: submodules_total - submodules_on, submodules_total,
    unassignable, stranded: strandedBy(navHidden).length,
  }
}

/**
 * WHAT THE TYPE A TENANT JUST PICKED ASSIGNS — for the tenant's own Setup Wizard step.
 *
 * The grid above is the platform super admin's editor and reads the super-admin payload. A tenant
 * admin standing in the Setup Wizard has a DIFFERENT payload and the same question, so this answers
 * it from what `GET /core/me` already hands every tenant: `hidden_modules` (the module grain, already
 * folded by `core/verticals.hidden_modules`) and `nav_hidden` (the page grain). Same two grains, same
 * fold, one home — the wizard does not get its own derivation and does not need the super-admin
 * endpoint, which would refuse it.
 *
 * Both arguments come from the payload; nothing is defaulted to a house list. An absent
 * `hidden_modules` means the platform withheld no module, which is a real answer, not a missing one.
 */
export function assignedFromMe(hiddenModules: readonly string[] | undefined,
                               navHidden: readonly string[] | undefined) {
  const hidden = new Set<string>()
  for (const m of hiddenModules || []) {
    hidden.add(m)
    const alias = MODULE_ALIASES[m]
    if (alias) hidden.add(alias)          // the registry's spelling and the nav's are one module
  }
  const mods = grantableModules().map(m => ({ key: m.key, label: m.label, on: !hidden.has(m.key) }))
  let submodules_on = 0
  for (const p of PAGES) {
    if (hidden.has(p.module)) continue
    if (hrefHiddenByVertical(p.href, navHidden as string[] | undefined)) continue
    submodules_on += 1
  }
  return {
    modules: mods,
    modules_on: mods.filter(m => m.on).length,
    modules_total: mods.length,
    submodules_on,
    submodules_total: PAGES.length,
  }
}


// ── §CORE-69 THE CARRIER AXIS ─────────────────────────────────────────────────────────────────────
//
// OWNER (2026-12-04), verbatim: *"in teh super admin when setting up teh tenants individually for the
// specifica carrier, we should have perminssions liekwe set up 2 categories as wireless and ups it
// shoudl also have verizon , boost cricket, total and whatever the user adds to allow them the reports
// or uploads they need or even reporting , make it like we did for roles / config and ups and
// wireless"*.
//
// THE DUPLICATE CHECK, stated. "Which reports and uploads does this kind of tenant get?" ALREADY has
// one home — `commcalc.report_kind.applies_to_carrier` / `.applies_to_vertical` (mig 1010 + 1022),
// read by `report_kinds.applies` and its TS twin `carrier-scope.kindApplies`, projected by
// `setup_documents.applicable_documents` (§COMMCALC-98) and written by
// `PUT /commcalc/report-kinds/house/{key}`. Nothing here adds a second answer, a second table or a
// second writer: the grid reads and writes exactly those, and the cell state below is `scopedTo`, the
// one rule, asked once per axis.
//
// WHAT WAS MISSING was not the fact but the SUBJECT: a carrier was not something the super admin could
// decide about on the screen where the kind of tenant is decided. The carrier scope was editable only
// as a comma-separated TEXT FIELD on another screen (`/admin/carrier-documents`), one report at a
// time, so the answer existed and could not be read off the surface the decision is made on — the same
// class §CORE-65 closed for the module and page grains.
//
// NO NEW VOCABULARY TABLE. The carriers are DERIVED (`carrierSubjects`) from the two places that
// already name them — every code a company declares (`commcalc.carrier`, through the one home
// `rbac.carrierCode`) and every code a registry row is scoped to — so a carrier the super admin adds
// to any company becomes a column by itself, which is what "whatever the user adds" asks for. This
// file still names no carrier (RULE TWO).

export type CarrierSubject = { key: string; label: string; declared_by: number }
export type ScopedKind = {
  key?: string
  applies_to_carrier?: string[]
  applies_to_vertical?: string[]
}
export type CarrierRow = { code?: string | null; name?: string | null }

/**
 * The carriers that are subjects you can decide about: every code a company declares, plus every code
 * a registry row is already scoped to, de-duplicated and ordered. `declared_by` counts the carrier
 * ROWS behind each code, so a surface can show a carrier no company runs yet without pretending one
 * does. The code comes from `rbac.carrierCode` — the one home — so a row with no code falls back to
 * its name exactly as the declaration reader does. PURE.
 */
export function carrierSubjects(kinds: readonly ScopedKind[] | undefined,
                                carrierRows: readonly CarrierRow[] | undefined): CarrierSubject[] {
  const labels = new Map<string, string>()
  const declared = new Map<string, number>()
  for (const r of carrierRows || []) {
    const key = carrierCode({ code: r?.code || undefined, name: r?.name || undefined })
    if (!key) continue
    declared.set(key, (declared.get(key) || 0) + 1)
    const nice = String(r?.name || '').trim()
    if (nice && !labels.has(key)) labels.set(key, nice)
  }
  for (const k of kinds || []) {
    for (const c of k?.applies_to_carrier || []) {
      const key = carrierCode({ code: String(c || '') })
      if (key && !declared.has(key)) declared.set(key, 0)
    }
  }
  return Array.from(declared.keys()).sort().map(key => ({
    key, label: labels.get(key) || key, declared_by: declared.get(key) || 0,
  }))
}

/**
 * THE FOLD for the reports-and-uploads grain: one state for one registry row, one category and one
 * carrier. BOTH axes are answered, in the order the gate answers them, and each through `scopedTo` —
 * so this cell can never disagree with what `kindApplies` offers the tenant. PURE.
 */
export function reportCellState(kind: ScopedKind, typeKey: string, carrierKey: string): PageState {
  if (!scopedTo(kind?.applies_to_carrier, carrierKey)) return { on: false, reason: REASON_OTHER_CARRIER }
  if (!scopedTo(kind?.applies_to_vertical, typeKey)) return { on: false, reason: REASON_OTHER_TYPE }
  return { on: true, reason: REASON_ON }
}

/**
 * The scope after including / excluding ONE subject — the twin of backend
 * `core/verticals.next_module_scope`, clause for clause, so the carrier axis and the module axis
 * cannot drift: an empty scope means every subject, so excluding one from it lists the OTHERS, and a
 * list that comes to cover every subject collapses back to empty (a subject added LATER then inherits
 * it). Excluding the last named subject leaves the empty list, which means every subject — the
 * surface must therefore refuse that write rather than call it an exclusion. PURE.
 */
export function toggleScope(scope: readonly string[] | undefined, subject: string, include: boolean,
                            allSubjects: readonly string[]): string[] {
  const cur = (scope || []).filter(Boolean)
  const everyone = Array.from(new Set(allSubjects.filter(Boolean))).sort()
  const members = new Set<string>(cur.length ? cur : everyone)
  if (include) members.add(subject)
  else members.delete(subject)
  const covers = everyone.length > 0 && everyone.every(k => members.has(k))
  return covers ? [] : Array.from(members).sort()
}

/**
 * Would including this carrier collapse the row's carrier scope to "every carrier" AND leave it naming
 * no category — that is, turn it GENERIC? A generic wireless report is one no business type that runs
 * no carrier is offered (`carrier-scope.genericWireless`, the one test, dereferenced here), so the tick
 * that collapses the scope quietly withdraws the row from such a category. The surface says this BEFORE
 * the tick; it is never discovered afterwards. PURE.
 */
export function collapseTurnsGeneric(kind: ScopedKind, carrierKey: string,
                                     allCarriers: readonly string[]): boolean {
  if (genericWireless({ applies_to_carrier: kind?.applies_to_carrier, applies_to_vertical: kind?.applies_to_vertical })) {
    return false
  }
  const next = toggleScope(kind?.applies_to_carrier, carrierKey, true, allCarriers)
  return genericWireless({ applies_to_carrier: next, applies_to_vertical: kind?.applies_to_vertical })
}

/**
 * THE HIDDEN SET a tenant actually reads: its business type's list PLUS its carrier's (§CORE-69, mig
 * 1145). One spelling, so no surface adds the two itself and none forgets the carrier half — the
 * backend's `payload()` folds exactly this into the one `nav_hidden` every gate already reads. PURE.
 */
export function hiddenFor(typeHidden: readonly string[] | undefined,
                          carrierHidden: readonly string[] | undefined): string[] {
  return Array.from(new Set([...(typeHidden || []), ...(carrierHidden || [])].filter(Boolean))).sort()
}

/**
 * WHERE a page tick is written when both a kind of tenant and a carrier are in view. A tick belongs to
 * exactly ONE home — writing it to both would make the other impossible to un-tick — so the surface
 * says which, and this is that answer: a carrier in view owns the write, otherwise the business type
 * does. PURE.
 */
export function pageWriteHome(carrierKey: string): 'carrier' | 'type' {
  return String(carrierKey || '').trim() ? 'carrier' : 'type'
}
