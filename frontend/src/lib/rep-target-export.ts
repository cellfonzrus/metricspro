// EVERY REP WORKING A SCOPE, BESIDE THE SCOPE'S OWN BASELINE GOAL (§COMMCALC-92).
//
// OWNER (the owner, 2026-12-03): *"under daily targets, when the targets are exported for the store
// level there should be an option to export the target for all reps working in the market or
// company or the store to dsiaplay with the store or the company targets whichever is the
// baseline"*.
//
// ★ THIS MODULE ADDS UP NOTHING ★ — it LAYS OUT rows. Every baseline, every rep goal, every total
// and every "these do not foot" verdict is the server's own, folded by `commcalc/rep_target_
// breakdown` over exactly the stores the RULE FIVE filters and the RBAC keyset left standing. A
// second answer here to "what is the market's goal" would drift from the one on the screen above
// it, which is the duplicate defect the house rules forbid — and on this report it would be
// visible, because printing rep goals beside a baseline invites the reader to add them up.
//
// ★ THE CATEGORY LIST IS A REQUIRED ARGUMENT ★ (the 2026-10-30 directive). `cats` is the tenant's
// own declared axis (`lib/target-axis`), with no default behind it: a caller that has not asked the
// org what it counts cannot build this sheet, and a tenant that has declared nothing gets a sheet
// with no category columns and a notice — never another tenant's words.

import type { ExportColumn } from '@/lib/export'

/** One person's own goal, as the server apportioned it. `targets[cat]` is null for a person whose
 *  share could not be measured — NOT zero, which would read as "you have nothing to hit". */
export interface RepTargetRow {
  rep: string
  share: number | null
  basis: string
  reason: string
  scheduled_hours: number | null
  targets: Record<string, number | null>
}

/** One store's baseline and the people it is divided between. */
export interface RepTargetBlock {
  store_code: string
  label: string
  market: string
  has_target_row: boolean
  baseline: Record<string, number>
  reps: RepTargetRow[]
  apportioned: Record<string, number>
  unapportioned: Record<string, number>
  share_total: number
  unmeasured: { person: string; reason: string }[]
  foots: boolean
}

/** One scope's roll-up: the sum of its stores' own baselines, and of their own rep rows. */
export interface ScopeRollup {
  scope: 'store' | 'market' | 'company'
  group: string
  stores: string[]
  store_count: number
  rep_count: number
  baseline: Record<string, number>
  rep_total: Record<string, number>
  unapportioned: Record<string, number>
  unmeasured: { person: string; store?: string; reason: string }[]
  stores_without_goal: string[]
  foots: boolean
}

export interface RepTargetScopes {
  company: ScopeRollup
  markets: ScopeRollup[]
  stores: ScopeRollup[]
  units: Record<string, string>
  notice: string[]
}

export const REP_EXPORT_SCOPES = ['store', 'market', 'company'] as const
export type RepExportScope = (typeof REP_EXPORT_SCOPES)[number]

export const SCOPE_LABEL: Record<RepExportScope, string> = {
  store: 'Store', market: 'Market', company: 'Company',
}

export interface AxisCat { key: string; label: string; unit: string }

export type RepSheetRowKind = 'baseline' | 'rep' | 'gap'

export interface RepSheetRow {
  kind: RepSheetRowKind
  scope: RepExportScope
  /** The baseline this row sits under — the store, the market, or the company. */
  group: string
  /** The store the PERSON works, which at market/company scope is not the group. */
  store: string
  who: string
  hours: number | null
  share: number | null
  values: Record<string, number | null>
  note: string
}

function rollupsFor(scopes: RepTargetScopes, scope: RepExportScope): ScopeRollup[] {
  if (scope === 'company') return [scopes.company]
  if (scope === 'market') return scopes.markets || []
  return scopes.stores || []
}

/** Which blocks belong under a given roll-up. A store roll-up is named for its own store, a market
 *  roll-up for its market, and the company roll-up holds everything the server returned. */
function blocksUnder(blocks: RepTargetBlock[], r: ScopeRollup): RepTargetBlock[] {
  if (r.scope === 'company') return blocks
  if (r.scope === 'market') return blocks.filter(b => (b.market || '') === r.group)
  return blocks.filter(b => (b.label || b.store_code) === r.group)
}

/** THE ROWS: one baseline row per scope group, then one row per person working it, then — only
 *  when the server says the parts do not foot — the gap, named rather than left to be discovered. */
export function repTargetRows(
  blocks: RepTargetBlock[], scopes: RepTargetScopes, scope: RepExportScope, cats: AxisCat[],
): RepSheetRow[] {
  const keys = cats.map(c => c.key)
  const pick = (src: Record<string, number | null> | undefined) => {
    const out: Record<string, number | null> = {}
    keys.forEach(k => { out[k] = src && k in src ? src[k] : null })
    return out
  }
  const rows: RepSheetRow[] = []
  for (const r of rollupsFor(scopes, scope)) {
    const under = blocksUnder(blocks, r)
    const noGoal = (r.stores_without_goal || [])
    rows.push({
      kind: 'baseline', scope, group: r.group, store: '', who: `${SCOPE_LABEL[scope]} target`,
      hours: null, share: null, values: pick(r.baseline),
      note: noGoal.length
        ? `${r.store_count} store(s), ${r.rep_count} people · no target saved for ${noGoal.join(', ')}`
        : `${r.store_count} store(s), ${r.rep_count} people`,
    })
    for (const b of under) {
      for (const rep of b.reps || []) {
        rows.push({
          kind: 'rep', scope, group: r.group, store: b.label || b.store_code, who: rep.rep,
          hours: rep.scheduled_hours, share: rep.share, values: pick(rep.targets),
          // A person the schedule forgot carries the REASON in the row, so an export read away
          // from the screen still says why their goal is blank rather than zero.
          note: rep.share == null ? rep.reason : '',
        })
      }
    }
    if (!r.foots) {
      rows.push({
        kind: 'gap', scope, group: r.group, store: '', who: 'Not assigned to anybody',
        hours: null, share: null, values: pick(r.unapportioned),
        note: (r.unmeasured || []).length
          ? `nobody holds this part of the goal — no published hours for ${(r.unmeasured || []).map(u => u.person).join(', ')}`
          : 'nobody holds this part of the goal',
      })
    }
  }
  return rows
}

export function repTargetColumns(cats: AxisCat[], scope: RepExportScope): ExportColumn[] {
  const cols: ExportColumn[] = [
    { header: SCOPE_LABEL[scope], get: (r: RepSheetRow) => r.group },
  ]
  // At store scope the group IS the store, so a second column of the same word is noise.
  if (scope !== 'store') cols.push({ header: 'Store', get: (r: RepSheetRow) => r.store })
  cols.push(
    { header: 'Who', get: (r: RepSheetRow) => r.who },
    { header: 'Scheduled hours', align: 'right', get: (r: RepSheetRow) => r.hours ?? '' },
    { header: 'Share of goal', align: 'right',
      get: (r: RepSheetRow) => (r.share == null ? '' : `${(r.share * 100).toFixed(1)}%`) },
  )
  for (const c of cats) {
    cols.push({
      header: c.label, align: 'right', money: c.unit === 'dollars',
      // A blank is the honest cell for a goal nobody could measure. A zero would read as a goal.
      get: (r: RepSheetRow) => {
        const v = r.values[c.key]
        return v == null ? '' : v
      },
    })
  }
  cols.push({ header: 'Note', get: (r: RepSheetRow) => r.note })
  return cols
}

/** The subtitle states which baseline was printed and whether the parts foot — so a sheet that
 *  left somebody out cannot be read as complete. */
export function repTargetSubtitle(scopes: RepTargetScopes, scope: RepExportScope,
                                  period: string): string {
  const rs = rollupsFor(scopes, scope)
  const unfooted = rs.filter(r => !r.foots).length
  const people = rs.reduce((n, r) => n + (r.rep_count || 0), 0)
  const base = `${period} · ${SCOPE_LABEL[scope].toLowerCase()} baseline with every rep's own share · ${people} people`
  return unfooted
    ? `${base} · ${unfooted} of ${rs.length} do NOT add up to the baseline (see the rows named below)`
    : base
}
