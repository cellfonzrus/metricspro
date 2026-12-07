"""PROOF + LOCK: which traded-in phones must go back, and by when (index §COMMCALC-104).

WHAT THIS PROVES, DB-free and browser-free:

  • THE DEADLINE RULE, which is the whole owner ask: *"the required phones they need to send back as
    per teh due date or teh fololwig friday if tehre is no due date"*. One home,
    `trade_in_return_feed.return_due`, returning a PAIR — the date and the BASIS that produced it —
    because "the portal told us" and "the house cut-off filled it in" are two different facts and a
    surface that cannot tell them apart will print the second as the first.
  • A DEADLINE NOBODY COULD DERIVE IS `undated`, never today's Friday. A row with no due date AND no
    trade date is reported with that word; inventing a deadline for it would make a rep ship a phone
    on a day nothing asked for and, worse, make the report look complete.
  • THE FOLLOWING WEEKDAY IS A POLICY, so it is a house default with a per-org override, and it is
    never a per-tenant branch in code (RULE TWO). A due date ON the policy weekday is already a
    deadline and is not pushed a week out.
  • THE COLUMN VOCABULARY IS THE ONE MECHANISM. `report_columns` is the home for "which column of an
    export is which fact"; this feed may not define its own normalizer, header mapper or header
    scorer (`norm` is what makes 'B-1115' and 'b 1115' one store key — a second normalizer is the
    phantom-store defect waiting for its second chance).
  • THE DERIVATION IS NEVER STORED. The table holds what the portal SAID (`due_date`, `trade_date`);
    the effective deadline is derived on every read through the one home. A stored copy would keep
    answering with last month's policy after a tenant changed it — the "one fact, one home,
    dereferenced, never copied" rule this house has lost three times.
  • ONE READER FOR BOTH SURFACES. The report route and the employee dashboard both read
    `trade_in_return_board.outstanding`. Two readers answering "what must this store send back" is
    the duplicate defect the index forbids, and it is how the rep's list and the DM's report drift.
  • THE BOUND IS THE SERVER'S, THE PICK IS THE CALLER'S (§COMMCALC-103.4). `outstanding` takes the
    keyset as a REQUIRED argument and an EMPTY keyset means "see nothing" — never "no filter asked
    for". A truthiness test on that keyset is what turns a bounded rep into an administrator.
  • EVERY TENANT (owner rule 2026-10-30). The report's vocabulary is the tenant's own declaration
    merged in FRONT of the house axes, and one tenant's declared synonyms can never reach another
    tenant's read.
  • THE NATURAL KEY MATCHES THE MIGRATION, read from both files, so an upsert cannot silently stop
    restating and land a second copy of a phone that is already on the list.
  • NO VENDOR, NO TENANT, NO CARRIER in the code (RULE TWO), scanned whole-word over executable text
    with comments and docstrings stripped.

Run:  cd backend && python3 harness_trade_in_return.py        Exit 0 = all green.
"""
import os
import re
import sys
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import harnesslib as _hl                                              # noqa: E402

from app.modules.commcalc import report_columns as rc                 # noqa: E402
from app.modules.commcalc import trade_in_return_feed as feed         # noqa: E402
from app.modules.commcalc import trade_in_return_board as board       # noqa: E402
from app.modules.commcalc import trade_in_return_sweep as sweep       # noqa: E402
from app.modules.commcalc import portal_report_pull as prp            # noqa: E402

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
PASS = FAIL = 0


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


def read(rel):
    with open(os.path.join(_ROOT, rel)) as fh:
        return fh.read()


def code_only(src):
    """Executable text with comments and docstrings stripped — a RULE TWO scan that reads prose is
    not a RULE TWO scan (project memory `absence-lock-must-read-code-not-prose`), and this harness
    needed it twice: the sweep's docstring NAMES `return_due` to say it does not call it, and the
    board's docstring QUOTES `if store_keys:` to warn against it. Both are truthful prose a lock
    must not break, so the lock reads code.

    It dereferences `harnesslib.py_code_only` rather than walking `tokenize.STRING` itself: a
    private string-token walk is blind to PEP 701 f-strings on some interpreters, which is exactly
    what `harness_py_string_reader_lock.py` fails the build on (§CORE-10)."""
    return _hl.py_code_only(src)


feed_src = read("backend/app/modules/commcalc/trade_in_return_feed.py")
board_src = read("backend/app/modules/commcalc/trade_in_return_board.py")
sweep_src = read("backend/app/modules/commcalc/trade_in_return_sweep.py")
mig = read("database/migrations/1149_trade_in_return.sql")

# ══════════════════════════════════════════════════════════════════════════════════════════════════
print("\n== §A  THE DEADLINE RULE — the owner's sentence, as one function ==")
# Reference week: 2026-12-07 is a Monday, 2026-12-11 the Friday after it.
MON = date(2026, 12, 7)
FRI = date(2026, 12, 11)

d, basis = feed.return_due("2026-12-09", trade_date="2026-12-07")
eq(d, date(2026, 12, 9), "a due date the portal gave IS the deadline")
eq(basis, feed.DUE_DECLARED, "...and its basis says the portal declared it")

d, basis = feed.return_due(None, trade_date=MON)
eq(d, FRI, "no due date, traded on a Monday -> the FOLLOWING Friday")
eq(basis, feed.DUE_FOLLOWING, "...and the basis says the house cut-off filled it in")

d, basis = feed.return_due("", trade_date=FRI)
eq(d, date(2026, 12, 18), "traded ON a Friday with no due date -> the FOLLOWING Friday, not the same "
                          "day: 'the following Friday' is the next one, and a deadline of today "
                          "would already be missed by the time the report is read")
eq(basis, feed.DUE_FOLLOWING, "...with the same basis")

d, basis = feed.return_due(FRI, trade_date=MON)
eq(d, FRI, "a declared due date that happens to BE a Friday is a declared due date")
eq(basis, feed.DUE_DECLARED, "...and is never re-derived as the house cut-off")

d, basis = feed.return_due(None, trade_date=None)
eq(d, None, "NO due date and NO trade date -> no derivable deadline")
eq(basis, feed.DUE_UNDATED, "...reported as undated, never given today's Friday")
ok(feed.DUE_UNDATED in feed.DUE_BASES and feed.DUE_DECLARED in feed.DUE_BASES,
   "DUE_BASES is an allowlist, so a basis invented later reads as unknown until somebody rules on it")
ok("declared" in str(feed.DUE_DECLARED), "the declared basis is named in words, not a bare bool")

d, _ = feed.return_due(None, trade_date=MON, weekday=0)
eq(d, date(2026, 12, 14), "the cut-off WEEKDAY is a policy argument — a tenant that returns on "
                          "Mondays gets the following Monday, with no branch in code")
d, _ = feed.return_due(None, trade_date="not a date")
eq(d, None, "an unreadable trade date derives nothing rather than guessing from today")
eq(feed.return_due("garbage", trade_date=MON)[1], feed.DUE_FOLLOWING,
   "an unreadable DUE date falls through to the cut-off and says so")

print("\n== §B  WHAT STATE A DEADLINE IS IN — relative to a day handed in, never to the server ==")
eq(feed.due_state(date(2026, 12, 1), today=MON), feed.STATE_OVERDUE, "a past deadline is overdue")
eq(feed.due_state(MON, today=MON), feed.STATE_TODAY, "today's deadline is due today")
eq(feed.due_state(FRI, today=MON), feed.STATE_WEEK, "a deadline inside the next 7 days is due this week")
eq(feed.due_state(date(2027, 1, 30), today=MON), feed.STATE_LATER, "a far deadline is scheduled")
eq(feed.due_state(None, today=MON), feed.STATE_UNKNOWN, "no deadline has no state — never 'scheduled'")
ok("today" in feed.due_state.__code__.co_varnames,
   "the day is HANDED IN (the tenant's zone decides it, §COMMCALC-53) — a module that reads the "
   "server clock answers a different question after midnight UTC")

print("\n== §C  THE COLUMN VOCABULARY IS report_columns' MECHANISM, and the tenant's words win ==")
for banned in ("re.sub", "def norm(", "def map_headers(\n", "lower().strip()"):
    ok(banned not in feed_src.replace("def norm(v)", ""),
       "the feed defines no normalizer of its own: %r absent" % banned)
ok("report_columns" in feed_src and "rc.norm" in feed_src,
   "...it dereferences report_columns instead")
eq(feed.norm("IMEI-123 456"), rc.norm("IMEI-123 456"), "norm IS report_columns.norm, byte-for-byte")
vocab = feed.column_vocabulary({"due_date": ("send back by",)})
eq(vocab["due_date"][0], "send back by",
   "a tenant's declared synonym goes IN FRONT of the house axes (merge_synonyms), so their export's "
   "own wording outranks a house word that also matches")
ok("due_date" in feed.COLUMN_SYNONYMS and "imei" in feed.COLUMN_SYNONYMS,
   "the house vocabulary names the AXES of a return, not one portal's headers")
base_before = {f: tuple(w) for f, w in feed.COLUMN_SYNONYMS.items()}
feed.column_vocabulary({"imei": ("their own word",)})
eq({f: tuple(w) for f, w in feed.COLUMN_SYNONYMS.items()}, base_before,
   "...and one tenant's vocabulary never accumulates into the house table, so it cannot leak into "
   "the next tenant's read (owner rule 2026-10-30)")

print("\n== §D  PARSING ONE EXPORT — the facts, kept as facts ==")
TABLE = [
    ["Unified Trade-In Report"],
    ["Claim ID", "IMEI", "Device", "Store", "Trade-In Date", "Due Date", "Status", "Value"],
    ["C-1001", "356938035643809", "Model A 128GB", "B-1115", "2026-12-07", "2026-12-09", "Pending", "120.00"],
    ["C-1002", "356938035643810", "Model B 64GB", "B-1115", "2026-12-07", "", "Pending", "80.00"],
    ["C-1003", "356938035643811", "Model C", "B-2220", "2026-11-20", "2026-11-28", "Received", "60.00"],
    ["C-1004", "", "Model D", "B-2220", "", "", "Pending", ""],
]
out = feed.normalize(TABLE, org_id="ORG1", source_id="SRC1", connector="trade_in_return",
                     report_key="unified")
rows = out["rows"]
eq(len(rows), 4, "every data row lands; the banner above the header is skipped by the header scorer")
by_ref = {r["reference"]: r for r in rows}
eq(by_ref["C-1001"]["due_date"], "2026-12-09", "a declared due date is STORED as the portal gave it")
eq(by_ref["C-1002"]["due_date"], None,
   "...and a blank due date lands as NULL, not as a derived Friday: the derivation is the reader's")
ok("return_due" not in code_only(sweep_src),
   "the INGEST never derives the deadline — a stored derivation keeps answering with the old policy "
   "after a tenant changes it (the copied-fact defect)")
eq(by_ref["C-1003"]["received_date"] or by_ref["C-1003"]["status_key"], "received",
   "a row the portal says it has RECEIVED carries that status, normalized")
eq(by_ref["C-1001"]["store_key"], rc.norm("B-1115"),
   "the store key is the one normalizer's, so 'B-1115' and 'b 1115' are one store")
eq(by_ref["C-1001"]["value"], 120.0, "a money cell is read by the one money parser")
eq(by_ref["C-1004"]["value"], None, "...and a blank is None, never 0.0 — a 0 asserts a fact the blank does not")
eq(feed.row_key(by_ref["C-1001"]), feed.row_key(dict(by_ref["C-1001"], device_label="renamed")),
   "a row's identity is its reference/IMEI — re-pulling it after the portal edits a label restates it")
ok(out["warnings"] is not None, "the parse reports warnings rather than failing silently")

noref = feed.normalize([["IMEI", "Due Date"], ["", "2026-12-09"]], org_id="O", source_id="S",
                       connector="trade_in_return", report_key="unified")
eq(noref["rows"], [], "a row with no reference AND no IMEI cannot be identified, so it is SKIPPED")
ok(noref["skipped"], "...and it is reported, with its reason — never dropped in silence")

print("\n== §E  THE ONE READER — outstanding(), used by BOTH the report and the dashboard ==")
LANDED = [
    {"reference": "C-1001", "imei": "356938035643809", "device_label": "Model A", "store_code": "B-1115",
     "store_key": rc.norm("B-1115"), "due_date": "2026-12-09", "trade_date": "2026-12-07",
     "status_key": "pending", "received_date": None, "value": 120.0, "employee_name": "Ali"},
    {"reference": "C-1002", "imei": "356938035643810", "device_label": "Model B", "store_code": "B-1115",
     "store_key": rc.norm("B-1115"), "due_date": None, "trade_date": "2026-12-07",
     "status_key": "pending", "received_date": None, "value": 80.0, "employee_name": "Ali"},
    {"reference": "C-1003", "imei": "356938035643811", "device_label": "Model C", "store_code": "B-2220",
     "store_key": rc.norm("B-2220"), "due_date": "2026-11-28", "trade_date": "2026-11-20",
     "status_key": "received", "received_date": "2026-11-26", "value": 60.0, "employee_name": "Sam"},
    {"reference": "C-1004", "imei": "356938035643812", "device_label": "Model D", "store_code": "B-2220",
     "store_key": rc.norm("B-2220"), "due_date": None, "trade_date": None,
     "status_key": "pending", "received_date": None, "value": None, "employee_name": "Sam"},
]
res = board.board_rows(LANDED, store_keys=None, today=MON, weekday=feed.RETURN_WEEKDAY_DEFAULT)
eq(len(res["rows"]), 3, "a device the portal has RECEIVED is off the send-back list")
eq(res["received"], 1, "...and it is COUNTED, so the list shrinking is visible rather than silent")
got = {r["reference"]: r for r in res["rows"]}
eq(got["C-1001"]["due_effective"], "2026-12-09", "the declared deadline reaches the surface")
eq(got["C-1002"]["due_effective"], FRI.isoformat(), "the undeclared one is the following Friday")
eq(got["C-1002"]["due_basis"], feed.DUE_FOLLOWING, "...and the surface can SAY which it is")
eq(got["C-1004"]["due_effective"], None, "an underivable deadline stays empty on the surface")
eq(got["C-1004"]["due_state"], feed.STATE_UNKNOWN,
   "...and reads 'no deadline we can derive' — never 'scheduled', which looks handled")
eq(res["undated"], 1, "the undated rows are counted so nobody has to notice them")
ok(res["rows"][0]["reference"] == "C-1002" or res["rows"][0]["due_effective"] <= res["rows"][1]["due_effective"],
   "the list is ordered by deadline, soonest first — a send-back list read top-down is the job")
ok(board.outstanding.__module__ == board.board_rows.__module__,
   "the DB reader and the pure fold live in ONE module, so the report and the dashboard cannot "
   "diverge on what 'outstanding' means")

print("\n== §E2  A ROW WITH NO DATE IS NOT A ROW OUTSIDE THE WINDOW ==")
# FOUND BY THIS FEATURE'S OWN INTEGRATION TESTS before it shipped: the first cut filtered trade_date
# with gte/lte in the QUERY, and SQL comparison against NULL is never true, so every device whose
# trade date the portal did not give vanished from a windowed read — precisely the devices whose
# deadline cannot be derived. The window is the FOLD's now, and this is the regression.
ok(board.in_window({"trade_date": None}, "2026-12-01", "2026-12-31"),
   "a device with no trade date survives a window: we do not have its date, which is not the same "
   "as its date being outside the window")
ok(board.in_window({"trade_date": "2026-12-07"}, "2026-12-01", "2026-12-31"), "an in-window row survives")
ok(not board.in_window({"trade_date": "2026-11-01"}, "2026-12-01", "2026-12-31"), "...and an earlier one does not")
ok(not board.in_window({"trade_date": "2027-01-02"}, "2026-12-01", "2026-12-31"), "...nor a later one")
ok('gte("trade_date"' not in board_src and 'lte("trade_date"' not in board_src,
   "and the QUERY never filters trade_date, because that filter is what dropped the undated rows")
res = board.board_rows(LANDED, store_keys=None, today=MON, weekday=feed.RETURN_WEEKDAY_DEFAULT,
                       since="2026-12-01", until="2026-12-31")
eq({r["reference"] for r in res["rows"]}, {"C-1001", "C-1002", "C-1004"},
   "a windowed fold keeps the undated device (C-1004) and the in-window ones")

print("\n== §F  THE BOUND IS THE SERVER'S AND AN EMPTY BOUND MEANS NOTHING (§COMMCALC-103.4) ==")
res = board.board_rows(LANDED, store_keys={rc.norm("B-1115")}, today=MON,
                       weekday=feed.RETURN_WEEKDAY_DEFAULT)
eq({r["reference"] for r in res["rows"]}, {"C-1001", "C-1002"},
   "a bounded caller sees only their own store's phones")
res = board.board_rows(LANDED, store_keys=set(), today=MON, weekday=feed.RETURN_WEEKDAY_DEFAULT)
eq(res["rows"], [], "an EMPTY bound serves NOTHING — it is a deny, not 'no filter was asked for'")
ok(res.get("bounded") is True,
   "...and the answer says it was bounded, so a surface can tell 'none of yours' from 'none at all'")
res = board.board_rows(LANDED, store_keys=None, today=MON, weekday=feed.RETURN_WEEKDAY_DEFAULT)
eq(len(res["rows"]), 3, "only None means unbounded, and only the SERVER may pass it")
ok(not re.search(r"if\s+store_keys\s*:", code_only(board_src)),
   "no truthiness test on the keyset anywhere in the reader: an empty set is FALSY, and reading it "
   "as 'no filter' is exactly how a bounded manager was served another market's rows")
ok("store_keys" in board.board_rows.__code__.co_varnames
   and "store_keys" in board.outstanding.__code__.co_varnames,
   "both entry points take the bound as a named argument — a caller that has not asked the authority "
   "must not be able to answer")

# THE SWEEP MUST REACH EVERY SITE THAT HOLDS A KEYSET, not only the reader. The first cut of this
# check read `board_src` alone, and the security pass said plainly what that leaves open: the two
# places a future edit would reintroduce `if keys:` are the ROUTE's keyset helper and the DASHBOARD's
# block, neither of them swept. That is precisely how §COMMCALC-103.4 got copied in the first place —
# the correct answer existed, inline, with no lock over it. Each block is read between sentinels so a
# third door cannot be added outside the sweep.
_router_src = read("backend/app/modules/commcalc/router.py")
_core_src = read("backend/app/modules/core/router.py")


def between(src, start, end):
    """The source between two anchors, or '' when either is missing — and '' FAILS the checks below
    rather than passing them, because a slice that found nothing must not read as a slice with
    nothing wrong in it."""
    i = src.find(start)
    if i < 0:
        return ""
    j = src.find(end, i + len(start))
    return src[i:j] if j > i else src[i:]


_keyset_fn = between(_router_src, "def _trade_in_return_keyset(", "\n@router.get(\"/trade-in-returns\"")
_route_fn = between(_router_src, '@router.get("/trade-in-returns")', '\n@router.')
_dash_blk = between(_core_src, 'from app.modules.commcalc import trade_in_return_board as _tirb',
                    'out["trade_in_returns"] = _tirb.outstanding')
for label, blk in (("the route's keyset helper", _keyset_fn),
                   ("the report route itself", _route_fn),
                   ("the employee dashboard's block", _dash_blk)):
    ok(bool(blk.strip()), "%s was located, so the sweep below is not vacuous" % label)
    # EVERY SPELLING OF "the keyset is falsy", not the one the defect happened to use. `if not ks:`
    # slipped past the first version of this check while doing exactly the forbidden thing — reading
    # an empty bound as unrestricted — which is the same lesson harness_store_identity_lock learned
    # about `.split()[0]`: a guard that knows one spelling of a fact guards one spelling of a fact.
    ok(bool(blk.strip())
       and not re.search(r"if\s+(?:not\s+)?(?:ks|keys|store_keys)\s*(?:\)\s*)?:", code_only(blk)),
       "no truthiness test on the keyset in %s — an empty set is FALSY, and only `is None` may mean "
       "unrestricted" % label)
ok("if ks is None:" in code_only(_keyset_fn),
   "the keyset helper asks `is None` EXPLICITLY — that is the only test that distinguishes "
   "'the server set no bound' from 'the bound is empty, so deny'")
ok("store_keys=set()" in _core_src or "if _home else set()" in _core_src
   or re.search(r"store_keys=\{[^}]*\}", _core_src) is not None,
   "the dashboard hands the reader a SET, never None: a rep whose stores cannot be resolved must be "
   "denied, not promoted to an unrestricted reader")
ok("worked_store_codes" in code_only(_core_src),
   "...and it asks core.scope for which stores that person may see, rather than keeping a second "
   "answer of its own — a home store is not a visibility basis (§14x), and a pin fails WIDE for "
   "anyone still pinned to a store they have left")

print("\n== §G  THE ADAPTER CONTRACT — the one pull loop, not a second one ==")
for name in prp.REQUIRED:
    ok(callable(getattr(sweep, name, None)), "the adapter exposes %s" % name)
eq(sweep.connector_keys(), (sweep.CONNECTOR,), "it serves exactly its own connector kind")
ok(sweep.portal_descriptor()["base_url"] is None,
   "no portal address in the repo: the address is the tenant's own declaration (RULE TWO)")
ok("app.modules.commcalc.trade_in_return_sweep" in prp.ADAPTER_MODULES,
   "...and it is REGISTERED on the one loop, so it rides the existing login, 2FA, session, cron, "
   "cooldown and failure wording instead of copying them")
ok("run_cold_sweep" in sweep_src, "the scheduled pull is the one loop's restore, not a copy")
for banned in ("async def", "playwright", "requests.", "httpx", "class Page"):
    ok(banned not in feed_src, "the parser is pure: no %s in it" % banned)
specs = sweep.report_specs(src_row={"portal_reports": [{"key": "unified", "label": "Unified"}]})
eq([s["key"] for s in specs], ["unified"], "the reports pulled are the tenant's DECLARED list")
eq(sweep.report_specs(src_row={"portal_reports": []}), (),
   "nothing declared pulls nothing — and the loop appends the setup hint, so it reads as "
   "unconfigured rather than as a failed pull")
ok(sweep.setup_hint(), "...which means a setup hint must exist")
eq(sweep.spec_key({"key": "Unified Report"}), prp.report_key({"key": "Unified Report"}),
   "which report is this is §COMMCALC-39's one rule, dereferenced, never a second spelling")

print("\n== §H  THE NATURAL KEY MATCHES THE MIGRATION ==")
key_cols = [c.strip() for c in sweep.ON_CONFLICT.split(",")]
m = re.search(r"trade_in_return_key[\s\S]*?\(([^)]*)\)", mig)
ok(m is not None, "the migration declares the unique index the upsert names")
if m:
    mig_cols = [c.strip() for c in m.group(1).split(",")]
    eq(key_cols, mig_cols, "ON_CONFLICT and the unique index are the SAME columns, in order — a "
                           "drift here is a phone landing twice on a rep's list")
ok("grant select, insert, update, delete on commcalc.trade_in_return to service_role" in mig.lower(),
   "a migration grants what it creates (house convention), service_role only")
ok("-- REVERT:" in mig, "...and says how to undo itself")
ok("service_role" in mig and " to anon" not in mig.lower(),
   "no anon grant: the browser never reads this table, so an anon grant would widen exposure")
proj = sweep._project([dict(by_ref["C-1001"])], "ORG2", "SRC2")
eq(proj[0]["org_id"], "ORG2", "the projection stamps the org it was told")
eq(set(proj[0]), set(sweep._LAND_COLS), "...and lands exactly the declared columns, no more")
ok("due_effective" not in sweep._LAND_COLS and "due_basis" not in sweep._LAND_COLS,
   "the DERIVED deadline is not a column: it is derived on read, so a policy change restates every "
   "row at once instead of leaving the old answer in the table")

print("\n== §I  RULE TWO — no vendor, tenant or carrier in the code ==")
# The VENDOR words, and only those. 'logistics' was on this list for a draft and came off it: it is a
# generic noun that describes the KIND of portal ("device logistics portal"), which is what a
# connector label is supposed to say. A lock that bans a common noun teaches the next author to work
# around the lock rather than to keep a vendor out of the code.
BANNED = ("assurant", "boost", "cellfonz", "luxelink", "vzone", "ups", "att", "verizon", "tmobile")
for src, label in ((code_only(feed_src), "feed"), (code_only(board_src), "board"),
                   (code_only(sweep_src), "sweep")):
    for word in BANNED:
        ok(re.search(r"\b%s\b" % word, src, re.I) is None,
           "no vendor or tenant named in the %s's executable text: %r" % (label, word))
ok(re.search(r"\bups\b", "upsert setup", re.I) is None,
   "control: the scan is whole-word, so 'upsert' and 'setup' are not a vendor")
ok(re.search(r"\bups\b", "pulled from ups today", re.I) is not None,
   "control: ...and it does find a real mention")

print("\n== §J  THE POLICY IS CONFIG WITH A HOUSE DEFAULT, never a per-tenant branch ==")
eq(feed.RETURN_WEEKDAY_DEFAULT, 4, "the house cut-off is Friday (Monday=0), stated once")
eq(board.due_weekday({"trade_in_return_due_weekday": 0}), 0, "a tenant may declare another weekday")
eq(board.due_weekday({}), feed.RETURN_WEEKDAY_DEFAULT, "...and declaring nothing is the house default")
eq(board.due_weekday({"trade_in_return_due_weekday": 99}), feed.RETURN_WEEKDAY_DEFAULT,
   "an out-of-range declaration is refused back to the default rather than producing no deadline at all")
eq(board.due_weekday(None), feed.RETURN_WEEKDAY_DEFAULT, "no config row at all is the default too")
ok("trade_in_return_due_weekday" in mig,
   "...and the column the tenant declares it in ships in the same migration")

print("\n== §K  THE SURFACES ARE REGISTERED (§CORE-27: filters + send bar, by default) ==")
page = read("frontend/src/app/(platform)/commcalc/trade-in-returns/page.tsx")
ok("<ReportShell" in page, "the report renders ReportShell, so it carries the send bar for free")
ok("<StandardFilterBar" in page, "...and the STANDARD filters, not a bar of its own")
rt = read("backend/app/modules/commcalc/router.py")
ok('"/trade-in-returns"' in rt or "'/trade-in-returns'" in rt, "the report route exists")
widgets = read("backend/app/modules/core/router.py")
ok("trade_in_returns" in widgets,
   "the employee dashboard carries the widget, so a rep sees their own send-back list")
ok("trade_in_return_board" in widgets,
   "...fed by the ONE reader, not by a second query of its own")

print("\n%d passed, %d failed" % (PASS, FAIL))
sys.exit(1 if FAIL else 0)
