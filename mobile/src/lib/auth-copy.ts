// THE MOBILE APP'S HOME for auth form example copy — the sibling of frontend/src/lib/auth-copy.ts
// (owner, 2026-12-11: a sign-in field may not name one tenant; see that module for the reasoning).
//
// Two homes exist only because this is a separate npm package with its own bundler and no monorepo
// resolution against frontend/. The lock that owns this fact —
// frontend/src/lib/__tests__/auth-email-placeholder.test.ts — reads BOTH files and fails the build
// if the words diverge, so the copy cannot drift even though the declaration is written twice.
export const AUTH_EMAIL_PLACEHOLDER = 'Your email address'
