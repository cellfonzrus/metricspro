// Proof harness — THE UPLOAD CATALOG, grouped for one surface (owner 2026-12-03, index §COMMCALC-95).
//
// Like prove_report_kinds.mjs, this does NOT re-implement the logic: it transpiles the REAL
// src/app/(platform)/commcalc/_lib/uploadCatalog.ts (and the real uploadRoutes.ts it dereferences)
// with the project's own TypeScript compiler and drives them. `backend/harness_upload_catalog.py` is
// the DB-free proof of the backend half; this pins the one fact only the frontend holds — whether
// THIS page ships an upload control for a document, or it is taken somewhere else.
//
// THE DEFECT THIS LOCKS OUT: before `catalogGroups`, the Uploads page's list WAS its route tables, so
// a document with no route key was not rendered at all. §B asserts such a row becomes a link instead.
//
// Run:  node frontend/prove_upload_catalog.mjs      (no network, no DB, no browser, no React)

import { readFileSync, writeFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { dirname, join } from 'node:path'
import { createRequire } from 'node:module'

const HERE = dirname(fileURLToPath(import.meta.url))
const require_ = createRequire(import.meta.url)
const ts = require_('typescript')

let pass = 0, fail = 0
const ck = (label, cond, extra) => { if (cond) { pass++; console.log(`  ok  ${label}`) } else { fail++; console.error(`  XX  ${label}${extra !== undefined ? '  — ' + JSON.stringify(extra).slice(0, 300) : ''}`) } }
const must = (cond, msg) => { if (!cond) { console.error(`FATAL: ${msg}`); process.exit(2) } }

const dir = mkdtempSync(join(tmpdir(), 'uploadcatalog-'))
async function loadModule(relPath, outName, rewrites = {}) {
  let src = readFileSync(join(HERE, relPath), 'utf8')
  src = src.replace(/^import\s[^\n]*from\s+'react'\s*$/m, '')
  src = src.replace(/^import\s[^\n]*from\s+'@\/lib\/client'\s*$/m, '')
  for (const [from, to] of Object.entries(rewrites)) src = src.replace(from, to)
  const js = ts.transpileModule(src, { compilerOptions: { target: ts.ScriptTarget.ES2020, module: ts.ModuleKind.ESNext } }).outputText
  const modPath = join(dir, outName)
  writeFileSync(modPath, js, 'utf8')
  return import(pathToFileURL(modPath).href)
}

const routes = await loadModule('src/app/(platform)/commcalc/_lib/uploadRoutes.ts', 'uploadRoutes.mjs')
const cat = await loadModule('src/app/(platform)/commcalc/_lib/uploadCatalog.ts', 'uploadCatalog.mjs',
  { "from './uploadRoutes'": "from './uploadRoutes.mjs'" })
const { catalogGroups, catalogRow, pageRouteIds, cadenceLine } = cat
for (const [n, f] of Object.entries({ catalogGroups, catalogRow, pageRouteIds, cadenceLine }))
  must(typeof f === 'function', `${n} did not export a function`)

// The documents as the BACKEND catalog carries them. Written as data, which is what the registry holds;
// no carrier, POS or distributor is named (RULE TWO — the house vocab guard scans this tree).
const DOCS = [
  { key: 'sales_imei_phone', label: 'Sales report with IMEI and phone number', required: true, cadence: 'daily',
    what_in_it: 'Every sale line with the device serial and the mobile number.', landing: 'sales',
    upload_types: ['daily_sales', 'sales'], upload_link: '/commcalc/upload/wizard', uploaded: true,
    last_uploaded_at: '2026-12-01T10:00:00Z' },
  { key: 'sales_by_invoice', label: 'Sales by invoice with tender types', required: false, cadence: 'monthly',
    what_in_it: 'One row per invoice, one amount column per tender type.', landing: 'invoice',
    upload_types: [], upload_link: '/onboarding/intake', uploaded: false, last_uploaded_at: null },
  { key: 'pos_sales_by_product', label: 'Sales by product', required: false, cadence: 'monthly',
    what_in_it: 'Accessory sales by department.', landing: 'custom_import',
    upload_types: [], upload_link: '/onboarding/intake', uploaded: false, last_uploaded_at: null },
  { key: 'vip_workbook', label: 'Distributor workbook', required: false, cadence: 'weekly',
    what_in_it: 'The distributor invoices, lines and devices sheets.', landing: 'module',
    upload_types: ['vip_workbook'], upload_link: '/commcalc/upload/wizard', uploaded: false, last_uploaded_at: null },
  { key: 'royalty_report', label: 'Franchise royalty report', required: true, cadence: 'monthly',
    what_in_it: 'What the franchisor billed.', landing: 'module',
    upload_types: [], upload_path: '/accounts/royalty', upload_link: '/accounts/royalty',
    uploaded: false, last_uploaded_at: null },
  // A kind this file has never heard of, with a route key that is not one of the page's: it must
  // still render, as a link — a registry row is DATA and may always name something new.
  { key: 'a_kind_shipped_later', label: 'Something registered after this code', required: false, cadence: 'monthly',
    upload_types: ['a_route_this_page_does_not_ship'], upload_link: '/commcalc/upload/wizard', what_in_it: null },
]
const WITHHELD = [
  { key: 'payment_detail', label: 'Processor payment detail', why: 'applies to carrier A — you declared carrier B' },
  { key: 'ma_commission', label: 'Marketplace commission details', why: 'applies to carrier C — you declared carrier B' },
]
// The custom-sheet labels the registry gave this tenant (the `custom_sheet_label` rows).
const SHEETS = ['Sales by Product']

console.log('A. the page controls what it ships a route for')
const g = catalogGroups(DOCS, WITHHELD, undefined, SHEETS)
const by = Object.fromEntries(g.rows.map(r => [r.key, r]))
ck('A1 every document is a row — none is dropped', g.rows.length === DOCS.length, g.rows.length)
ck('A2 a document whose route the page ships is a tile, naming the route',
  by.sales_imei_phone.how === 'tile' && ['daily_sales', 'sales'].includes(by.sales_imei_phone.route), by.sales_imei_phone)
ck('A3 a module route the page ships is a tile too', by.vip_workbook.how === 'tile' && by.vip_workbook.route === 'vip_workbook')
ck('A4 the route keys come from the REAL route tables, not a list in the catalog',
  pageRouteIds().includes('sales') && pageRouteIds().includes('vip_workbook')
  && pageRouteIds().length === Object.keys(routes.PERIOD_ROUTES).length + Object.keys(routes.MODULE_ROUTES).length
    + Object.keys(routes.LINK_ROUTES).length, pageRouteIds().length)
ck('A5 a document captured as a custom sheet has a control here too',
  by.pos_sales_by_product.how === 'sheet', by.pos_sales_by_product)
ck('A6 the sheet match is case- and space-insensitive against the registry label',
  catalogRow({ key: 'k', label: '  sales BY product ', upload_types: [], required: false }, pageRouteIds(), SHEETS).how === 'sheet')

console.log('B. a row with no control becomes a LINK, never a dropped row (the reported defect)')
ck('B1 the by-invoice export is a link to the page that takes it',
  by.sales_by_invoice.how === 'page' && by.sales_by_invoice.href === '/onboarding/intake', by.sales_by_invoice)
ck('B2 a document with its own page links there', by.royalty_report.how === 'page' && by.royalty_report.href === '/accounts/royalty')
ck('B3 a route key this page does not ship is still rendered, as a link',
  by.a_kind_shipped_later.how === 'page' && by.a_kind_shipped_later.href === '/commcalc/upload/wizard')
ck('B4 every row has a tile or an href — no dead end',
  g.rows.every(r => r.how !== 'page' || !!r.href), g.rows.filter(r => r.how === 'page' && !r.href).map(r => r.key))
ck('B5 here + elsewhere is exactly rows, with no overlap',
  g.here.length + g.elsewhere.length === g.rows.length
  && !g.here.some(h => g.elsewhere.some(e => e.key === h.key)))
ck('B6 the order is the backend\'s, never re-sorted here',
  g.rows.map(r => r.key).join(',') === DOCS.map(d => d.key).join(','))

console.log('C. what to do first, and what was withheld')
ck('C1 outstanding = required and never arrived',
  g.outstanding.map(r => r.key).join(',') === 'royalty_report', g.outstanding.map(r => r.key))
ck('C2 a required document that HAS arrived is not outstanding', !g.outstanding.some(r => r.key === 'sales_imei_phone'))
ck('C3 the withheld rows are carried through with their reasons',
  g.withheld.length === 2 && g.withheld.every(w => !!w.why), g.withheld)
ck('C4 withheld and offered never overlap',
  !g.withheld.some(w => g.rows.some(r => r.key === w.key)))
ck('C5 a malformed withheld row is dropped rather than rendered blank',
  catalogGroups(DOCS, [null, { label: 'no key' }, ...WITHHELD], undefined, SHEETS).withheld.length === 2)

console.log('D. honest on an empty or missing payload')
for (const [label, v] of [['null', null], ['undefined', undefined], ['empty', []]]) {
  const e = catalogGroups(v, v)
  ck(`D1 [${label}] no rows, no groups, no throw`,
    e.rows.length === 0 && e.here.length === 0 && e.elsewhere.length === 0 && e.outstanding.length === 0
    && e.withheld.length === 0)
}
ck('D2 a surface may pass its OWN control set, so neither keeps a copy of the other\'s',
  catalogRow(DOCS[0], ['sales'], []).route === 'sales'
  && catalogRow(DOCS[0], ['nothing_it_owns'], []).how === 'page')

console.log('E. the cadence line a listing row prints')
ck('E1 a document that has arrived says when',
  /Every day · last arrived /.test(cadenceLine(by.sales_imei_phone)), cadenceLine(by.sales_imei_phone))
ck('E2 one that never has says so, not a blank or an epoch date',
  cadenceLine(by.sales_by_invoice) === 'Every month · never uploaded', cadenceLine(by.sales_by_invoice))
ck('E3 a weekly document reads as a week', /Every week/.test(cadenceLine(by.vip_workbook)), cadenceLine(by.vip_workbook))
ck('E4 no cadence is "As needed", never "Every null"',
  cadenceLine({ key: 'x', label: 'x', required: false }) === 'As needed · never uploaded',
  cadenceLine({ key: 'x', label: 'x', required: false }))
ck('E5 an unparseable timestamp is printed as given, not as Invalid Date',
  !/Invalid Date/.test(cadenceLine({ key: 'x', label: 'x', required: false, cadence: 'monthly', last_uploaded_at: 'soon' })),
  cadenceLine({ key: 'x', label: 'x', required: false, cadence: 'monthly', last_uploaded_at: 'soon' }))

console.log(`\n${pass} ok, ${fail} failed`)
process.exit(fail ? 1 : 0)
