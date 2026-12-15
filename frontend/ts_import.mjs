// ── IMPORT THE REAL `src/**` MODULE IN A PROOF — no verbatim re-implementation ────────────────────
//
// WHY THIS EXISTS. The house proof pattern for a pure frontend one-home has been a VERBATIM
// RE-IMPLEMENTATION of the shipped logic inside the `prove_*.mjs` file (see
// `scratchpad/prove_tile_hubs.mjs`, "KEEP IN SYNC"). That is a SECOND COPY of the very fact the
// proof exists to pin, and CLAUDE.md's 2026-09-20 directive names a second copy as a future
// divergence: the copy can be corrected while the shipped module is not, and the proof then passes
// over code nobody ran.
//
// Node 22 strips TypeScript annotations natively and erases `import type`, so a pure `src/lib/*.ts`
// module can be imported AS IT SHIPS. The only thing in the way is the `@/` path alias, which
// `tsconfig.json` resolves and Node does not — so this registers one resolve hook that maps
// `@/x` to `<frontend>/src/x.ts`, exactly as `tsconfig.json`'s `paths` does.
//
// A module this can load must be PURE: no React, no `next/*`, no runtime import of anything outside
// `src/` (a type-only import of any of those is fine — it is erased). That constraint is a feature:
// it is the same constraint that makes the logic provable at all.
import { registerHooks } from 'node:module'
import { pathToFileURL } from 'node:url'
import { existsSync } from 'node:fs'
import { dirname, join, resolve as resolvePath } from 'node:path'
import { fileURLToPath } from 'node:url'

const SRC = join(dirname(fileURLToPath(import.meta.url)), 'src')

/** Resolve `@/lib/x` the way tsconfig's `paths` does: `<frontend>/src/lib/x` + a real extension. */
function aliasToPath(spec) {
  const base = join(SRC, spec.slice(2))
  for (const ext of ['.ts', '.tsx', '/index.ts', '/index.tsx']) {
    if (existsSync(base + ext)) return base + ext
  }
  return base + '.ts'   // let Node report the honest ENOENT against the path tsconfig would use
}

let installed = false
/** Install the alias resolver once. Idempotent, so several proofs may call it. */
export function installAlias() {
  if (installed) return
  installed = true
  registerHooks({
    resolve(spec, ctx, next) {
      if (spec.startsWith('@/')) return next(pathToFileURL(aliasToPath(spec)).href, ctx)
      // A REAL MODULE IMPORTS ITS NEIGHBOURS RELATIVELY, AND WITHOUT AN EXTENSION. TypeScript
      // resolves `./table-sort` to `./table-sort.ts`; Node does not, so a proof that drove one
      // module could not drive any module that imports a sibling — which is most of `src/lib`.
      // Resolved the way tsconfig would, against the IMPORTING file's own directory.
      if ((spec.startsWith('./') || spec.startsWith('../')) && !/\.[cm]?[jt]sx?$/.test(spec)
          && ctx?.parentURL?.startsWith('file:')) {
        const dir = dirname(fileURLToPath(ctx.parentURL))
        for (const ext of ['.ts', '.tsx', '.js', '.mjs']) {
          const cand = resolvePath(dir, spec + ext)
          if (existsSync(cand)) return next(pathToFileURL(cand).href, ctx)
        }
      }
      return next(spec, ctx)
    },
  })
}

/** Import a real module under `src/` by its `@/` specifier (or a path relative to `src/`). */
export async function importSrc(spec) {
  installAlias()
  const s = spec.startsWith('@/') ? spec : '@/' + spec.replace(/^\/+/, '')
  return import(pathToFileURL(aliasToPath(s)).href)
}
