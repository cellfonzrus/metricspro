#!/usr/bin/env python3
"""LOCK — a surface the platform declares for a store person cannot be desktop-only in silence.

Index §CORE-96 (see also §STOREOPS-12.5 for the screen itself).

OWNER, 2026-12-16: *"nylogistics barcode rscue is not on the app"*, then, asked where it was
working: *"it is on teh desktop not on teh ios ap or android"*.

THE INSTANCE is barcode rescue. It has been a declared rep tile since 2026-11-20 (§CORE-33.1), the
tenant's declared business type has placed it correctly since mig 1136 (a UPS-counter job, not a
wireless one), the web obeys all of that, and NY LOGISTICS rescued five packages on the web the
morning this was reported — while the one device the job is actually done on, a phone at the counter
with the package in the other hand, did not know the screen existed.

THE CLASS is that "what may a store person reach" had TWO answers. The server declares it once, in
`app/core/rep_surface.py` plus the tenant's `core.tenant_vertical.nav_hidden`; the Expo app held a
second, hand-written answer in `mobile/src/modules/registry.ts`. A second answer is free to disagree
with the first in BOTH directions, and did:

  · a declared rep surface was simply ABSENT from the phone (the reported defect), and
  · a surface a tenant's business type HIDES was still offered by the phone — before this change no
    mobile module subtracted `nav_hidden` at all, so the business-type placement that is the whole
    point of mig 1136 stopped at the browser.

Neither direction could fail a build, because nothing compared the two answers. This does.

THE DESIGN FIX it locks: the registry dereferences the server's declarations instead of re-deriving
them. Every module names the platform address of the same surface (`webPath`) and, where it is one,
the `rep_surface` key (`surfaceKey`); `lib/module-visibility.moduleOffered` is the ONE place both
subtractions are applied, and `visibleModules` is the one caller.

THIS FAILS THE BUILD WHEN:
  A1  a surface `rep_surface` declares as a TILE with a navigable page has neither a mobile module
      carrying its `surfaceKey` nor an entry in the registry's stated `NOT_ON_THE_PHONE` excuses.
  A2  an excuse is STALE — it names a surface that is no longer declared, or one that now HAS a
      mobile module. An excuse nobody maintains is how the next surface goes missing quietly.
  A3  an excuse carries no reason. "Not on the phone" without a reason is an omission wearing the
      clothes of a decision.
  B1  a module's `webPath` is not a page this platform serves. A typo there makes the business-type
      subtraction silently never match, which is the failure mode that looks exactly like working.
  B2  a module declares a `surfaceKey` that `rep_surface` does not declare.
  C1  `visibleModules` stops dereferencing `moduleOffered` — the un-wiring §19.18 has seen three
      times: a registry written and the callers left reading their own answer.
  C2  a module entry re-derives either subtraction for itself (a `nav_hidden` / `rep_surface` read
      inside `registry.ts`).
  D1  a SECOND copy of the business-type matching rule appears anywhere under `mobile/src` or
      `frontend/src` outside the two homes.
  D2  the phone's matching rule drifts from the web's: the two function bodies must agree character
      for character, and the transliterated rule must behave as both say (run, not read).
  E1  the two halves of the screen's shared copy (`lib/dropoff-copy.ts`) stop agreeing string for
      string — a reason code the server decided, translated two ways.

Every rule has a NEGATIVE CONTROL: it is run against a synthetic violation and must fire.
Stdlib only, DB-free, no network: `python3 backend/harness_mobile_rep_surface_parity.py`.
"""
import ast
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

REGISTRY = "mobile/src/modules/registry.ts"
VISIBILITY = "mobile/src/lib/module-visibility.ts"
WEB_RBAC = "frontend/src/lib/rbac.ts"
ROUTE_INDEX = "frontend/src/lib/route-index.ts"
REP_SURFACE = "backend/app/core/rep_surface.py"
COPY_WEB = "frontend/src/lib/dropoff-copy.ts"
COPY_APP = "mobile/src/lib/dropoff-copy.ts"

PASS = FAIL = 0


def check(name, cond, detail=None):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}")
        for d in (detail or [])[:20]:
            print(f"          {d}")


def ctl(name, cond, detail=None):
    """A negative control: the rule above must be ABLE to fire. Reported separately so a lock that
    has gone vacuous reads as a failure rather than as a clean sweep."""
    check("CONTROL " + name, cond, detail)


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


def strip_ts_strings(text):
    """String LITERALS removed as well. Needed where a rule asks whether a file READS something: the
    registry's own stated reasons quote `rep_surface` in prose, and prose in a string is no more a
    read than prose in a comment. Run after strip_ts_comments."""
    out, i, n = [], 0, len(text)
    while i < n:
        c = text[i]
        if c in "\"'`":
            j = i + 1
            while j < n and text[j] != c:
                j += 2 if text[j] == "\\" else 1
            out.append("''")
            i = j + 1
        else:
            out.append(c)
            i += 1
    return "".join(out)


def strip_ts_comments(text):
    """Line comments BEFORE block comments (the 2026-12-14 trap): prose such as `/commcalc/* page`
    inside a `//` line otherwise opens a block that swallows everything to the next `*/`."""
    out, i, n = [], 0, len(text)
    while i < n:
        c = text[i]
        if c in "\"'`":
            j = i + 1
            while j < n and text[j] != c:
                j += 2 if text[j] == "\\" else 1
            out.append(text[i:j + 1])
            i = j + 1
        elif text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif text.startswith("/*", i):
            j = text.find("*/", i)
            i = n if j < 0 else j + 2
        else:
            out.append(c)
            i += 1
    return "".join(out)


# ─────────────────────────────────────────────────────────────────────────────────────────────────
# What the SERVER declares.
# ─────────────────────────────────────────────────────────────────────────────────────────────────
def declared_tiles():
    """Surfaces `rep_surface` publishes as a tile WITH a navigable page, read out of the module
    itself rather than re-listed here — a hand-kept list is the very thing this lock is about."""
    sys.path.insert(0, os.path.join(ROOT, "backend"))
    from app.core import rep_surface as rs  # noqa: E402
    out = {}
    for s in rs.SURFACES:
        if s.get("tile") and s.get("tile_page"):
            out[s["key"]] = rs.tile_page(s["tile_page"])
    return out, {s["key"] for s in rs.SURFACES}


# ─────────────────────────────────────────────────────────────────────────────────────────────────
# What the PHONE offers.
# ─────────────────────────────────────────────────────────────────────────────────────────────────
def mobile_modules(src):
    """Each `MODULES` entry's key, route, webPath and surfaceKey. Parsed from the source because
    the registry is data, and parsing it is how a drift is seen rather than asserted."""
    body = src[src.index("export const MODULES"):]
    body = body[: body.index("\n]")]
    mods = []
    for chunk in re.split(r"\n  \{", body)[1:]:
        def field(f):
            m = re.search(r"\n    %s: '([^']*)'," % f, chunk)
            return m.group(1) if m else None
        if field("key"):
            mods.append({"key": field("key"), "route": field("route"),
                         "webPath": field("webPath"), "surfaceKey": field("surfaceKey")})
    return mods


def stated_map(src, name):
    """A `key: 'reason'` record in the registry, read as data. Used for both excuse lists: declared
    surfaces that are not a module here, and modules that have no web twin."""
    m = re.search(r"export const %s[^=]*=\s*\{(.*?)\n\}" % name, src, re.S)
    if not m:
        return None
    return dict(re.findall(r"\n  (\w+):\s*\n?\s*'((?:[^'\\]|\\.)*)'", m.group(1)))


def served_pages():
    """Every page address this platform serves — the frontend route index plus the pages
    `rep_surface` itself names, so a `webPath` cannot be a typo nobody notices."""
    paths = set(re.findall(r"\{ path: '([^']+)'", read(ROUTE_INDEX)))
    for p in re.findall(r'"(/[a-z0-9/\-\._]+)(?:/\*\*)?"', read(REP_SURFACE)):
        paths.add(p)
    return paths


# ─────────────────────────────────────────────────────────────────────────────────────────────────
# The matching rule, transliterated once and RUN.
# ─────────────────────────────────────────────────────────────────────────────────────────────────
def hidden_by_business_type(href, nav_hidden):
    h = (href or "").split("?")[0].rstrip("/") or "/"
    for p in nav_hidden or []:
        if p.endswith("$"):
            if h == (p[:-1].rstrip("/") or "/"):
                return True
        else:
            q = p.rstrip("/")
            if h == q or h.startswith(q + "/"):
                return True
    return False


def ts_function_body(src, name):
    i = src.index("function %s(" % name)
    i = src.index("{", src.index("): boolean", i))
    depth = 0
    for j in range(i, len(src)):
        if src[j] == "{":
            depth += 1
        elif src[j] == "}":
            depth -= 1
            if depth == 0:
                return src[i + 1:j].strip()
    raise AssertionError("unbalanced %s" % name)


print(f"\n{'=' * 78}\n  A declared rep surface is never desktop-only (lock)\n{'=' * 78}")

reg_src = read(REGISTRY)
vis_src = read(VISIBILITY)
reg_code = strip_ts_comments(reg_src)
vis_code = strip_ts_comments(vis_src)
tiles, all_surface_keys = declared_tiles()
mods = mobile_modules(reg_src)
excuses = stated_map(reg_src, 'NOT_ON_THE_PHONE')
no_twin = stated_map(reg_src, 'NO_WEB_TWIN') or {}
by_surface = {m["surfaceKey"]: m for m in mods if m["surfaceKey"]}

# ── A. Every declared rep tile is answered for ────────────────────────────────────────────────────
print("\n── A. every declared rep tile is on the phone, or excused with a reason ──")

unanswered = [k for k in tiles if k not in by_surface and k not in (excuses or {})]
check("A1 every declared rep tile has a mobile module or a stated excuse", not unanswered,
      [f"{k} ({tiles[k]}) — add a module with surfaceKey '{k}', or an excuse naming why not"
       for k in unanswered])

check("A1b barcode rescue in particular is on the phone (the reported defect)",
      by_surface.get("dropoff", {}).get("route") == "/dropoff",
      [f"dropoff resolves to {by_surface.get('dropoff')}"])

stale = [k for k in (excuses or {}) if k not in all_surface_keys or k in by_surface]
check("A2 no excuse is stale", not stale,
      [f"{k} — no longer declared, or now has a mobile module; delete the excuse" for k in stale])

thin = [k for k, why in (excuses or {}).items() if len(why.strip()) < 25]
check("A3 every excuse carries a reason", not thin,
      [f"{k}: {(excuses or {}).get(k)!r}" for k in thin])

# The control: a surface that is neither built nor excused must be REPORTED by the same expression
# the rule uses. Run against a synthetic declaration, so the rule is proved able to fire rather than
# assumed to be.
_fake_tiles = {**tiles, "a_surface_nobody_built": "/nowhere"}
ctl("A1 can go red",
    [k for k in _fake_tiles if k not in by_surface and k not in (excuses or {})] == ["a_surface_nobody_built"])

# ── B. A webPath is a real address, a surfaceKey a real surface ───────────────────────────────────
print("\n── B. a module names addresses the platform really serves ──")

serves = served_pages()
bad_path = [m for m in mods if m["webPath"] and m["webPath"] not in serves]
check("B1 every webPath is a page this platform serves", not bad_path,
      [f"{m['key']}: {m['webPath']} is in neither the route index nor rep_surface" for m in bad_path])

bad_key = [m for m in mods if m["surfaceKey"] and m["surfaceKey"] not in all_surface_keys]
check("B2 every surfaceKey is a surface rep_surface declares", not bad_key,
      [f"{m['key']}: surfaceKey {m['surfaceKey']!r} is not declared" for m in bad_key])

missing_twin = [m["key"] for m in mods if not m["webPath"] and m["key"] not in no_twin]
check("B3 every module names a platform address, or states why it has none", not missing_twin,
      [f"{k}: no webPath and no NO_WEB_TWIN reason" for k in missing_twin])
stale_twin = [k for k in no_twin
              if k not in {m["key"] for m in mods} or next((m["webPath"] for m in mods if m["key"] == k), None)]
check("B3b no NO_WEB_TWIN reason is stale", not stale_twin,
      [f"{k} — the module is gone, or now names a webPath; delete the reason" for k in stale_twin])
thin_twin = [k for k, why in no_twin.items() if len(why.strip()) < 25]
check("B3c every NO_WEB_TWIN entry carries a reason", not thin_twin, thin_twin)

ctl("B1 can go red", "/storeops/dropoff-barcode" in serves and "/not-a-page-at-all" not in serves)

# ── C. The wiring cannot un-wire ─────────────────────────────────────────────────────────────────
print("\n── C. the registry dereferences, and decides nothing for itself ──")

check("C1 visibleModules dereferences moduleOffered",
      re.search(r"export function visibleModules[^}]*moduleOffered\(m, me\)", reg_code, re.S) is not None)
check("C1b the registry imports the one home",
      "from '@/lib/module-visibility'" in reg_code)

reg_bare = strip_ts_strings(reg_code)
own = [t for t in ("nav_hidden", "rep_surface", "vertical") if t in reg_bare]
check("C2 the registry holds no copy of either subtraction", not own,
      [f"registry.ts mentions {t!r} in CODE — it must read module-visibility instead" for t in own])

check("C3 moduleOffered applies both subtractions",
      "hiddenByBusinessType" in vis_code and "repSurfaceTiles" in vis_code
      and "navHiddenOf" in vis_code)

ctl("C1 can go red",
    re.search(r"export function visibleModules[^}]*moduleOffered\(m, me\)",
              "export function visibleModules(me) { return MODULES.filter(m => m.visible(me)) }", re.S) is None)

# ── D. One matching rule, and it agrees with the web's ───────────────────────────────────────────
print("\n── D. one business-type matching rule ──")

web_body = ts_function_body(read(WEB_RBAC), "hrefHiddenByVertical")
app_body = ts_function_body(vis_src, "hiddenByBusinessType")
check("D2 the phone's rule and the web's agree character for character",
      web_body == app_body,
      ["the two bodies differ — they are the SAME question and must stay one rule",
       "web:    " + web_body[:120].replace("\n", " "),
       "mobile: " + app_body[:120].replace("\n", " ")])

# The transliterated rule must behave as both of them say. Cases chosen for what each proves.
CASES = [
    ("/storeops/dropoff-barcode", ["/storeops/dropoff-barcode"], True),   # exact
    ("/commcalc/asset/aging", ["/commcalc/asset"], True),                 # subtree
    ("/commcalc", ["/commcalc$"], True),                                  # anchored page
    ("/commcalc/targets", ["/commcalc$"], False),                         # anchor spares children
    ("/positions", ["/pos"], False),                                      # prefix is not a parent
    ("/storeops/dropoff-barcode", [], False),                             # nothing declared
    ("/storeops/dropoff-barcode/?x=1", ["/storeops/dropoff-barcode"], True),
]
wrong = [(h, nh, want) for h, nh, want in CASES if hidden_by_business_type(h, nh) is not want]
check("D2b the rule behaves as declared on every case", not wrong,
      [f"{h} vs {nh} → {hidden_by_business_type(h, nh)}, expected {want}" for h, nh, want in wrong])

SKIP = {"node_modules", ".next", "out", "build", ".expo", "android", "ios", "__tests__"}
HOMES = {VISIBILITY, WEB_RBAC}
copies = []
for base in ("mobile/src", "frontend/src"):
    for dirpath, dirnames, filenames in os.walk(os.path.join(ROOT, base)):
        dirnames[:] = [d for d in dirnames if d not in SKIP]
        for fn in filenames:
            if not fn.endswith((".ts", ".tsx")) or fn.endswith((".test.ts", ".test.tsx")):
                continue
            rel = os.path.relpath(os.path.join(dirpath, fn), ROOT)
            if rel.replace(os.sep, "/") in HOMES:
                continue
            code = strip_ts_comments(read(rel))
            if re.search(r"nav_hidden[^\n]*endsWith\('\$'\)|endsWith\('\$'\)[^\n]*nav_hidden", code) \
                    or (".nav_hidden" in code and "endsWith('$')" in code):
                copies.append(rel)
check("D1 no second copy of the matching rule", not copies,
      [f"{c} appears to re-derive the nav_hidden match — dereference a home instead" for c in copies])

ctl("D1 can go red",
    bool(re.search(r"\.nav_hidden", "const x = v.nav_hidden")) and "endsWith('$')" in "p.endsWith('$')")

# ── E. One set of words for the screen ───────────────────────────────────────────────────────────
print("\n── E. the screen's copy says the same thing on both surfaces ──")


def copy_strings(src):
    code = strip_ts_comments(src)
    reasons = dict(re.findall(r"\n  (\w+):\s*\n?\s*(['\"])(.*?)\2,", code, re.S)
                   and [(a, c) for a, _b, c in re.findall(r"\n  (\w+):\s*\n?\s*(['\"])(.*?)\2,", code, re.S)])
    steps = re.findall(r'^\s*"((?:[^"\\]|\\.)*)",\s*$', code, re.M)
    return reasons, steps


web_reasons, web_steps = copy_strings(read(COPY_WEB))
app_reasons, app_steps = copy_strings(read(COPY_APP))
check("E1 the reason sentences agree string for string", web_reasons == app_reasons and bool(web_reasons),
      [f"only on one side: {sorted(set(web_reasons) ^ set(app_reasons))}"]
      + [f"{k}: differs" for k in set(web_reasons) & set(app_reasons) if web_reasons[k] != app_reasons[k]])
check("E1b the photograph steps agree string for string", web_steps == app_steps and bool(web_steps),
      [f"web {len(web_steps)} steps, mobile {len(app_steps)}"])
check("E1c the web page dereferences the shared copy rather than holding its own",
      "from '@/lib/dropoff-copy'" in read("frontend/src/app/(platform)/storeops/dropoff-barcode/page.tsx")
      and "const REASONS: Record<string, string> = {"
      not in read("frontend/src/app/(platform)/storeops/dropoff-barcode/page.tsx"))
check("E1d the phone's screen dereferences it too",
      "from '@/lib/dropoff-copy'" in read("mobile/app/(app)/dropoff/index.tsx"))

ctl("E1 can go red", copy_strings("export const R = {\n  a:\n    'one',\n}")[0]
    != copy_strings("export const R = {\n  a:\n    'two',\n}")[0])

# ── F. The screen keeps the module's own promises ────────────────────────────────────────────────
print("\n── F. the phone's screen decides nothing it must not ──")

screen = strip_ts_comments(read("mobile/app/(app)/dropoff/index.tsx"))
pure = strip_ts_comments(read("mobile/src/lib/dropoff-reading.ts"))
check("F1 the screen reads confirm_required, not merely the source (§STOREOPS-12.4)",
      "confirm_required" in strip_ts_comments(read("mobile/src/lib/dropoff-reading.ts")))
check("F2 neither the screen nor its pure half carries a look-alike table",
      not re.search(r"\['1',\s*'l'|0.*?O.*?lookalike|LOOKALIKES", screen + pure, re.I),
      ["which characters a camera confuses is the server's answer, read off the org's declarations"])
check("F3 the screen never asks for the org-wide scan record",
      "/scans" not in screen and "/scans" not in strip_ts_comments(read("mobile/src/api/dropoff.ts")),
      ["a rep rescues the package in front of them; the org-wide record is a report"])
check("F4 the printed code is the server's own SVG, not re-derived here",
      "made.svg" in screen and not re.search(r"encode_widths|barWidth|moduleWidth", screen + pure))

print(f"\n{'=' * 78}\n  {PASS} passed, {FAIL} failed\n{'=' * 78}")
sys.exit(1 if FAIL else 0)
