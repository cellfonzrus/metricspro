import Link from 'next/link'

// WHERE A TENANT DEFINES ITS GOAL TYPES — one answer, mounted on every surface that shows goals.
//
// Owner ask 2026-12-03 (Sanjot): *"need to let the user decide what goals are tehre rather than have
// them hard coded, add a page to define goals also unless it is already there m, then make it
// visible in taregts and coaching page"*.
//
// IT WAS ALREADY THERE, and that is the whole defect. The editor has existed since mig 1072 and the
// goals it defines have been targetable since mig 1074 — but it sits on the Closing screen and the
// search index called it "Cash Count Setup", which is what denomination counting is called. An owner
// looking for "where do I add a tablets goal" could not find it, and so believed goal types were
// hard-coded. They were not; the door was unmarked.
//
// ONE COMPONENT, not a link hand-written on each page: three pages each spelling their own href and
// their own sentence is three places to fix when the editor moves, and one of them would be missed.
// `GOAL_TYPES_HREF` is the single spelling of the address.
export const GOAL_TYPES_HREF = '/closing/count-config'

export default function GoalTypesLink({ note = '' }: { note?: string }) {
  return (
    <p className="pg-note" style={{ color: 'var(--text2)', fontSize: 13, margin: '6px 0 0' }}>
      {note || 'Goals are whatever your business declares — not a fixed list.'}{' '}
      <Link href={GOAL_TYPES_HREF} style={{ textDecoration: 'underline' }}>
        Define your goal types
      </Link>{' '}
      to add one (tablets, drop-offs, printing, anything you sell). Pick <em>Measured by</em> and we
      count it from your own sales feed, with nothing for a rep to type in.
    </p>
  )
}
