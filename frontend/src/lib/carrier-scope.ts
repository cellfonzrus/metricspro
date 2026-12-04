// Carrier-scoping compliance — DISPLAY-ONLY helpers (frontend lens).
//
// The house org holds BOTH Boost and Total. No screen may reveal that. These helpers are the
// display-side of the active-carrier lens: they select the active carrier's slice and neutralize any
// wording that would name the other carrier or a carrier-revealing vendor brand. NONE of this changes
// money math — the backend keeps computing everything and returning both carriers' data; the frontend
// simply shows one carrier at a time. Every helper is PURE so the proof harness can exercise it.

// Human display name for an active carrier code (for the switcher + copy).
export function carrierDisplayName(code: string | undefined): string {
  const c = (code || '').toLowerCase().trim()
  if (c === 'boost') return 'Boost'
  if (c === 'total') return 'Total'
  if (c === 'cricket') return 'Cricket'
  if (!c) return 'Carrier'
  return c.charAt(0).toUpperCase() + c.slice(1).replace(/-/g, ' ')
}

// Which carrier (if any) a piece of free text names. Used to hide a carrier-named preset/template
// (e.g. the seeded "Total Wireless default" management-incentive plan) that isn't the active carrier.
export function textCarrier(text: string | undefined): 'boost' | 'total' | 'cricket' | null {
  const s = (text || '').toLowerCase()
  if (/\bboost\b/.test(s)) return 'boost'
  if (/total\s*wireless|\btotal\b|vidapay/.test(s)) return 'total'
  if (/\bcricket\b/.test(s)) return 'cricket'
  return null
}

// A carrier-named preset is visible when: the tenant is single-carrier (unchanged), OR the preset
// names no carrier, OR it names the active carrier. Hides the other carrier's presets in a dual tenant.
export function presetVisibleForCarrier(name: string | undefined, activeCarrier: string, multi: boolean): boolean {
  if (!multi) return true
  const c = textCarrier(name)
  return !c || c === (activeCarrier || '').toLowerCase().trim()
}

// ATU commission carry for the active carrier — the backend returns BOTH boost_carry_monthly and
// total_carry_monthly plus the combined carry_monthly; this picks ONE carrier's carry and NEVER the
// combined, so the ATU page can never sum the two carriers into one figure.
export function atuActiveCarry(
  money: { boost_carry_monthly?: number; total_carry_monthly?: number; carry_monthly?: number } | undefined,
  activeCarrier: string,
): number {
  if (!money) return 0
  return (activeCarrier || '').toLowerCase().trim() === 'total'
    ? (money.total_carry_monthly || 0)
    : (money.boost_carry_monthly || 0)
}

// ── Financing vendor relabelling (owner: "keep per-vendor breakdown but NEUTRAL names") ────────────
// The seeds ship carrier-revealing brands (ACIMA on Boost, Edge/TW on Total). The report keeps the
// per-vendor breakdown but must NEVER print ACIMA / TW / Edge. This maps known vendor keys to neutral
// display labels and scrubs any custom label that still names a brand/carrier.
const NEUTRAL_VENDOR_LABELS: Record<string, string> = {
  acima: 'Lease-to-own',
  edge: 'Carrier financing',
  tw: 'Carrier financing',
  't-w': 'Carrier financing',
}
// Words that reveal the real vendor brand or a carrier — a label containing any is neutralized.
const VENDOR_LEAK_WORDS = /\b(acima|edge|t-?w|total\s*wireless|total|boost|cricket|vidapay)\b/i

// Neutral display label for a financing vendor. Known carrier-revealing keys map to a generic label;
// a custom label that names a brand/carrier collapses to "Financing"; anything else passes through.
export function financingVendorLabel(vendorKey: string | undefined, rawLabel?: string): string {
  const key = (vendorKey || '').toLowerCase().trim()
  if (NEUTRAL_VENDOR_LABELS[key]) return NEUTRAL_VENDOR_LABELS[key]
  const raw = (rawLabel || '').trim()
  if (!raw) return 'Financing'
  if (VENDOR_LEAK_WORDS.test(raw)) return 'Financing'
  return raw
}

// Does a financing vendor serve the active carrier? A vendor with no carrier assignment is carrier-
// neutral ("any carrier") and always matches. Carrier rows carry a name/id like "Total"/"Boost".
export function vendorServesCarrier(
  carriers: { carrier_name?: string | null; carrier_id?: string | null }[] | undefined,
  activeCarrier: string,
): boolean {
  const cs = carriers || []
  if (cs.length === 0) return true
  const a = (activeCarrier || '').toLowerCase().trim()
  if (!a) return true
  return cs.some(c => {
    const t = ((c.carrier_name || c.carrier_id || '') as string).toLowerCase()
    if (!t) return true
    return t.includes(a) || a.includes(t)
  })
}

// Does a carrier lookup row (id/name/code) belong to the active carrier? Used to filter payout-schedule
// and MRC lists by the active carrier's carrier_id. A null carrier_id ("Any carrier") is neutral.
export function carrierRowIds(
  carriers: { id?: string; name?: string; code?: string }[] | undefined,
  activeCarrier: string,
): Set<string> {
  const a = (activeCarrier || '').toLowerCase().trim()
  const out = new Set<string>()
  for (const c of carriers || []) {
    const t = ((c.code || c.name || '') as string).toLowerCase()
    if (a && t && (t.includes(a) || a.includes(t)) && c.id) out.add(c.id)
  }
  return out
}

// ── WHICH POS DOES THIS TENANT RUN (owner bug report 2026-09-13) ───────────────────────────────────
// Owner: "since we declared that the pos is not b2b anymore it is rq that shoud not give the option
// for b2b any more … since the pos was never updated at the ground level it did not propogate to the
// other attched modules."
//
// The tenant's POS is ALREADY a single piece of config: the `pos_system` vocabulary term (mig 953
// house presets + a tenant override, resolved by report_labels.py → useReportLabels().term). Nothing
// new is stored here and no second POS record is introduced — these two helpers just let a surface
// ASK that one answer, which is exactly what no surface was doing.
//
// The comparison must be tolerant because the value is operator-editable free text: the same POS is
// spelled 'b2bsoft', 'B2B Soft' and 'B2BSoft' across the house presets and tenant overrides, and a
// gate that treated those as three different systems would hide a tenant's own imports.

/** Case- and punctuation-insensitive key for a POS system name ('B2B Soft' → 'b2bsoft'). */
export function posSquash(name: string | undefined | null): string {
  return (name || '').toLowerCase().replace(/[^a-z0-9]+/g, '')
}

/**
 * Is a POS-SPECIFIC surface shown to a tenant running `currentPos`?
 *
 * Deliberately the same shape as `implementation_spine.carrier_visible`, one axis over, so the two
 * gates can never drift into disagreeing about what a tenant sees:
 *   · a surface with NO pos tag is POS-agnostic and always shows;
 *   · a tenant whose `pos_system` is unresolved hides NOTHING — a lookup that fails must never
 *     withhold an upload somebody needs;
 *   · otherwise it shows only to the POS it belongs to.
 */
export function posVisible(tilePos: string | undefined | null, currentPos: string | undefined | null): boolean {
  const want = posSquash(tilePos)
  if (!want) return true
  const have = posSquash(currentPos)
  if (!have) return true
  return want === have
}

// ── THE POS GATE'S OVERRIDE LIVES AT THE *KIND* LEVEL (owner directive 2026-09-13; index §45) ────
// Owner: "if they need them then the super admin should have a full role permission exclusiveluy for
// super admin to assign to the new or existing tenants which have been gated out due to carrier or
// pos settings." That requirement stands, and it is met — one level down from where it started.
//
// THERE IS NO POS *SURFACE* GATE ANY MORE. When this was written, a whole surface (the Upload page's
// email-report tiles) was hidden by the tenant's POS, so it needed a surface-level escape hatch:
// a `POS_GATED_SURFACES` registry plus a `posOK(surfaceKey, …)` override ladder over the
// `pos:<surface>` cap namespace. Since 2026-09-20 that gating is per REGISTRY ROW instead
// (`reportKindsVisible` below, `kind:<key>` caps), and the surface-level pair lost its last caller.
//
// It was removed on 2026-10-01 rather than left in place, because a dead override ladder is WORSE
// than none: its own comment promised that "an existing 'pos:' override row still resolves through
// posOK unchanged", and with no caller that promise was false — a `pos:` row would have been read by
// nothing while the registry claimed it was honoured. (Verified before removing: zero `cap`-scope
// rows exist in `commcalc.ui_label_override` in any org, so no stored override was relied upon.)
//
// WHERE THE ESCAPE HATCH IS NOW: the per-kind `kind:<key>` cap, same `ui_label_override` store, same
// POST /commcalc/nav-labels endpoint, same /admin/labels screen (its "POS- and carrier-gated report
// kinds" section lists every gated row), and the same asymmetry enforced server-side — anyone may
// hide or reset, only a platform super-admin may turn a gated-out row back ON.
//
// `posVisible` above stays: it is the pure POS-matching clause, and `posSquash` is what
// `reportKindsVisible` matches a declaration with. `harness_screen_link_guard.py` §I fails the build
// if a POS gate is re-introduced at the surface level without a re-grant path to go with it.

// ── REPORT KINDS — the visibility family, extended (owner directives 2026-09-20; design §7) ──────
// Owner: "it is very important that we don't have extra file upload paths for a new tenant who does
// not need those based on the carrier they pick … no patchwork, it should work as a design."
//
// THE ONE VISIBILITY FUNCTION for report kinds. `reportKindsVisible` is the clause-for-clause twin
// of backend `report_kinds.visible_kinds` (both harnesses run the same cases): a registry row shows
// iff it is active AND its POS applies-to intersects the declared POS (or is any) AND its carrier
// applies-to intersects the declared carriers (or is any) — with the super-admin `cap` override
// (`kind:<key>` show|hide, the SAME ui_label_override mechanism as carrier:/pos:) applied first and
// RECORDED as provenance. Every upload surface renders from this through lib/report-kinds.ts; no
// page keeps a list of kinds, patterns, tables or presets of its own (locked by
// backend/harness_report_kind_lock.py). Nothing here names a POS or a carrier: codes are data.

export type ReportKindRow = {
  key: string; label: string; what_in_it?: string | null; recognisable_columns?: string[]; source_hint?: string | null
  applies_to_pos?: string[]; applies_to_carrier?: string[]; defined_by?: 'house' | 'tenant'; defined_by_org?: string | null
  // the tenant VERTICALS a kind applies to (mig 1022; '{}'/absent = any) — the twin of backend report_kinds.applies
  applies_to_vertical?: string[]
  statement_type?: string | null; landing: string; layout?: string | null   // a registry token ('commission' | 'residual' | one a row adds)
  signature_fields?: string[]; upload_types?: string[]; custom_sheet_label?: string | null
  sort_order?: number; is_active?: boolean
  provenance?: string; provenance_text?: string; confirmations?: number
  // WHERE THIS UPLOAD SHOWS UP — derived by the backend from ONE home (landing_identity.shows_in:
  // registry row → landing table → CONSUMERS); a page renders it, never a list of its own (2026-09-20)
  shows_in?: { table: string | null; consumers: { screen: string; label: string; needs: string[]; gate: boolean; why?: string | null }[]; note: string | null }
  where?: { screen: string; label: string; upload_types: string[]; custom_sheet_label?: string }
}
export type ReportDeclaration = {
  pos: string[]; pos_source?: string; carriers: string[]; carrier_source?: string; reasons?: string[]
  // the tenant's resolved vertical key (backend report_kinds.tenant_declaration → core/verticals.tenant_vertical);
  // null/absent = not known, and an unknown vertical hides every vertical-scoped row (show less, never more)
  vertical?: string | null; vertical_source?: string
  // THE FOURTH AXIS (owner 2026-12-03, index §COMMCALC-98) — the business type's own `uses_carriers`
  // DATA, which subtracts the GENERAL wireless POS reports (the rows scoped to no carrier and no
  // business type) for a company that runs no carrier at all. Absent reads as true: the wider answer,
  // and what every caller answered before the axis existed.
  uses_carriers?: boolean
}

/**
 * THE SHAPE THE PREDICATE READS — what a registry row must carry to be gated by the declaration. Report
 * kinds (ReportKindRow) and connectors (lib/connectors.ts ConnectorRow, mig 1014) both satisfy it, so ONE
 * function below serves both registries — the connector class of 2026-09-21 reused this rather than
 * copying it (CLAUDE.md: one fact, one home, dereferenced).
 */
export type ScopedRow = {
  key: string; applies_to_pos?: string[]; applies_to_carrier?: string[]; applies_to_vertical?: string[]; defined_by?: 'house' | 'tenant'
  is_active?: boolean; sort_order?: number; provenance?: string; provenance_text?: string
}

export const KIND_CAP_PREFIX = 'kind:'
export const KIND_PROVENANCE = {
  house: 'house default', override: 'your override', widened: 'widened by super-admin',
  tenant: 'defined by a tenant on this carrier',
} as const

/**
 * THE ONE HOME of "what does an applies-to list mean" (§CORE-69).
 *
 * An EMPTY or absent list claims nothing, so it means EVERY subject — the `module_applies` rule, the
 * `kindApplies` POS / carrier / business-type clauses and the super admin's grid all asked this same
 * question separately before, and a fifth subject (the carrier, as a column of the tenant-type grid)
 * would have been a fifth copy. An UNKNOWN subject (`''`) NARROWS against a declared list and widens
 * against an empty one: show less and say why, never show another subject's rows. PURE.
 *
 * `squash` is the comparison the axis uses — `posSquash` for POS and carrier codes, plain lowercase
 * for business-type keys, which are compared as written (the twin of backend report_kinds.applies).
 */
export function scopedTo(appliesTo: readonly string[] | undefined, subject: string,
                         squash: (s: string) => string = (s) => String(s || '').trim().toLowerCase()): boolean {
  const list = (appliesTo || []).map(v => squash(String(v ?? ''))).filter(Boolean)
  if (!list.length) return true
  const want = squash(String(subject ?? ''))
  return !!want && list.includes(want)
}

/** THE ONE TEST for "a general wireless POS report": a row scoped to no carrier and no business type.
 *  The twin of backend report_kinds.generic_wireless (which setup_documents.is_generic dereferences). */
export function genericWireless(row: Pick<ScopedRow, 'applies_to_carrier' | 'applies_to_vertical'>): boolean {
  return (row.applies_to_carrier || []).length === 0 && (row.applies_to_vertical || []).length === 0
}

/** The rows a kind's applies-to and a declaration intersect on (empty applies-to = any). Same squash as posSquash. */
export function kindApplies(row: Pick<ScopedRow, 'applies_to_pos' | 'applies_to_carrier' | 'applies_to_vertical'>, decl: ReportDeclaration | null | undefined): boolean {
  // Each axis asks the ONE rule (`scopedTo`, §CORE-69) rather than restating "empty means any": a
  // declaration can name SEVERAL POS systems or carriers, so an axis is in scope when ANY declared
  // value is, and an axis the tenant declared nothing for narrows — which is what `scopedTo('')` says.
  const anyOf = (list: string[] | undefined, declared: string[], squash: (s: string) => string) =>
    !((list || []).map(v => squash(String(v ?? ''))).filter(Boolean).length)
      ? true
      : declared.some(d => scopedTo(list, d, squash))
  const posOk = anyOf(row.applies_to_pos, (decl?.pos || []).map(String), posSquash)
  const carOk = anyOf(row.applies_to_carrier, (decl?.carriers || []).map(String), posSquash)
  // THE VERTICAL AXIS (mig 1022): vertical keys are compared as written (snake_case), never squashed — the twin
  // of backend report_kinds.applies. No applies_to_vertical (every connector, every pre-1022 kind) = any.
  const verOk = scopedTo(row.applies_to_vertical, String(decl?.vertical || ''))
  // THE BUSINESS-TYPE AXIS (§COMMCALC-98), the twin of backend report_kinds.applies' `biz_ok`: a
  // general wireless report — scoped to no carrier and no business type — is not offered to a company
  // whose business type runs no carrier. `genericWireless` is the one test, so this clause and the
  // backend's cannot drift.
  const bizOk = decl?.uses_carriers !== false || !genericWireless(row)
  return posOk && carOk && verOk && bizOk
}

/** The `<prefix><key>` cap override: true = show, false = hide, null = auto (follow the declaration).
 *  `kind:` for report kinds; the connector registry passes `connector:` — one override mechanism, one more namespace. */
export function kindCapOverride(caps: Record<string, boolean | null> | undefined, key: string, capPrefix: string = KIND_CAP_PREFIX): boolean | null {
  const v = (caps || {})[capPrefix + key]
  return v === true ? true : v === false ? false : null
}

/**
 * THE rule (design §7): registry rows visible to a tenant, each with its provenance. Inactive rows
 * never show; a hide override wins; a show override widens and is recorded; else the declaration
 * decides. An UNKNOWN declaration (no POS / no carrier declared) shows LESS, never more — the
 * POS-specific and carrier-specific rows stay hidden and the payload's `reasons` say why.
 */
export function reportKindsVisible<T extends ScopedRow = ReportKindRow>(
  rows: T[] | null | undefined,
  decl: ReportDeclaration | null | undefined,
  caps?: Record<string, boolean | null>,
  capPrefix: string = KIND_CAP_PREFIX,
): T[] {
  const out: T[] = []
  for (const r of rows || []) {
    if (r.is_active === false) continue
    const ov = kindCapOverride(caps, r.key, capPrefix)
    if (ov === false) continue
    const byRule = kindApplies(r, decl)
    if (!byRule && ov !== true) continue
    const prov = ov === true && !byRule ? KIND_PROVENANCE.widened
      : r.provenance || (r.defined_by === 'tenant' ? KIND_PROVENANCE.tenant : KIND_PROVENANCE.house)
    out.push({ ...r, provenance: prov, provenance_text: r.provenance_text || prov })
  }
  return out.sort((a, b) => (a.sort_order ?? 100) - (b.sort_order ?? 100) || a.key.localeCompare(b.key))
}
