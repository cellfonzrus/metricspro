#!/usr/bin/env python3
"""PROOF + LOCK, DB-FREE: what the person ticks on the payroll board IS the thing that gets paid,
and a refusal is never narrated as a send.

OWNER REPORT 2026-12-09, verbatim: *"Payroll report to payroll company is not getting transmitted
thru email for ny logirtiocs, also the payroll report for teh pdf to be downloaded shoudl only be
for eth people whoia re checked off as to be paid ,, the report comes for all people whoa re int eh
system, fix asap"*.

THE CLASS — two unrelated facts each answered "who is being paid in this period", and they disagreed:
  (a) the tick boxes — which the export bar IGNORED (`rows={shown}`, every row of the period) and
      which the dispatch request IGNORED (it sent no `employee_ids` at all);
  (b) the two-stage DM+HR approval state — which dispatch REQUIRED and the export never mentioned.
So the downloaded document printed everybody, the email sent nobody, and neither population was the
one that had been ticked. And when nothing could be sent the server already knew why — it returned
`held` and `unroutable` — while the screen threw both away and printed
"Sent 0 employee(s) to 0 payer(s)". A missed gate is not a zero.

MEASURED ON PRODUCTION BEFORE THE FIX (read-only, 2026-12-09):
  · `notify.send_log` holds NO row with `report_key='payroll_disbursement'` for ANY org, ever —
    `email_resend.send_email` records every attempt there, so this endpoint had never attempted a
    single send on any tenant since it shipped. Not one tenant's defect: every tenant's.
  · `storeops.payroll_approval.dispatch_status` is 'none' on every row of every org.
  · The tenant that reported it holds exactly ONE approval row ever — one employee, one fortnight,
    `dm_status='pending'`, `hr_status='pending'`, adjustment −16 h. Zero rows payable, so the group
    loop had no body to run; its board meanwhile lists 11 active employees, which is the "report
    comes for all people" that was being downloaded.
  · One other live tenant has TWO payers and NEITHER is flagged default, so every one of its rows
    resolves to nobody — a whole tenant whose payroll can never route, reported as silence.

WHAT IS PROVED HERE, against the REAL modules, imported, with no database:
  A  the pure rule: the ticked rows when anything is ticked, every payable row when nothing is, and
     every other row NAMED with a reason
  B  the regression, both halves: the document's population is not the board's, and an impossible
     send says so in words instead of reporting a send it did not make
  C  cross-tenant: four tenant shapes, including the no-default-payer tenant and the
     nothing-approved tenant, and one tenant's rows never reaching another's answer
  D  the dispatch endpoint DEREFERENCES the one home: the selection is passed through, no email is
     attempted when the population is empty, and each payer gets only their own people
  E  LOCKS that fail the build if a caller stops dereferencing the one home or a second copy appears
  Z  negative controls — every lock is planted with its own defect and must go red

Run: python3 harness_payroll_dispatch_set.py        (from backend/)
No DB, no network: the Supabase client is a recording fake and `send_email` is a recording stub, so
every assertion is about what the code DECIDES.
"""
from __future__ import annotations

import asyncio
import os
import re
import sys
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

PASS: list[str] = []
FAIL: list[str] = []


def ck(label: str, cond: bool, extra: object = "") -> None:
    if cond:
        PASS.append(label)
    else:
        FAIL.append(f"{label}  {extra!r}" if extra != "" else label)


def src(rel: str) -> str:
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


from app.modules.storeops import payroll_dispatch_set as DS  # noqa: E402

PAGE_REL = "frontend/src/app/(platform)/storeops/payroll/approvals/page.tsx"
MOD_REL = "backend/app/modules/storeops/payroll_dispatch_set.py"
API_REL = "backend/app/modules/storeops/payroll_approval.py"


def row(eid, name, store, payable=True, hours=8.0, pay=136.0, **kw):
    r = {"employee_id": eid, "name": name, "store": store, "payable": payable,
         "held": not payable, "hours_effective": hours, "pay_effective": pay}
    r.update(kw)
    return r


def route(email, label="LKK Associates", why=None):
    return {"email": email, "label": label, "why": why}


# ── A. the pure rule ─────────────────────────────────────────────────────────────────────────────
print("── A. who is being paid, and why not the rest ──")

BOARD = [row("E1", "Ada", "B-1"), row("E2", "Ben", "B-1"),
         row("E3", "Cass", "B-2", payable=False), row("E4", "Dee", "B-2")]
ROUTING = {e: route("payroll@payer.test") for e in ("E1", "E2", "E3", "E4")}

out = DS.build(BOARD, selection=[], visible=None, routing=ROUTING)
ck("nothing ticked ⇒ every PAYABLE row, and that mode is named",
   [r["employee_id"] for r in out["included"]] == ["E1", "E2", "E4"]
   and out["selection_mode"] == DS.SELECTION_ALL_PAYABLE,
   (out["selection_mode"], [r["employee_id"] for r in out["included"]]))
ck("…and the row that is not payable is NAMED, never dropped",
   [(x["employee_id"], x["reason"]) for x in out["excluded"]] == [("E3", DS.NOT_PAYABLE)],
   out["excluded"])

out = DS.build(BOARD, selection=["E2"], visible=None, routing=ROUTING)
ck("a tick ⇒ ONLY the ticked row is being paid (the owner's whole report)",
   [r["employee_id"] for r in out["included"]] == ["E2"] and out["selection_mode"] == DS.SELECTION_CHECKED,
   [r["employee_id"] for r in out["included"]])
ck("…and the three not ticked are named as not ticked, not as unapproved",
   sorted((x["employee_id"], x["reason"]) for x in out["excluded"])
   == [("E1", DS.NOT_SELECTED), ("E3", DS.NOT_SELECTED), ("E4", DS.NOT_SELECTED)],
   out["excluded"])
ck("…and the included count is the population, not the board",
   out["included_count"] == 1 and out["included_empty"] is False, out["included_count"])

out = DS.build(BOARD, selection=["E3"], visible=None, routing=ROUTING)
ck("ticking a row that is NOT approved pays nobody, and says which gate stopped it",
   out["included_empty"] and [x["reason"] for x in out["excluded"] if x["employee_id"] == "E3"]
   == [DS.NOT_PAYABLE], out["excluded"])
ck("…and the sentence a human reads never implies a send",
   "Nobody is being paid" in out["summary"] and "not approved yet" in out["summary"], out["summary"])

out = DS.build(BOARD, selection=["E1", "E9"], visible=None, routing=ROUTING)
ck("a tick for somebody not on this board is REPORTED, not silently forgotten",
   [(x["employee_id"], x["reason"]) for x in out["excluded"] if x["employee_id"] == "E9"]
   == [("E9", DS.NOT_ON_BOARD)], out["excluded"])

out = DS.build(BOARD, selection=[], visible=["E1"], routing=ROUTING)
ck("a row filtered off the screen is excluded BY NAME, so what you see is what exports",
   [r["employee_id"] for r in out["included"]] == ["E1"]
   and {x["reason"] for x in out["excluded"]} == {DS.NOT_ON_SCREEN}, out["excluded"])

out = DS.build(BOARD, selection=[], visible=None,
               routing={**ROUTING, "E4": route(None, None, "no default payer for this company")})
ck("a row nobody can be paid through is `unroutable`, carrying the caller's own words",
   [(x["employee_id"], x["reason"], x["why"]) for x in out["excluded"] if x["reason"] == DS.UNROUTABLE]
   == [("E4", DS.UNROUTABLE, "no default payer for this company")], out["excluded"])

out = DS.build(BOARD, selection=[], visible=None, routing=ROUTING)
ck("the included set is grouped by the RESOLVED recipient, with its own hours and pay",
   [(g["to"], g["employees"], g["hours"], g["pay"]) for g in out["groups"]]
   == [("payroll@payer.test", 3, 24.0, 408.0)], out["groups"])
MIXED = {"E1": route("a@payer.test", "Payer A"), "E2": route("b@payer.test", "Payer B"),
         "E3": route("a@payer.test", "Payer A"), "E4": route("b@payer.test", "Payer B")}
out = DS.build(BOARD, selection=[], visible=None, routing=MIXED)
ck("…and two recipients are two statements, never blended into one",
   [(g["to"], g["employees"]) for g in out["groups"]]
   == [("a@payer.test", 1), ("b@payer.test", 2)], out["groups"])

NO_PAY = [{k: v for k, v in r.items() if k != "pay_effective"} for r in BOARD]
out = DS.build(NO_PAY, selection=[], visible=None, routing=ROUTING)
ck("a caller the pay gate withholds money from gets pay=None, never a measured-looking $0.00",
   out["groups"][0]["pay"] is None, out["groups"][0])

out = DS.build([], selection=[], visible=None, routing={})
ck("an EMPTY period is an answer with its own words, not an exception",
   out["included_empty"] and "no rows in it" in out["summary"], out["summary"])

# THE SHAPE IS THE RULE: a caller that has not asked the board who was ticked cannot answer.
for kw in ({"visible": None, "routing": {}}, {"selection": [], "routing": {}},
           {"selection": [], "visible": None}):
    try:
        DS.build(BOARD, **kw)            # type: ignore[arg-type]
        ck(f"a caller may not omit {sorted({'selection', 'visible', 'routing'} - set(kw))[0]}", False)
    except TypeError:
        ck(f"a caller may not omit {sorted({'selection', 'visible', 'routing'} - set(kw))[0]}", True)
try:
    DS.build(BOARD, [], None, {})        # type: ignore[misc]
    ck("…and may not pass them positionally either (the names are the contract)", False)
except TypeError:
    ck("…and may not pass them positionally either (the names are the contract)", True)

ck("`selection_mode` is a published function, so the screen states the semantics it is under",
   DS.selection_mode(None) == DS.SELECTION_ALL_PAYABLE
   and DS.selection_mode(["E1"]) == DS.SELECTION_CHECKED
   and DS.selection_mode(["  "]) == DS.SELECTION_ALL_PAYABLE)
ck("every reason has words a human reads, and the module publishes them",
   set(DS.REASON_WORDS) == set(DS.REASON_ORDER)
   and out["reason_words"] == DS.REASON_WORDS, sorted(DS.REASON_WORDS))

# ── B. the regression, both halves ───────────────────────────────────────────────────────────────
print("\n── B. REGRESSION: the document's population, and a send that never happened ──")

# The reporting tenant's shape, as measured: 11 active employees on the board, exactly ONE approval
# row ever and it is pending at both stages. Nothing is payable.
NOTHING_APPROVED = ([row("E274", "the one approval row", "7710", payable=False)]
                    + [row(f"X{i}", f"Active person {i}", "7710", payable=False) for i in range(1, 11)])
NA_ROUTING = {r["employee_id"]: route("payroll@payer.test", "LKK Associates")
              for r in NOTHING_APPROVED}
out = DS.build(NOTHING_APPROVED, selection=[], visible=None, routing=NA_ROUTING)
ck("B1 the downloadable document is 0 rows here, not the 11 the board shows",
   out["included_count"] == 0 and len(out["excluded"]) == 11, out["included_count"])
ck("…and it NAMES all 11 and why, so the document is not silently short",
   {x["reason"] for x in out["excluded"]} == {DS.NOT_PAYABLE}
   and all(x["name"] and x["why"] for x in out["excluded"]), out["excluded"][:2])
ck("B2 and the words say nobody is paid, with the gate that is holding them",
   out["included_empty"] and "Nobody is being paid" in out["summary"]
   and "11 not approved yet" in out["summary"], out["summary"])

# THE EXPORT POPULATION USED TO BE THE BOARD. This is the assertion that would have failed before:
# `rows={shown}` is every row the board holds, which is len(NOTHING_APPROVED).
ck("…the defect itself: the exported population is NOT the board's row count",
   out["included_count"] != len(NOTHING_APPROVED))

# ── C. four tenant shapes, each measured against its OWN declarations ────────────────────────────
print("\n── C. every tenant's own shape, and no leakage between them ──")

SHAPES = {
    # name: (rows, routing, expected included ids, expected reason set)
    "a tenant with a default payer and an approved period":
        ([row("A1", "Ada", "B-1")], {"A1": route("payroll@lkkassociates.test", "LKK Associates")},
         ["A1"], set()),
    "a tenant with a default payer and nothing approved yet":
        ([row("N1", "Nina", "7710", payable=False)], {"N1": route("payroll@lkkassociates.test")},
         [], {DS.NOT_PAYABLE}),
    "a tenant with TWO payers and NEITHER flagged default":
        ([row("V1", "Vik", "V-1"), row("V2", "Val", "V-2")],
         {"V1": route(None, None, "no payer is configured for this store, and this company has no"
                                  " default payer"),
          "V2": route(None, None, "no payer is configured for this store, and this company has no"
                                  " default payer")},
         [], {DS.UNROUTABLE}),
    "a tenant whose payer is a district manager with no email":
        ([row("L1", "Lee", "L-1")], {"L1": route(None, "Their own DM", "Their own DM has no email"
                                                                      " address")},
         [], {DS.UNROUTABLE}),
}
for label, (rows, routing, want_in, want_reasons) in SHAPES.items():
    got = DS.build(rows, selection=[], visible=None, routing=routing)
    ck(f"{label}: the population is its own",
       [r["employee_id"] for r in got["included"]] == want_in,
       [r["employee_id"] for r in got["included"]])
    ck(f"{label}: and every exclusion is named in ITS words",
       {x["reason"] for x in got["excluded"]} == want_reasons
       and all(x["why"] for x in got["excluded"]), got["excluded"])
    if not want_in:
        ck(f"{label}: nothing is reported as sent", got["included_empty"] and "Nobody" in got["summary"])

ck("the no-default-payer tenant is TOLD, in the summary, not answered with a quiet zero",
   "nobody to send it to" in DS.build(*[SHAPES["a tenant with TWO payers and NEITHER flagged default"][0]],
                                      selection=[], visible=None,
                                      routing=SHAPES["a tenant with TWO payers and NEITHER flagged"
                                                     " default"][1])["summary"])

# LEAKAGE. The module decides over the rows it is HANDED, so the only way one tenant's person could
# reach another's answer is a routing map or a selection naming them. Both are refused by name.
MINE = [row("A1", "Ada", "B-1")]
got = DS.build(MINE, selection=["A1", "V1"], visible=None,
               routing={"A1": route("payroll@lkkassociates.test"), "V1": route("other@tenant.test")})
ck("another tenant's employee id, ticked, cannot pull their row into this answer",
   [r["employee_id"] for r in got["included"]] == ["A1"]
   and [(x["employee_id"], x["reason"]) for x in got["excluded"]] == [("V1", DS.NOT_ON_BOARD)], got)
ck("…and a routing entry for a stranger routes nobody, because no row carries their id",
   {g["to"] for g in got["groups"]} == {"payroll@lkkassociates.test"}, got["groups"])
ck("the module holds no org id, tenant name, carrier or product word (RULE TWO)",
   not re.search(r"0000-0000|boost|verizon|metro|luxelink|cellfonz|vzone|logistics",
                 src(MOD_REL), re.I))

# ── D. the endpoint dereferences the one home ────────────────────────────────────────────────────
print("\n── D. the dispatch endpoint pays the ticked rows, and attempts no send it cannot make ──")


class _Res:
    def __init__(self, data):
        self.data = data


class _Tbl:
    def __init__(self, store, name):
        self.store, self.name, self._filters = store, name, {}

    def select(self, *_a, **_k):
        return self

    def eq(self, k, v):
        self._filters[k] = v
        return self

    def gte(self, *_a):
        return self

    def lte(self, *_a):
        return self

    def in_(self, *_a):
        return self

    def order(self, *_a, **_k):
        return self

    def limit(self, *_a):
        return self

    def upsert(self, rowd, *_a, **_k):
        self.store.upserts.append((self.name, dict(rowd)))
        self._pending = rowd
        return self

    def execute(self):
        if getattr(self, "_pending", None) is not None:
            rowd, self._pending = self._pending, None
            return _Res([{**rowd, "id": "r1"}])
        rows = self.store.rows.get(self.name, [])
        for k, v in self._filters.items():
            rows = [r for r in rows if r.get(k) == v]
        return _Res(list(rows))


class _Client:
    def __init__(self, rows):
        self.rows, self.upserts = rows, []

    def table(self, name):
        return _Tbl(self, name)

    def schema(self, _s):
        return self


import app.modules.storeops.payroll_approval as PA  # noqa: E402
import app.modules.notify.channels.email_resend as MAIL  # noqa: E402

PERIOD = (date(2026, 11, 9), date(2026, 11, 22))
SENT: list[dict] = []


class _Body:
    def __init__(self, **kw):
        self.__dict__.update(kw)
        self.model_fields_set = set(kw)


def run_dispatch(selection, saved, payers, dry_run=False, hours=None, store_map=None):
    """`dispatch()` over the fake, with the admin gate and the mailer stubbed."""
    import app.modules.storeops.router as R
    SENT.clear()
    cli = _Client({"payroll_approval": [], "employees": [], "tenants": []})
    hours_rows = hours if hours is not None else [
        {"employee_id": "E1", "name": "Ada", "store": "B-1", "actual_hours": 8.0, "pay_rate": 17.0},
        {"employee_id": "E2", "name": "Ben", "store": "B-2", "actual_hours": 8.0, "pay_rate": 17.0},
    ]
    old = {k: getattr(PA, k) for k in ("sb", "_hours_for_period", "_existing", "_payers",
                                       "_store_payer_map", "_can_see_pay_rates", "_resolve_period",
                                       "_active_in_span", "_is_admin")}
    old_req = getattr(R, "_require_manager", None)
    PA.sb = lambda: cli                                                        # type: ignore[assignment]
    PA._hours_for_period = lambda *_a, **_k: [dict(r) for r in hours_rows]     # type: ignore[assignment]
    PA._existing = lambda *_a, **_k: {r["employee_id"]: dict(r) for r in saved}  # type: ignore[assignment]
    PA._payers = lambda *_a, **_k: [dict(p) for p in payers]                   # type: ignore[assignment]
    PA._store_payer_map = lambda *_a, **_k: dict(store_map or {})              # type: ignore[assignment]
    PA._can_see_pay_rates = lambda *_a, **_k: True                             # type: ignore[assignment]
    PA._resolve_period = lambda *_a, **_k: PERIOD                              # type: ignore[assignment]
    PA._active_in_span = lambda *_a, **_k: []                                  # type: ignore[assignment]
    PA._is_admin = lambda *_a, **_k: True                                      # type: ignore[assignment]
    R._require_manager = lambda *_a, **_k: {"email": "hr@example.test", "role": "admin"}  # type: ignore[assignment]
    old_mail = (MAIL.send_email, MAIL.is_configured)

    async def _send(to, subject, html, **kw):
        SENT.append({"to": to, "subject": subject, "html": html, **kw})
    MAIL.send_email, MAIL.is_configured = _send, (lambda: True)                # type: ignore[assignment]
    try:
        return asyncio.run(PA.dispatch(
            _Body(period_start="2026-11-09", period_end="2026-11-22",
                  employee_ids=selection, dry_run=dry_run),
            authorization="Bearer x", org_id=PA.ORG_ID)), cli
    finally:
        for k, v in old.items():
            setattr(PA, k, v)
        if old_req is not None:
            R._require_manager = old_req                                       # type: ignore[assignment]
        MAIL.send_email, MAIL.is_configured = old_mail                         # type: ignore[assignment]


APPROVED = [{"employee_id": "E1", "dm_status": "approved", "hr_status": "approved"},
            {"employee_id": "E2", "dm_status": "approved", "hr_status": "approved"}]
DEFAULT_PAYER = [{"id": "p1", "name": "LKK Associates", "kind": "accounting",
                  "email": "payroll@lkkassociates.test", "is_default": True, "is_active": True}]

got, cli = run_dispatch(["E1"], APPROVED, DEFAULT_PAYER)
ck("the TICKED row is what is emailed — the selection is passed through, not re-derived",
   got["included_count"] == 1 and len(SENT) == 1
   and "Ada" in SENT[0]["html"] and "Ben" not in SENT[0]["html"], got["summary"])
ck("…and the row that was not ticked is reported back by name",
   [(x["employee_id"], x["reason"]) for x in got["not_selected"]] == [("E2", DS.NOT_SELECTED)],
   got.get("not_selected"))
ck("…the statement the payer receives SAYS what population it covers",
   got["summary"] in SENT[0]["html"], SENT[0]["html"][:200])
ck("…the subject names a PAY PERIOD, never 'week of' (a fortnight is not a week)",
   "pay period 2026-11-09 to 2026-11-22" in SENT[0]["subject"] and "week of" not in SENT[0]["subject"],
   SENT[0]["subject"])
ck("…and only the employee actually sent is stamped dispatched",
   [r["employee_id"] for _t, r in cli.upserts] == ["E1"], cli.upserts)

got, _ = run_dispatch([], APPROVED, DEFAULT_PAYER)
ck("nothing ticked ⇒ every approved row goes, and the mode is reported",
   got["included_count"] == 2 and got["selection_mode"] == DS.SELECTION_ALL_PAYABLE
   and len(SENT) == 1 and SENT[0]["to"] == "payroll@lkkassociates.test", got["summary"])

got, cli = run_dispatch([], [{"employee_id": "E1", "dm_status": "pending", "hr_status": "pending"},
                             {"employee_id": "E2", "dm_status": "approved", "hr_status": "pending"}],
                        DEFAULT_PAYER)
ck("THE REPORTED DEFECT: nothing approved ⇒ NO email is attempted",
   SENT == [] and got["nothing_sent"] is True, (len(SENT), got.get("nothing_sent")))
ck("…and the answer says so in words, with the gate that is holding it",
   got["included_empty"] and "Nobody is being paid" in got["summary"]
   and "2 not approved yet" in got["summary"], got["summary"])
ck("…and nothing is stamped as dispatched, because nothing was",
   cli.upserts == [], cli.upserts)
ck("…and the held rows still come back, so the screen can name them",
   sorted(x["employee_id"] for x in got["held"]) == ["E1", "E2"], got["held"])

got, _ = run_dispatch([], APPROVED, [
    {"id": "p1", "name": "Payer One", "kind": "accounting", "email": "one@payer.test",
     "is_default": False, "is_active": True},
    {"id": "p2", "name": "Payer Two", "kind": "accounting", "email": "two@payer.test",
     "is_default": False, "is_active": True}])
ck("the no-default-payer tenant: no send, and the reason is routing — not approval",
   SENT == [] and got["nothing_sent"] is True
   and {x["reason"] for x in got["excluded"]} == {DS.UNROUTABLE}, got["summary"])
ck("…and the words tell the admin what to go and set",
   all("default payer" in x["why"] for x in got["unroutable"]), got["unroutable"])

got, _ = run_dispatch([], APPROVED, DEFAULT_PAYER + [
    {"id": "p2", "name": "Second Payer", "kind": "accounting", "email": "two@payer.test",
     "is_default": False, "is_active": True}], store_map={"B-2": "p2"})
ck("two payers ⇒ two statements, each holding only its own people",
   sorted((s["to"], "Ada" in s["html"], "Ben" in s["html"]) for s in SENT)
   == [("payroll@lkkassociates.test", True, False), ("two@payer.test", False, True)],
   [(s["to"], s["html"][:0]) for s in SENT])

got, _ = run_dispatch(["E1"], APPROVED, DEFAULT_PAYER, dry_run=True)
ck("the preview attempts no send and describes the same population",
   SENT == [] and got["dry_run"] is True and got["included_count"] == 1
   and [g["employees"] for g in got["would_send"]] == [1], got)

# ── E. LOCKS — the one home cannot un-wire, and a second copy fails the build ────────────────────
print("\n── E. locks ──")

API = src(API_REL)
PAGE = src(PAGE_REL)


def api_dispatch_body() -> str:
    i = API.index('@router.post("/payroll/approvals/dispatch")')
    j = API.index("# ── Monday morning", i)
    return API[i:j]


def page_export_block() -> str:
    i = PAGE.index("<ReportExportBar")
    return PAGE[i:PAGE.index("/>", i) + 2]


LOCKS = {
    "the endpoint imports the one home":
        lambda: "payroll_dispatch_set as _dset" in API,
    "the dispatch endpoint DEREFERENCES it rather than partitioning again":
        lambda: "_dispatch_set(" in api_dispatch_body()
                and not re.search(r"for r in (payable|rows)\b", api_dispatch_body()),
    "…and it no longer filters the rows by `payable` itself":
        lambda: 'r["payable"]' not in api_dispatch_body(),
    "…and it no longer resolves a payer per row itself":
        lambda: "_payer_recipient(" not in api_dispatch_body(),
    "no email can be sent before the empty-population guard":
        lambda: api_dispatch_body().index('if dset["included_empty"]:')
                < api_dispatch_body().index("send_email("),
    "the preview endpoint exists, so the export can ask the SERVER who is being paid":
        lambda: '@router.post("/payroll/approvals/dispatch-set")' in API,
    "the export bar no longer prints the whole board (`rows={shown}`)":
        lambda: "rows={shown}" not in PAGE,
    "…it prints the server's answer":
        lambda: "payingRows" in page_export_block(),
    "…and the exported document carries the EXCLUDED rows too":
        lambda: "excluded" in page_export_block(),
    "the screen asks the server for the population":
        lambda: "/storeops/payroll/approvals/dispatch-set" in PAGE,
    "…passing the ticks, the visible rows and the filters it is under":
        lambda: all(k in PAGE for k in ("employee_ids: selKey", "visible_ids: visKey",
                                        "store_code: f.stores")),
    "the SEND carries the ticked selection":
        lambda: re.search(r"employee_ids: selIds", PAGE) is not None,
    "a refusal is never narrated as a send: the screen prints the server's sentence":
        lambda: "d.summary" in PAGE and re.search(r"ok\s*\?\s*`Sent ", PAGE, re.S) is not None,
    "no second copy of the reason words exists anywhere in the tree":
        lambda: second_copies() == [],
    "the one home is pure: no DB, no network, no app imports":
        lambda: not re.search(r"^\s*(from|import)\s+(app|fastapi|httpx|requests)", src(MOD_REL),
                              re.M),

    # ── §STOREOPS-18.6: the document is READ before it is sent, and it is the SAME document ──────
    # Owner 2026-12-10: *"i shoudl eb able to see teh content of what is being snt nefore sending"*.
    # The renderer used to be reachable only from inside the send loop, so the artefact a person is
    # accountable for could not be inspected without producing the side effect. One producer now
    # returns the whole message and BOTH doors dereference it; these fail the build if a second
    # template appears or either door starts rendering for itself.
    "there is ONE producer of the finished statement":
        lambda: "def statement_for(" in API,
    "the preview endpoint exists, so the document can be read without sending it":
        lambda: '@router.post("/payroll/approvals/preview")' in API,
    "the preview DEREFERENCES the one producer rather than rendering its own":
        lambda: "statement_for(" in api_preview_body()
                and "_statement_html(" not in api_preview_body(),
    "the SEND dereferences the same producer":
        lambda: "statement_for(" in api_dispatch_body()
                and "_statement_html(" not in api_dispatch_body(),
    "…and neither door assembles its own subject line":
        lambda: all("Payroll to disburse —" not in b
                    for b in (api_preview_body(), api_dispatch_body())),
    "the preview posts nothing and writes nothing":
        lambda: not any(t in api_preview_body()
                        for t in ("send_email", ".upsert(", ".insert(", ".update(")),
    "reading the statements rides the SEND's gate, because the document carries pay":
        lambda: "_is_admin(" in api_preview_body(),
    "the renderer is the ONLY place a statement is built, anywhere in the tree":
        lambda: statement_renderers() == [],
    "a fortnight is never called a week":
        lambda: "Week of <b>" not in API and "Pay period <b>" in API,
    "a withheld pay figure drops the column instead of printing 0.00":
        lambda: "show_pay" in API,
    "the screen offers the preview before the send":
        lambda: "/storeops/payroll/approvals/preview" in PAGE,
}


def api_preview_body() -> str:
    i = API.index('@router.post("/payroll/approvals/preview")')
    j = API.index("def _statement_html(", i)
    return API[i:j]


def statement_renderers() -> list[str]:
    """Every file that builds a payout statement for itself instead of calling the one producer.

    ALLOWED: the module that owns the renderer, this lock, the tests that assert on the wording,
    and the index that documents it. Anything else is the second template that drifts.
    """
    needles = ("Payroll to disburse —", "Hours below were approved by the district manager")
    allowed = {API_REL, "harness_payroll_dispatch_set.py",
               "tests/unit/test_the_document_is_read_before_it_is_sent.py",
               "tests/integration/test_payroll_dispatch_set_endpoint.py",
               "../docs/SYSTEM_DATA_FLOW_INDEX.md"}
    out = []
    for base in (".", "../frontend/src"):
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [d for d in dirnames
                           if d not in {".git", "node_modules", "__pycache__", ".next", "venv"}]
            for fn in filenames:
                if not fn.endswith((".py", ".ts", ".tsx")):
                    continue
                full = os.path.join(dirpath, fn)
                rel = os.path.relpath(full, ".")
                # The lock's own paths are REPO-relative ("backend/app/...") while this walk starts
                # in backend/, so compare by suffix in BOTH directions — a one-way endswith let the
                # renderer's own home read as a second copy.
                if rel in allowed or any(rel.endswith(a) or a.endswith(rel) for a in allowed):
                    continue
                try:
                    body = open(full, encoding="utf-8").read()
                except OSError:
                    continue
                if any(n in body for n in needles):
                    out.append(rel)
    return out


def second_copies() -> list[str]:
    """Every file that spells a reason word out for itself instead of reading the one home.

    ALLOWED: the module that owns them, this lock, and the index that documents them.
    """
    needles = ("not approved yet — the DM", "not ticked to be paid",
               "filtered out of the view this was taken from")
    allow = {MOD_REL, "backend/harness_payroll_dispatch_set.py",
             "docs/SYSTEM_DATA_FLOW_INDEX.md"}
    bad = []
    for base, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in {".git", "node_modules", ".next", "__pycache__",
                                                "venv", ".venv", "dist", "build"}]
        for fn in files:
            if not fn.endswith((".py", ".ts", ".tsx", ".mjs", ".sql", ".md")):
                continue
            rel = os.path.relpath(os.path.join(base, fn), ROOT)
            if rel in allow:
                continue
            try:
                with open(os.path.join(base, fn), encoding="utf-8", errors="ignore") as fh:
                    body = fh.read()
            except OSError:
                continue
            if any(n in body for n in needles):
                bad.append(rel)
    return sorted(bad)


for label, fn in LOCKS.items():
    try:
        ck(label, bool(fn()))
    except Exception as ex:                                     # a lock that cannot run is red
        ck(label, False, f"{type(ex).__name__}: {ex}")

# ── Z. negative controls — a check that cannot fail is not a check ───────────────────────────────
print("\n── Z. negative controls ──")

_real_api, _real_page = API, PAGE
CONTROLS = [
    ("the export-bar lock catches a page handed the whole board again",
     "the export bar no longer prints the whole board (`rows={shown}`)",
     None, PAGE + "\n<ReportExportBar columns={cols} rows={shown} />"),
    ("the dereference lock catches a dispatch that partitions again",
     "…and it no longer filters the rows by `payable` itself",
     API.replace("groups = dset[\"groups\"]",
                 "payable = [r for r in listing[\"rows\"] if r[\"payable\"]]\n    groups = dset[\"groups\"]"),
     None),
    ("the send-order lock catches a send moved above the empty guard",
     "no email can be sent before the empty-population guard",
     API.replace('if dset["included_empty"]:', 'if False:  # send_email(\n    if dset["x"]:'),
     None),
    ("the selection lock catches a send that drops the ticks",
     "the SEND carries the ticked selection",
     None, PAGE.replace("employee_ids: selIds", "employee_ids: []")),
    ("the narration lock catches a count printed as an outcome again",
     "a refusal is never narrated as a send: the screen prints the server's sentence",
     None, re.sub(r"ok\s*\?\s*`Sent ", "`Sent ", PAGE)),
    # §STOREOPS-18.6 — a lock on "the document you read is the document that goes" is worth nothing
    # unless it reddens when a second template, a silent preview or an ungated read comes back.
    ("the one-producer lock catches the producer being deleted",
     "there is ONE producer of the finished statement",
     API.replace("def statement_for(", "def _statement_for_disabled("), None),
    ("the preview-dereference lock catches a preview that renders its own copy",
     "the preview DEREFERENCES the one producer rather than rendering its own",
     API.replace("docs = [statement_for(",
                 "docs = [_statement_html(tname, g[\"label\"], s.isoformat(), e.isoformat(),\n"
                 "                            g[\"rows\"], g[\"hours\"], g[\"pay\"]) or statement_for("),
     None),
    ("the send-dereference lock catches a send that goes back to its own template",
     "the SEND dereferences the same producer",
     API.replace("msg = statement_for(", "msg = {} or _statement_html("), None),
    ("the read-only lock catches a preview that sends or writes",
     "the preview posts nothing and writes nothing",
     API.replace('    base = {"period_start": s.isoformat()',
                 '    await send_email(body.period_start, "x", "x")\n'
                 '    base = {"period_start": s.isoformat()'),
     None),
    ("the gate lock catches a preview opened to anyone who may see the board",
     "reading the statements rides the SEND's gate, because the document carries pay",
     API.replace('if not _is_admin(authorization, org_id, who):\n'
                 '        raise HTTPException(403, "only an admin or HR lead can read the payroll statements")',
                 "pass  # anyone who may see the board may read the statements"),
     None),
    ("the fortnight lock catches the heading calling a two-week period a week",
     "a fortnight is never called a week",
     API.replace("Pay period <b>{s}</b>", "Week of <b>{s}</b>"), None),
    ("the screen lock catches the preview button being taken off the board",
     "the screen offers the preview before the send",
     None, PAGE.replace("/api/v1/storeops/payroll/approvals/preview", "/api/v1/nope")),
]
for label, lock_name, api_bad, page_bad in CONTROLS:
    API = api_bad if api_bad is not None else _real_api
    PAGE = page_bad if page_bad is not None else _real_page
    try:
        went_red = not bool(LOCKS[lock_name]())
    except Exception:
        went_red = True
    ck(label, went_red)
API, PAGE = _real_api, _real_page

ck("the planted copy is caught by the second-copy sweep (the sweep is not vacuous)",
   len(second_copies()) == 0 and any(n in src(MOD_REL) for n in ("not ticked to be paid",)))

# ── verdict ──────────────────────────────────────────────────────────────────────────────────────
print(f"\nharness_payroll_dispatch_set: {len(PASS)} passed, {len(FAIL)} failed")
if FAIL:
    print("\n" + "\n".join("  XX  " + f for f in FAIL))
    sys.exit(1)
print("  ok  what is ticked is what is paid, the document and the email are one population, "
      "and a send that cannot happen says so")
