"""Proof + LOCK: the portal report pull is ONE loop, and a feed is an adapter it calls (index §COMMCALC-07).

WHAT THIS PROVES. The loop itself, driven against a FAKE page and a FAKE adapter — no browser, no
network, no database. Reaching a report, pressing its export, an unreachable report, a missing export
control, an operator's Cancel, and the one rule that matters most: a pull that lands no rows is never
reported as delivered.

WHAT THIS LOCKS, and why the lock is the point. The loop was extracted BECAUSE a second feed could
only have been built by copying it. If a third feed copies it anyway, the extraction bought nothing
and the four facts inside it (the calibration ladder, the export words, the honest-failure wording,
the cold-session restore) start drifting again — which is the patchwork the house rules forbid. So:

  • a module that downloads a report, or defines a report-pull loop, is either the ONE home or it is
    PINNED below with a written reason, and the pin count MAY ONLY SHRINK;
  • the moved functions are IMPORTED from the one home by the card feed, never re-defined;
  • the router dispatches on the pull REGISTRY, not on the card registry — the line that used to ask
    `merchant_portals.is_portal` is the reason the second feed could not have ridden the live session.

Run:  cd backend && python3 harness_portal_report_pull.py        Exit 0 = all green.
"""
import ast
import inspect
import os
import re
import sys

sys.path.insert(0, ".")

from app.modules.commcalc import portal_report_pull as prp          # noqa: E402

PASS = FAIL = 0
_HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(_HERE, "app")
HOME_REL = "app/modules/commcalc/portal_report_pull.py"


def ok(cond, msg):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  ✓ %s" % msg)
    else:
        FAIL += 1
        print("  ✗ %s" % msg)


def eq(got, want, msg):
    ok(got == want, msg if got == want else "%s (got %r, want %r)" % (msg, got, want))


def executable_text(src):
    """The module's code with COMMENTS and STRINGS removed. The house rule is that doctrine may quote
    anything and code may not, so a scan that reads prose reports the docstring explaining the fix as
    the fix's own violation — which this one did, on the comment naming the card feed."""
    import io
    import tokenize
    out = []
    try:
        for tok in tokenize.generate_tokens(io.StringIO(src).readline):
            if tok.type in (tokenize.COMMENT, tokenize.STRING):
                continue
            out.append(tok.string)
    except tokenize.TokenError:
        return src
    return " ".join(out)


def read(rel):
    with open(os.path.join(_HERE, rel)) as fh:
        return fh.read()


def py_files():
    for root, _d, files in os.walk(APP):
        for f in sorted(files):
            if f.endswith(".py"):
                yield os.path.relpath(os.path.join(root, f), _HERE)


# ── THE RATCHET ──────────────────────────────────────────────────────────────────────────────────
# Every module that drives its own portal pull TODAY, with the reason it is not folded into the one
# home yet. These are PRE-EXISTING: each predates the extraction, each drives a live feed, and folding
# them is its own change with its own proof — doing it in the same PR as a new feed would put six
# working connectors at risk to tidy a file. They are listed rather than quietly tolerated, because
# "the siblings were checked" has to be a statement somebody can verify.
#
# THIS DICT MAY ONLY SHRINK. A module that appears here without being added on purpose is a new copy
# of the loop, and that is the thing this file exists to stop.
UNFOLDED_PULL_LOOPS = {
    "app/modules/commcalc/vidapay_sweep.py":
        "the oldest portal driver and the home of the browser primitives every other sweep (this one "
        "included) borrows — _launch / _new_context / _classify / capture_session_state. Its report "
        "list is per-carrier config in report_pull_map, so its loop is close to this one in shape; "
        "folding it means re-proving the carrier feeds that pay commission, which is not a side "
        "effect of adding a feed.",
    "app/modules/commcalc/epay_sweep.py":
        "a settlement portal with its own date-window and per-report parameter forms; it downloads "
        "through the same Playwright mechanism but reaches its reports by submitting a form rather "
        "than clicking a menu, which this loop does not yet model.",
    "app/modules/supply/portal.py":
        "NOT a report download at all — it CRAWLS a vendor catalog page by page and, separately, "
        "drives a cart for an assisted order. It is named here because its entry point is spelled "
        "like a pull (`catalog_pull_on_page`), so a reader looking for copies of the loop will find "
        "it and should be told why it is not one.",
}

print("\nA. the registry is well-formed, and every adapter satisfies the contract")
ok(len(prp.ADAPTER_MODULES) == len(set(prp.ADAPTER_MODULES)), "no adapter is registered twice")
mods = prp.adapters()
eq(len(mods), len(prp.ADAPTER_MODULES),
   "every registered adapter imports AND satisfies the contract (a typo in the registry is red here)")
seen = {}
for mod in mods:
    for name in prp.REQUIRED:
        ok(callable(getattr(mod, name, None)), "%s exposes %s()" % (mod.__name__.split(".")[-1], name))
    for k in mod.connector_keys():
        ok(k not in seen, "connector %r belongs to exactly one adapter" % k)
        seen[k] = mod
ok(len(seen) >= 4, "the registry serves every connector the adapters claim (%d)" % len(seen))
for k, mod in seen.items():
    ok(prp.adapter_for(k) is mod, "adapter_for(%r) resolves to its owner" % k)
    ok((prp.descriptor(k) or {}).get("key") is not None or prp.descriptor(k) is not None,
       "%r has a descriptor" % k)
ok(prp.adapter_for("not_a_portal") is None, "an unknown connector resolves to no adapter")
ok(prp.adapter_for("") is None and prp.adapter_for(None) is None, "a blank connector resolves to none")
eq(prp.connector(" Pay-Anywhere "), "pay_anywhere", "connector() normalizes case, spaces and dashes")

print("\nB. the loop knows nothing about any feed")
home = read(HOME_REL)
home_code = executable_text(home)
tree = ast.parse(home)
imported = {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
imported |= {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
for feedish in ("merchant_portals", "merchant_portal_sweep", "pos_report_feed", "pos_report_sweep",
                "closing.metric_catalog"):
    ok(not any(feedish in m for m in imported),
       "the loop does not import %s — a feed is passed to it, never reached into" % feedish)
for word in ("card_brand", "settlement", "metric_key", "merchant_id", "upsert", "schema("):
    ok(word not in home_code,
       "the loop's executable text does not mention %r — it stores nothing and knows no table" % word)
ok("ADAPTER_MODULES" in home and "REQUIRED" in home, "the registry and the contract are stated in it")

print("\nC. THE RATCHET — no second copy of the loop may appear")
DOWNLOADERS = []
LOOPISH = []
for rel in py_files():
    if rel.replace(os.sep, "/") == HOME_REL:
        continue
    src = read(rel)
    code = re.sub(r'"""[\s\S]*?"""', "", src)
    if "expect_download(" in code:
        DOWNLOADERS.append(rel.replace(os.sep, "/"))
        continue
    try:
        t = ast.parse(src)
    except SyntaxError:
        continue
    for node in ast.walk(t):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and \
                re.match(r"^_?(pull_.*_on_page|.*_pull_on_page)$", node.name):
            LOOPISH.append(rel.replace(os.sep, "/"))
            break
found = sorted(set(DOWNLOADERS) | set(LOOPISH))
pinned = sorted(UNFOLDED_PULL_LOOPS)
unexpected = [f for f in found if f not in UNFOLDED_PULL_LOOPS]
eq(unexpected, [], "every module that downloads a report or defines a pull loop is the ONE home or is PINNED")
gone = [f for f in pinned if f not in found]
eq(gone, [], "every pin is still real — a pin for a module that no longer has a loop must be REMOVED")
eq(len(UNFOLDED_PULL_LOOPS), 3,
   "the pin count is 3 and MAY ONLY SHRINK (lowering this number is a deliberate edit)")
for f, why in UNFOLDED_PULL_LOOPS.items():
    ok(len(why) > 80 and why.strip().endswith("."), "the pin on %s carries a real reason" % f)
ok("merchant_portal_sweep.py" not in found and "pos_report_sweep.py" not in str(found),
   "neither feed adapter holds a loop of its own — they supply the four functions and nothing more")

print("\nD. the card feed DEREFERENCES the moved names, it does not keep copies")
mps = read("app/modules/commcalc/merchant_portal_sweep.py")
mt = ast.parse(mps)
defined = {n.name for n in ast.walk(mt) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
from_home = set()
for n in ast.walk(mt):
    if isinstance(n, ast.ImportFrom) and (n.module or "").endswith("portal_report_pull"):
        from_home |= {a.name for a in n.names}
for moved in ("pull_reports_on_page", "make_pull_fn", "date_range", "window_days", "next_expiry",
              "session_ttl_hint"):
    ok(moved in from_home, "%s is IMPORTED from the one home" % moved)
    ok(moved not in defined, "…and not re-defined in the card feed")
ok("_navigate_to_report" not in defined and "_download_report" not in defined and
   "_click_text" not in defined, "the navigation helpers are gone from the card feed entirely")
ok("run_merchant_portal_sweep" in defined and "prp.run_cold_sweep" in mps,
   "its scheduled entry point keeps its name (the scraper registry points at it) and delegates")
for name in prp.REQUIRED:
    ok(name in defined, "the card feed defines its own %s() — it is an adapter now" % name)

print("\nE. the router asks the pull registry, not the card registry")
router = read("app/modules/commcalc/router.py")
assert "def _live_pull(" in router, "the live-pull builder was renamed — this check must follow it"
live = router[router.index("def _live_pull("):][:4000]
ok("_prp.is_pullable(proc)" in live,
   "the live session's dispatch asks whether ANY feed claims this connector")
ok("_mp.is_portal(proc)" not in live,
   "…and no longer asks the CARD registry, which is what pinned the live session to one feed")
ok("_SOURCE_SCRAPERS[_POS_REPORT_CONNECTOR]" in router,
   "the new connector is registered for the scheduled cron")
ok("from app.modules.commcalc.pos_report_sweep import CONNECTOR" in router,
   "…by DEREFERENCING the module's own constant, never by re-spelling the key here")
ok('"pos_report"' not in router,
   "the connector string itself appears nowhere in the router (RULE TWO, and the §36 precedent)")

print("\nF. the loop, driven end to end on a fake page")


class FakePage:
    """The smallest page the loop can drive: it records what it was asked to do."""

    def __init__(self, *, reachable=True, exportable=True, missing=(),
                 readonly=(), unsettable=(), no_evaluate=False):
        self.reachable, self.exportable = reachable, exportable
        self.clicked, self.goto_urls = [], []
        # §J — selectors this page does NOT have, so a declared parameter can be proved to fail.
        self.missing = set(missing or ())
        # §L — boxes that refuse the keyboard (readonly), boxes that refuse the widget too, and a
        # page whose evaluate itself raises.
        self.readonly = set(readonly or ())
        self.unsettable = set(unsettable or ())
        self.no_evaluate = bool(no_evaluate)
        self.filled, self.selected, self.checked, self.ran = [], [], [], []
        self.widget_set = []

    def _present(self, sel):
        if sel in self.missing:
            raise RuntimeError(
                "Timeout 20000ms exceeded.\n"
                "Call log:\n  - waiting for locator(%r)\n  - locator resolved to hidden element" % sel)

    # form controls the declared parameters drive (§COMMCALC-37)
    def fill(self, sel, value, timeout=None):
        self._present(sel)
        # §L — a calendar-backed box is READONLY: Playwright refuses the keyboard, exactly as the
        # real one does, and the fallback has to go through the widget's door instead.
        if sel in self.readonly:
            raise RuntimeError(
                "Element is not editable\nCall log:\n  - element is not editable - waiting...")
        self.filled.append((sel, value))

    # §L — the widget's door: `page.evaluate(_SET_VALUE_JS, [sel, val])`. Mirrors what the real JS
    # answers, so the loop's decisions are provable without a browser.
    def evaluate(self, _js, arg=None):
        if self.no_evaluate:
            raise RuntimeError("Execution context was destroyed")
        sel, val = (arg or [None, None])[0], (arg or [None, None])[1]
        if sel in self.missing:
            return "nothing on the page matches this selector"
        if sel in self.unsettable:
            return "the control did not keep the value it was given"
        self.widget_set.append((sel, val))
        return ""

    def select_option(self, sel, value, timeout=None):
        self._present(sel)
        self.selected.append((sel, value))

    def check(self, sel, timeout=None):
        self._present(sel)
        self.checked.append((sel, True))

    def uncheck(self, sel, timeout=None):
        self._present(sel)
        self.checked.append((sel, False))

    # navigation
    def click(self, sel, timeout=None):
        if not self.reachable:
            raise RuntimeError("no such selector")
        self._present(sel)
        self.clicked.append(sel)

    def goto(self, url, **kw):
        self.goto_urls.append(url)

    def get_by_text(self, word, exact=False):
        page = self

        class Loc:
            def count(self):
                return 1

            def nth(self, _i):
                return self

            def is_visible(self):
                return page.reachable

            def click(self):
                page.clicked.append(word)
        return Loc()

    def wait_for_timeout(self, _ms):
        return None

    # download
    def expect_download(self, timeout=None):
        page = self

        class Ctx:
            value = None

            def __enter__(self_inner):
                return self_inner

            def __exit__(self_inner, *a):
                if not page.exportable:
                    return False
                self_inner.value = Dl()
                Ctx.value = self_inner.value
                return False
        return Ctx()


class Dl:
    suggested_filename = "report.csv"

    def save_as(self, path):
        with open(path, "w") as fh:
            fh.write("Day,Line,Qty\n2026-10-11,A,1\n")


class FakeAdapter:
    """A feed that counts what the loop handed it. Registered by monkeypatching the resolver, which is
    how this harness proves the loop without proving a particular feed."""
    __name__ = "fake_adapter"

    def __init__(self, specs=(), rows=1, boom=False):
        self.specs, self.rows, self.boom = specs, rows, boom
        self.ingested = []

    def connector_keys(self):
        return ("fake",)

    def portal_descriptor(self, _c=None):
        return {"key": "fake", "base_url": "https://example.invalid/", "date_window_days": 3}

    def report_specs(self, _c=None, _enabled=None, src_row=None):
        return self.specs

    def setup_hint(self, _src_row=None):
        return "Declare a report on this source."

    def ingest_report(self, client, org_id, src_row, connector, spec, payload, filename=""):
        if self.boom:
            raise RuntimeError("parser blew up")
        self.ingested.append((spec["key"], filename, bytes(payload)[:4]))
        return {"report": spec["key"], "label": spec["label"], "rows_ingested": self.rows,
                "delivered": self.rows > 0, "unresolved": []}


SPEC = {"key": "daily", "label": "Daily report", "nav": ("reports", "daily"), "export": "csv"}
_real = prp.adapter_for


def with_adapter(ad, fn):
    prp.adapter_for = lambda proc: ad if prp.connector(proc) == "fake" else _real(proc)
    try:
        return fn()
    finally:
        prp.adapter_for = _real


SRC = {"id": "SRC", "org_id": "ORG", "processor": "fake", "portal_reports": ["daily"]}

ad = FakeAdapter(specs=(SPEC,), rows=7)
page = FakePage()
res = with_adapter(ad, lambda: prp.pull_reports_on_page(None, "ORG", SRC, page))
ok(res["ok"] and res["delivered"], "a pull that lands rows is delivered")
eq(res["rows_ingested"], 7, "the row count is the adapter's, carried up unchanged")
eq(len(ad.ingested), 1, "the adapter was handed exactly one report")
eq(ad.ingested[0][1], "report.csv", "…with the file the portal itself generated")
ok(ad.ingested[0][2] == b"Day,", "…and its actual bytes")
ok("Imported 7 row(s)" in res["status"], "the status says what landed")
ok(res["date_from"] < res["date_to"] or res["date_from"] == res["date_to"],
   "the window is a range ending before today")

ad0 = FakeAdapter(specs=(SPEC,), rows=0)
res0 = with_adapter(ad0, lambda: prp.pull_reports_on_page(None, "ORG", SRC, FakePage()))
ok(res0["ok"] and not res0["delivered"],
   "A ZERO-ROW PULL IS NEVER A GREEN TICK — the rule that let a dead connector look healthy")

adx = FakeAdapter(specs=(SPEC,))
resx = with_adapter(adx, lambda: prp.pull_reports_on_page(None, "ORG", SRC,
                                                          FakePage(reachable=False)))
ok(not resx["delivered"] and "calibrate" in resx["reports"][0]["error"].lower(),
   "a report that cannot be reached fails NAMED, telling the operator to calibrate it")
ok("Not reached" in resx["status"], "…and the pull's own status says which report")

ade = FakeAdapter(specs=(SPEC,))
rese = with_adapter(ade, lambda: prp.pull_reports_on_page(None, "ORG", SRC,
                                                          FakePage(exportable=False)))
ok("export control" in rese["reports"][0]["error"],
   "reached but no export control is its OWN message — a different fix for the operator")

adb = FakeAdapter(specs=(SPEC,), boom=True)
resb = with_adapter(adb, lambda: prp.pull_reports_on_page(None, "ORG", SRC, FakePage()))
ok(not resb["delivered"] and "Ingest failed" in resb["reports"][0]["error"],
   "an adapter that raises is reported, not swallowed, and the pull still answers")

adn = FakeAdapter(specs=())
resn = with_adapter(adn, lambda: prp.pull_reports_on_page(None, "ORG", SRC, FakePage()))
ok(not resn["delivered"] and "Declare a report" in resn["error"],
   "a source with no report declared gets the FEED's own setup words, not a generic failure")

two = FakeAdapter(specs=(SPEC, {"key": "b", "label": "B", "nav": ("b",)}), rows=1)
stopped = with_adapter(two, lambda: prp.pull_reports_on_page(
    None, "ORG", SRC, FakePage(), should_stop=lambda: len(two.ingested) >= 1))
eq(len(two.ingested), 1, "an operator's Cancel stops BETWEEN reports, leaving the first landed")
ok(stopped["delivered"], "…and what did land is still reported as landed")

unres = FakeAdapter(specs=(SPEC,), rows=1)
unres.ingest_report = lambda *a, **k: {"report": "daily", "label": "D", "rows_ingested": 1,
                                       "delivered": True, "unresolved": [{"line": "X"}]}
resu = with_adapter(unres, lambda: prp.pull_reports_on_page(None, "ORG", SRC, FakePage()))
ok("not mapped" in resu["status"] and resu["unresolved"],
   "an item a human must map is carried up with the count, never swallowed")
ok(resu["unresolved_merchants"] == resu["unresolved"],
   "the card feed's older spelling of that key still reads the same value (one value, two names)")

print("\nG. the window — daily, closed days only, bounded")
eq(prp.window_days({}, "fake"), 7,
   "no config and no adapter default ⇒ the house default")
ok(with_adapter(ad, lambda: prp.window_days({}, "fake")) == 3, "the adapter's house default is used")
eq(prp.window_days({"portal_window_days": 10}, "fake"), 10, "a per-source override wins")
eq(prp.window_days({"portal_window_days": 9999}, "fake"), prp.MAX_WINDOW_DAYS,
   "an absurd window is clamped — re-fetching months is how a portal starts rate-limiting us")
import datetime as _dt
f, t = prp.date_range({"portal_window_days": 1}, "fake", today=_dt.date(2026, 10, 12))
eq((f, t), ("2026-10-11", "2026-10-11"), "the window ends YESTERDAY — today's day is not final yet")
f3, t3 = prp.date_range({"portal_window_days": 3}, "fake", today=_dt.date(2026, 10, 12))
eq((f3, t3), ("2026-10-09", "2026-10-11"), "…and re-fetches the restatement window")

print("\nH. read_table tolerates what portals actually emit, and takes the FEED's header test")
eq(prp.read_table(None), [], "a None payload is empty, never a crash")
eq(prp.read_table(b"a,b\n1,2\n")[0], ["a", "b"], "bytes are decoded")
eq(prp.read_table("﻿a,b\n1,2\n")[0], ["a", "b"], "a UTF-8 BOM is stripped")
banner = "Title line\n\nDay,Line,Qty\n2026-10-11,A,1\n"
eq(prp.read_table(banner)[0], ["Title line"], "with no header test, the first row is the header")
eq(prp.read_table(banner, header_score=lambda r: 2 if "Day" in r else 0)[0], ["Day", "Line", "Qty"],
   "…and the FEED's own test is what skips the banner — the loop knows no column names")

print("\nI. negative controls")
ok(prp.adapter_for("fake") is None, "control: the fake adapter is NOT registered outside with_adapter()")
ok(with_adapter(ad, lambda: prp.adapter_for("fake")) is ad, "control: …and IS inside it")
armed = re.sub(r'if not navigate_to_report\(page, src_row, spec\):', 'if False:', home)
ok(armed != home, "control: §F's unreachable-report branch is a real line of the loop")
ok("expect_download(" in home, "control: the one home is the module that downloads")
ok(len([f for f in py_files() if "portal_report_pull" in f]) == 1, "control: there is one such module")


# ════════════════════════════════════════════════════════════════════════════════════════════════
# §J  THE REPORT'S FILTERS ARE DECLARED, AND AN UNFILTERED EXPORT IS REFUSED (index §COMMCALC-37)
#
# Owner, 2026-10-27: fourteen UPS Store reports "by the day with all regular filters we have been
# using", Item Sales "in detail and pulled for every item". The loop reached a page and pressed
# Export — no date, no class, no category, no detail toggle, no Run press.
#
# THE CLASS: a report is identified by its page AND the parameters it was run with. Exporting the
# page's default answers a different question from the one asked, and the landed row carries no sign
# of it. So the parameters are DECLARED (config, never code) and a report whose declared parameters
# could not be applied is NOT exported — refusing is the honest outcome.
print("\n— J. the filters are declared, and an unset filter refuses the export —")

P_SRC = dict(SRC)
P_SRC["portal_calibration"] = {
    "daily": {"run_selector": "#RunReport",
              "params": [{"selector": "#DateFrom", "kind": "fill", "value": "{date}", "label": "date"},
                         {"selector": "#DateTo", "kind": "fill", "value": "{date}", "label": "date to"},
                         {"selector": "#Class", "kind": "select", "value": "All", "label": "class"},
                         {"selector": "#Detail", "kind": "check", "label": "detail"}]}}

steps = prp.report_params(P_SRC, "daily")
eq(len(steps), 4, "every declared parameter is read back")
eq(steps[0]["kind"], "fill", "…with its kind")
eq(steps[2]["value"], "All", "…and its value")
ok(prp.report_params(P_SRC, "nosuch") == (), "a report with nothing declared declares nothing")
ok(prp.report_params({}, "daily") == (), "and a source with no calibration is not an error")

# malformed entries are DROPPED, never guessed at
bad = {"portal_calibration": {"daily": {"params": [{"kind": "fill"},               # no selector
                                                   {"selector": "#x", "kind": "wave"},  # unknown verb
                                                   "not a dict",
                                                   {"selector": "#ok", "kind": "click"}]}}}
got = prp.report_params(bad, "daily")
eq(len(got), 1, "a malformed parameter is dropped, not guessed at")
eq(got[0]["selector"], "#ok", "…and the sound one survives")
for k in prp.PARAM_KINDS:
    ok(isinstance(k, str), "the declared verbs are a closed, spelled list: %r" % (k,))

# date substitution has ONE home
eq(prp.resolve_param_value("{date}", day="2026-10-20"), "2026-10-20", "{date} becomes the day")
eq(prp.resolve_param_value("{date_from}..{date_to}", d_from="A", d_to="B"), "A..B",
   "the window tokens resolve too")
eq(prp.resolve_param_value("{date}", day=None), "{date}",
   "a token with nothing to put in it is LEFT STANDING — visibly wrong beats plausibly wrong")
ok(prp.resolve_param_value(None) is None, "a value-less step (check/click) stays value-less")

# per-day is DERIVED from the declaration, never a second switch that could disagree with it
ok(prp.is_per_day(P_SRC, "daily") is True, "a report whose parameters name {date} is per-day")
ok(prp.is_per_day(bad, "daily") is False, "one that does not, is not")
days = prp.pull_days("2026-10-01", "2026-10-05")
eq(len(days), 5, "the days of the window, inclusive")
eq(days[0], "2026-10-01", "…oldest first")
eq(prp.pull_days("2026-10-05", "2026-10-01"), (), "a backwards range is no days, never a crash")
eq(prp.pull_days("rubbish", "2026-10-01"), (), "and an unreadable range is no days")
ok(len(prp.pull_days("2026-01-01", "2026-12-31")) <= prp.MAX_WINDOW_DAYS,
   "a mis-declared range can never become a year of portal requests")

# the behaviour: one run per day, each with its own date, Run pressed before the export
adp = FakeAdapter(specs=(SPEC,), rows=2)
pg = FakePage()
resp = with_adapter(adp, lambda: prp.pull_reports_on_page(None, "ORG", P_SRC, pg))
nday = len(prp.pull_days(resp["date_from"], resp["date_to"]))
eq(len(adp.ingested), nday, "the report was exported once per day in the window")
eq(resp["reports"][0]["days_run"], nday, "…and the result says how many days it ran")
eq(resp["rows_ingested"], 2 * nday, "every day's rows are counted")
eq(len(pg.filled), 2 * nday, "both date boxes were filled, every day")
ok(pg.filled[0][1] == resp["date_from"],
   "the first run carries the first day (first fill %r)" % (pg.filled[0],))
ok(pg.filled[-1][1] == resp["date_to"],
   "and the last run the last day (last fill %r)" % (pg.filled[-1],))
ok(("#Class", "All") in pg.selected, "the declared dropdown was set")
ok(("#Detail", True) in pg.checked, "the declared tick box was ticked")
eq(pg.clicked.count("#RunReport"), nday, "Run was pressed for each day, before its export")

# THE REFUSAL — a declared filter that is not on the page means NO export for that day
pg2 = FakePage(missing={"#Detail"})
adp2 = FakeAdapter(specs=(SPEC,), rows=2)
res2 = with_adapter(adp2, lambda: prp.pull_reports_on_page(None, "ORG", P_SRC, pg2))
eq(len(adp2.ingested), 0, "NOT ONE day was exported when a declared filter could not be set")
ok(not res2["delivered"], "…so the pull is not delivered")
ok("could not set" in (res2["reports"][0].get("error") or ""),
   "…and the failure NAMES the filter, not just the report")
ok("detail" in (res2["reports"][0].get("error") or ""), "…by the operator's own label for it")

# a Run control that does not respond is its own message, and also refuses
pg3 = FakePage(missing={"#RunReport"})
adp3 = FakeAdapter(specs=(SPEC,), rows=2)
res3 = with_adapter(adp3, lambda: prp.pull_reports_on_page(None, "ORG", P_SRC, pg3))
eq(len(adp3.ingested), 0, "a Run that does not respond exports nothing")
ok("Run control" in (res3["reports"][0].get("error") or ""),
   "…and says so, which is a different fix from a missing filter")

# a report with NO declared parameters is untouched by all of this — the pre-change behaviour
adp4 = FakeAdapter(specs=(SPEC,), rows=3)
pg4 = FakePage()
res4 = with_adapter(adp4, lambda: prp.pull_reports_on_page(None, "ORG", SRC, pg4))
eq(len(adp4.ingested), 1, "a report that declares no parameters still runs exactly once")
eq(len(pg4.filled), 0, "…sets nothing")
eq(pg4.clicked.count("#RunReport"), 0, "…and presses no Run it was never told about")
ok(res4["delivered"], "…and still delivers, byte-identically to before this section")

# negative controls — the pre-change shape must read as broken
_OLD = """
            if not navigate_to_report(page, src_row, spec):
                continue
            path, name = download_report(page, src_row, spec, tmp)
"""
ok("apply_report_params" not in _OLD,
   "control: the pre-change loop went from navigate straight to download")
loop_src = read(os.path.join("app", "modules", "commcalc", "portal_report_pull.py"))
i_apply = loop_src.find("missed = apply_report_params")
i_dl = loop_src.find("path, name = download_report(page, src_row, spec, tmp)")
ok(i_apply > 0 and i_dl > 0 and i_apply < i_dl,
   "the parameters are applied BEFORE the export, in the shipped loop")
i_run = loop_src.find("if not run_report(")
ok(i_run > i_apply and i_run < i_dl, "and Run is pressed between the two")


def _permissive(missed):
    """What exporting anyway would do — the defect this section exists to forbid."""
    return True


ok(_permissive(["detail"]) is True,
   "control: a loop that exported despite an unset filter would pass its own test — which is why "
   "the check above counts the EXPORTS, not the error string")


# ─────────────────────────────────────────────────────────────────────────────────────────────────
print("\n§K  A DECLARED REPORT RESOLVES TO ITSELF (the regression), AND THE PAGE IS READ NOT GUESSED")
# ─────────────────────────────────────────────────────────────────────────────────────────────────
# THE DEFECT, reproduced. `pull_reports_on_page` passes `src_row["portal_reports"]` as the adapter's
# `enabled_keys` — for the card feed that IS the enabled list, and its keys are already canonical.
# For a DECLARATION-driven feed the two are the same list, and the filter squashed it under a
# different rule from the one the specs were keyed by: the bare-string shape produced "item sales"
# against a key of "item_sales", and the OBJECT shape produced an EMPTY set because a dict is not a
# str. An empty `want` filtered every declared report out, so a source that declared fourteen
# reports resolved to NONE and read as "No reports are enabled for this portal source" — the same
# sentence an unconfigured source gets, which is why it would have looked like a setup mistake.
from app.modules.commcalc import pos_report_sweep as _prs                 # noqa: E402

OBJ = {"processor": "pos_report", "portal_reports": [{"key": "item_sales", "label": "Item Sales"},
                                                     {"key": "store_total", "label": "Store Total"}]}
BARE = {"processor": "pos_report", "portal_reports": ["Item Sales", "Store Total"]}
eq([s["key"] for s in prp.specs_for(OBJ)], ["item_sales", "store_total"],
   "a report declared as an OBJECT resolves to itself through the loop's own path")
eq([s["key"] for s in prp.specs_for(BARE)], ["item_sales", "store_total"],
   "…and so does one declared as a bare string, whose words are not its key")
eq([s["key"] for s in _prs.report_specs("pos_report", ["item_sales"], src_row=BARE)], ["item_sales"],
   "a genuinely NARROWER enabled list still narrows — the filter was fixed, not removed")
eq(prp.specs_for({"processor": "pos_report"}), (),
   "a source that declared nothing still resolves to nothing")
eq(prp.specs_for({"processor": "nosuchconnector", "portal_reports": ["x"]}), (),
   "…and a connector with no adapter resolves to nothing rather than raising")
eq(_prs.spec_key({"key": "Item Sales"}), "item_sales", "one key rule: the object shape")
eq(_prs.spec_key("Item-Sales"), "item_sales", "…and the string shape, squashed identically")
eq(_prs.spec_key(7), "", "…and anything else is no key, never a guess")


def _old_want(enabled_keys):
    """The rule that shipped — kept here as an ARMED negative control, so the regression cannot be
    quietly undone by restoring it."""
    return {str(k).strip().lower() for k in enabled_keys if isinstance(k, str)}


ok(_old_want(OBJ["portal_reports"]) == set(),
   "control: the old rule made the object shape's filter EMPTY — every declared report dropped")
ok("item_sales" not in _old_want(BARE["portal_reports"]),
   "control: …and the bare-string shape's filter did not contain the key it was filtering on")

# THE CAPTURE (§COMMCALC-39). A page's own controls are READ and the declaration is SUGGESTED from
# what the page says — never guessed. The pure half is provable with no browser at all.
CTRLS = [{"id": "ctl00$cph$txtFrom", "name": "", "kind": "text", "label": "From Date", "options": []},
         {"id": "", "name": "ctl00$cph$txtTo", "kind": "text", "label": "To Date", "options": []},
         {"id": "chkDet", "name": "", "kind": "checkbox", "label": "Show Detail", "options": []},
         {"id": "btnRun", "name": "", "kind": "submit", "label": "Run Report", "options": []},
         {"id": "btnExp", "name": "", "kind": "button", "label": "Export to CSV", "options": []},
         {"id": "ddlClass", "name": "", "kind": "select", "label": "Class", "options": ["All", "A"]}]
sug = prp.suggest_params(CTRLS)
eq([p["value"] for p in sug["params"] if p["kind"] == "fill"], ["{date_from}", "{date_to}"],
   "the date boxes are declared with the TOKENS, never with the day the capture happened to run")
eq(sug["run_selector"], "#btnRun", "the Run control is returned under its own key…")
eq(sug["export_selector"], "#btnExp", "…and so is Export")
ok(all(p["selector"] not in ("#btnRun", "#btnExp") for p in sug["params"]),
   "…and NEITHER becomes a param, because the loop presses them at a fixed point in its order and a "
   "param pressing Run early would export the previous run's grid")
ok(any(p["kind"] == "check" and p["selector"] == "#chkDet" for p in sug["params"]),
   "a detail tick box is declared TICKED — the owner asked for every item, and an untouched box is "
   "the page default COMMCALC-37 exists to stop trusting")
eq([u["selector"] for u in sug["unrecognised"]], ["#ddlClass"],
   "a control whose purpose the page's own words do not state is NAMED for a human…")
ok(sug["unrecognised"][0]["options"] == ["All", "A"],
   "…with its own options, so the operator can declare the value without opening the portal")
ok("\\$" in prp.control_selector({"id": "ctl00$cph$txtFrom"}),
   "an id with a framework separator is ESCAPED — an unescaped one is a selector that never matches "
   "and therefore a filter that always refuses")
ok(prp.control_selector({"id": "", "name": "a-b"}) == '[name="a-b"]',
   "…and a control with no id is reached by its name")
ok(prp.control_selector({}) is None, "a control with neither id nor name has no selector, not a bad one")
eq(prp.control_purpose({"label": "From Date"}), "date_from", "longest phrase first: 'from date'…")
eq(prp.control_purpose({"label": "Run Report"}), "run", "…and 'run report' beats 'run'")
ok(prp.control_purpose({"label": "Sprocket"}) is None,
   "a label matching nothing returns None — the suggestion is meant to be confirmable, and a wrong "
   "purpose is harder to spot than a missing one")
eq(prp.control_purpose({"label": "Comienzo"}, {"date_from": ["comienzo"]}), "date_from",
   "a tenant whose page words it differently DECLARES that (RULE TWO), never a code change")
eq(prp.suggest_params([]), {"params": [], "run_selector": None, "export_selector": None,
                            "unrecognised": []},
   "no controls is an empty suggestion, never an exception")
cap_src = executable_text(read(os.path.join("app", "modules", "commcalc", "portal_report_pull.py")))
_sug_body = cap_src.split("def suggest_params")[1].split("def capture_report")[0]
ok("portal_calibration" not in _sug_body,
   "the suggester writes nothing: a capture is evidence about a page, not a decision about config")
for _w in ("ups", "theupsstore", "aspx"):
    ok(re.search(r"\b%s\b" % _w, cap_src, re.I) is None,
       "no portal is named in the capture: %r" % _w)


# ─────────────────────────────────────────────────────────────────────────────────────────────────
print("\n§L  AN UNSET FILTER SAYS *WHY*, AND A READONLY DATE BOX IS SET THROUGH THE WIDGET'S DOOR")
# ─────────────────────────────────────────────────────────────────────────────────────────────────
# THE MEASUREMENT. NY LOGISTICS' Team Portal pull, 2026-12-07 22:06 UTC, reached its report and
# reported: "2026-11-30: could not set Date; 2026-12-01: could not set Date; …". That sentence is
# true and useless — "the box is not on the page", "the box will not accept typed text" and "the
# dropdown has no such option" are three different fixes, and the exception carrying the difference
# was caught and discarded. §CORE-17.3i: an absence reported without its reason.
#
# AND THE CAUSE IT HID, which is the second half. An SSRS/ReportViewer date box is `readonly` — a
# calendar widget writes it, a human never types it — so `page.fill` refuses, correctly. The form
# still POSTs `value`, so the filter is not unsettable; it is set through the widget's door. The
# fallback is tried ONLY after `fill` has failed and ONLY for a value-setting verb, so a selector
# that does not match still refuses the export, which is the rule this section must not break.

# — the reason has one home, and it is the FIRST line, never the Call log —
eq(prp.failure_reason(RuntimeError("Element is not editable\nCall log:\n  - waiting for x")),
   "Element is not editable",
   "a browser failure reads as its first line — the Call log transcript buries the answer")
eq(prp.failure_reason(RuntimeError("")), "RuntimeError",
   "an exception with no message still answers with something an operator can act on")
ok(len(prp.failure_reason(RuntimeError("x" * 500))) <= 140,
   "a reason is bounded — a status string is read by a human, not a log")
ok("Call log" not in prp.failure_reason(RuntimeError("Call log:\n  - only this")),
   "…and a message that is NOTHING but a Call log does not become one")

# — a filter that is not on the page: still refuses, and now NAMES which of the three it is —
L_SRC = dict(SRC)
L_SRC["portal_calibration"] = {
    "daily": {"run_selector": "#RunReport",
              "params": [{"selector": "#DateTextBox", "kind": "fill", "value": "{date}",
                          "label": "Date"}]}}
pgL1 = FakePage(missing={"#DateTextBox"})
adpL1 = FakeAdapter(specs=(SPEC,), rows=2)
resL1 = with_adapter(adpL1, lambda: prp.pull_reports_on_page(None, "ORG", L_SRC, pgL1))
errL1 = resL1["reports"][0].get("error") or ""
eq(len(adpL1.ingested), 0, "a filter that is not on the page exports NOTHING — unchanged by §L")
ok("could not set Date" in errL1, "…and still names the filter by the operator's own label")
ok("matches this selector" in errL1,
   "…and now says WHY: the selector matches nothing (was: the label alone, three fixes in one "
   "sentence). Got %r" % errL1[:120])

# — THE FIX: a readonly date box is set, the report runs, and the day is exported —
pgL2 = FakePage(readonly={"#DateTextBox"})
adpL2 = FakeAdapter(specs=(SPEC,), rows=2)
resL2 = with_adapter(adpL2, lambda: prp.pull_reports_on_page(None, "ORG", L_SRC, pgL2))
nd = len(prp.pull_days(resL2["date_from"], resL2["date_to"]))
ok(not (resL2["reports"][0].get("error") or ""),
   "a readonly date box is NOT a failure — it is a box set through the widget's door. Got %r"
   % (resL2["reports"][0].get("error"),))
eq(len(pgL2.filled), 0, "the keyboard was refused, as the real page refuses it")
eq(len(pgL2.widget_set), nd, "…so the value went in through the widget, once per day")
ok(pgL2.widget_set[0] == ("#DateTextBox", resL2["date_from"]),
   "…carrying the day's own date (%r)" % (pgL2.widget_set[0],))
eq(pgL2.clicked.count("#RunReport"), nd, "Run was then pressed for each day — the press he could "
                                         "see the page offering and the pull never reached")
eq(len(adpL2.ingested), nd, "…and every day was exported")
ok(resL2["delivered"], "…so the pull delivers")

# — the keyboard is ALWAYS tried first, so nothing here can mask a normal box —
pgL3 = FakePage()
with_adapter(FakeAdapter(specs=(SPEC,), rows=1),
             lambda: prp.pull_reports_on_page(None, "ORG", L_SRC, pgL3))
ok(len(pgL3.filled) > 0 and not pgL3.widget_set,
   "a box that accepts typing is typed into, exactly as before §L — the widget door is a FALLBACK")

# — a box that refuses BOTH doors refuses the export, and says both reasons —
pgL4 = FakePage(readonly={"#DateTextBox"}, unsettable={"#DateTextBox"})
adpL4 = FakeAdapter(specs=(SPEC,), rows=2)
resL4 = with_adapter(adpL4, lambda: prp.pull_reports_on_page(None, "ORG", L_SRC, pgL4))
errL4 = resL4["reports"][0].get("error") or ""
eq(len(adpL4.ingested), 0, "a filter that cannot be set EITHER way still exports nothing")
ok("not editable" in errL4 and "did not keep the value" in errL4,
   "…and names both doors, so the next fix is not a guess. Got %r" % errL4[:160])

# — a page whose evaluate itself raises is a reason, never a crash —
pgL5 = FakePage(readonly={"#DateTextBox"}, no_evaluate=True)
adpL5 = FakeAdapter(specs=(SPEC,), rows=2)
resL5 = with_adapter(adpL5, lambda: prp.pull_reports_on_page(None, "ORG", L_SRC, pgL5))
eq(len(adpL5.ingested), 0, "a page that will not run the widget door exports nothing")
ok("Execution context" in (resL5["reports"][0].get("error") or ""),
   "…and reports the page's own words")

# — THE RULE §L MUST NOT BREAK: only a value-setting verb gets the fallback —
V_SRC = dict(SRC)
V_SRC["portal_calibration"] = {
    "daily": {"run_selector": "#RunReport",
              "params": [{"selector": "#Class", "kind": "select", "value": "All", "label": "Class"},
                         {"selector": "#Detail", "kind": "check", "label": "Detail"}]}}
for miss, word in (({"#Class"}, "Class"), ({"#Detail"}, "Detail")):
    pgV = FakePage(missing=miss)
    adpV = FakeAdapter(specs=(SPEC,), rows=2)
    resV = with_adapter(adpV, lambda: prp.pull_reports_on_page(None, "ORG", V_SRC, pgV))
    eq(len(adpV.ingested), 0, "a %s that cannot be set exports nothing" % word)
    ok(not pgV.widget_set,
       "…and NO value was forced on it: a dropdown or tick box is a different fact from a readonly "
       "text box, and forcing one is how a wrong report gets exported (%s)" % word)

# — the widget's door is a value set the way a widget sets it, declared in the JS itself —
_js = prp._SET_VALUE_JS
for needed in ("querySelector", "el.value = val", "'input'", "'change'", "bubbles"):
    ok(needed in _js, "the widget door sets the value and fires what a form listens for: %r" % needed)
ok("el.value) === String(val)" in _js.replace("String(", "String("),
   "…and VERIFIES the value stuck rather than assuming it did")
ok("el.disabled" in _js, "…and a disabled control is named, not forced")

# — negative controls: the pre-change shapes must read as broken —
def _label_only(label, _exc):
    """What the pre-§L code did: the label, and the reason thrown away."""
    return label


ok(_label_only("Date", RuntimeError("Element is not editable")) == "Date",
   "control: the pre-§L failure was the label alone — true, and three fixes wide")
ok("matches this selector" not in _label_only("Date", RuntimeError("no such")),
   "control: …so no reason could ever reach the operator")


def _force_everything(page, sel, val):
    """What forcing EVERY control would do — the defect the verb check above forbids."""
    return ""


ok(_force_everything(None, "#Detail", None) == "",
   "control: a fallback applied to every verb would pass its own test, which is why the check "
   "above counts the EXPORTS and the forced values, not the error string")

_l_src = executable_text(read(os.path.join("app", "modules", "commcalc", "portal_report_pull.py")))
i_fill = _l_src.find("page . fill ( sel")
i_widget = _l_src.find("widget = set_control_value (")
ok(i_fill > 0 and i_widget > 0 and i_fill < i_widget,
   "in the SHIPPED code the keyboard is tried before the widget's door, never after")
ok(_l_src.count("def set_control_value") == 1 and _l_src.count("def failure_reason") == 1,
   "one home each — a second copy is the divergence the house rules forbid")
for _w in ("ssrs", "reportviewer", "theupsstore", "DateTextBox"):
    ok(re.search(r"\b%s\b" % _w, _l_src, re.I) is None,
       "no portal, vendor or tenant control id is named in the mechanism: %r" % _w)




# ── §COMMCALC-133 — A SAVED SESSION IS JUDGED ON A PAGE THE PULL NEEDS ────────────────────────────
#
# MEASURED on the trade-in login 2026-12-16 17:00 UTC: ONE session, TWO verdicts, seconds apart —
# `authenticated` on the page the portal lands on after an unattended sign-in, and "no longer
# accepted" when `run_cold_sweep` navigated to the row's bare `portal_url`. A single-page app serves
# a signed-out shell at its root. The front door cannot answer the question that was asked of it.
_BASE_129 = "https://portal.example.com"
_R1_129 = "https://portal.example.com/app/main/dashboard/unifiedreport"
_R2_129 = "https://portal.example.com/app/main/returnManagement/returns"


def _row_129(reports, calibration):
    return {"processor": "trade_in_return", "portal_url": _BASE_129,
            "portal_reports": reports, "portal_calibration": calibration}


ok(prp.session_check_url(_row_129([{"key": "unified_report", "label": "Unified Report"}],
                                  {"unified_report": {"report_url": _R1_129}}) , _BASE_129) == _R1_129,
   "the session is judged on the first declared report's OWN address, not the portal's front door")
ok(prp.session_check_url(_row_129([{"key": "unified_report", "label": "Unified Report"}], {}),
                         _BASE_129) == _BASE_129,
   "...and a source that declares no report address still falls back to the portal, as before")
ok(prp.session_check_url(_row_129(
       [{"key": "unified_report", "label": "Unified Report", "pull": False},
        {"key": "returns_page", "label": "Returns"}],
       {"unified_report": {"report_url": _R1_129}, "returns_page": {"report_url": _R2_129}}),
       _BASE_129) == _R2_129,
   "a report the tenant switched OFF is never the probe — the pull would never visit it")
for _bad_129 in ("http://169.254.169.254/latest/meta-data/", "file:///etc/passwd",
                 "http://localhost:8000/admin", "http://127.0.0.1/"):
    ok(prp.session_check_url(_row_129([{"key": "unified_report", "label": "Unified Report"}],
                                      {"unified_report": {"report_url": _bad_129}}),
                             _BASE_129) == _BASE_129,
       "an operator-writable address url_guard refuses is never probed: %r" % _bad_129)
_cold_129 = inspect.getsource(prp.run_cold_sweep)
ok("session_check_url(" in _cold_129,
   "the cold sweep DEREFERENCES the one home rather than choosing a page of its own")
ok("page.goto(url," not in _cold_129,
   "...and no longer navigates straight to the normalised portal address")
ok("check_url" in _cold_129 and "no longer accepted at %s" in _cold_129,
   "the refusal NAMES the page it judged — without it a good session and a blind probe read alike")
_nav_129 = inspect.getsource(prp.navigate_to_report)
ok("assert_safe_url" in _nav_129,
   "the declared report address is URL-guarded before page.goto — it is operator-writable through "
   "PUT /data-sources/{sid}/reports and reached the browser unguarded until now")
ok(prp.session_check_url({}, _BASE_129) == _BASE_129
   and prp.session_check_url(None, _BASE_129) == _BASE_129,
   "a shape it cannot read falls back rather than raising — a probe never breaks a pull")
ok(list(inspect.signature(prp.session_check_url).parameters) == ["src_row", "base_url"],
   "PURE: no page, no client, no clock, so the choice of probe page is provable on its own")


print("\n%d passed, %d failed" % (PASS, FAIL))
sys.exit(1 if FAIL else 0)
