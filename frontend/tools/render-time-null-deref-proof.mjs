#!/usr/bin/env node
// THE BUILD LOCK for "a derivation that runs on every render may not assume data that arrives later
// has already arrived" (index §CORE-110).
//
// WHAT IT STOPS, measured. On 2026-12-26 the owner reported `/commcalc/sales-report` as
// "This screen didn't load". A top-level `useMemo` in that page read `accFields.departments`, a
// piece of state whose initial value is `null` because the distinct-value lists only arrive when a
// modal fetches them. A `useMemo` body — and its dependency array — is evaluated on EVERY render
// including the first, so the page threw `Cannot read properties of null` before any data existed,
// on every one of the four live companies. The route's error boundary carries no `digest` for a
// client-side throw, so the crash left NO server trace: `/health` was green, every endpoint the page
// calls answered 200, and the database logged no 5xx. A failure that leaves no trace is exactly the
// kind that has to be caught at build time.
//
// THE RULE. Inside one component, a `useMemo` / `useCallback` body or dependency array must not
// dereference with a plain `.` a name that the SAME component initialises with `useState(null)` or
// `useState(undefined)`. Use `?.`, guard it inside the body, or — better — hand the nullable value
// to a one home that ANSWERS its absence (src/lib/box-gate-values.ts is the worked example).
//
// WHY THOSE TWO HOOKS AND NOT `useEffect`. An effect body runs after the commit, by which time a
// `null` is usually a legitimate "not yet" the code already handles; its DEPENDENCY ARRAY, though,
// is evaluated during render exactly like a memo's, so arrays are checked for every hook.
//
// Shrink-only, like tools/proof_red_pending.txt: no allow-list to add to and no --accept flag. The
// negative controls at the bottom prove the sweep can still go red.
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { dirname, join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'

const ROOT = dirname(dirname(fileURLToPath(import.meta.url)))   // frontend/
const SRC = join(ROOT, 'src')

function walk(dir) {
  const out = []
  for (const e of readdirSync(dir)) {
    const p = join(dir, e)
    if (statSync(p).isDirectory()) out.push(...walk(p))
    else if (p.endsWith('.tsx') || p.endsWith('.ts')) out.push(p)
  }
  return out
}

// COMMENTS AND STRING LITERALS ARE NOT CODE, and a sweep that reads them finds defects that are
// prose. `can(me, 'policy.write')` reads as a dereference of a state named `policy`; the operator
// roster was flagged for exactly that. Line comments are stripped BEFORE block comments, or a `//`
// comment containing `/*` swallows the file from there on and every later check passes vacuously
// (the comment-strip-order trap, already paid for once in this repo). Each stripped span keeps its
// newlines so reported line numbers stay true.
function code(src) {
  const keepLines = (s) => s.replace(/[^\n]/g, '')
  return src
    .replace(/(^|[^:])\/\/[^\n]*/g, (m, p) => p)                 // // line comments (not `https://`)
    .replace(/\/\*[\s\S]*?\*\//g, keepLines)                     // /* block comments */
    .replace(/`(?:\\[\s\S]|[^`\\])*`/g, keepLines)               // template literals
    .replace(/'(?:\\.|[^'\\\n])*'/g, () => "''")                 // 'single quoted'
    .replace(/"(?:\\.|[^"\\\n])*"/g, () => '""')                 // "double quoted"
}

// A component boundary. Scoping per component is not cosmetic: three files in this tree declare a
// `useState(null)` in one component and take a NON-nullable prop of the same name in a sibling
// (month-review's `pack`, chat's `me`, the operator roster's `policy`). A file-wide sweep calls all
// three a defect and is therefore a sweep nobody can keep green.
const COMPONENT = /^(?:export\s+)?(?:export\s+default\s+)?(?:async\s+)?function\s+(\w+)|^(?:export\s+)?const\s+(\w+)\s*[:=][^=]*=>\s*\{/gm

/** The [start, end) source span of every top-level component in `src`, with its name. */
function components(src) {
  const marks = []
  for (const m of src.matchAll(COMPONENT)) marks.push({ at: m.index, name: m[1] || m[2] })
  const out = []
  for (let i = 0; i < marks.length; i++) {
    out.push({ name: marks[i].name, start: marks[i].at, end: i + 1 < marks.length ? marks[i + 1].at : src.length })
  }
  return out
}

/** Names this span initialises with useState(null) / useState(undefined). */
function nullableStates(span) {
  const names = new Set()
  const re = /const\s*\[\s*(\w+)\s*,\s*set\w+\s*\]\s*=\s*useState\s*(?:<[^>]*>)?\(\s*(?:null|undefined)\s*\)/g
  for (const m of span.matchAll(re)) names.add(m[1])
  return names
}

/** Every useMemo/useCallback body+deps in a span, as {code, offset}. Brace/paren balanced. */
function renderTimeHooks(span) {
  const out = []
  for (const m of span.matchAll(/use(?:Memo|Callback)\s*(?:<[^>]*>)?\(/g)) {
    const start = m.index + m[0].length
    let depth = 1, i = start
    while (i < span.length && depth > 0) {
      const c = span[i]
      if (c === '(') depth++
      else if (c === ')') depth--
      i++
    }
    out.push({ code: span.slice(start, i - 1), offset: start })
  }
  // A dependency array is evaluated during render whichever hook it belongs to.
  for (const m of span.matchAll(/use(?:Effect|LayoutEffect|ImperativeHandle)\s*\(/g)) {
    const start = m.index + m[0].length
    let depth = 1, i = start
    while (i < span.length && depth > 0) {
      const c = span[i]
      if (c === '(') depth++
      else if (c === ')') depth--
      i++
    }
    const whole = span.slice(start, i - 1)
    const deps = whole.lastIndexOf('[')
    if (deps >= 0) out.push({ code: whole.slice(deps), offset: start + deps })
  }
  return out
}

/** Does this hook body already establish that `name` is there before using it? */
function guarded(code, name) {
  const n = name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  return new RegExp(
    `!${n}\\b` +                       // if (!x) return
    `|\\b${n}\\s*&&` +                 // x && x.y
    `|\\b${n}\\s*\\?\\.` +             // x?.y  (optional chaining IS the guard)
    `|\\b${n}\\s*(?:===|!==|\\?)` +    // x === null ? … / x ? … : …
    `|\\(\\s*${n}\\s*\\)` +            // if (x) { … }
    `|\\b${n}\\s*\\|\\|`,              // (x || fallback).y
  ).test(code)
}

/** Unguarded plain-dot dereferences of `name` in `code`. */
function derefs(code, name) {
  const n = name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  // Not preceded by a word char, `.` or `?` — so `other.accFields` and `x?.accFields` are not hits.
  return new RegExp(`(?<![\\w.?])${n}\\s*\\.(?!\\s*\\?)`).test(code)
}

/** Every offence in one source text. `label` is only used in the message. */
export function offences(raw, label) {
  const src = code(raw)
  const found = []
  for (const comp of components(src)) {
    const span = src.slice(comp.start, comp.end)
    const names = nullableStates(span)
    if (!names.size) continue
    for (const hook of renderTimeHooks(span)) {
      for (const name of names) {
        if (!derefs(hook.code, name)) continue
        if (guarded(hook.code, name)) continue
        const line = src.slice(0, comp.start + hook.offset).split('\n').length
        found.push({ label, line, name, component: comp.name })
      }
    }
  }
  return found
}

// ── THE SWEEP ───────────────────────────────────────────────────────────────────────────────────
let bad = 0
for (const file of walk(SRC)) {
  const rel = relative(ROOT, file)
  for (const o of offences(readFileSync(file, 'utf8'), rel)) {
    console.error(`FAIL  ${o.label}:${o.line}  <${o.component}> dereferences \`${o.name}\`, which this `
      + 'component initialises as null, inside a hook that runs on every render.')
    bad++
  }
}

// ── NEGATIVE CONTROLS — a sweep that cannot go red is not a lock ────────────────────────────────
const dedent = (s) => s.split('\n').map(l => l.replace(/^\s+/, '')).join('\n')
const MUST_FAIL = [
  // The 2026-12-26 defect itself, in its original shape.
  `function P() {
     const [accFields, setAccFields] = useState<any>(null)
     const vals = useMemo<string[]>(() => (accFields.departments || []) as string[], [accFields])
   }`,
  // The same thing hiding in a dependency array.
  `function P() {
     const [me, setMe] = useState<Me | null>(null)
     useEffect(() => { go() }, [me.employee_id])
   }`,
  `function P() {
     const [pack, setPack] = useState(undefined)
     const cell = useCallback((r) => read(r, pack.months), [pack])
   }`,
]
const MUST_PASS = [
  // The fix: the nullable value is handed to a one home that answers its absence.
  `function P() {
     const [accFields, setAccFields] = useState<any>(null)
     const vals = useMemo<string[]>(() => boxGateValueOptions(field, accFields), [field, accFields])
   }`,
  // Optional chaining is the guard.
  `function P() {
     const [me, setMe] = useState(null)
     const v = useMemo(() => me?.employee_id, [me])
   }`,
  // Guarded inside the body.
  `function P() {
     const [pack, setPack] = useState(null)
     const rows = useMemo(() => { if (!pack) return []; return pack.months }, [pack])
   }`,
  // A nullable state in one component and a NON-nullable prop of the same name in its sibling —
  // the three real files in this tree that a file-wide sweep gets wrong.
  `function Table({ pack }: { pack: Pack }) {
     const rows = useMemo(() => storeRows(pack, k), [pack.months])
   }
   function Page() {
     const [pack, setPack] = useState(null)
   }`,
  // A different object that merely ends in the same word.
  `function P() {
     const [accFields, setAccFields] = useState(null)
     const v = useMemo(() => other.accFields.departments, [other])
   }`,
]
let controls = 0
for (const [i, src] of MUST_FAIL.entries()) {
  if (offences(dedent(src), 'control').length === 0) {
    console.error(`FAIL  negative control ${i + 1} was NOT flagged — the sweep can no longer go red.`)
    controls++
  }
}
for (const [i, src] of MUST_PASS.entries()) {
  const o = offences(dedent(src), 'control')
  if (o.length > 0) {
    console.error(`FAIL  positive control ${i + 1} was flagged (\`${o[0].name}\`) — the sweep is over-reading.`)
    controls++
  }
}

if (bad || controls) {
  if (bad) {
    console.error(`\n${bad} render-time derivation(s) assume data that has not arrived.`)
    console.error('      Use `?.`, guard it in the body, or hand the nullable value to a one home')
    console.error('      that answers its absence — src/lib/box-gate-values.ts is the worked example.')
  }
  process.exit(1)
}
console.log(`PASS  no component dereferences its own null-initialised state inside a render-time hook `
  + `(${MUST_FAIL.length} negative + ${MUST_PASS.length} positive controls).`)
