// WHAT TIER AM I ON — THE SERVED ANSWER, READ (index §COMMCALC-116).
//
// OWNER 2026-12-09: *"teh rep commision is showing 100% as thier tier on luxelink it shoudl show
// whioch accessory tier they fall under and which activatiomn tier they fall under"*.
//
// ★ THE DEFECT THIS MODULE EXISTS TO CLOSE ★
// `calculator.py` writes `tier: 1.0, tier_source: 'plan'` for every rep of a PLAN tenant, under its
// own comment "A PLAN TENANT IS NOT KPI-TIERED". That 1.0 is the identity element of a
// multiplication the plan engine never performs — the platform saying *this question does not apply
// here*. Nine surfaces printed it as `Math.round(tier * 100) + '%'`, so a LuxeLink rep read "tier
// 100%" where there was no score at all.
//
// ★ NO BAND, THRESHOLD, MULTIPLIER, PERCENTAGE OR DISTANCE IS COMPUTED IN THIS FILE ★
// Every figure below is read off `tier_display`, which `plan_tier_targets.tier_display` composed on
// the server from the SAME selectors the pay path bands on. A surface that worked out its own band
// would be a second answer to a question the pay path already answers, and this repo has shipped
// that defect three times (§19.18). The ONLY arithmetic here is the `* 100` that renders a
// KPI-tiered tenant's stored score, and it is reachable only behind `isPlanTier` — which is the
// whole point: the percentage is correct for that tenant and wrong for every other.
//
// Locked by `backend/harness_rep_tier_display_lock.py`: `tier * 100` may appear in this file and
// nowhere else under `frontend/src`, and the sentences below must stay byte-identical to the
// server's.

/** The three answers, spelled exactly as `plan_tier_targets` spells them. */
export const DISPLAY_BANDS = 'bands'
export const DISPLAY_KPI = 'kpi'
export const DISPLAY_NO_LADDER = 'no_ladder'

/** The `tier_source` a PLAN-mode `rep_commissions` row carries. The one predicate in this file. */
export const PLAN_TIER_SOURCE = 'plan'

/** Byte-identical to `plan_tier_targets.NOT_A_SCORE_MESSAGE`. */
export const NOT_A_SCORE_MESSAGE =
  'This commission plan does not score reps out of a total, so there is no percentage to show. ' +
  'The bands below are what the plan actually pays on.'

export type TierBandDisplay = {
  what: string
  short: string
  metric_label: string | null
  /** THE COUNT, IN THE UNIT THE REP CONTROLS (owner directive 2026-12-14).
   *
   *  *"these targets should be shown in employee dashboards also"*, after *"how does the
   *  productivity per hour calculated in terms of numbers for easy understanding of sales reps
   *  rather than doing per hour"*. The dashboards had only the RATIO distance, so a rep read
   *  "14.78 from the top band" where `/my/targets` told the same rep "21 more boxes".
   *
   *  Named `units_*`, not `boxes_*`: the plan-wide ladder counts boxes and a rule ladder counts
   *  accessory dollars, and a field called `boxes_*` on a dollar band is a lie waiting to be
   *  printed. `unit_kind` / `unit_noun` say which it is, in the server's own words.
   *
   *  `count_sentence` is composed by `plan_tier_targets._count_sentence` and READ here: no figure
   *  and no sentence is composed in this file, as the header above says. `null` for a rep the
   *  ladder could not measure and for one already on the top band — a refusal this file renders as
   *  nothing at all, never as a 0. */
  unit_kind: string | null
  unit_noun: string | null
  denominator_kind: string | null
  denominator_value: number | null
  denominator_noun: string | null
  units_for_next: number | null
  more_units_needed: number | null
  units_for_top: number | null
  more_units_to_top: number | null
  count_sentence: string | null
  rule_id?: string | null
  kind: string
  basis: string
  measured: boolean
  tier: number | null
  of: number | null
  label: string | null
  pays_with: string
  pays: number | null
  value: number | null
  next: { tier: number; min_ratio: number | null } | null
  to_next_ratio: number | null
  top: { tier: number; min_ratio: number | null } | null
  at_top: boolean | null
  to_top_ratio: number | null
  to_top_pct: number | null
  message: string
}

export type TierDisplay = {
  kind: string
  gate?: TierGate | null
  badge: string
  headline: string
  bands: TierBandDisplay[]
  stored_tier: number | null
  tier_source: string | null
  message: string | null
  plan_name?: string | null
}

/** One rep's row from GET /commcalc/rep-tier-targets/{period} — only the parts a surface reads.
 *  Declared here so the dashboards can carry it without an `any`: the eslint ratchet only turns one
 *  way, and a new `any` in a wired file is a finding this change is not entitled to add. */
export type RepTierStanding = {
  rep?: string | null
  tier_display?: TierDisplay | null
  standing?: { top?: unknown; at_top?: boolean | null } | null
}

/** A stored `rep_commissions` row, as every Rep Incentive surface already receives it. */
export type StoredTierRow = { tier?: number | null; tier_source?: string | null }

/**
 * TRUE when this row's stored `tier` is a NOT-APPLICABLE rather than a score.
 *
 * An ABSENT or blank `tier_source` reads as plan mode on purpose: unknown provenance is not a
 * licence to print the stored number, and the server's own `tier_display` makes the identical
 * choice. This is the one predicate a surface may ask, and it may ask nothing else.
 */
export function isPlanTier(row: StoredTierRow | null | undefined): boolean {
  const src = String(row?.tier_source ?? '').trim().toLowerCase()
  return !src || src === PLAN_TIER_SOURCE
}

export type TierBadge = { text: string; title: string; kind: string }

/**
 * What to print where a tier used to be printed.
 *
 * `block` is the row's served `tier_display`, when the surface has one. With no block — a tenant
 * this endpoint serves no row for, or a period never calculated — a KPI-tiered tenant still gets
 * the percentage its stored tier really is, and a plan tenant gets a dash and the server's own
 * sentence. NEVER "100%".
 */
export function tierBadge(
  block: TierDisplay | null | undefined,
  row?: StoredTierRow | null,
): TierBadge {
  if (block && block.badge) return { text: block.badge, title: block.headline, kind: block.kind }
  if (isPlanTier(row)) return { text: '—', title: NOT_A_SCORE_MESSAGE, kind: DISPLAY_NO_LADDER }
  return {
    text: `${Math.round((row?.tier || 0) * 100)}%`,
    title: 'KPI tier, scored from this store’s own KPI rows.',
    kind: DISPLAY_KPI,
  }
}

/** The qualification gate's served verdict, as `tier_display.gate` carries it (§COMMCALC-120). */
export type TierGate = {
  qualified?: boolean | null
  incomplete?: boolean | null
  multiplier?: number | null
  reason?: string | null
  failed?: string[] | null
  unmeasured?: string[] | null
}

/**
 * THE SENTENCE A REP IS OWED WHEN A GATE WITHHELD THEIR MONTH, or '' when none did.
 *
 * Read, never composed: the words are the ones `commcalc/kpi_gate` wrote on the pay row when the
 * engine applied the gate, so a surface cannot tell a rep a different story from the one the money
 * was decided by. '' for every tenant that has not declared a gate, which is every tenant today.
 */
export function gateNote(block: TierDisplay | null | undefined): string {
  const g = (block as { gate?: TierGate | null } | null | undefined)?.gate
  return g && g.reason ? String(g.reason) : ''
}

/** TRUE when a gate withheld pay (as opposed to an unfinished setting, which withholds nothing). */
export function gateWithheld(block: TierDisplay | null | undefined): boolean {
  const g = (block as { gate?: TierGate | null } | null | undefined)?.gate
  return !!g && g.qualified === false
}

/** The served share of the way to the TOP band, as a bar width in percent, or null. */
export function topTierBarPct(band: TierBandDisplay | null | undefined): number | null {
  const p = band?.to_top_pct
  return typeof p === 'number' ? Math.round(p * 1000) / 10 : null
}

/**
 * THE SERVED COUNT SENTENCE for one band, or '' when the server withheld one.
 *
 * Read, never composed — the whole point of the 2026-12-14 change. The server already decided that
 * an unmeasured rep gets no count, that a rep on the top band has no distance to it, and which noun
 * the band's own quantity takes; a surface that assembled those words would be a second answer to
 * the question `plan_tier_targets` answers, which is the defect this repo has shipped three times.
 */
export function bandCountSentence(band: TierBandDisplay | null | undefined): string {
  return band?.count_sentence ? String(band.count_sentence) : ''
}

/** The rows of a per-band table, in the order the server served them. No sorting, no re-ranking. */
export function tierBands(block: TierDisplay | null | undefined): TierBandDisplay[] {
  return block?.bands || []
}

/** How a band's payout is written — a multiplier or a percentage, per the band's OWN `pays_with`. */
export function paysText(band: TierBandDisplay | null | undefined): string {
  if (!band || band.pays === null || band.pays === undefined) return '—'
  return band.pays_with === 'tier_pct'
    ? `${Math.round(band.pays * 10000) / 100}%`
    : `×${band.pays}`
}

/**
 * A KPI-tiered tenant's stored score as a whole percentage, or null for a plan tenant.
 *
 * The ONLY other place `tier * 100` is allowed to happen, and it refuses for a plan tenant rather
 * than returning a plausible 100. A caller folding a tier distribution asks this and gets `null`
 * for every row that has no score, which is how such a chart stops counting not-applicables as
 * full marks.
 */
export function kpiTierPct(row: StoredTierRow | null | undefined): number | null {
  if (isPlanTier(row)) return null
  return Math.round((row?.tier || 0) * 100)
}

/**
 * How many reps are on each band of each ladder, folded from the SERVED band numbers.
 *
 * Counting is folding, which this report already does over its own rows; no band is decided here.
 * `tier: null` is the not-measured bucket and is kept separate on purpose — an unmeasured rep is not
 * on band 1, and a chart that put them there would hide the §COMMCALC-87.4 data gap.
 */
export function bandDistribution(
  blocks: TierDisplay[],
): { what: string; of: number; counts: Record<string, number>; unmeasured: number }[] {
  const byWhat = new Map<string, { what: string; of: number; counts: Record<string, number>; unmeasured: number }>()
  for (const b of blocks) {
    for (const band of b.bands || []) {
      const key = band.what
      let e = byWhat.get(key)
      if (!e) { e = { what: key, of: band.of || 0, counts: {}, unmeasured: 0 }; byWhat.set(key, e) }
      if (band.of && band.of > e.of) e.of = band.of
      if (band.tier === null || band.tier === undefined) e.unmeasured += 1
      else e.counts[String(band.tier)] = (e.counts[String(band.tier)] || 0) + 1
    }
  }
  return [...byWhat.values()]
}
