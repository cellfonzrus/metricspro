// THE ONE HOME for the words an AUTH form uses as an example value (owner, 2026-12-11: the login
// screen's email field showed *"you@cellfonzrus.com"*; *"it should not show cellfonzrus — it should
// show your email address"*).
//
// WHY IT IS A CONSTANT AND NOT A DECLARATION. Everywhere else in this platform a tenant's own
// vocabulary is a REQUIRED argument read from that org's declarations (owner directive 2026-10-30).
// A sign-in screen is the one surface that CANNOT ask: nobody has identified themselves yet, so
// there is no org to ask, and the field is read by Cellfonz R Us, LuxeLink, Vzone and NY Logistics
// staff alike. The only correct copy is therefore tenant-neutral — and a house-flavoured example is
// exactly the "default that is really one tenant's vocabulary" that directive bans.
//
// It is prose rather than a neutral specimen address ("you@company.com") on purpose: a label is the
// same in every locale and in every tenant, and it cannot grow a domain later.
//
// Locked by src/lib/__tests__/auth-email-placeholder.test.ts, which fails the build if an auth
// screen stops dereferencing this, if a second copy appears, or if any form field anywhere spells a
// domain this platform operates. The mobile app is a separate npm package and cannot import this
// module; it keeps mobile/src/lib/auth-copy.ts, and the same lock asserts the two agree letter for
// letter.
// Only the EMAIL field lives here, deliberately. The password fields show a bullet mask on the web
// and the word "Password" in the app — two different decisions, neither of them a tenant's words,
// and a registry written without wiring its callers is the failure this repo has already had three
// times (§19.18). When those two are reconciled, they belong here; until then they do not.
export const AUTH_EMAIL_PLACEHOLDER = 'Your email address'
