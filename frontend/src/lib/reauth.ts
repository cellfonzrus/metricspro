// ONE HOME for *"prove this human typed their password, just now, without disturbing their session"*.
//
// Index §CORE-93. Before this file the pattern existed ONCE, inlined in
// `auth-context.unlockClockPunch` (the kiosk manager override), and the operator console door needed
// the same thing. Two copies of a security primitive is the duplicate defect CLAUDE.md forbids — and
// the sort that drifts quietly, because the copy that forgets `persistSession: false` signs the
// person out of their own session and nobody notices until a user reports it.
//
// WHAT IT DOES, AND WHY EACH PART MATTERS
// ───────────────────────────────────────
//   · A THROWAWAY client, with `persistSession: false`, `autoRefreshToken: false` and a storage key
//     of its own. The caller's live session is never touched: without these the sign-in below
//     REPLACES the session in local storage, and proving your password would silently re-scope who
//     you are acting as.
//   · The token comes back to the caller to hand to the SERVER, which re-verifies it. The browser's
//     word that a password was right is worth nothing (security checklist item 3 — never trust the
//     frontend); the token is the part the server can check for itself.
//   · The throwaway client is signed out in a `finally`, so no refresh token for it survives.
//
// THE PASSWORD NEVER REACHES THIS PLATFORM'S OWN SERVER. It goes to the identity provider, over
// HTTPS, and what this application handles is the resulting token.
import { createClient } from '@supabase/supabase-js'

export type ProofToken = {
  /** The freshly minted access token, for the server to re-verify. */
  token: string
  /** Whose sign-in it is. The server checks this agrees with the caller — a token proves only its
   *  own human, and accepting somebody else's is an IDOR wearing a re-authentication's clothes. */
  email: string
}

/**
 * Re-authenticate `email` with `password` on a throwaway client and return the resulting token.
 *
 * `storageKey` must be unique per caller, so two proofs in flight cannot share storage.
 * Throws with a human sentence when the password is wrong — the caller shows it as-is.
 */
export async function mintProofToken(
  { email, password, storageKey }: { email: string; password: string; storageKey: string },
): Promise<ProofToken> {
  const mail = (email || '').trim()
  if (!mail) throw new Error('There is no email address on this account, so a password cannot be checked.')
  if (!password) throw new Error('Enter your password.')
  const tmp = createClient(
    process.env.NEXT_PUBLIC_SUPABASE_URL!,
    process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY!,
    { auth: { persistSession: false, autoRefreshToken: false, storageKey } },
  )
  try {
    const { data, error } = await tmp.auth.signInWithPassword({ email: mail, password })
    if (error || !data?.session?.access_token) {
      throw new Error(error?.message || 'That password did not work.')
    }
    return { token: data.session.access_token, email: mail }
  } finally {
    try { await tmp.auth.signOut() } catch { /* throwaway: nothing to clean up that matters */ }
  }
}
