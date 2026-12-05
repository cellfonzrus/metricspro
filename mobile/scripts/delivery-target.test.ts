import { describe, expect, it } from 'vitest'

// eslint-disable-next-line @typescript-eslint/no-var-requires
const mod = require('./delivery-target.js')
const { artifactUrl, submitBlockers, target, platforms, TARGETS } = mod as {
  artifactUrl: (buildLog: unknown, platform: string) => string
  submitBlockers: (
    easJson: unknown,
    platform: string,
    options?: { profile?: string; fileExists?: (path: string) => boolean },
  ) => string[]
  target: (platform: string) => {
    store: string
    artifactExtension: string
    submitRequires: string
    submitSecret: string | null
  }
  platforms: () => string[]
  TARGETS: Record<string, unknown>
}

// A real `eas build --wait` log, reduced to the lines that matter: progress above, the finished
// artifact URL at the bottom. Both platforms appear in it on purpose — an Android job that picked
// up an iOS URL would download the wrong binary and report success.
const LOG = [
  'Build details: https://expo.dev/accounts/cellfonzrus/projects/metricspro/builds/abc',
  'Build finished',
  'https://expo.dev/artifacts/eas/older-build.ipa',
  'https://expo.dev/artifacts/eas/jY2kqr9Zc8.aab',
  'https://expo.dev/artifacts/eas/3Kd8Zq1Pm2.ipa',
].join('\n')

describe('target — one declaration per store, never a default', () => {
  it('knows both platforms and what each ships', () => {
    expect(platforms().sort()).toEqual(['android', 'ios'])
    expect(target('android').artifactExtension).toBe('aab')
    expect(target('ios').artifactExtension).toBe('ipa')
  })

  it('names the store a person will look in', () => {
    expect(target('android').store).toBe('Play internal testing')
    expect(target('ios').store).toBe('TestFlight')
  })

  // Play has refused .apk for new apps since 2021; an apk here would mean build minutes spent on a
  // file the console will not accept.
  it('asks Android for an app bundle, not an apk', () => {
    expect(target('android').artifactExtension).not.toBe('apk')
  })

  // The §CORE-26.9 class: a platform nobody declared must not inherit the other one's vocabulary.
  it('refuses a platform it has not declared, rather than defaulting', () => {
    expect(() => target('web')).toThrow(/no delivery is declared/i)
    expect(() => target('')).toThrow(/no delivery is declared/i)
  })

  it('keeps Apple’s public id in eas.json and Google’s private key in a secret', () => {
    expect(TARGETS.ios).toMatchObject({ submitRequires: 'ascAppId', submitSecret: null })
    expect(TARGETS.android).toMatchObject({
      submitRequires: 'serviceAccountKeyPath',
      submitSecret: 'GOOGLE_PLAY_SERVICE_ACCOUNT_JSON',
    })
  })
})

describe('artifactUrl — the binary EAS actually made', () => {
  it('reads the bundle for the platform asked about', () => {
    expect(artifactUrl(LOG, 'android')).toBe('https://expo.dev/artifacts/eas/jY2kqr9Zc8.aab')
  })

  it('never hands one platform the other platform’s binary', () => {
    expect(artifactUrl(LOG, 'ios')).toBe('https://expo.dev/artifacts/eas/3Kd8Zq1Pm2.ipa')
  })

  it('takes the LAST url, because --wait logs progress above it', () => {
    const log = [
      'https://expo.dev/artifacts/eas/first.ipa',
      'https://expo.dev/artifacts/eas/second.ipa',
    ].join('\n')
    expect(artifactUrl(log, 'ios')).toBe('https://expo.dev/artifacts/eas/second.ipa')
  })

  // The defect an empty return would cause: curl downloads nothing, the step succeeds, and the
  // "bundle" a person downloads is zero bytes.
  it('throws when the log carries no bundle at all', () => {
    expect(() => artifactUrl('Build failed', 'android')).toThrow(/no \.aab artifact URL/)
    expect(() => artifactUrl('', 'ios')).toThrow(/no \.ipa artifact URL/)
    expect(() => artifactUrl(undefined, 'ios')).toThrow(/no \.ipa artifact URL/)
  })

  it('does not accept an ios log as an android build', () => {
    const iosOnly = 'https://expo.dev/artifacts/eas/only-this.ipa'
    expect(() => artifactUrl(iosOnly, 'android')).toThrow(/no \.aab artifact URL/)
  })

  // `.aab` must be the END of the URL, not a substring of a longer extension.
  it('does not match an extension that merely starts the same way', () => {
    expect(() => artifactUrl('https://expo.dev/artifacts/eas/x.aabc', 'android')).toThrow()
  })
})

describe('submitBlockers — what a store needs before an unattended submit can run', () => {
  const EAS = {
    submit: {
      production: {
        ios: { ascAppId: '6804841051' },
        android: { track: 'internal', serviceAccountKeyPath: './play-service-account.json' },
      },
    },
  }

  it('is empty for iOS, whose app id is public and lives in eas.json', () => {
    expect(submitBlockers(EAS, 'ios')).toEqual([])
  })

  it('is empty for Android once the key file is there', () => {
    expect(submitBlockers(EAS, 'android', { fileExists: () => true })).toEqual([])
  })

  // This is the iOS defect of 2026-10-31 (R6.17) caught on the other platform BEFORE the build
  // minutes were spent: a submit profile missing the field an unattended submit cannot run without.
  it('names the missing field when the submit profile does not declare it', () => {
    const noPath = { submit: { production: { android: { track: 'internal' } } } }
    const blockers = submitBlockers(noPath, 'android', { fileExists: () => true })
    expect(blockers).toHaveLength(1)
    expect(blockers[0]).toContain('serviceAccountKeyPath')
  })

  it('names the missing field for iOS too, from the same rule', () => {
    const noId = { submit: { production: { ios: {} } } }
    expect(submitBlockers(noId, 'ios')[0]).toContain('ascAppId')
  })

  // A path is only half the fact. The key itself is never committed, so "declared" and "present"
  // are two different questions and both have to be asked.
  it('says the key is absent, and names the secret that supplies it', () => {
    const blockers = submitBlockers(EAS, 'android', { fileExists: () => false })
    expect(blockers).toHaveLength(1)
    expect(blockers[0]).toContain('GOOGLE_PLAY_SERVICE_ACCOUNT_JSON')
    expect(blockers[0]).toContain('uploaded by hand')
  })

  it('treats a completely absent submit section as a blocker, not as readiness', () => {
    expect(submitBlockers({}, 'android', { fileExists: () => true })).toHaveLength(1)
    expect(submitBlockers(undefined, 'ios')).toHaveLength(1)
  })

  // Default-deny: with no predicate given, "is the key there" is answered no, because the
  // plausible-looking answer (yes) would let a doomed submit run.
  it('assumes the key is absent when nobody checked', () => {
    expect(submitBlockers(EAS, 'android')).toHaveLength(1)
  })

  it('reads the profile it is asked about', () => {
    const preview = {
      submit: { preview: { android: { serviceAccountKeyPath: './k.json' } }, production: {} },
    }
    expect(
      submitBlockers(preview, 'android', { profile: 'preview', fileExists: () => true }),
    ).toEqual([])
    expect(submitBlockers(preview, 'android', { fileExists: () => true })).toHaveLength(1)
  })
})
