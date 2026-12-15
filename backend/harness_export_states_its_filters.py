"""AN EXPORTED FILE SAYS WHICH FILTERS PRODUCED IT — and cannot stop saying it (index §CORE-85).

THE REPORTED DEFECT, 2026-12-14. The owner exported Executive MTD for December 2026 twice, one
minute apart, and read the two files as one report contradicting itself: 16 stores / 466 activations
/ $111,089.06 against 1 store / 4 activations / $656.84. BOTH FILES WERE CORRECT. The first was
filtered to markets NYC + NJ + LI, the second to store '1115 Liberty Ave' AND rep 'Mehmood, Kashif';
both were reproduced to the cent by running the real `_exec_mtd` read-only against production. And
nothing in either file said so, because the only thing an export has ever recorded about itself is
`Exported by <who> • <when> • MetricsPro`.

THE CLASS, not the instance: a figure must say what it rests on. §58.8 was the GP figure that did not
say its declaration had expired; §48.11 was a gap chip that said "vs declared" while sitting on the
declared basis. A number whose basis is unstated cannot be checked, and the reader's only remaining
move is to stop trusting the report.

WHAT THIS LOCK HOLDS

 (a) THE ONE HOME EXISTS AND IS THE ONLY SENTENCE BUILDER. `app/core/export_scope.sentence` is the
     only thing in the repository that composes the "Filters: …" line. A second builder — in the
     browser, or beside another export route — is the copy that drifts, and the watermark is
     deliberately server-derived so the caller does not get to assert what the file says about
     itself.

 (b) THE THREE STATES STAY THREE. A list of filters, an EMPTY list ("this surface reports its
     filters and none were active") and NOT DECLARED ("this surface does not report its filters")
     must produce three different sentences, and an unusable scope must degrade to NOT DECLARED
     rather than to "none". Collapsing the last two puts "everything" in the mouth of a surface
     nobody has wired, and zero is the plausible-looking answer (owner directive 2026-10-30:
     nothing declared means nothing identified, and the surface says so).

 (c) THE BROWSER STILL SENDS IT, AND SENDS ABSENCE AS ABSENCE. `governExport` must pass `scope`
     through to `/core/export-event` and must NOT default it to `[]` — a default there would erase
     state three for every surface at once, which is the §CORE-45 "a default copied into data is no
     longer a default" shape.

 (d) EVERY SHARED EXPORT BAR ANSWERS THE QUESTION. The subject set is DERIVED — a component is in
     scope because it BUILDS an `ExportPayload`, never because it is named — and the derived set is
     then held against a NAMED roster, each member with its reason. Never a lower bound on the
     count: that is the weak form §CORE-10 gate B bans, where a bar dropping out of the scan stops
     having an assertion rather than failing one.

 (e) THE DESCRIBE FUNCTION NAMES EVERY NARROWING THE VALUE SHAPE CARRIES. `StandardFilterValue`'s
     narrowing keys are derived from the type declaration itself and each must be read by
     `describeStandardFilters`. This is the assertion that makes the fix survive the next filter:
     the manager filter landing in the shared bar cannot become a narrowing the footer omits.

 (f) THE REPORT THE DEFECT WAS REPORTED ON IS WIRED. Executive MTD passes its filter value, and the
     value it passes is the SAME one it sends to the server — a footer naming a different narrowing
     from the one the numbers were computed under would be worse than no footer.

 (g) A PROJECTION IS A FUNCTION OF A TOTAL (§CORE-85.7, the second defect found while measuring
     the first). Inside ONE run of Executive MTD the TOTAL row disagreed with itself between its two
     tabs — Trending Box 1,110 by location against 1,112 by employee over the same 466 activations —
     because the total SUMMED each row's already-rounded projection. Every projected figure on the
     report, rows and total alike, must dereference `month_trend.carry`, and the total must not be
     summed from the rows.

 (h) NEGATIVE CONTROLS — every one of the above can go red. A lock whose controls do not fire passes
     vacuously, which is how §CORE-53's probe reported CLEAN on a question it never asked.

DELIBERATELY NOT HELD: that all 169 export surfaces pass a filter value. They do not yet, and the
honest footer for one that has not been wired is "Filters: not recorded by this report" — which is
why state three exists. `export_scope_pending.txt` is the shrink-only register of those surfaces, so
the debt is visible and can only go down.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harnesslib import js_code_only, py_code_only            # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BE = os.path.join(ROOT, "backend")
FE = os.path.join(ROOT, "frontend", "src")
SCOPE_HOME = os.path.join(BE, "app", "core", "export_scope.py")
CORE_ROUTER = os.path.join(BE, "app", "modules", "core", "router.py")
COMMCALC_ROUTER = os.path.join(BE, "app", "modules", "commcalc", "router.py")
MONTH_TREND = os.path.join(BE, "app", "modules", "commcalc", "month_trend.py")
EXPORT_LIB = os.path.join(FE, "lib", "export.tsx")
STD_FILTERS = os.path.join(FE, "lib", "standard-filters.ts")
EXEC_MTD = os.path.join(FE, "app", "(platform)", "commcalc", "exec", "mtd", "page.tsx")
FILTER_BAR = os.path.join(FE, "components", "StandardFilterBar.tsx")
REPORT_SHELL = os.path.join(FE, "components", "ReportShell.tsx")
PENDING = os.path.join(BE, "export_scope_pending.txt")
WORKFLOW = os.path.join(ROOT, ".github", "workflows", "carrier-vocab-guard.yml")

# THE SHARED EXPORT BARS, each named with the reason it is in the roster. (d) derives the same set
# from the source and holds the two equal, so a new bar joins deliberately and a departing one says
# so.
EXPORT_BARS = {
    "components/ReportShell.tsx":
        "the universal report frame — owns its own rep/store/date/month/typed filters, so it "
        "describes them itself and always answers",
    "components/ReportExportBar.tsx":
        "the export set for surfaces keeping their own rendering — takes the page's "
        "StandardFilterValue through its `filters` prop",
}
# ── (i) THE SCREEN SAYS IT TOO (owner ask 2026-12-15, §CORE-90) ───────────────────────────────────
# The two frames that render a report's own filter controls, each named with why it is in the roster.
# (i) derives the same set from the source and holds the two equal, so a third frame cannot start
# narrowing a report silently and an existing one cannot stop saying so.
SCREEN_FRAMES = {
    "components/StandardFilterBar.tsx":
        "the shared bar — owns period/market/store/person/manager, so it names those",
    "components/ReportShell.tsx":
        "the universal frame — owns its month, day range, rep/store pickers and typed clauses, and "
        "names ONLY those, because most pages render the bar beside it over the same value",
}
# The on-screen line is found by the ACCESSIBLE NAME it is announced under, not by a variable name:
# the name is the thing a reader (or a screen reader) actually gets, and a renamed local would
# otherwise slip past.
SCREEN_LABEL = 'aria-label="Filters narrowing this report"'
SCREEN_LIVE = re.compile(r'role="status"[^>]*aria-live="polite"|aria-live="polite"[^>]*role="status"',
                         re.S)

# A component BUILDS an export payload when it constructs one for the export buttons. That is the
# shape that can silently stop naming its filters; a page that merely holds an ExportPayload type
# import does not.
BUILDS_PAYLOAD = re.compile(r"\):\s*ExportPayload\s*=>|:\s*ExportPayload\s*=\s*\{")
ANSWERS_SCOPE = re.compile(r"\bscope:\s")

P = F = 0


def check(label, ok, detail=""):
    global P, F
    if ok:
        P += 1
        print("  PASS  %s" % label)
    else:
        F += 1
        print("  FAIL  %s   %s" % (label, str(detail)[:500]))


def read(path):
    if not os.path.exists(path):
        return ""
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def walk(root, exts):
    for base, _dirs, files in os.walk(root):
        if "node_modules" in base or "__tests__" in base:
            continue
        for name in files:
            if name.endswith(exts):
                full = os.path.join(base, name)
                yield os.path.relpath(full, root).replace(os.sep, "/"), read(full)


# ══ (a) ONE SENTENCE BUILDER ══════════════════════════════════════════════════════════════════════
scope_src = read(SCOPE_HOME)
check("(a) app/core/export_scope.py exists", bool(scope_src.strip()), SCOPE_HOME)
scope_code = py_code_only(scope_src)
check("(a) it defines sentence() and normalize()",
      "def sentence(" in scope_code and "def normalize(" in scope_code)

# THE NEEDLE IS THE PREFIX THE FILE PRINTS, matched in CODE only — prose quoting it (this docstring
# quotes it repeatedly, and so does the migration) must never make the sweep pass or fail. Each
# candidate's strings are what is searched, so a comment explaining the defect cannot trip it.
FILTERS_PREFIX = re.compile(r"""["'`]\s*Filters:""")
builders = set()
for root, exts in ((BE, (".py",)), (FE, (".ts", ".tsx"))):
    strip = py_code_only if root is BE else js_code_only
    for rel, src in walk(root, exts):
        if root is BE and rel.startswith("tests/"):
            continue
        if root is BE and rel.startswith("harness_"):
            continue
        if FILTERS_PREFIX.search(strip(src)):
            builders.add(("backend/" if root is BE else "frontend/src/") + rel)
check("(a) exactly ONE place composes the 'Filters:' line, and it is the one home",
      builders == {"backend/app/core/export_scope.py"}, sorted(builders))

# ══ (b) THE THREE STATES STAY THREE ═══════════════════════════════════════════════════════════════
sys.path.insert(0, BE)
from app.core import export_scope as _es                      # noqa: E402

_listed = _es.sentence([{"label": "Markets", "values": ["NYC", "NJ", "LI"]}])
_empty = _es.sentence([])
_undeclared = _es.sentence(None)
check("(b) a narrowed file names its filters", "Markets" in _listed and "NYC" in _listed, _listed)
check("(b) the three states are three different sentences",
      len({_listed, _empty, _undeclared}) == 3, [_listed, _empty, _undeclared])
check("(b) none of the three is blank — a file always says something about its scope",
      all(s.strip() for s in (_listed, _empty, _undeclared)))
check("(b) an UNUSABLE scope degrades to 'not declared', never to 'none'",
      all(_es.sentence(j) == _undeclared for j in ("junk", 42, [1, 2], [{"values": ["x"]}], [None])))
check("(b) normalize keeps the three states apart for the audit row",
      _es.normalize(None) is None and _es.normalize([]) == [] and _es.normalize("junk") is None)
check("(b) the sentence is bounded so it cannot run off a PDF footer",
      len(_es.sentence([{"label": "L" * 500, "values": ["V" * 500] * 20}])) <= _es.MAX_SENTENCE)
check("(b) the audited row keeps the WHOLE pick the sentence abbreviates",
      len(_es.normalize([{"label": "S", "values": [str(i) for i in range(12)]}])[0]["values"]) == 12)
check("(b) a browser-supplied label cannot punctuate like our own watermark fields",
      _es.sentence([{"label": "a · b = c", "values": ["d · e"]}]).count("·") == 0)

# ══ THE WATERMARK IS BUILT ONCE, AND CARRIES THE SCOPE ════════════════════════════════════════════
core_code = py_code_only(read(CORE_ROUTER))
WATERMARK_BUILD = re.compile(r"watermark\s*=\s*f?[\"']")
check("(a) exactly one watermark builder in core/router.py",
      len(WATERMARK_BUILD.findall(core_code)) == 1, WATERMARK_BUILD.findall(core_code))
check("(a) the watermark dereferences the one home rather than wording the scope itself",
      "export_scope.sentence(" in core_code and "scope_text" in core_code)
# THE FIELD IS DELIBERATELY UNTYPED. `list | None` made a scalar scope 422 the whole request, and
# `governExport` swallows that — so the file exported with NO watermark at all, losing the who and the
# when to a malformed footer. The shape is validated in ONE place (`export_scope.normalize`); a type
# here would be a second validator that can REFUSE, which this field must never do.
check("(a) the export-event body accepts a scope",
      re.search(r"^\s*scope:\s*Any\s*=\s*None", core_code, re.M) is not None)
check("(a) …and cannot refuse a request over its shape",
      re.search(r"scope:\s*(list|dict|str|int)\b", core_code) is None)
check("(a) the audited row stores BOTH the structured pick and the stamped sentence",
      '"scope"' in core_code and '"scope_text"' in core_code)

# ══ (c) THE BROWSER SENDS IT, AND SENDS ABSENCE AS ABSENCE ════════════════════════════════════════
lib_code = js_code_only(read(EXPORT_LIB))
check("(c) governExport takes a scope and sends it to /core/export-event",
      re.search(r"scope\??:\s*ExportScopeItem\[\]", lib_code) is not None
      and re.search(r"^\s*scope,\s*$", lib_code, re.M) is not None)
check("(c) …and does NOT default it to [] — that would erase 'not declared' platform-wide",
      re.search(r"scope:\s*(scope\s*\|\|\s*\[\]|\[\])", lib_code) is None)
check("(c) auditExport forwards the payload's own scope",
      "p.scope" in lib_code)
check("(c) ExportPayload declares the field", re.search(r"scope\?:\s*ExportScopeItem\[\]", lib_code) is not None)

# ══ (d) EVERY SHARED EXPORT BAR ANSWERS THE QUESTION ══════════════════════════════════════════════
derived_bars = set()
for rel, src in walk(FE, (".tsx",)):
    if not rel.startswith("components/"):
        continue
    code = js_code_only(src)
    if BUILDS_PAYLOAD.search(code) and "ExportButtons" in code:
        derived_bars.add(rel)
check("(d) the derived set of shared export bars IS the named roster",
      derived_bars == set(EXPORT_BARS), sorted(derived_bars ^ set(EXPORT_BARS)))
for rel, why in sorted(EXPORT_BARS.items()):
    code = js_code_only(read(os.path.join(FE, *rel.split("/"))))
    check("(d) %s answers 'which filters' in its payload  [%s]" % (rel, why[:48]),
          bool(ANSWERS_SCOPE.search(code)))
    check("(d) %s derives it rather than wording it" % rel,
          "describeStandardFilters" in code or "ExportScopeItem" in code)

# ══ (e) EVERY NARROWING THE VALUE SHAPE CARRIES IS NAMED ══════════════════════════════════════════
std_src = read(STD_FILTERS)
std_code = js_code_only(std_src)
_decl = re.search(r"export type StandardFilterValue\s*=\s*\{(.*?)\n\}", std_code, re.S)
check("(e) StandardFilterValue's declaration is readable", _decl is not None)
# A key NARROWS when it can remove rows. `sort` reorders and removes none, and `period`/`periodTo` are
# the date window the describe function reads as one item — both named here with their reason so the
# excuse cannot rot into "whatever this harness forgot".
NOT_A_NARROWING = {"sort": "reorders the rows and removes none of them"}
# A RESOLUTION IS NOT A SECOND NARROWING (§CORE-87). `storeKeys` holds the same stores as `stores`
# spelled every way the roster knows them, and `repKeys` the same people by name AND employee id.
# They exist so a report keyed on a carrier code or an id matches a pick made by address or by name.
# The footer must print what the READER TICKED — a footer reading "39 stores" to somebody who ticked
# 19 is a figure they carry away and act on — so describing them would make the account wrong rather
# than fuller. The excuse cannot hide a narrowing: a resolution is only ever consulted while its own
# pick is non-empty, which is asserted below, so there is no state in which one of these removes a
# row that `stores`/`reps` does not already account for.
A_RESOLUTION_OF = {"storeKeys": "stores", "repKeys": "reps"}
NOT_A_NARROWING.update({k: "a resolution of %s, which IS described" % v
                        for k, v in A_RESOLUTION_OF.items()})
DESCRIBED_AS_A_PAIR = {"period": "read together with periodTo as one Dates item",
                       "periodTo": "read together with period as one Dates item"}
# A KEY CAN BE READ THROUGH ITS OWN ONE HOME RATHER THAN RAW, AND THAT IS BETTER, NOT WORSE. This
# assertion first demanded a literal `s.<key>` and went red on `showInactive` — which IS described,
# via `isStandardInactiveShown(s)`, the module's declared reader for "are inactive rows being shown"
# (§CORE-45 put it there precisely so nothing reads the raw flag). A lock that forces a caller to
# bypass a one home is wrong in shape, so each such key names its reader here, and the reader must
# be the one this module actually exports — a renamed reader fails the build rather than silently
# excusing its key.
READ_THROUGH = {"showInactive": "isStandardInactiveShown"}
for _k, _fn in sorted(READ_THROUGH.items()):
    check("(e) %s's declared reader %s() is exported by the module" % (_k, _fn),
          re.search(r"export function %s\(" % re.escape(_fn), std_code) is not None)
_keys = set(re.findall(r"^\s{2}(\w+)\??:", _decl.group(1) if _decl else "", re.M))
_narrowing = _keys - set(NOT_A_NARROWING)
_describe = re.search(r"export function describeStandardFilters\(.*?\n\}", std_code, re.S)
check("(e) describeStandardFilters is present", _describe is not None)
_body = _describe.group(0) if _describe else ""


def _reads(key):
    if ("s.%s" % key) in _body or ("sel.%s" % key) in _body:
        return True
    fn = READ_THROUGH.get(key)
    return bool(fn) and ("%s(" % fn) in _body


_unread = sorted(k for k in _narrowing if not _reads(k))
check("(e) every narrowing key of the value shape is read by the describe function",
      not _unread, {"narrowing": sorted(_narrowing), "unread": _unread})
check("(e) the pair keys are named with their reason, so the excuse cannot rot",
      set(DESCRIBED_AS_A_PAIR) <= _keys)
check("(e) a sort is deliberately NOT described", "s.sort" not in _body and "sel.sort" not in _body)
check("(e) the manager pick's empty-coverage case is described, not read as 'no filter'",
      "managerPickIsEmpty" in _body)
# THE EXCUSE ABOVE IS ONLY TRUE WHILE A RESOLUTION CANNOT NARROW ON ITS OWN. The matcher reads
# `storeKeys` in place of `stores`, but ONLY inside a branch guarded by the pick's own length — so a
# resolution left behind an emptied pick is inert, and no narrowing can live in a key the footer does
# not print. If that guard is ever rewritten to test the resolution instead, this goes red.
_match = re.search(r"export function matchesStandardFilter[^(]*\(.*?\n\}", std_code, re.S)
check("(e) the matcher is readable", _match is not None)
_mbody = _match.group(0) if _match else ""
for _res, _pick in sorted(A_RESOLUTION_OF.items()):
    check("(e) %s is only consulted while %s itself is non-empty" % (_res, _pick),
          re.search(r"if\s*\(\s*sel\.%s\.length[^)]*\)\s*\{[^}]*sel\.%s"
                    % (re.escape(_pick), re.escape(_res)), _mbody, re.S) is not None,
          _res)
check("(e) control: the keys excused as resolutions are declared on the value shape",
      set(A_RESOLUTION_OF) <= _keys, sorted(_keys))

# ══ (f) THE REPORTED REPORT IS WIRED, TO THE VALUE ITS NUMBERS USED ═══════════════════════════════
mtd_code = js_code_only(read(EXEC_MTD))
_bar = re.search(r"<ReportExportBar[^>]*?/>", mtd_code, re.S)
check("(f) Executive MTD's export bar is found", _bar is not None)
_bartext = _bar.group(0) if _bar else ""
check("(f) …and it passes a filter value", re.search(r"filters=\{(\w+)\}", _bartext) is not None, _bartext[:300])
_passed = re.search(r"filters=\{(\w+)\}", _bartext)
_name = _passed.group(1) if _passed else ""
# THE SAME VALUE THE NUMBERS WERE COMPUTED UNDER. A footer naming a different narrowing from the one
# the server applied would be worse than none at all: it would be a wrong account rather than a
# missing one. The page sends its filters to the server as stores/markets/reps off this same value.
check("(f) …the SAME value the page sends to the server as stores/markets/reps",
      bool(_name) and re.search(r"%s\.(stores|markets|reps)\b" % re.escape(_name), mtd_code) is not None,
      _name)

# ══ (g) A PROJECTION IS A FUNCTION OF A TOTAL (§CORE-85.7) ═════════════════════════════════════
mt_code = py_code_only(read(MONTH_TREND))
check("(g) month_trend.carry is the one home for carrying a figure at a resolved factor",
      "def carry(" in mt_code)
from app.modules.commcalc import month_trend as _mt           # noqa: E402
check("(g) the projection of a total does not depend on how the total was split up",
      len({_mt.carry(sum(g), 2.384615, unit='count')
           for g in ([466], [233, 233], [1] * 466,
                     [58, 53, 47, 39, 38, 31, 27, 25, 22, 21, 21, 19, 18, 18, 16, 13])}) == 1)
check("(g) carry agrees with project over the same complete window",
      _mt.carry(466, _mt.factor({'complete': True, 'elapsed': 13, 'days_in_month': 31}), unit='count')
      == _mt.project(466, {'complete': True, 'elapsed': 13, 'days_in_month': 31}, unit='count'))

cc_code = py_code_only(read(COMMCALC_ROUTER))
_exec_block = cc_code[cc_code.find("def _exec_mtd("):]
_exec_block = _exec_block[:_exec_block.find("\n@router.get(\"/exec-mtd/")] or _exec_block[:400000]
PROJECTED = ("trending_box", "trending_acc_sales", "trending_acc_plus_setup")
for k in PROJECTED:
    # Every assignment of a projected key inside the report must go through the one home. An inline
    # `* trend_factor` is the copy that let the rows round individually and the total sum them.
    _assigns = re.findall(r"['\"]?%s['\"]?\s*[:=]\s*([^\n,]+)" % k, _exec_block)
    _inline = [a for a in _assigns if "trend_factor" in a and "_month_trend.carry" not in a]
    check("(g) every %s in Executive MTD is projected through the one home" % k,
          not _inline, _inline)
_totals = re.search(r"def _totals\(rowset, label_key\):(.*?)\n        return t", _exec_block, re.S)
check("(g) _totals is readable", _totals is not None)
_tbody = _totals.group(1) if _totals else ""
_summed = re.search(r"for k in \((.*?)\):", _tbody, re.S)
_summed_keys = set(re.findall(r"'(\w+)'", _summed.group(1) if _summed else ""))
check("(g) the TOTAL row no longer SUMS the projected figures",
      not (_summed_keys & set(PROJECTED)), sorted(_summed_keys & set(PROJECTED)))
check("(g) …it projects each of them from the total it is a projection of",
      all(re.search(r"t\['%s'\]\s*=\s*_month_trend\.carry\(" % k, _tbody) for k in PROJECTED))

# ══ THE PENDING REGISTER IS SHRINK-ONLY ═══════════════════════════════════════════════════════════
# The surfaces that do not yet pass a filter value. Their footer says so in words, which is the whole
# point of state three — but the debt is counted here so it can only go down.
pend = [ln.strip() for ln in read(PENDING).splitlines()
        if ln.strip() and not ln.strip().startswith("#")]
_declared_total = None
for ln in read(PENDING).splitlines():
    m = re.match(r"#\s*COUNT:\s*(\d+)", ln.strip())
    if m:
        _declared_total = int(m.group(1))
check("(ratchet) the pending register declares its own count", _declared_total is not None)
check("(ratchet) the register holds exactly the count it declares",
      _declared_total == len(pend), {"declared": _declared_total, "listed": len(pend)})
_wired = [p for p in pend if "filters={" in js_code_only(read(os.path.join(FE, *p.split("/"))))]
check("(ratchet) no surface on the pending list has quietly been wired without leaving it",
      not _wired, _wired)

# ══ (i) A NARROWED REPORT SAYS SO ON THE SCREEN, NOT ONLY IN THE FILE ═════════════════════════════
# §CORE-85 made the FILE state what produced it. The screen kept the older blindness: a date
# narrowing was stated in words while market, store, person and manager sat as counts inside
# dropdowns — which is how a reader takes 4 activations for a month's work (the owner's follow-up,
# 2026-12-15: a rep alone had 30 across three stores). The screen and the file must name the SAME
# narrowing, which is why both read `describeStandardFilters` instead of wording it twice.
derived_frames = set()
for rel, src in walk(FE, (".tsx",)):
    if not rel.startswith("components/"):
        continue
    if SCREEN_LABEL in js_code_only(src):
        derived_frames.add(rel)
check("(i) the derived set of frames that say what narrowed the report IS the named roster",
      derived_frames == set(SCREEN_FRAMES), sorted(derived_frames ^ set(SCREEN_FRAMES)))
for rel, why in sorted(SCREEN_FRAMES.items()):
    code = js_code_only(read(os.path.join(FE, *rel.split("/"))))
    check("(i) %s says on screen what is narrowing it  [%s]" % (rel, why[:44]),
          SCREEN_LABEL in code)
    check("(i) %s DERIVES that from the one home rather than wording it" % rel,
          "describeStandardFilters" in code)
    check("(i) %s announces it to a screen reader, not only to the eye" % rel,
          bool(SCREEN_LIVE.search(code)))

_bar_code = js_code_only(read(FILTER_BAR))
check("(i) the bar asks the one home with the value it renders",
      re.search(r"describeStandardFilters\(\s*value\b", _bar_code) is not None)
check("(i) …and names a manager pick the way the footer does, empty coverage included",
      "managerLabels" in _bar_code and "managerPickIsEmpty" in _bar_code)
check("(i) an UNNARROWED screen says nothing — the pickers beside it already say it",
      re.search(r"scopeItems\.length\s*>\s*0\s*&&", _bar_code) is not None)

_shell_code = js_code_only(read(REPORT_SHELL))
# EACH SURFACE NAMES WHAT IT OWNS. 18 pages render both frames over one value, so a shell that put
# the bar's picks on screen too would print one narrowing twice — while the FILE must still carry
# both, because it has no bar beside it to read.
_own = re.search(r"const ownScope = useMemo\(\(\): ExportScopeItem\[\] => \{(.*?)"
                 r"\n  \}", _shell_code, re.S)
check("(i) the shell derives its OWN narrowings separately", _own is not None)
check("(i) …and its own list does NOT re-describe the shared bar's pick",
      _own is not None and "describeStandardFilters" not in _own.group(1), (_own.group(1)[:200] if _own else ""))
check("(i) …while the EXPORTED file still carries both",
      re.search(r"const shellScope = useMemo\(\s*\(\): ExportScopeItem\[\] =>\s*\[\s*\.\.\.\(filters \? describeStandardFilters\(filters\) : \[\]\),\s*\.\.\.ownScope",
                _shell_code) is not None)
check("(i) …and the payload sends the union, not the screen's half",
      re.search(r"scope:\s*shellScope\b", _shell_code) is not None)
check("(i) the shell's own pickers can be NAMED by a screen reader",
      _shell_code.count("aria-label={`Filter by ${") >= 2)

# ══ (h) NEGATIVE CONTROLS — every assertion above can go red ══════════════════════════════════════
check("(h) control: the 'Filters:' needle fires on a second builder's CODE",
      bool(FILTERS_PREFIX.search(js_code_only("const w = `Filters: ${x}`"))))
check("(h) control: …and NOT on prose that quotes it",
      not FILTERS_PREFIX.search(js_code_only("// the footer reads Filters: none when nothing is picked")))
check("(h) control: …nor on a block comment quoting it",
      not FILTERS_PREFIX.search(js_code_only("/* stamps \"Filters: …\" onto the sheet */")))
check("(h) control: the default-to-empty needle fires on the form it forbids",
      re.search(r"scope:\s*(scope\s*\|\|\s*\[\]|\[\])", "body: { scope: scope || [] }") is not None)
check("(h) control: …and not on the form that shipped",
      re.search(r"scope:\s*(scope\s*\|\|\s*\[\]|\[\])", "body: { report, format, scope, }") is None)
check("(h) control: a payload builder with no scope is detected as not answering",
      not ANSWERS_SCOPE.search("const buildPayload = (): ExportPayload => ({ title, sheets })"))
check("(h) control: a payload builder is recognised by its shape, not its name",
      bool(BUILDS_PAYLOAD.search("const anyName = (): ExportPayload => ({})")))
check("(h) control: a narrowing key the describe function ignores is caught",
      "managers" in sorted(k for k in {"stores", "managers"} if ("s.%s" % k) not in "if (s.stores) {}"))
check("(h) control: a key read through its declared one home still counts as read",
      _reads("showInactive") and "isStandardInactiveShown" in _body)
check("(h) control: …but an undeclared reader does NOT excuse a key",
      not (lambda k: bool(READ_THROUGH.get(k)) and ("%s(" % READ_THROUGH.get(k, "x")) in _body)("markets")
      or "s.markets" in _body)
check("(h) control: summing a projected key in the totals list would be caught",
      bool({"trending_box"} & set(re.findall(r"'(\w+)'", "'acc_sales', 'trending_box',"))))
check("(h) control: an inline projection would be caught",
      bool([a for a in ["round(ta * trend_factor)"] if "trend_factor" in a and "_month_trend.carry" not in a]))
check("(h) control: a typed scope field — one that could 422 an export — is caught",
      re.search(r"scope:\s*(list|dict|str|int)\b", "    scope: list | None = None") is not None)
check("(h) control: …and the untyped form is not",
      re.search(r"scope:\s*(list|dict|str|int)\b", "    scope: Any = None") is None)
check("(h) control: the grain-independence property can fail",
      len({sum(round(n * 2.384615) for n in g)
           for g in ([466], [58, 53, 47, 39, 38, 31, 27, 25, 22, 21, 21, 19, 18, 18, 16, 13])}) == 2)

check("(h) control: a frame that renders the line is found by its accessible NAME, not a variable",
      SCREEN_LABEL in js_code_only('<div role="status" aria-label="Filters narrowing this report">'))
check("(h) control: …and prose quoting that name does not satisfy it",
      SCREEN_LABEL not in js_code_only('// renders aria-label="Filters narrowing this report" below'))
check("(h) control: a frame that shows the line WITHOUT asking the one home would be caught",
      "describeStandardFilters" not in js_code_only(
          '<div aria-label="Filters narrowing this report">{`Stores: ${sel.stores}`}</div>'))
check("(h) control: a shell that re-described the bar's pick in its OWN list would be caught",
      "describeStandardFilters" in "out.push(...describeStandardFilters(filters))")
check("(h) control: a line rendered unconditionally — 'Filters: none' on every screen — is caught",
      re.search(r"scopeItems\.length\s*>\s*0\s*&&", "{scopeItems.map(i => <b>{i.label}</b>)}") is None)

# ── wired, or it is not a lock ────────────────────────────────────────────────────────────────────
wf = read(WORKFLOW)
check("(wired) this lock runs in carrier-vocab-guard.yml", "harness_export_states_its_filters.py" in wf)

print("\n%d passed, %d failed" % (P, F))
if F:
    print("\n  An export must say what it rests on. Build the scope ONCE "
          "(app/core/export_scope.sentence),\n"
          "  derive it from the value the shared filter bar drives "
          "(describeStandardFilters), and keep\n"
          "  'not declared' distinct from 'none active' — a surface that cannot answer must say so\n"
          "  rather than imply the file holds everything. Projected figures: project the TOTAL, "
          "never\n  sum the rows' projections (month_trend.carry).")
    sys.exit(1)
print("OK — one sentence builder, %d shared export bar(s) all answering, %d narrowing key(s) all "
      "named, %d surface(s) still pending." % (len(EXPORT_BARS), len(_narrowing), len(pend)))
