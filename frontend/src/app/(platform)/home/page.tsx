'use client'
// ── THE TILED LANDING PAGE (owner 2026-11-29, index §CORE-56) ────────────────────────────────────
//
// OWNER 2026-11-29: *"make the landing page of the app.metricspro.com as tiled instead of the
// modules on the left and data on teh right, the modules will stay on the left but priorty tiles
// will be displayed on the main page"*.
//
// One tile per MODULE this viewer has. The tile opens to the module's own pages, and leads with the
// module's dashboard where it has one. Which tiles appear is the viewer's own choice, made with the
// checkboxes beside the modules in the left bar — the same preference, read here.
//
// EVERY LIST ON THIS PAGE COMES FROM TWO PLACES AND NO OTHERS:
//   · `lib/viewer-modules.useViewerModules()` — which modules this viewer has, already through the
//     one gate every tiled surface shares (`lib/hub-gate.useHubGate`)
//   · `lib/landing-tiles.moduleTiles()` — which of them are on the landing right now
// The sidebar's checkboxes read the very same two things, so a checkbox and a tile cannot disagree.
//
// NOT THE REP LANDING. A confined employee and a store manager land on `/my` — a tiled page of
// their OWN things, declared by the server (`backend/app/core/rep_surface`, §CORE-33). That page
// answers "what are my things"; this one answers "which modules do I have". `rbac.homeFor` keeps
// sending a viewer with a declared landing to theirs, so this page changes nothing for them.
import Link from 'next/link'
import { useMemo } from 'react'
import HubTiles from '@/components/HubTiles'
import { useViewerModules } from '@/lib/viewer-modules'
import { useLandingPref } from '@/lib/ui-pref'
import { moduleTiles, moduleChoices, LANDING_PREF_DEFAULT } from '@/lib/landing-tiles'
import { useAuth } from '@/lib/auth-context'

export default function HomeLandingPage() {
  const { user } = useAuth()
  const mods = useViewerModules()
  const { pref, loaded, stored, saveError, save } = useLandingPref()

  const tiles = useMemo(() => moduleTiles(mods, pref), [mods, pref])
  const choices = useMemo(() => moduleChoices(mods, pref), [mods, pref])
  const hiddenCount = choices.filter(c => !c.shown).length
  const firstName = (user?.full_name || '').trim().split(/\s+/)[0]

  return (
    <div>
      <div style={{ marginBottom: 6, display: 'flex', alignItems: 'baseline', gap: 12, flexWrap: 'wrap' }}>
        <h1 style={{ fontSize: 22, fontWeight: 700, margin: 0 }}>
          {firstName ? `Welcome back, ${firstName}` : 'Your modules'}
        </h1>
        {hiddenCount > 0 && (
          <span style={{ fontSize: 11, color: 'var(--text3)', border: '1px solid var(--border)',
            borderRadius: 10, padding: '1px 8px' }}>
            {hiddenCount} module{hiddenCount === 1 ? '' : 's'} hidden
          </span>
        )}
      </div>
      <p className="pg-note" style={{ color: 'var(--text2)', fontSize: 14, margin: '0 0 16px', lineHeight: 1.5 }}>
        Every module you can open, as a tile. Click a tile to see the pages inside; a tile with one
        page opens it directly. Use the checkboxes beside the modules in the left bar to choose which
        tiles appear here.
      </p>

      {/* A SAVE THAT DID NOT HAPPEN IS SAID OUT LOUD. The choice still applies for this visit — the
          preference is already in state — but a person must never be left believing it was kept.
          The server's own sentence is shown, not a rewrite of it (`setup-notice-hides-db-errors`). */}
      {saveError && (
        <div style={{ margin: '0 0 16px', padding: '10px 14px', borderRadius: 8,
          border: '1px solid var(--c-bg-f59e0b)', background: 'rgba(245,158,11,0.08)', fontSize: 13 }}>
          <strong style={{ color: 'var(--c-fg-b45309)' }}>Your choice is not being saved.</strong>{' '}
          <span style={{ color: 'var(--text2)' }}>{saveError} It applies on this screen for now.</span>
        </div>
      )}

      {!loaded && tiles.length === 0 ? (
        <div style={{ display: 'flex', justifyContent: 'center', padding: 60 }}><div className="spinner" /></div>
      ) : tiles.length === 0 && choices.length > 0 ? (
        // Every module turned off. The way back is ON this page, because the checkboxes are in a bar
        // that may itself be collapsed to icons — a page with no way out of its own empty state is
        // the dead end §CORE-54 was about.
        <div className="card" style={{ padding: 24, fontSize: 13.5, color: 'var(--text2)' }}>
          <div style={{ fontSize: 15, fontWeight: 700, marginBottom: 6, color: 'var(--text1, inherit)' }}>
            You have hidden every module tile
          </div>
          <p style={{ margin: '0 0 14px', lineHeight: 1.5 }}>
            Nothing is lost — every module is still in the left bar, and every page still opens.
            This page is empty only because all {choices.length} tiles are turned off.
          </p>
          <button className="btn" onClick={() => save({ ...pref, hidden_modules: [] })}>
            Show all module tiles
          </button>
        </div>
      ) : tiles.length === 0 ? (
        // No MODULE at all reached the gate. Honest about which question that answers: it is not a
        // preference, so offering "show all" here would be a button that does nothing.
        <div className="card" style={{ padding: 24, fontSize: 13.5, color: 'var(--text2)' }}>
          <div style={{ fontSize: 15, fontWeight: 700, marginBottom: 6, color: 'var(--text1, inherit)' }}>
            Nothing to show yet
          </div>
          <p style={{ margin: 0, lineHeight: 1.5 }}>
            No module is enabled for your role in this company, so there is no tile to draw. Ask your
            administrator if you believe you should see one — you can still{' '}
            <Link href="/account/password">change your password</Link>.
          </p>
        </div>
      ) : (
        <HubTiles groups={tiles} />
      )}

      {/* Before migration 1139 is applied there is nowhere to keep the choice. Said once, quietly,
          and only to someone who has actually made a choice — a default landing says nothing. */}
      {loaded && !stored && !saveError
        && JSON.stringify(pref) !== JSON.stringify(LANDING_PREF_DEFAULT) && (
        <p style={{ marginTop: 18, fontSize: 12, color: 'var(--text3)' }}>
          These choices are not saved yet — they will be kept once your company&apos;s database has
          been updated.
        </p>
      )}
    </div>
  )
}
