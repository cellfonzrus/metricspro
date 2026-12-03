// Proof harness — THE UPLOAD SCREEN DEREFERENCES THE DECLARATION, frontend twin of
// backend/harness_feed_declared_metrics_lock.py (§COMMCALC-77).
//
// WHY THIS EXISTS. The backend lock proves the PARSER refuses a unit basis or a sign convention it
// does not know. That is only half a design fix: a SCREEN that types its own list of choices offers
// the operator a value the parser will refuse, and the operator reads the refusal as a bug in their
// file. Worse, a list typed here is the second copy CLAUDE.md's "one fact, one home" rule forbids —
// and a tenant's own column words typed into this file would be the per-tenant code RULE TWO bans.
//
// So this harness reads the REAL component source and the REAL endpoint source and proves:
//   §A  the declared vocabularies are READ from the backend's reply, never written here
//   §B  the endpoint actually SERVES every one of them, from report_declaration's own homes
//   §C  the file goes to the one upload door, org-scoped, and an empty parse is not a green tick
//   §D  RULE TWO: no tenant's words are in the screen
// Negative controls prove each scan would see the defect it is there to stop.
//
// No network, no DB, no browser, no React. Run:  node frontend/prove_declared_report_reading.mjs

import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { dirname, join } from 'node:path'

const HERE = dirname(fileURLToPath(import.meta.url))
const ROOT = join(HERE, '..')

let pass = 0, fail = 0
const ck = (label, cond, extra) => {
  if (cond) { pass++; console.log(`  ok  ${label}`) }
  else { fail++; console.error(`  XX  ${label}${extra !== undefined ? '  — ' + String(extra).slice(0, 300) : ''}`) }
}

const EDITOR = readFileSync(join(HERE, 'src/components/commcalc/PortalReportEditor.tsx'), 'utf8')
const ROUTER = readFileSync(join(ROOT, 'backend/app/modules/commcalc/router.py'), 'utf8')
const DECL = readFileSync(join(ROOT, 'backend/app/modules/commcalc/report_declaration.py'), 'utf8')

// The component's EXECUTABLE text: comments carry the prose that explains the rule, and the rule is
// about what the code does. A `//` or `/* */` comment naming a tenant is handled by §D separately.
const CODE = EDITOR
  .replace(/\/\*[\s\S]*?\*\//g, '')
  .replace(/^[ \t]*\/\/.*$/gm, '')

console.log('\n§A — the declared vocabularies are READ, not written here')
// `measures` joined the list on 2026-12-03 (§COMMCALC-07.7): a WIDE export states its figures in
// its HEADINGS, so the screen must let a tenant say which headings are measures and whether each
// holds money or a count. It is the same rule as the other three and so it is the same loop — a
// vocabulary with its own private check is how one of them comes to be forgotten.
for (const key of ['bindable_fields', 'unit_bases', 'amount_signs', 'measures']) {
  ck(`the screen dereferences meta?.${key}`,
     new RegExp(`meta\\?\\.${key}`).test(CODE))
}
// The parser's own words for a basis or a sign must never be typed here: offering one is how a
// screen comes to show a choice the parser refuses.
for (const word of ['payout_negative', 'payout_positive', 'payout_negative_netted',
                    "'amount'", "'units'"]) {
  ck(`the screen does not spell the sign convention '${word}'`, !CODE.includes(word))
}
ck("the screen does not spell a unit basis value of its own",
   !/['"]column['"]\s*[,:)\]]/.test(CODE) && !/value=['"]row['"]/.test(CODE))
// WAS A COUNT OF BLANK PLACEHOLDERS, NOW THE RULE ITSELF (2026-11-26). Pinning
// `<option value="">` at exactly 2 made the gate fail the moment a THIRD dropdown was added that
// obeys the rule perfectly — §COMMCALC-85's "where its rows land", whose options come from
// `meta.landing_targets`. A hand-kept count of the compliant shape is not the rule; the rule is
// that NO option carries a typed value. So assert that directly: every `<option>` in this screen
// either has the empty value (a placeholder, which declares nothing) or takes its value from an
// expression, which can only be a word the backend sent. That is strictly stronger than the count
// — it catches a hand-typed option anywhere in the file, including in a dropdown added later —
// and it no longer has to be re-pinned when a declared vocabulary gains a screen.
const TYPED_OPTIONS = (CODE.match(/<option[^>]*\svalue="[^"]+"/g) || [])
ck('every <option> is either a blank placeholder or valued from the reply, never typed',
   TYPED_OPTIONS.length === 0, TYPED_OPTIONS.join(' | '))
ck('CONTROL: the component really does render options from the reply',
   /unit_bases \|\| \[\]\)\.map/.test(CODE) && /amount_signs \|\| \[\]\)\.map/.test(CODE)
   && /landing_targets \|\| \[\]\)\.map/.test(CODE) && /measures \|\| \[\]\)\.map/.test(CODE))
ck('NEGATIVE CONTROL: a typed option value would be caught by that scan',
   (('<option value="payout_negative">Negative</option>').match(/<option[^>]*\svalue="[^"]+"/g) || [])
     .length === 1)
ck('NEGATIVE CONTROL: a hand-typed sign option would be caught',
   ['payout_negative'].some(w => '<option value="payout_negative">'.includes(w)))

console.log('\n§B — the endpoint serves all three, from the declaration\'s own homes')
const block = ROUTER.slice(ROUTER.indexOf('"control_fields": list(rd.CONTROL_FIELDS)'))
  .slice(0, 1600)
ck('bindable_fields is served from rd.BINDABLE_FIELDS', /"bindable_fields": list\(rd\.BINDABLE_FIELDS\)/.test(block))
ck('unit_bases is served from rd.UNIT_BASES', /"unit_bases":[\s\S]{0,200}rd\.UNIT_BASES/.test(block))
ck('amount_signs is served from rd.AMOUNT_SIGNS', /"amount_signs":[\s\S]{0,200}rd\.AMOUNT_SIGNS/.test(block))
ck('measures is served from rd.MEASURES', /"measures":[\s\S]{0,200}rd\.MEASURES/.test(block))
// and those homes are themselves dereferenced from the parser, never restated
ck('the declaration dereferences the parser rather than restating its vocabulary',
   /UNIT_BASES = _feed\.UNIT_BASES/.test(DECL) && /AMOUNT_SIGNS = _feed\.AMOUNT_SIGNS/.test(DECL)
   && /BINDABLE_FIELDS = tuple\(_feed\.COLUMN_SYNONYMS\)/.test(DECL)
   && /MEASURES = _feed\.MEASURES/.test(DECL))
ck('every reading field round-trips through the declaration row',
   /READING_FIELDS = \("column_bindings", "unit_basis", "amount_sign", "metric_columns"\)/.test(DECL))
ck('a wide export\'s measure columns are editable on the screen, not only in the database',
   /metric_columns/.test(CODE))

console.log('\n§C — one door, org-scoped, and an empty parse is not a green tick')
ck('the file is sent to the one upload door', /commcalc\/pos-report\/upload/.test(CODE))
ck('the post is org-scoped, from the client\'s own ORG_ID', /org_id=\$\{ORG_ID\}/.test(CODE)
   && /import \{[^}]*ORG_ID[^}]*\} from '@\/lib\/client'/.test(EDITOR))
ck('exactly one place in the screen sends a file',
   (CODE.match(/pos-report\/upload/g) || []).length === 1)
ck('the green tick is the BACKEND\'s `delivered`, not a row count read here',
   /landed\[r\.key\]\.delivered \? /.test(CODE) && !/rows_ingested[^\n]*> 0 \?/.test(CODE))
ck('what matched no declared category is SHOWN, never dropped',
   /unresolved_count/.test(CODE) && /\.unresolved \|\| \[\]/.test(CODE))
ck('a binding that names no column is reported by the backend, so the screen shows its warnings',
   /\.warnings \|\| \[\]/.test(CODE))
// The reader takes the container by SIGNATURE (§COMMCALC-07.7), so a file picker that refuses a
// PDF hides a container the platform can read — and the operator's only other door is email.
ck('the file picker offers every container the reader can take',
   /accept="[^"]*\.xlsx[^"]*"/.test(CODE) && /accept="[^"]*\.pdf[^"]*"/.test(CODE))
ck('NEGATIVE CONTROL: a tick computed on this screen would be caught',
   /rows_ingested[^\n]*> 0 \?/.test('x = landed.rows_ingested > 0 ? "ok" : "no"'))

console.log('\n§D — RULE TWO: no tenant\'s words are in the screen')
const FORBIDDEN = ['nda', '2da', 'ups domestic', 'mailbox', 'overnight', 'notary', 'luxelink',
                   'cellfonz', 'boost', 'logistics']
const spells = (text, word) =>
  new RegExp(`(?<![a-z0-9])${word.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}(?![a-z0-9])`)
    .test(text.toLowerCase())
for (const word of FORBIDDEN) ck(`the editor does not spell '${word}'`, !spells(EDITOR, word))
ck('CONTROL: the word scan finds a real mention and is not fooled by "upsert"',
   spells('a notary service', 'notary') && !spells('upsert', 'ups'))

console.log(`\n${pass} passed, ${fail} failed`)
if (fail) process.exit(1)
console.log('OK — the screen asks the backend what the choices are, and the backend asks the parser.')
