// ── WHAT THE BARCODE-RESCUE SCREEN SAYS TO WHOEVER IS HOLDING THE PACKAGE (index §STOREOPS-12) ───
//
// ONE HOME for two pieces of copy that both surfaces need and that were, until 2026-12-16, written
// out once — in the web page — while the phone had no screen at all. The moment the phone got one,
// the choice was "copy these sentences" or "dereference them", and a copy of a sentence is a future
// divergence the same way a copy of a rate is: the server's reason CODES are a contract, and two
// screens free to translate them differently will, the day one of them is edited.
//
// THE SPLIT, which is the part worth not re-deriving:
//   · `REASONS` translates a reason code the SERVER decided (`dropoff_label_api.unread_reason`) into
//     a sentence a store person can act on. The code is the fact and lives on the server; the
//     sentence is copy and lives here. Every branch ends with the thing that always works — type the
//     reference in by hand — because a screen that only explains is a dead end (§CORE-39).
//   · `PHOTO_STEPS` is what to do BEFORE the shutter, in the order a person would do it. Each step
//     names something they can do differently; none of them explains how the platform works, which
//     is not their job. They are only useful before the photograph is taken, so both surfaces put
//     them above the camera button and not in a manual nobody opens (owner 2026-11-20).
//
// WHY A SECOND FILE AND NOT AN IMPORT. `mobile/` is a separate npm package with no monorepo
// resolution, so it cannot import from `frontend/` — the same reason `lib/auth-copy.ts` exists in
// both (§CORE-77). The words are therefore MIRRORED, and
// `backend/harness_mobile_rep_surface_parity.py` asserts the two files agree string for string, so a
// sentence edited on one surface cannot quietly stay old on the other. Emphasis markup belongs to
// the surface that renders it, so these strings carry none.

/** A server reason code → the sentence shown to the person. An unknown code falls through to the
 *  server's own words, never to silence. */
export const REASONS: Record<string, string> = {
  no_label_types_declared:
    "The printed text could not be matched, because no label types have been set up for your company yet. Reading the barcode in the photo still works, and so does typing the reference in by hand — and there is a note further down about getting this set up.",
  no_reference_matched_a_declared_label_type:
    "Nothing on this photo matched the label types set up for your company.",
  nothing_readable:
    "Nothing readable on this photo — check it shows the barcode or the reference line.",
  text_read_did_not_run:
    "The barcode could not be read, and the printed-character read could not run on this photo — so this is not a problem with your photograph, and nothing on your side needs changing. The platform has recorded why. Type the reference in by hand to carry on.",
  photo_format_not_readable:
    "The barcode could not be read, and this photo is in a format the text reader cannot open — phones often save photos as HEIC. Type the reference in by hand to carry on, or set the camera to save photos as JPEG and take it again.",
  photo_too_large:
    "The barcode could not be read, and this photo is too large to read text from. Type the reference in by hand to carry on, or take the photo closer in so the file is smaller.",
  text_read_not_enabled:
    "The barcode could not be read, and reading the printed characters is not switched on for your company — so there is nothing wrong with your photograph. Type the reference in by hand to carry on.",
  text_read_limit_reached:
    "The barcode could not be read, and today's allowance for reading printed characters has been used up. Type the reference in by hand to carry on — photo reading works again later.",
  not_read_yet:
    "Not read — the batch ran out of time. Send this one again on its own.",
}

/** What to do before the shutter, in order. */
export const PHOTO_STEPS: string[] = [
  "Put the package on the counter with the label facing up, and smooth the label flat if it is creased or curled.",
  "Stand so the ceiling light is behind you, not bouncing off the label. Glare across the barcode is the most common reason a photo cannot be read.",
  "Hold the phone square to the label, not at an angle, and fill the frame with it. Both the barcode and the line of printed characters need to be in the shot.",
  "Tap the screen to focus, wait until it looks sharp, then take the photo. One package per photo is best — several labels laid out flat in one photo works too.",
  "Do every stranded package, then press Take photos of the labels and pick them all at once. Up to 25 in one go.",
  "On the next step, read each reference against the label before you print. A highlighted character is one a camera often gets wrong.",
]

/** The sentence for a reason the server gave. Unknown codes are passed through as they came, so a
 *  reason this bundle has never heard of still reaches the person instead of disappearing. */
export function reasonText(reason: string | null | undefined): string {
  const r = (reason || '').trim()
  if (!r) return ''
  return REASONS[r] || r
}
