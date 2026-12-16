import { api } from './client'

// ── DROP-OFF BARCODE RESCUE, on the phone (index §STOREOPS-12, §CORE-95) ─────────────────────────
//
// THE DUPLICATE CHECK, stated here because it is the whole design of this file: nothing new is
// built. The platform already answers every question this screen asks, through the four endpoints
// the web page at `/storeops/dropoff-barcode` calls, and this module is their native twin and
// nothing more — no second reader, no second shape, no endpoint of its own.
//
//   · the reference a photograph carries   → POST /storeops/dropoff-label/read   (writes nothing)
//   · the tenant's declared label types    → GET  …/profiles                     (read-only)
//   · a confirmed reference → a barcode    → POST …/barcode                      (+ the audit row)
//
// WHAT THIS MODULE DELIBERATELY DOES NOT HAVE. `…/scans` — the whole organisation's rescue record,
// every store — is not reachable from here, exactly as it is not granted to a rep on the web: the
// person at the counter rescues the package in front of them, and reading what every other store
// took in is a report. `…/profiles` POST/DELETE declare and retire a tenant's own paperwork, which
// is an admin act and stays on the web. Both are refused by the server for a confined employee
// anyway (`app/core/rep_surface.py`); their absence here is so the phone does not ASK for something
// it already knows will be refused.
//
// AND NOTHING HERE DECIDES ANYTHING ABOUT A REFERENCE. Which string is this package's reference is
// `storeops/dropoff_label.py`'s answer, read off the tenant's own declarations; whether it must be
// confirmed by a person is `confirm_required` on the reading. The phone renders that answer and
// never forms its own.

/** A reading, exactly as `storeops/dropoff_label.resolve_reading` shapes it. `source: 'barcode'` is
 *  a decoded, check-verified FACT; `source: 'text'` is a reading of printed characters a person must
 *  confirm; `null` means the platform could not read it and says so. */
export type Reading = {
  source: 'barcode' | 'text' | null
  reference: string | null
  label_name: string | null
  profile_id: string | null
  matched_declaration: boolean
  confirm_required: boolean
  /** Characters a camera can blur together (1/l/I, 0/O, 5/S), NAMED and never substituted. */
  ambiguous: { index: number; char: string; could_be: string[] }[]
  /** Characters re-read from a font glyph (a receipt printer's slashed Ø IS a zero), reported so the
   *  screen says "read Ø as 0" rather than showing a character nobody printed. */
  redrawn?: { index: number; printed: string; read_as: string }[]
  /** Other barcodes on the same paper that are NOT this package's reference — a drop-off receipt's
   *  own iShip id, for instance. Shown, never silently dropped (§STOREOPS-12.4). */
  other_codes?: string[]
  reason: string | null
}

export type ReadResponse = {
  reading: Reading
  barcode?: { best?: string | null; votes?: number; unavailable?: string }
  text_read?: boolean
  declared_label_types?: number
  blocker?: { reason?: string } | null
}

export type ProfilesResponse = {
  available?: boolean
  declared?: number
  profiles?: { id: string; label_name: string; reference_pattern: string }[]
  blocker?: { reason?: string } | null
  barcode_read_available?: boolean
  text_read_available?: boolean
}

export type BarcodeResponse = {
  reference: string
  /** The server's OWN rendering. The phone rasterises this; it never re-derives bar geometry, so a
   *  QR label needs no code here (the same promise `frontend/src/lib/export.tsx` makes). */
  svg: string
  symbology?: string
  verified_symbology?: boolean
  recorded_id?: string | null
  note?: string | null
  corrected?: boolean
}

const BASE = '/api/v1/storeops/dropoff-label'

/** The tenant's declared label types, and whether the two kinds of read are available to them. */
export function getProfiles() {
  return api.get<ProfilesResponse>(`${BASE}/profiles`)
}

/** One photo → what the reference appears to be, with its provenance. Writes nothing.
 *  A photo read can take a while (the bars are measured, and printed text may go to a vision
 *  model), so this one call is given longer than the client's 20s default. */
export function readLabel(image: string, ext: 'jpg' | 'png') {
  return api.post<ReadResponse>(`${BASE}/read`, { image, ext }, { timeoutMs: 60000 })
}

/** A reference a PERSON confirmed → a printable code, and the audit row naming who confirmed it.
 *  `reading` rides along so the row keeps BOTH what the platform read and what was accepted, which
 *  is what makes a wrong character traceable afterwards. */
export function makeBarcode(args: {
  reference: string
  reading?: Reading | null
  store_code?: string
  photo_name?: string
}) {
  return api.post<BarcodeResponse>(`${BASE}/barcode`, {
    reference: args.reference,
    reading: args.reading ?? undefined,
    store_code: args.store_code || undefined,
    photo_name: args.photo_name || undefined,
  })
}
