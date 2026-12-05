#!/usr/bin/env node
// The command-line face of scripts/delivery-target.js, so the build workflow DEREFERENCES the one
// home instead of carrying its own grep for an artifact URL or its own idea of which store a
// platform ships to (index §CORE-26.9, locked by backend/harness_running_bundle_lock.py §R10).
//
//   node scripts/delivery-target.mjs store android
//       → Play internal testing
//   node scripts/delivery-target.mjs artifact-url android /tmp/build.log
//       → https://expo.dev/artifacts/eas/....aab          (exit 1, with a reason, if there is none)
//   node scripts/delivery-target.mjs artifact-name android
//       → aab
//   node scripts/delivery-target.mjs submit-blockers android
//       → nothing at all, and exit 0, when an unattended submit can run
//       → one sentence per blocker, and exit 0, when it cannot
//
// `submit-blockers` exits 0 either way ON PURPOSE. A missing Play credential is not a build
// failure: the bundle was built correctly and can be uploaded by hand, which is what Google
// requires for an app's first release anyway. The caller reads the lines and decides.
import { readFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const require = createRequire(import.meta.url)
const here = dirname(fileURLToPath(import.meta.url))
const { artifactUrl, submitBlockers, target } = require('./delivery-target.js')

const [command, platform, ...rest] = process.argv.slice(2)

function die(message) {
  console.error(message)
  process.exit(1)
}

if (!command || !platform) {
  die(
    'usage: node scripts/delivery-target.mjs <store|artifact-name|artifact-url|submit-blockers> ' +
      '<ios|android> [build-log-path]',
  )
}

try {
  if (command === 'store') {
    process.stdout.write(`${target(platform).store}\n`)
  } else if (command === 'artifact-name') {
    process.stdout.write(`${target(platform).artifactExtension}\n`)
  } else if (command === 'artifact-url') {
    const logPath = rest[0]
    if (!logPath) die('artifact-url needs the path of the build log to read')
    process.stdout.write(`${artifactUrl(readFileSync(logPath, 'utf8'), platform)}\n`)
  } else if (command === 'submit-blockers') {
    const easJson = require(resolve(here, '..', 'eas.json'))
    const fileExists = (path) => {
      try {
        readFileSync(resolve(here, '..', path))
        return true
      } catch {
        return false
      }
    }
    const blockers = submitBlockers(easJson, platform, { profile: rest[0] || 'production', fileExists })
    for (const blocker of blockers) process.stdout.write(`${blocker}\n`)
  } else {
    die(`unknown command ${JSON.stringify(command)}`)
  }
} catch (error) {
  die(String(error instanceof Error ? error.message : error))
}
