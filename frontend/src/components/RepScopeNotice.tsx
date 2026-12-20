'use client'

/**
 * THE ONE RENDERER for "which person this report's rep filter actually reached" — index
 * §COMMCALC-137.
 *
 * OWNER REPORT 2026-12-20: *"wht cant we see rosa amata accesspry sales in luxelinlk"*. Measured on
 * production: a rep filter compared the pick LETTER-FOR-LETTER while the options come from the
 * ROSTER and the rows carry whatever the till wrote — not one of LuxeLink's 49 active roster names
 * equals a December feed spelling. So the report was empty under a productive person's own name, and
 * an empty report under somebody's name reads as "they sold nothing".
 *
 * The server now resolves the pick to a PERSON and publishes `meta.scope`. This component renders
 * that shape and nothing else: it BRANCHES ON A FACT (`rep_unmatched`) rather than parsing a
 * sentence, and it prints the server's own wording rather than composing a second one — the same
 * discipline as §CORE-103's single `REP_UNMATCHED_HINT`. A second copy of this sentence in a page is
 * a second thing to update when the merge screen is renamed.
 */
export type RepScope = {
  rep: string | null
  matched_as?: string[]
  rep_unmatched?: boolean
  note?: string | null
}

export function RepScopeNotice({ scope }: { scope?: RepScope | null }) {
  if (!scope || !scope.rep) return null

  // THE STATE THAT WAS SILENT. Not an error: the report cannot tell a missing till login from a
  // quiet month, so it states the fact and names the screen that settles it.
  if (scope.rep_unmatched) {
    return (
      <div className="card" style={{ marginBottom: 14, borderLeft: '4px solid var(--amber)', fontSize: 12.5 }}>
        <div style={{ fontWeight: 700, marginBottom: 4 }}>
          ⚠ Nothing in this report is filed under “{scope.rep}”
        </div>
        <div style={{ color: 'var(--text2)' }}>
          {scope.note || ''}{' '}
          <a href="/commcalc/targets/rep-map" style={{ textDecoration: 'underline' }}>
            Open Merge duplicate reps
          </a>
        </div>
      </div>
    )
  }

  // AND THE AUDITABLE HALF: a reader who ticked a roster name and sees rows filed under the till's
  // spelling can see why those rows are theirs.
  const also = (scope.matched_as || []).filter(n => n && n !== scope.rep)
  if (!also.length) return null
  return (
    <div style={{ color: 'var(--text3)', fontSize: 12, marginBottom: 10 }}>
      Showing rows the till files under {also.map(n => `“${n}”`).join(', ')} — the same person as “{scope.rep}”.
    </div>
  )
}
