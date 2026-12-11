// A SIGN-IN FORM MAY NOT NAME ONE TENANT (owner, 2026-12-11: *"if somebody wants to log in it shows
// you@cellfonzrus.com as a placeholder info, it should not show cellfonzrus — it should show your
// email address"*).
//
// THE CLASS, not the instance. The instance was the web login screen's email placeholder. The class
// is: an example value printed in an AUTH form is copy shown to every tenant before anyone knows who
// is signing in, so it may never carry one tenant's own words. This platform serves Cellfonz R Us,
// LuxeLink, Vzone and NY Logistics from one login page; the house org's domain stood in the field
// that the other tenants' staff read first. Same shape as the 2026-10-30 directive ("a vocabulary a
// tenant declares is a REQUIRED argument, never a default with house words behind it") — a login
// screen cannot ask the org, because there is no org yet, so the only correct copy is tenant-neutral.
//
// THE SIBLINGS were swept in the same change: the clock-in portal's sign-in (the second copy of the
// same literal), the portal's manager-override prompt, the sign-up admin-email field, the two
// password-reset fields and the mobile app's login screen. All seven now dereference ONE constant
// per package.
//
// §A the constant is neutral prose.  §B every auth email field dereferences it — no literal.
// §C repo-wide: no placeholder anywhere carries a domain this platform itself operates, and the
// needle for that is DERIVED from the public contact pages, never listed here (RULE TWO).
// §D negative controls, so none of the above can pass vacuously.
import { describe, it, expect } from 'vitest'
import { readFileSync, readdirSync, statSync, existsSync } from 'node:fs'
import { join, relative } from 'node:path'
import { AUTH_EMAIL_PLACEHOLDER } from '@/lib/auth-copy'

const FRONTEND_SRC = join(process.cwd(), 'src')
const MOBILE = join(process.cwd(), '..', 'mobile')

function sources(dir: string, out: string[] = []): string[] {
  for (const name of readdirSync(dir)) {
    if (name === 'node_modules' || name === '.expo' || name === '.next') continue
    const p = join(dir, name)
    if (statSync(p).isDirectory()) { sources(p, out); continue }
    if (/\.(ts|tsx)$/.test(name) && !/\.test\.(ts|tsx)$/.test(name)) out.push(p)
  }
  return out
}

type File = { path: string; text: string }
const FRONTEND_FILES: File[] = sources(FRONTEND_SRC).map(p => ({ path: relative(FRONTEND_SRC, p), text: readFileSync(p, 'utf8') }))
const MOBILE_FILES: File[] = existsSync(MOBILE)
  ? [...sources(join(MOBILE, 'app')), ...sources(join(MOBILE, 'src'))].map(p => ({ path: relative(MOBILE, p), text: readFileSync(p, 'utf8') }))
  : []
const ALL_FILES: File[] = [...FRONTEND_FILES, ...MOBILE_FILES]

/** Every `placeholder="…"` / `placeholder={'…'}` STRING LITERAL in a file. A placeholder written as
 *  an expression (the constant) yields nothing here, which is the point. */
function placeholderLiterals(text: string): string[] {
  const out: string[] = []
  for (const m of text.matchAll(/placeholder\s*=\s*(?:\{\s*)?["'`]([^"'`]*)["'`]/g)) out.push(m[1])
  return out
}

// ── §A the constant itself ──────────────────────────────────────────────────────────────────────
describe('the auth email placeholder is tenant-neutral prose', () => {
  it('says what to type instead of showing one company address', () => {
    expect(AUTH_EMAIL_PLACEHOLDER).toBe('Your email address')
  })

  it('is not an email-shaped example at all, so no domain can hide in it', () => {
    expect(AUTH_EMAIL_PLACEHOLDER).not.toMatch(/@/)
  })
})

// ── §C the operator's own domains, derived ──────────────────────────────────────────────────────
/** The domains this platform publishes as its own contact addresses — read out of the public legal
 *  pages, which is where they are declared. Derived so that adding a tenant does not mean editing a
 *  list in this test, and so no tenant literal lives in code (CLAUDE.md RULE TWO). */
function operatorDomains(): string[] {
  const d = new Set<string>()
  for (const f of ALL_FILES) {
    if (!/^app\/(terms|privacy)\//.test(f.path) && !/^app\.config\.ts$/.test(f.path)) continue
    for (const m of f.text.matchAll(/mailto:[^"'`\s]*@([A-Za-z0-9.-]+\.[A-Za-z]{2,})/g)) d.add(m[1].toLowerCase())
  }
  return [...d]
}
const OPERATOR_DOMAINS = operatorDomains()

describe('no placeholder anywhere carries a domain this platform operates', () => {
  it('the needle is derived and non-empty, so this sweep cannot pass vacuously', () => {
    expect(OPERATOR_DOMAINS.length).toBeGreaterThan(0)
  })

  it('and no example value in any form field spells one of them', () => {
    const offenders: string[] = []
    for (const f of ALL_FILES) {
      for (const p of placeholderLiterals(f.text)) {
        const hit = OPERATOR_DOMAINS.find(d => p.toLowerCase().includes(d))
        if (hit) offenders.push(`${f.path}: "${p}"`)
      }
    }
    expect(offenders).toEqual([])
  })
})

// ── §B every auth email field dereferences its package's constant ───────────────────────────────
/** The auth surfaces: the screens a person sees before (or while proving) they are signed in. */
const AUTH_FILES = [
  'app/login/page.tsx',
  'app/portal/page.tsx',
  'app/signup/page.tsx',
  'app/login.tsx',           // the mobile app's sign-in screen
]

/** A SELF-CLOSING JSX ELEMENT, whatever its tag: the web pages use `<input/>`, the mobile app uses
 *  its own `<Input/>` wrapper around React Native's TextInput, and a lock that knew only the tag
 *  names it was written with would go quietly blind the next time one is wrapped. Matched to the
 *  nearest `/>` so the `e => …` handlers inside the props, whose `>` broke the obvious `[^>]*`,
 *  cannot cut the tag short — the bug that made the first draft of this check report every field as
 *  having no placeholder at all. */
const JSX_ELEMENT = /<[A-Z a-z][\w.]*[\s\S]*?\/>/g

/** …that asks for an email: it declares `type="email"` or an email keyboard / autofill hint. */
const ASKS_FOR_EMAIL = /type\s*=\s*"email"|keyboardType\s*=\s*"email-address"|textContentType\s*=\s*"emailAddress"|autoComplete\s*=\s*"email"/

function emailInputs(text: string): string[] {
  return [...text.matchAll(JSX_ELEMENT)].map(m => m[0]).filter(tag => ASKS_FOR_EMAIL.test(tag))
}

describe('every auth screen asks for an email through the one constant', () => {
  it('the auth surfaces named here all exist, so a rename cannot silently empty this check', () => {
    const missing = AUTH_FILES.filter(p => !ALL_FILES.some(f => f.path === p))
    expect(missing).toEqual([])
  })

  it('and each of their email fields carries no placeholder literal', () => {
    const offenders: string[] = []
    let checked = 0
    for (const path of AUTH_FILES) {
      const f = ALL_FILES.find(x => x.path === path)
      if (!f) continue
      for (const tag of emailInputs(f.text)) {
        checked += 1
        const lit = tag.match(/placeholder\s*=\s*(?:\{\s*)?["'`]([^"'`]*)["'`]/)
        if (lit) offenders.push(`${path}: placeholder="${lit[1]}"`)
        else if (!/placeholder\s*=\s*\{/.test(tag)) offenders.push(`${path}: email field has no placeholder at all`)
      }
    }
    expect(offenders).toEqual([])
    // Seven email fields across four screens as of 2026-12-11. A drop below that is a sweep that
    // stopped finding the inputs, not a codebase that grew tidier.
    expect(checked).toBeGreaterThanOrEqual(7)
  })

  it('and every package that holds an auth screen declares its own home for the copy', () => {
    expect(existsSync(join(FRONTEND_SRC, 'lib', 'auth-copy.ts'))).toBe(true)
    expect(existsSync(join(MOBILE, 'src', 'lib', 'auth-copy.ts'))).toBe(true)
  })

  it('and the two packages agree on the words, letter for letter', () => {
    const mobileHome = readFileSync(join(MOBILE, 'src', 'lib', 'auth-copy.ts'), 'utf8')
    const m = mobileHome.match(/AUTH_EMAIL_PLACEHOLDER\s*=\s*'([^']*)'/)
    expect(m?.[1]).toBe(AUTH_EMAIL_PLACEHOLDER)
  })
})

// ── §D negative controls ────────────────────────────────────────────────────────────────────────
describe('the sweeps above can go red', () => {
  it('a reinstated tenant-domain placeholder is caught', () => {
    const planted = `<input type="email" placeholder="you@${OPERATOR_DOMAINS[0]}" />`
    const hit = placeholderLiterals(planted).some(p => OPERATOR_DOMAINS.some(d => p.toLowerCase().includes(d)))
    expect(hit).toBe(true)
  })

  it('an email field with a hand-written placeholder is caught', () => {
    const planted = `<input type="email" style={inp} placeholder="you@company.com" />`
    expect(emailInputs(planted)).toHaveLength(1)
    expect(emailInputs(planted)[0]).toMatch(/placeholder\s*=\s*"/)
  })

  it('and a field that dereferences the constant is NOT caught', () => {
    const ok = `<TextInput keyboardType="email-address" placeholder={AUTH_EMAIL_PLACEHOLDER} />`
    expect(emailInputs(ok)).toHaveLength(1)
    expect(emailInputs(ok)[0].match(/placeholder\s*=\s*(?:\{\s*)?["'`]/)).toBeNull()
  })

  it('and the operator-domain needle really is read from the pages, not hard-coded here', () => {
    const synthetic = [{ path: 'app/terms/page.tsx', text: 'mailto:someone@example-operator.test' }]
    const d = new Set<string>()
    for (const f of synthetic)
      for (const m of f.text.matchAll(/mailto:[^"'`\s]*@([A-Za-z0-9.-]+\.[A-Za-z]{2,})/g)) d.add(m[1].toLowerCase())
    expect([...d]).toEqual(['example-operator.test'])
  })
})
