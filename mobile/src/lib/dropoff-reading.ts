import type { Reading } from '@/api/dropoff'

// ── THE PURE HALF OF BARCODE RESCUE ON THE PHONE (index §STOREOPS-12, §CORE-96) ──────────────────
//
// Separated from the screen so CI can prove it without a device: this is where a wrong answer costs
// a store a package. Everything here is a rendering of the SERVER's answer; nothing here forms one.
// In particular this module contains NO look-alike table and NO pattern — which characters a camera
// confuses, and which string is this package's reference, are `storeops/dropoff_label.py`'s answers,
// read off the tenant's own declarations. A second opinion on either would be the browser-side gate
// §STOREOPS-12 exists to kill.

/**
 * The positions in the reference the SERVER marked as confusable, as a set the screen can ask per
 * character.
 *
 * Marked, never substituted: choosing between `0` and `O` is guessing at somebody's reference, and
 * the one thing worse than an unreadable barcode is a readable one pointing at the wrong record.
 * A reading that is missing or arrives in an unexpected shape marks nothing rather than throwing —
 * a screen at a counter must not go blank over a payload field.
 */
export function ambiguousIndexes(reading: Reading | null | undefined): Set<number> {
  const out = new Set<number>()
  const marks = reading?.ambiguous
  if (!Array.isArray(marks)) return out
  for (const m of marks) {
    const i = (m as { index?: unknown })?.index
    if (typeof i === 'number' && Number.isInteger(i) && i >= 0) out.add(i)
  }
  return out
}

/**
 * One line saying where this reading came from and whether a person has to check it.
 *
 * ★ KEYED ON `confirm_required`, NOT ON `source` — the §STOREOPS-12.4 lesson. "The bars checked out"
 * and "this is the reference" are two different facts: a drop-off receipt carries its OWN barcode
 * beside the printed return reference, and a screen that trusted `source === 'barcode'` presented
 * that receipt's iShip id with full confidence. The server already answers the second question
 * (against the tenant's declared label types) and puts the answer in `confirm_required`.
 */
export function provenanceLine(reading: Reading | null | undefined): string {
  if (!reading || !reading.reference) {
    return 'The platform could not read a reference from this photo. Type it in from the label to carry on.'
  }
  const named = reading.label_name ? ` It matches your ${reading.label_name} labels.` : ''
  const how = reading.source === 'barcode'
    ? 'Read from the barcode in the photo, which carries its own check.'
    : 'Read from the printed characters on the label.'
  if (!reading.confirm_required) return `${how}${named}`
  return `${how}${named} Check it against the label before you print.`
}

/** The server's own ceiling, kept here too so a person sees the refusal before an audit row is
 *  written rather than as an API error afterwards. */
const MAX_REFERENCE = 64

/**
 * Why this reference cannot be printed, or `null` when it can.
 *
 * The first two mirror `dropoff_label_api.make_barcode`'s refusals exactly. The third is the
 * phone's own, and it is about the phone: a keyboard adds a space after a word, and a reference
 * carrying one scans as a different string entirely.
 */
export function printableRefusal(reference: string): string | null {
  const ref = (reference || '').trim()
  if (!ref) return 'Type the reference printed on the label.'
  if (ref.length > MAX_REFERENCE) return 'That reference is too long to print as one barcode.'
  if (/\s/.test(ref)) return 'That reference has a space in it. The label has none — remove it before printing.'
  return null
}

function escapeHtml(s: string): string {
  return s.replace(/[&<>"']/g, (c) =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c] as string)
}

/**
 * The page handed to the printer: the server's SVG and the reference in words beneath it.
 *
 * THE SVG IS EMBEDDED AS IT CAME. Nothing here re-derives bar geometry, which is why a label type a
 * tenant declared as a QR needs no code on this screen — the same promise `frontend/src/lib/export`
 * keeps on the web. The reference is ESCAPED: it is a value a person typed, and a value a person
 * typed is never markup.
 */
export function printHtml(reference: string, svg: string): string {
  const ref = escapeHtml((reference || '').trim())
  return `<!DOCTYPE html><html><head><meta charset="utf-8">
<style>
  @page { margin: 10mm; }
  body { font-family: -apple-system, system-ui, sans-serif; text-align: center; }
  .code { margin: 0 auto; }
  .ref { font-family: monospace; font-size: 20pt; font-weight: 700; letter-spacing: 2px; margin-top: 8mm; }
  .note { font-size: 9pt; color: #555; margin-top: 4mm; }
</style></head><body>
<div class="code">${svg}</div>
<div class="ref">${ref}</div>
<div class="note">Stick this over the label that would not scan, then scan it to consolidate the package.</div>
</body></html>`
}
