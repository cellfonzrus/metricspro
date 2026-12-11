// WHAT A PERSON ACTUALLY SEES in the email field of the real sign-in screen (owner, 2026-12-11:
// *"if somebody wants to log in it shows you@cellfonzrus.com as a placeholder info, it should not
// show cellfonzrus — it should show your email address"*).
//
// The sibling source-sweep (lib/__tests__/auth-email-placeholder.test.ts) proves no file CARRIES a
// tenant-named example and that every auth field dereferences the one constant. It cannot prove the
// field renders at all. This renders the REAL page — only `next/navigation` and the auth context are
// faked, and only to say "nobody is signed in yet" — and reads the placeholder out of the DOM, which
// is the thing the owner was looking at.
//
// It asserts the words AND, separately, that nothing resembling a company address is in the field,
// so the test still fails if the copy is changed to a different tenant's domain.
import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import { AUTH_EMAIL_PLACEHOLDER } from '@/lib/auth-copy'

vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
  usePathname: () => '/login',
  useSearchParams: () => new URLSearchParams(''),
}))

// Nobody is signed in: the state in which the sign-in form is the page.
vi.mock('@/lib/auth-context', () => ({
  useAuth: () => ({
    session: null, permissions: {}, loading: false, provisioned: false, active: false, user: null,
    signOut: vi.fn(), tenants: [], needsTenantChoice: false, switchTenant: vi.fn(),
    pendingConnections: [], connectTenant: vi.fn(), disableAndSwitch: vi.fn(), dismissPending: vi.fn(),
    needs2fa: false, twofa: null, startTwoFactor: vi.fn(), verifyTwoFactor: vi.fn(), tenant: null,
  }),
}))

import LoginPage from '../page'

describe('the sign-in screen', () => {
  it('invites any tenant to type their email, naming no company', () => {
    render(<LoginPage />)
    const field = screen.getByPlaceholderText(AUTH_EMAIL_PLACEHOLDER)
    expect(field).toBeTruthy()
    expect((field as HTMLInputElement).type).toBe('email')
  })

  it('and prints no example address in that field', () => {
    render(<LoginPage />)
    const field = document.querySelector('input[type="email"]') as HTMLInputElement | null
    expect(field).not.toBeNull()
    // An "@" here is an example address, and an example address on a shared login page belongs to
    // somebody — which is how the house org's domain came to greet every other tenant's staff.
    expect(field!.placeholder).not.toMatch(/@/)
    expect(field!.placeholder).toBe(AUTH_EMAIL_PLACEHOLDER)
  })
})
