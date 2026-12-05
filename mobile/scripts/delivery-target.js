// ── WHERE A BUILT BINARY LANDS, AND WHAT A STORE NEEDS BEFORE IT CAN BE SENT — ONE HOME ─────────
//
// The sibling of scripts/delivery-env.js. That module owns what a bundle CARRIES; this one owns
// what happens to the binary once EAS has made it: which file EAS produced, where it can be
// fetched from, which store it goes to, and what must be in place before a NON-INTERACTIVE
// `eas submit` can run unattended.
//
// WHY IT EXISTS (index §CORE-26.9). The build button (§CORE-26.8) was written for iOS and the
// Android half was never finished, in three places that are all one fact wearing three hats:
//
//   1. `mobile/eas.json` submit.production.android carried only `track: internal`. That is exactly
//      the shape that broke iOS: the fourth build SUCCEEDED and then died at `eas submit` with
//      "Set ascAppId in the submit profile" (§CORE-26.8, harness R6.17), because an INTERACTIVE
//      submit from somebody's Mac never has to write that field down, so it stayed missing until
//      an unattended one needed it. Android's missing field is `serviceAccountKeyPath`, and it
//      would have failed the same way, for the same reason, one press later.
//   2. The .aab had no way of reaching a person. Google requires the FIRST release of an app to be
//      uploaded by hand through the Play Console before its API will accept one, so a pipeline that
//      can only submit through the API cannot ship the first release at all.
//   3. The step that reads the artifact URL out of the build log grepped for `\.ipa` inline in
//      YAML. Adding `\.aab` beside it would have been the second copy the house rules forbid.
//
// THE CLASS: "what does platform X need from us before a binary can leave" was answered inside one
// platform's step. One home, both platforms, dereferenced — never copied.
//
// Pure string and object work on purpose: no network, no Expo, no EAS, no Mac, no filesystem. The
// one fact that must come from the filesystem — does the service-account key exist in this
// checkout — is passed IN as a predicate, so the rule is provable in CI on any machine.
// Proved by scripts/delivery-target.test.ts; locked by backend/harness_running_bundle_lock.py §R10.

/**
 * The two stores this app ships to, and everything that differs between them.
 *
 * `artifactExtension` is what EAS names the file it built: an .ipa goes to Apple, and Play has
 * required an Android App Bundle (.aab) for new apps since August 2021 — an .apk is refused at
 * upload, which is a failure you only see after the build minutes are spent.
 *
 * `submitRequires` is the submit-profile field a non-interactive `eas submit` cannot run without,
 * named here rather than discovered by a failing job.
 */
const TARGETS = {
  ios: {
    store: 'TestFlight',
    artifactExtension: 'ipa',
    submitRequires: 'ascAppId',
    // Apple's app record id is public, so it lives in eas.json and nothing has to be injected.
    submitSecret: null,
  },
  android: {
    store: 'Play internal testing',
    artifactExtension: 'aab',
    submitRequires: 'serviceAccountKeyPath',
    // Google's is a PRIVATE KEY, so eas.json names the PATH and the key itself arrives from a
    // repository secret at build time. The path is gitignored; see harness §R10.
    submitSecret: 'GOOGLE_PLAY_SERVICE_ACCOUNT_JSON',
  },
}

/** Every platform this module knows how to deliver. */
function platforms() {
  return Object.keys(TARGETS)
}

/**
 * The delivery facts for one platform.
 *
 * Throws on anything else rather than returning a default: a platform nobody has declared must not
 * silently inherit the other one's extension or store name. That is the same "a default that is
 * really one subject's vocabulary" defect the owner ruled on for reports (2026-10-30) — here it
 * would mean looking for an .ipa in an Android build log and reporting that nothing was built.
 */
function target(platform) {
  const known = TARGETS[platform]
  if (!known) {
    throw new Error(
      `delivery-target: no delivery is declared for platform ${JSON.stringify(platform)}. ` +
        `Declared: ${platforms().join(', ')}.`,
    )
  }
  return { ...known }
}

/**
 * The URL of the binary an `eas build` just produced, read out of the build log.
 *
 * EAS prints the artifact URL on success; the LAST one is this build's, because `--wait` logs
 * progress above it. Anchored on the platform's own extension, so an Android job can never pick up
 * an iOS URL (and vice versa) — the whole reason this is one function and not two greps.
 *
 * Throws, naming the extension it looked for, rather than returning '' — an empty string flows on
 * into a `curl` that downloads nothing and a step that reports success.
 */
function artifactUrl(buildLog, platform) {
  const { artifactExtension } = target(platform)
  const text = typeof buildLog === 'string' ? buildLog : ''
  const pattern = new RegExp(
    `https://expo\\.dev/artifacts/eas/[A-Za-z0-9_.@-]+\\.${artifactExtension}\\b`,
    'g',
  )
  const found = text.match(pattern)
  if (!found || found.length === 0) {
    throw new Error(
      `delivery-target: the build log carries no .${artifactExtension} artifact URL, so the ` +
        `${platform} binary cannot be read or downloaded. The build did not finish, or EAS ` +
        'changed where it prints the artifact.',
    )
  }
  return found[found.length - 1]
}

/**
 * Why an unattended `eas submit` for this platform cannot run yet — in plain sentences, one per
 * blocker, aimed at somebody who will fix it in a browser. An empty array means it can run.
 *
 * `fileExists` is injected (not read here) so the rule stays pure and provable without a
 * checkout; the workflow passes a real filesystem check.
 */
function submitBlockers(easJson, platform, { profile = 'production', fileExists = () => false } = {}) {
  const { submitRequires, submitSecret, store } = target(platform)
  const submit = ((easJson || {}).submit || {})[profile] || {}
  const forPlatform = submit[platform] || {}
  const value = String(forPlatform[submitRequires] || '').trim()
  const blockers = []

  if (!value) {
    blockers.push(
      `mobile/eas.json submit.${profile}.${platform} does not name ${submitRequires}, which a ` +
        `non-interactive \`eas submit\` to ${store} cannot run without.`,
    )
    return blockers
  }

  // A path is only half the fact: the file has to be there when the submit runs. For Android that
  // file is a PRIVATE KEY, so it is never committed — it is written from a repository secret.
  if (submitSecret && !fileExists(value)) {
    blockers.push(
      `${value} is not present, so there is no credential for ${store}. It is written from the ` +
        `${submitSecret} repository secret, which is not set. Until it is, the build still ` +
        'produces the bundle and leaves it to be uploaded by hand.',
    )
  }

  return blockers
}

module.exports = { TARGETS, platforms, target, artifactUrl, submitBlockers }
