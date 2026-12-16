'use client'
// THE OPERATOR CONSOLE'S OWN DOOR — index §CORE-93.
//
// OWNER DIRECTIVE 2026-12-16: "a super admin dashboard with its own login rather than a part of main
// functioning platform and a link from there to log in to whichever tenant is required".
//
// The console shell (owner directive 2026-09-05) already replaces the tenant chrome entirely. This is
// the half it never had: being signed into the company application does not open it. The operator
// proves their password HERE, the server re-verifies that proof, and the sign-in is recorded.
//
// ★ THE PASSWORD NEVER REACHES THIS PLATFORM'S SERVER ★ `mintProofToken` (the one home, shared with
// the kiosk manager override) proves it against the identity provider on a throwaway client, so the
// operator's live session is untouched and what this application handles is a token the SERVER can
// check for itself — never the browser's word that a password was right.
//
// ★ THE WAY OUT IS ALWAYS ON SCREEN ★ A console that dead-ends its only operator is an outage. The
// link back to the tenant application is always rendered, and the Policy screen — which is where this
// requirement is turned OFF — is exempt from the requirement server-side, so it can be reached from
// here in every state.
import { useState } from 'react'
import Link from 'next/link'
import { useAuth } from '@/lib/auth-context'
import { mintProofToken } from '@/lib/reauth'
import { consoleSignIn, OPS, type ConsoleSession } from '@/lib/operator'

export default function ConsoleDoor(
  { session, onOpened }: { session: ConsoleSession; onOpened: (s: ConsoleSession) => void },
) {
  const { user } = useAuth()
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')

  const email = (user?.email || '').trim()

  async function openDoor(e: React.FormEvent) {
    e.preventDefault()
    if (busy) return
    setBusy(true)
    setErr('')
    try {
      // Prove the password against the identity provider, then hand the server the resulting token.
      const proof = await mintProofToken({ email, password, storageKey: 'mp-operator-console-door' })
      const res = await consoleSignIn(proof.token, session.session_minutes)
      setPassword('')   // never kept a moment longer than the request it was needed for
      onOpened(res.session)
    } catch (e: unknown) {
      setErr((e as Error)?.message || 'That password did not work.')
      setPassword('')
    } finally {
      setBusy(false)
    }
  }

  // Each refused state has its own sentence, server-side: "expired" and "never signed in" ask the
  // person for different things, so the server's own wording is shown rather than one covering line.
  const why = session.verdict?.message || ''

  return (
    <div style={{ minHeight: '100vh', background: OPS.bg, color: OPS.text, display: 'flex',
      alignItems: 'center', justifyContent: 'center', padding: 24, fontSize: 14 }}>
      <div style={{ width: '100%', maxWidth: 420 }}>
        <div style={{ textAlign: 'center', marginBottom: 22 }}>
          <div style={{ fontSize: 34, marginBottom: 10 }}>🛰️</div>
          <strong style={{ color: OPS.accent, fontSize: 11.5, letterSpacing: '0.09em' }}>
            PLATFORM OPERATOR
          </strong>
          <h1 style={{ fontSize: 19, margin: '8px 0 10px', color: OPS.text }}>
            This console has a sign-in of its own
          </h1>
          <p style={{ color: OPS.text2, fontSize: 13.5, lineHeight: 1.65, margin: 0 }}>
            {why || 'Confirm your password to open the platform operator console. Being signed into '
              + 'the company application is not enough to open it.'}
          </p>
        </div>

        <form onSubmit={openDoor} style={{ background: OPS.panel, border: `1px solid ${OPS.border}`,
          borderRadius: 10, padding: 18 }}>
          <label htmlFor="operator-console-email" style={labelStyle}>Signed in as</label>
          <input id="operator-console-email" type="email" value={email} readOnly disabled
            autoComplete="username"
            style={{ ...inputStyle, color: OPS.text2, background: OPS.panelSoft }} />

          <label htmlFor="operator-console-password" style={{ ...labelStyle, marginTop: 14 }}>
            Your password
          </label>
          <input id="operator-console-password" type="password" value={password} autoFocus
            onChange={ev => setPassword(ev.target.value)}
            autoComplete="current-password" disabled={busy}
            placeholder="Confirm your password"
            style={inputStyle} />

          {err ? (
            <p role="alert" style={{ color: 'var(--red)', fontSize: 12.5, lineHeight: 1.55,
              margin: '12px 0 0' }}>{err}</p>
          ) : null}

          <button type="submit" disabled={busy || !password}
            style={{ width: '100%', marginTop: 16, padding: '10px 14px', borderRadius: 8,
              border: `1px solid ${OPS.accent}`, background: busy ? OPS.panelSoft : OPS.accentSoft,
              color: OPS.accent, fontSize: 13.5, fontWeight: 600,
              cursor: busy || !password ? 'not-allowed' : 'pointer', opacity: !password ? 0.6 : 1 }}>
            {busy ? 'Opening the console…' : 'Open the operator console'}
          </button>

          <p style={{ color: OPS.text3, fontSize: 11.5, lineHeight: 1.6, margin: '14px 0 0' }}>
            This sign-in lasts {session.session_minutes} minutes and is recorded against your own
            account. It does not sign you out of the company application.
          </p>
        </form>

        {/* ★ THE WAY OUT, ALWAYS ★ Both of them: back to the tenant application, and through to the
            screen where this requirement is turned off again. The second is what makes turning it on
            reversible — the server exempts the policy endpoint for the same reason. */}
        <div style={{ textAlign: 'center', marginTop: 18, display: 'flex', gap: 16,
          justifyContent: 'center', flexWrap: 'wrap' }}>
          <Link href="/commcalc" style={{ color: OPS.text2, fontSize: 12.5 }}>
            ← Back to the company application
          </Link>
          <Link href="/operator/operators" style={{ color: OPS.text3, fontSize: 12.5 }}>
            Operators &amp; policy
          </Link>
        </div>
      </div>
    </div>
  )
}

const labelStyle: React.CSSProperties = {
  display: 'block', fontSize: 11.5, letterSpacing: '0.04em', textTransform: 'uppercase',
  color: OPS.text3, marginBottom: 6,
}

const inputStyle: React.CSSProperties = {
  width: '100%', padding: '9px 11px', borderRadius: 7, fontSize: 13.5,
  border: `1px solid ${OPS.border}`, background: OPS.panelSoft, color: OPS.text,
}
