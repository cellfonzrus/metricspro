// THE UPLOAD CATALOG, GROUPED FOR ONE SURFACE — pure (owner 2026-12-03, index §COMMCALC-96).
//
// Owner, verbatim: *"mention clearly what reports need to be uploaded so the user know what they
// have to do … the onboarding link is a great tool to upload but onboarding means first time and the
// user will forget what to do the next time, so it has to be built as Intuitive so the user knows
// what files to be uploaded for which carrier, once the carrier is selected at the begins of setting
// the tent the other uploads should be hidden automatically with an option to inside"*.
//
// WHAT THIS FILE IS, and what it deliberately is NOT. The LIST of documents a tenant uploads is the
// backend's one answer (`setup_documents.catalog` on GET /commcalc/setup-documents — the same rows
// the setup wizard and the super-admin board read). This file adds the ONE fact only the frontend
// holds: whether THIS page ships an upload control for a document, which is decided by the route
// tables in ./uploadRoutes.ts and by nothing else. No list of documents, kinds, carriers or tables
// lives here, and no vendor is named (RULE TWO).
//
// WHY A ROW MAY HAVE NO CONTROL, said once so nobody "fixes" it by dropping the row. Some reports do
// not arrive as a single file posted to a capture: the by-invoice sales export has to have its TENDER
// COLUMNS declared before it can land, so it is taken by the guided intake. Before this function, a
// document like that appeared in none of the Uploads page's route tables and the page simply did not
// render it — measured live 2026-12-03: 8 / 8 / 6 / 1 documents per tenant that the page could not
// reach, while the wizard lists only the REQUIRED ones, so an optional one was reachable from no
// surface at all. A row with no control here therefore becomes a LINK to the page that takes it
// (`upload_link`, always a real page — backend `setup_documents.upload_link`), never a dropped row.
import { PERIOD_ROUTES, MODULE_ROUTES, LINK_ROUTES } from './uploadRoutes'

/** One document as the backend's catalog carries it (setup_documents.document_status). Deliberately
 *  open: a kind this file has never heard of must still render. */
export type CatalogDoc = {
  key: string; label: string; what_in_it?: string | null; source_hint?: string | null
  required: boolean; cadence?: string | null; landing?: string | null
  upload_types?: string[]; upload_path?: string | null; upload_link?: string | null
  download_url?: string | null; download_steps?: string | null
  uploaded?: boolean; last_uploaded_at?: string | null; state?: string | null
  carriers?: string[]
}
export type WithheldDoc = { key: string; label: string; why: string }

/** How a document is uploaded FROM THIS PAGE. `tile` = a file control the page ships for one of the
 *  document's own route keys; `sheet` = the self-serve custom-import sheet; `page` = elsewhere, and
 *  `href` says where. */
export type CatalogHow = 'tile' | 'sheet' | 'page'
export type CatalogRow = CatalogDoc & { how: CatalogHow; route: string | null; href: string | null }

/** Every route key this page ships a file control for — read from the route tables, never listed. */
export function pageRouteIds(): string[] {
  return [...Object.keys(PERIOD_ROUTES), ...Object.keys(MODULE_ROUTES), ...Object.keys(LINK_ROUTES)]
}

/**
 * ONE document → how this page offers it. `routeIds` defaults to the page's own tables; a surface
 * with a different set of controls (the wizard) passes its own, so neither keeps a copy of the other's.
 *
 * `sheetLabels` are the custom-sheet labels the registry gave this tenant (`kinds.forSurface('upload')`
 * rows with a `custom_sheet_label`): a document captured that way has no route key but DOES have a
 * control here. A document with neither is a link.
 */
export function catalogRow(doc: CatalogDoc, routeIds: string[], sheetLabels: string[] = []): CatalogRow {
  const route = (doc.upload_types || []).find(u => routeIds.includes(u)) || null
  if (route) return { ...doc, how: 'tile', route, href: null }
  const sheet = sheetLabels.some(l => (l || '').trim().toLowerCase() === (doc.label || '').trim().toLowerCase())
  if (sheet) return { ...doc, how: 'sheet', route: null, href: null }
  return { ...doc, how: 'page', route: null, href: doc.upload_link || null }
}

export type CatalogGroups = {
  /** Every applicable document, in the registry's own order, each saying how it is uploaded. */
  rows: CatalogRow[]
  /** The ones this page controls directly (a tile or a custom sheet) — what the tiles below are. */
  here: CatalogRow[]
  /** The ones taken somewhere else, with the link that takes them. These were the dropped rows. */
  elsewhere: CatalogRow[]
  /** The ones the platform marks required and that have never arrived — what to do first. */
  outstanding: CatalogRow[]
  /** Hidden by the tenant's own declaration, each with the reason (the "option to unhide" group). */
  withheld: WithheldDoc[]
}

/**
 * THE grouping every listing surface renders. Pure, and proved against the real module by
 * frontend/prove_upload_catalog.mjs; `backend/harness_upload_catalog.py` §E fails the build if a
 * page stops asking it.
 */
export function catalogGroups(docs: CatalogDoc[] | null | undefined, withheld: WithheldDoc[] | null | undefined,
                              routeIds?: string[], sheetLabels: string[] = []): CatalogGroups {
  const ids = routeIds && routeIds.length ? routeIds : pageRouteIds()
  const rows = (docs || []).map(d => catalogRow(d, ids, sheetLabels))
  return {
    rows,
    here: rows.filter(r => r.how !== 'page'),
    elsewhere: rows.filter(r => r.how === 'page'),
    outstanding: rows.filter(r => r.required && !r.uploaded),
    withheld: (withheld || []).filter(w => !!w && !!w.key),
  }
}

/** The backend's cadence words (setup_documents.CADENCES) in the words a person reads. A cadence this
 *  map has not been taught is printed as given rather than mangled — never "Every dai day". */
const EVERY: Record<string, string> = { daily: 'Every day', weekly: 'Every week', monthly: 'Every month' }

/** The one-line "how often, and when it last arrived" a listing row prints. No date maths in a page. */
export function cadenceLine(row: CatalogRow): string {
  const every = row.cadence ? (EVERY[row.cadence] || `Every ${row.cadence}`) : 'As needed'
  if (!row.last_uploaded_at) return `${every} · never uploaded`
  const d = new Date(row.last_uploaded_at)
  const when = isNaN(d.getTime()) ? row.last_uploaded_at
    : d.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' })
  return `${every} · last arrived ${when}`
}
