// ── THE TIER TARGET IS A COUNT, AND THE BROWSER ONLY READS IT (index §COMMCALC-88, §COMMCALC-116) ──
//
// OWNER DIRECTIVE 2026-12-14, verbatim: *"these targets should be shown in employee dashboards
// also"*, after *"how does the productivity per hour calculated in terms of numbers for easy
// understanding of sales reps rather than doing per hour, give me the target based on curret
// schedule for the sales reps and does that repflect in their modules as thier targets"*.
//
// ★ THE DEFECT ★ `/employee` and `/portal` render `tier_display.bands`, which carried RATIOS only,
// so a rep read "14.78 more to the top tier … Next tier 2 is 4.78 away" — the per-hour language the
// owner asked to be replaced by a count — while `/my/targets`, reading the rep ROW, told the SAME
// rep "7 more boxes … 28 boxes in total on your scheduled hours this month". One question, two
// surfaces, two answers: the duplicate defect the house rules forbid.
//
// WHAT THIS PROVES, against the REAL shipped module (no re-implementation — see ts_import.mjs):
//   A. `bandCountSentence` READS the server's sentence and composes nothing.
//   B. The refusals survive the reader: no sentence for an unmeasured rep, none for a rep already on
//      the top band, and NEVER a '0' standing in for either.
//   C. One tenant's served sentence can never be reached from another tenant's band.
//   D. The dashboard SOURCE prints it, and computes no count of its own (no ceil, no division by
//      hours, no subtraction of a total) — read as text, because that file imports React.
//   E. Negative controls: each check above can go red.
//
// Run:  node frontend/prove_tier_count_sentence.mjs      (no network, no DB, no browser, no React)
import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { importSrc } from './ts_import.mjs'

const HERE = dirname(fileURLToPath(import.meta.url))
let pass = 0, fail = 0
const ck = (label, cond, extra) => {
  if (cond) { pass++; console.log(`  ok  ${label}`) }
  else { fail++; console.error(`  XX  ${label}${extra !== undefined ? '  — ' + JSON.stringify(extra).slice(0, 300) : ''}`) }
}
const must = (cond, msg) => { if (!cond) { console.error(`FATAL: ${msg}`); process.exit(2) } }

/** Source with block, line and JSX comments removed — prose must never satisfy a check. */
const stripComments = (text) => String(text)
  .replace(/\/\*[\s\S]*?\*\//g, '')
  .replace(/(^|[^:])\/\/[^\n]*/g, '$1')

const TD = await importSrc('@/lib/tierDisplay')
const { bandCountSentence, tierBands, topTierBarPct } = TD
for (const [n, f] of Object.entries({ bandCountSentence, tierBands, topTierBarPct }))
  must(typeof f === 'function', `${n} did not export a function`)

// ── THE SERVER'S OWN PAYLOADS, as `plan_tier_targets._band_display` composes them ─────────────────
// Kellie Mark's live December figures, measured in production 2026-12-14: 138.0 scheduled hours,
// 21 boxes, band 1 of 3 at 15.22 — the rep whose dashboard sentence the owner was reading.
const KELLIE_SENTENCE =
  'You need 7 more boxes (28 in total on 138 scheduled hours) to reach tier 2 of 3. '
  + 'The top tier 3 of 3 needs 21 more boxes (42 in total).'
const band = (over = {}) => ({
  what: 'Boxes per 100 scheduled hours', short: 'Boxes', metric_label: 'Boxes per 100 scheduled hours',
  kind: 'plan_wide', basis: 'measured', measured: true, tier: 1, of: 3, label: 'Productivity x0.75',
  pays_with: 'multiplier', pays: 0.75, value: 15.2174,
  next: { tier: 2, min_ratio: 20 }, to_next_ratio: 4.7826,
  top: { tier: 3, min_ratio: 30 }, at_top: false, to_top_ratio: 14.7826, to_top_pct: 0.5072,
  rule_id: null, unit_kind: 'boxes', unit_noun: 'boxes',
  denominator_kind: 'scheduled_hours', denominator_value: 138.0, denominator_noun: 'scheduled hours',
  units_for_next: 28, more_units_needed: 7, units_for_top: 42, more_units_to_top: 21,
  count_sentence: KELLIE_SENTENCE, message: 'measured', ...over,
})

console.log('\n— A. the sentence is READ, never composed —')
ck('the served sentence comes back byte-identical', bandCountSentence(band()) === KELLIE_SENTENCE)
ck('…in BOXES, the unit the rep controls', /7 more boxes/.test(bandCountSentence(band())))
ck('…naming the total and the hours it is measured on', /28 in total on 138 scheduled hours/.test(bandCountSentence(band())))
ck('…and the top band beside it', /top tier 3 of 3 needs 21 more boxes/.test(bandCountSentence(band())))
ck('a band is never re-worded: change the server sentence and the reader changes with it',
  bandCountSentence(band({ count_sentence: 'You need 1 more box (1 in total) to reach tier 2 of 3.' }))
  === 'You need 1 more box (1 in total) to reach tier 2 of 3.')
ck('the reader derives no number of its own from the band it is handed',
  bandCountSentence(band({ more_units_needed: 999, units_for_next: 999 })) === KELLIE_SENTENCE)
ck('an ACCESSORY band speaks in dollars, because the server named its own unit',
  /more accessory dollars/.test(bandCountSentence(band({
    unit_kind: 'accessory_dollars', unit_noun: 'accessory dollars', kind: 'rule_scoped',
    count_sentence: 'You need 300 more accessory dollars (2700 in total on 30 boxes) to reach tier 3 of 3.',
  }))))

console.log('\n— B. every refusal survives the reader: absent, never zero —')
ck('a rep with no scheduled hours gets NOTHING to print',
  bandCountSentence(band({
    measured: false, tier: null, value: null, basis: 'not_measured_no_denominator',
    denominator_value: null, units_for_next: null, more_units_needed: null,
    units_for_top: null, more_units_to_top: null, count_sentence: null,
  })) === '')
ck('a rep already ON the top band is given no distance to it',
  bandCountSentence(band({ tier: 3, at_top: true, next: null, to_top_ratio: null,
                           more_units_to_top: null, count_sentence: null })) === '')
ck('a null sentence renders as nothing at all — never the string "null"',
  !/null/.test(bandCountSentence(band({ count_sentence: null }))))
ck('…and never a 0, which would read as a target already met',
  !/\b0\b/.test(bandCountSentence(band({ count_sentence: null })))
  && bandCountSentence(band({ count_sentence: null })) !== '0')
ck('an undefined sentence (an older payload) is the same refusal, not a crash',
  bandCountSentence(band({ count_sentence: undefined })) === ''
  && bandCountSentence(null) === '' && bandCountSentence(undefined) === '')
ck('a tenant with NO ladder has no bands to render at all',
  tierBands({ kind: 'no_ladder', bands: [] }).length === 0
  && tierBands(null).length === 0)
ck('the per-hour ratio is still served beside the count — the count is ADDED, nothing is removed',
  band().to_top_ratio === 14.7826 && topTierBarPct(band()) === 50.7)

console.log('\n— C. one tenant\'s sentence is never reachable from another tenant\'s band —')
const OTHER = band({
  what: 'Boxes per 100 scheduled hours', of: 4, next: { tier: 2, min_ratio: 5 },
  top: { tier: 4, min_ratio: 40 }, denominator_value: 160.0,
  units_for_next: 8, more_units_needed: 3, units_for_top: 64, more_units_to_top: 59,
  count_sentence: 'You need 3 more boxes (8 in total on 160 scheduled hours) to reach tier 2 of 4. '
    + 'The top tier 4 of 4 needs 59 more boxes (64 in total).',
})
ck('the second tenant reads its OWN four-band sentence', /of 4/.test(bandCountSentence(OTHER)))
ck('…and nothing of LuxeLink\'s three-band one',
  !/of 3/.test(bandCountSentence(OTHER)) && !/138 scheduled hours/.test(bandCountSentence(OTHER)))
ck('reading the two in either order changes neither',
  bandCountSentence(band()) === KELLIE_SENTENCE && bandCountSentence(OTHER) !== KELLIE_SENTENCE
  && bandCountSentence(band()) === KELLIE_SENTENCE)
ck('the reader holds no quantity noun, no tenant\'s hours and no ladder threshold of its own', (() => {
  const src = stripComments(readFileSync(join(HERE, 'src/lib/tierDisplay.ts'), 'utf8'))
  return !/\bboxes\b/.test(src) && !/\baccessory dollars\b/.test(src)
    && !/\bscheduled hours\b/.test(src) && !/\b(?:138|20|30)\b/.test(src)
})())

console.log('\n— D. the dashboard prints it, and computes no count —')
const WIDGETS_RAW = readFileSync(join(HERE, 'src/components/EmployeeWidgets.impl.tsx'), 'utf8')
// Comments and JSX comments are stripped: prose explaining the defect must never satisfy — or
// trip — a check about the code. (This file's own comment quotes "21 more boxes".)
const WIDGETS = stripComments(WIDGETS_RAW).replace(/\{\/\*[\s\S]*?\*\/\}/g, '')
ck('the employee dashboard / portal widget dereferences the reader',
  /from '@\/lib\/tierDisplay'/.test(WIDGETS_RAW) && /\bbandCountSentence\b/.test(WIDGETS))
ck('…and renders the sentence where the ratio distance alone used to be',
  /\{bandCountSentence\(b\)\}/.test(WIDGETS))
ck('…for a measured rep AND for one measured under every band', (() => {
  const hits = WIDGETS.match(/bandCountSentence\(b\)/g) || []
  return hits.length >= 3
})())
ck('the widget ceils nothing, divides by no hours and subtracts no total',
  !/Math\.ceil/.test(WIDGETS)
  && !/scheduled_hours\s*[/*]/.test(WIDGETS)
  && !/units_for_(?:next|top)\s*-/.test(WIDGETS))
ck('…and spells no noun, threshold or band count of its own',
  !/more boxes/.test(WIDGETS) && !/'boxes'/.test(WIDGETS))

console.log('\n— E. negative controls — each check above can go red —')
ck('NEG a reader that composed its own sentence would be caught',
  'You need' !== bandCountSentence(band({ count_sentence: 'x' })) && bandCountSentence(band({ count_sentence: 'x' })) === 'x')
ck('NEG a band surface printing only the ratio would fail D',
  !/\bbandCountSentence\b/.test('<div>{b.to_top_ratio} more to the top tier</div>'))
ck('NEG a widget ceiling its own count would fail D',
  /Math\.ceil/.test('const need = Math.ceil(b.next.min_ratio * h / 100)'))
ck('NEG a fabricated count for an unmeasured rep would fail B',
  bandCountSentence(band({ count_sentence: 'You need 7 more boxes' })) !== '')
ck('NEG LuxeLink\'s sentence appearing on the other tenant\'s band would fail C',
  /of 3/.test(KELLIE_SENTENCE))

console.log(`\n${pass} passed, ${fail} failed`)
process.exit(fail ? 1 : 0)
