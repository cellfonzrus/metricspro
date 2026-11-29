// ── "IS THE LEFT MODULE BAR AN ICON RAIL RIGHT NOW?" — ONE home (owner 2026-11-29, index §CORE-56) ─
//
// OWNER 2026-11-29: *"make the left module bar collapsible so when you click on the button it stays
// opened when you hover over it it opes and closes"*. Two controls over one appearance:
//
//   PIN   — a click. The menu stays open (or stays shut) until the next click. Persisted per user
//           (`lib/landing-tiles.LandingPref.sidebar_pinned`), so it is still what you left it next
//           time you sign in.
//   PEEK  — a hover. While the menu is NOT pinned open, pointing at it opens it and moving away
//           closes it, so the rail costs nothing to read from and nothing to leave.
//
// WHY A FUNCTION AND NOT `!pinned && !peek` AT THE CALL SITE. The third input is the one a call site
// forgets: a NARROW viewport never shows the rail at all. §CORE-25 is the whole reason — in the rail
// every group renders open, which on a phone is 182 unlabelled icons, and as a flex child with no
// height bound it stretched the page to 7,452px. The platform layout therefore opens the FULL,
// labelled menu over the page on a phone. Before this file the rail state was a plain `collapsed`
// boolean that the layout ignored only in `menuFrame` — so a viewer who collapsed the menu on a desk
// and then picked up a phone (or rotated one) got the rail's unlabelled icons back, because every
// `{!collapsed && …}` label in the sidebar still read the desk's answer. Asking ONE function means a
// call site cannot answer this with two of the three facts.
//
// PURE and import-free, so `frontend/prove_landing_tiles.mjs` drives the shipped code itself.
// Locked by `backend/harness_landing_tiles_lock.py`: the platform layout must DEREFERENCE this, and
// the three-input shape may not be re-derived anywhere.

/** Is the left module bar showing as the narrow ICON RAIL?
 *  @param pinned  the user's persisted click: true = keep the full menu open
 *  @param peek    the pointer is over the bar right now (hover opens an unpinned bar)
 *  @param narrow  the viewport is too narrow for a desk layout (`lib/viewport.useNarrowViewport`)
 */
export function sidebarRail(pinned: boolean, peek: boolean, narrow: boolean): boolean {
  if (narrow) return false   // §CORE-25 — a phone gets the full labelled menu, over the page
  return !pinned && !peek
}

/** Does a hover change anything? False while pinned — so the layout can skip the hover handlers
 *  entirely and a pinned menu never flickers under a passing pointer. */
export function peekApplies(pinned: boolean, narrow: boolean): boolean {
  return !narrow && !pinned
}
