"""WHAT DOES THIS NEW ITEM STILL NEED — the one home for that fact (index §CORE-99).

WHAT WAS ASKED FOR (owner 2026-12-17, verbatim)
───────────────────────────────────────────────
*"all new addtions should have a work flow assigned to ... assign an agen to check all modules for
adding new items, where ever we have any new item to be introduced the next logical step should be
wired into it and a flow chart shown to tell the user what steps are required to complete the set up
of that feature or kpi or import or employee or store etc"*

THE DEFECT, STATED PLAINLY. Every add-point in this platform ends at a sentence. Measured on
`origin/main` 2026-12-17 across fifteen of them: `setMsg('✅ Carrier added.')`,
`setMsg('Added ' + newStore.store_code)`, `setMsg('Saved ' + m.label)`. The row is written, the
toast is read, and the person is alone with a thing that does not work yet — a store with no
market, a KPI measured from nothing, a portal login with no report declared.

THE CLASS, NOT THE INSTANCE (CLAUDE.md, *"A fix is a DESIGN fix or it is not a fix"*). The instance
is "the KPI screen forgets to ask about the mapping". The general fact that is wrong is this:
**creating a thing and finishing its setup are two different events, and the platform records only
the first.** Repairing that per screen is fifteen edits that will drift, and the sixteenth add-point
written next month reads exactly like all fifteen did before the repair. So the answer to *what does
a thing of this kind still need* lives HERE, once, and every add-point dereferences it.

WHAT IS ALREADY TRUE, AND SO IS NOT REBUILT (the duplicate-check build gate)
────────────────────────────────────────────────────────────────────────────
Four mechanisms already answer questions that SOUND like this one. Each was checked, and each
answers a different question, which is exactly why none of them could answer this one:

  · `lib/flowcharts` + `components/WorkflowNext` (§39) answer **"what SCREEN comes after this
    screen"** in an operating runbook. Per screen, not per item: it cannot know that the store you
    just typed has no market, and it says the same thing to somebody who added nothing.
  · `core/workflow_index` (§CORE-54) answers **"which step of a guided flow am I standing on"**. It
    is the map of the four guided flows, and it is DEREFERENCED here rather than copied: where a
    kind already has a guided flow, this registry names the flow and declares no steps of its own.
    A second step list for employee setup is precisely the sibling derivation the index rules ban.
  · `core/guided_workflow` (§CORE-51) answers **"how far through a flow is one subject"**, and it
    owns the five status words. This module declares NO status vocabulary — it builds its steps with
    `guided_workflow.step/declare` and renders them through `guided_workflow.rail`, so there is one
    vocabulary and one rail on the platform. (`harness_guided_workflow.py` §L fails the build if a
    fourth copy of that vocabulary appears; this is not that copy.)
  · `core/onboarding` (§mig 733) answers **"what is this TENANT still missing in this module"** — one
    checklist per org, predicate-evaluated. Per tenant, not per item. Two hundred stores share one
    row of it, so it can never say which of them is unfinished.
  · `core/setup_fix` (§CORE-39) answers **"this named gap — here is how you close it, and who to ask
    if you may not"**. A gap is detected by a surface that already knows it has one; nothing detects
    the gap that a brand-new row IS. The two are complementary and the step rows carry `fix_key`
    so a step may hand its remedy to that home rather than re-stating it.

TENANT-INDEPENDENT BY CONSTRUCTION, AND THAT IS THE 2026-10-30 RULE APPLIED, NOT SIDESTEPPED. Which
steps finish a store, a carrier or a KPI is the PRODUCT's structure — a policy — and no tenant's
vocabulary appears here: not a carrier name, not a department word, not a role. The per-tenant half
is the ANSWER (does this store have a market, does this carrier have a category rule), and that is
read from the tenant's own rows at request time, org-scoped, by the caller. So a tenant that has
declared nothing still gets the chart; it simply has every step open.

WHY THE PROBES ARE DECLARED AND NOT WRITTEN AS QUERIES. A step answers one of exactly two shapes:

  · `own_field`  — a column on the item's OWN row carries something (a store's market).
  · `related`    — at least one row elsewhere points at this item (a carrier's category rules).

Both the table and the column come from THIS FILE, never from the request. The request carries a
kind key and an item id and nothing else, so no caller can turn this into a probe of an arbitrary
table or another tenant's rows — the same posture `onboarding.PREDICATE_TABLES` takes, and the
reason it is a whitelist there too. A step that cannot be probed says so (`probe=None`) and is
rendered as an open step with its screen; it is NEVER rendered as done. A plausible-looking "done"
is the failure mode this whole package exists to abolish.

PURE: no I/O, no database client, no framework import. The caller reads the rows and hands the facts
in. Proof: `backend/harness_item_setup_flow.py` (DB-free) + `backend/tests/unit/test_item_setup_flow.py`.
"""
from __future__ import annotations

import json as _json

from app.modules.core import guided_workflow as _gw
from app.modules.core import workflow_index as _wfi

# ══════════════════════════════════════════════════════════════════════════════════════════════════
# THE PROBE SHAPES. Three, and nothing may invent a fourth without the lock noticing.
# ══════════════════════════════════════════════════════════════════════════════════════════════════
#: A column on the item's own row carries a usable value.
OWN_FIELD = "own_field"
#: At least `min` rows in another relation point at this item.
RELATED = "related"
#: A LIST the item's own row carries holds at least `min` entries, and every entry of it carries
#: each of `entry_fields`.
#:
#: WHY A THIRD SHAPE EXISTS, when the header said two. Some items are finished not by a row
#: elsewhere but by a LIST OF RULES on their own row — a mailbox's filename rules, and every other
#: sweep built in that shape. Counting that list is not `own_field`: a jsonb `[]` is a value, so
#: "carries something" reads TRUE for an empty list, and a half-written entry (a rule that names the
#: report it feeds but no file to match) reads true for the whole list. Both are the same failure
#: this package exists to abolish — a plausible-looking done. Measured on a live mailbox
#: 2027-01-02: one of its eleven rules carried `pattern: ""`, so it could never match a file, and
#: nothing anywhere said so.
#:
#: It needs NO READ the other two do not already make: the list is a column of the item's own row,
#: which `own_row_spec` already names, so the request surface does not widen by one table.
LIST_FIELD = "list_field"
PROBE_TYPES = (OWN_FIELD, RELATED, LIST_FIELD)

#: Every relation a probe may read. A kind's own table is listed here too, because the caller reads
#: that row through this same whitelist. Nothing outside this tuple can be reached from a request —
#: see the header. Add a relation here in the same change that declares the step that needs it.
PROBE_RELATIONS = (
    ("storeops", "stores"),
    ("storeops", "employees"),
    ("commcalc", "store_mapping"),
    ("commcalc", "carrier"),
    ("commcalc", "carrier_category_map"),
    ("commcalc", "carrier_kpi_metric"),
    ("commcalc", "commission_plan"),
    ("commcalc", "commission_rule"),
    ("commcalc", "commission_tier"),
    ("commcalc", "commission_plan_assignment"),
    ("commcalc", "data_source"),
    ("commcalc", "email_sweep_config"),
)


def _s(v) -> str:
    return str(v if v is not None else "").strip()


def _probe(kind, **kw) -> dict:
    """One step's probe. `kind` is OWN_FIELD or RELATED; anything else is a defect here, not data."""
    if kind not in PROBE_TYPES:
        raise ValueError(f"unknown probe type {kind!r}")
    out = {"type": kind}
    out.update(kw)
    if kind == RELATED:
        rel = (out.get("schema"), out.get("table"))
        if rel not in PROBE_RELATIONS:
            raise ValueError(f"probe names an unregistered relation {rel!r}")
        out.setdefault("min", 1)
        out.setdefault("link_value", "id")
    if kind == LIST_FIELD:
        if not _s(out.get("field")):
            raise ValueError("a list probe must name the column holding the list")
        out.setdefault("min", 1)
        out["entry_fields"] = tuple(out.get("entry_fields") or ())
    return out


def _step(key, title, *, why, screen, probe=None, required=True, depends_on=(), fix_key="",
          missing="") -> dict:
    """One setup step, declared through the house step builder so there is one step shape.

    `missing` is the sentence a person reads when the probe says the step is not done — never a bare
    "incomplete", because a status with nothing named is the dead end this package exists to end.
    `fix_key` optionally hands the remedy to `core/setup_fix` instead of re-stating it.
    """
    s = _gw.step(key, title, why=why, required=required, depends_on=depends_on, screen=screen)
    s["probe"] = probe
    s["fix_key"] = str(fix_key or "").strip()
    s["missing"] = str(missing or "").strip() or f"{title} is not done yet."
    return s


# ══════════════════════════════════════════════════════════════════════════════════════════════════
# THE REGISTRY. One entry per KIND of thing somebody can add.
#
# `table` is where the item itself lives, `id_field` the column an add-point knows it by (a store is
# known by its code, not by a serial id) and `label_field` what a person reads. `table` may be None for a kind that is not a row
# at all — a market is a value written on stores — and such a kind may declare no `own_field` step,
# because there is no own row to read.
#
# `workflow` names a flow in `core/workflow_index` when one already walks this kind's setup. Such an
# entry declares NO steps: the steps are READ from that index, so the chart a person sees after
# adding and the flow they are walked through can never disagree.
# ══════════════════════════════════════════════════════════════════════════════════════════════════
KINDS = (
    # ── a store ───────────────────────────────────────────────────────────────────────────────────
    {
        "key": "store",
        "title": "Store",
        "subject": "this store",
        "added_at": ("/storeops/admin", "/storeops/setup/stores"),
        "schema": "storeops", "table": "stores", "id_field": "store_code", "label_field": "store_code",
        "steps": (
            _step("market", "Put the store in a market",
                  why="Market is how every report groups, filters and rolls this store up.",
                  screen="/storeops/admin",
                  probe=_probe(OWN_FIELD, field="market"),
                  missing="This store is in no market, so it falls out of every market report."),
            _step("door", "Match it to the carrier's door",
                  why="Carrier money arrives under the carrier's own store name; the match is what "
                      "turns it into this store's money.",
                  screen="/commcalc/store-match",
                  probe=_probe(RELATED, schema="commcalc", table="store_mapping",
                               link="store_code", link_value="store_code"),
                  missing="Nothing matches this store to a carrier door, so carrier money for it "
                          "lands nowhere."),
            _step("people", "Put somebody in the store",
                  why="A store with nobody whose home it is has no sales, no hours and no closings.",
                  screen="/storeops/setup/employees",
                  probe=_probe(RELATED, schema="storeops", table="employees",
                               link="home_store", link_value="store_code"),
                  missing="No employee calls this store home."),
            _step("target", "Give it a monthly target",
                  why="Targets drive the gap columns on the executive and performance reports.",
                  screen="/storeops/admin", required=False,
                  probe=_probe(OWN_FIELD, field="monthly_target", nonzero=True),
                  missing="No monthly target, so every target gap for this store reads as zero."),
        ),
    },
    # ── a market. Not a row anywhere: it is a value written on stores. ────────────────────────────
    {
        "key": "market",
        "title": "Market",
        "subject": "this market",
        "added_at": ("/storeops/admin", "/storeops/setup/stores"),
        "schema": None, "table": None, "id_field": "market", "label_field": "market",
        "steps": (
            _step("stores", "Put stores in it",
                  why="A market nothing belongs to shows as an empty column on every report that "
                      "offers it as a filter.",
                  screen="/storeops/admin",
                  probe=_probe(RELATED, schema="storeops", table="stores", link="market"),
                  missing="No store is in this market yet."),
        ),
    },
    # ── an employee. A guided flow already walks this; its steps are READ, never copied. ──────────
    {
        "key": "employee",
        "title": "Employee",
        "subject": "this employee",
        "added_at": ("/storeops/admin", "/storeops/setup/employees", "/hr/people"),
        "schema": "storeops", "table": "employees", "id_field": "employee_id", "label_field": "name",
        "workflow": "employee_setup",
    },
    # ── a report emailed or pulled in. Same: the guided flow owns the steps. ───────────────────────
    {
        "key": "email_import",
        "title": "Report coming in by email",
        "subject": "this report",
        # The portal login / mailbox itself. NOT /commcalc/connectors: that screen saves a
        # connector INSTANCE, which is a different row with a different setup, and claiming it
        # here would have this gate check a screen that adds something else.
        "added_at": ("/commcalc/email-imports",),
        "schema": "commcalc", "table": "data_source", "id_field": "id", "label_field": "label",
        "workflow": "email_feed_setup",
    },
    # ── THE MAILBOX ITSELF. A DIFFERENT THING FROM THE LOGIN ABOVE, AND THAT WAS THE DEFECT. ──────
    #
    # `email_import` above is a PORTAL LOGIN (`commcalc.data_source`) — a credential the platform
    # signs in with. A MAILBOX (`commcalc.email_sweep_config`) is the other half of the same screen:
    # an inbox the platform opens and takes attachments out of. Two rows, two tables, two setups —
    # and only one of them was registered, so somebody who added a mailbox on 2027-01-02 read
    # "✅ Saved." and nothing else, which is the exact sentence §CORE-99 was written to abolish. The
    # screen rendered the panel, so the lock was green: §C asked whether the SCREEN renders it, and
    # a screen that adds two kinds satisfies that with one of them. Its §C now asks per kind.
    #
    # Keyed by `account`, not by an id: the table has no id column. It is one row per mailbox per
    # org, and `account` is what the add-point knows it by — so the id a request may carry is a name
    # the tenant chose, scoped to the tenant's own rows exactly as every other kind is.
    #
    # NO SECRET IS EVER A PROBE. The password column is not named by any step here, so it is not in
    # `own_row_spec`'s field list and cannot reach a response. "Is the password saved" is answered
    # by the mail server test, which the first-run step sends a person to, not by reading it.
    {
        "key": "email_mailbox",
        "title": "Mailbox the reports arrive in",
        "subject": "this mailbox",
        "added_at": ("/commcalc/email-imports",),
        "schema": "commcalc", "table": "email_sweep_config",
        "id_field": "account", "label_field": "label",
        "steps": (
            _step("server", "Say which mail server to open",
                  why="Nothing can be fetched until the mailbox names a server. Picking the mail "
                      "provider fills the server and port; the password is entered beside it and is "
                      "never read back.",
                  screen="/commcalc/email-imports",
                  probe=_probe(OWN_FIELD, field="imap_host"),
                  missing="No mail server is saved, so this mailbox cannot be opened."),
            _step("rules", "Name the reports, and what each one feeds",
                  why="The sweep takes a report only when its NAME matches a rule — the attachment's "
                      "filename, or the subject line when the report is printed in the mail itself "
                      "rather than attached — and it can only import it when that rule also names "
                      "what the report feeds. A rule missing either half is a rule that imports "
                      "nothing, with no error to read. Check the sender filter too: while it is set, "
                      "mail from anybody else is not looked at at all, however well a rule matches.",
                  screen="/commcalc/email-imports",
                  probe=_probe(LIST_FIELD, field="patterns",
                               entry_fields=("pattern", "upload_type")),
                  missing="No complete rule, so nothing will ever import from here. A rule needs "
                          "both the name to match and what the report feeds."),
            _step("enabled", "Switch it on",
                  why="A mailbox is saved switched off, so that half-entered credentials never "
                      "start fetching. Nothing runs on the schedule until it is on.",
                  screen="/commcalc/email-imports",
                  probe=_probe(OWN_FIELD, field="enabled"),
                  missing="This mailbox is saved but switched off, so its schedule will never run."),
            _step("first_run", "Let it run once, and read what it says",
                  why="A first run is the only thing that proves the password, the folder and the "
                      "rules agree with what is actually arriving. Test connection lists the "
                      "attachment names it can see; Run now imports them.",
                  screen="/commcalc/email-imports",
                  probe=_probe(OWN_FIELD, field="last_run_at"),
                  missing="It has never run. Use Test connection, then Run now, and read the result "
                          "before trusting the schedule."),
        ),
    },
    # ── a carrier ─────────────────────────────────────────────────────────────────────────────────
    {
        "key": "carrier",
        "title": "Carrier",
        "subject": "this carrier",
        "added_at": ("/commcalc/carrier-mapping",),
        "schema": "commcalc", "table": "carrier", "id_field": "id", "label_field": "name",
        "steps": (
            _step("categories", "Tell it what its money lines mean",
                  why="Until a line on the carrier's statement is classified, its money cannot be "
                      "placed on a commission, a residual or the P&L.",
                  screen="/commcalc/carrier-mapping",
                  probe=_probe(RELATED, schema="commcalc", table="carrier_category_map",
                               link="carrier_id"),
                  missing="No category rule names this carrier, so its statement lines classify as "
                          "nothing."),
            _step("kpis", "Declare the KPIs it measures people on",
                  why="Each carrier scores different things; without its own metrics a rep is "
                      "measured on another carrier's.",
                  screen="/admin/kpi-metrics",
                  probe=_probe(RELATED, schema="commcalc", table="carrier_kpi_metric",
                               link="carrier_id"),
                  missing="This carrier declares no KPI metrics of its own."),
            _step("plan", "Give it a commission plan",
                  why="The plan is what turns its qualifying sales into somebody's pay.",
                  screen="/commcalc/commission-plans",
                  probe=_probe(RELATED, schema="commcalc", table="commission_plan",
                               link="carrier_id"),
                  missing="No commission plan applies to this carrier."),
            _step("source", "Say where its data arrives from",
                  why="A carrier whose data arrives by hand is fine; one that should arrive on its "
                      "own needs a login or a mailbox.",
                  screen="/commcalc/email-imports", required=False,
                  probe=_probe(RELATED, schema="commcalc", table="data_source", link="carrier_id"),
                  missing="No feed or login brings this carrier's data in."),
        ),
    },
    # ── a KPI metric. The owner's own example, and the one whose missing step he named. ───────────
    {
        "key": "kpi_metric",
        "title": "KPI",
        "subject": "this KPI",
        "added_at": ("/admin/kpi-metrics",),
        "schema": "commcalc", "table": "carrier_kpi_metric", "id_field": "id", "label_field": "label",
        "steps": (
            _step("measure", "Map it to the data it is measured from",
                  why="A KPI with no column behind it scores every person at zero, and reads like a "
                      "person who sold nothing rather than like a KPI nobody mapped.",
                  screen="/commcalc/column-mapping",
                  # NOT PROBED, DELIBERATELY. Which feed column measures a metric is declared in the
                  # column mapping of whichever feed carries it, so "is this KPI measured" cannot be
                  # answered by one relation. Saying so beats a probe that would be wrong: an
                  # unprobed step is OPEN with its screen named, never done.
                  probe=None,
                  missing="Nothing yet says which column in the incoming data measures this KPI."),
            _step("target", "Say where its target is kept",
                  why="The target is what 'failing' is measured against, per period.",
                  screen="/admin/kpi-metrics",
                  probe=_probe(OWN_FIELD, field="payout_config_col"),
                  missing="No target column, so this KPI has nothing to pass or fail against."),
        ),
    },
    # ── a commission plan ─────────────────────────────────────────────────────────────────────────
    {
        "key": "commission_plan",
        "title": "Commission plan",
        "subject": "this plan",
        "added_at": ("/commcalc/commission-plans",),
        "schema": "commcalc", "table": "commission_plan", "id_field": "id", "label_field": "name",
        "steps": (
            _step("rules", "Add the rules that pay",
                  why="A plan with no rules matches no sale and pays nobody.",
                  screen="/commcalc/commission-plans",
                  probe=_probe(RELATED, schema="commcalc", table="commission_rule",
                               link="plan_id"),
                  missing="This plan has no rules, so it pays nothing."),
            _step("assignment", "Say who it applies to",
                  why="An unassigned plan is never reached, however right its rules are.",
                  screen="/commcalc/commission-plans",
                  probe=_probe(RELATED, schema="commcalc", table="commission_plan_assignment",
                               link="plan_id"),
                  missing="Nobody and nowhere is assigned to this plan."),
            _step("tiers", "Add its tiers",
                  why="Only needed when the plan's payout scales with volume.",
                  screen="/commcalc/commission-plans", required=False,
                  probe=_probe(RELATED, schema="commcalc", table="commission_tier",
                               link="plan_id"),
                  missing="No tiers, so every rule on this plan pays at its flat rate."),
        ),
    },
)

_BY_KEY = {k["key"]: k for k in KINDS}


# ══════════════════════════════════════════════════════════════════════════════════════════════════
# THE MAP
# ══════════════════════════════════════════════════════════════════════════════════════════════════
def kinds() -> tuple:
    """Every kind key, in declared order."""
    return tuple(k["key"] for k in KINDS)


def kind(key) -> dict | None:
    """One kind by key, or None. An unknown key is an unknown key — never the first entry."""
    return _BY_KEY.get(_s(key)) or None


def steps_of(key) -> tuple:
    """This kind's steps in order — its own, or the named workflow's, read from the one index.

    A workflow-backed kind holds no step list of its own, so the chart shown after adding and the
    flow the person is then walked through cannot drift apart.
    """
    k = kind(key)
    if not k:
        return ()
    wf = _s(k.get("workflow"))
    if wf:
        got = _wfi.workflow(wf)
        if not got:
            return ()
        return tuple(
            _step(s["key"], s["title"], why=s["why"], screen=s["screen"], required=s["required"],
                  probe=None, missing=f"{s['title']} — open the guided flow to finish this step.")
            for s in got["steps"])
    return tuple(k.get("steps") or ())


def board_href(key, item_id) -> str:
    """Where this kind's guided flow is entered for ONE item, or '' when the kind has no flow.

    The item travels as a query parameter so the board opens ON the thing just created rather than
    on a chooser the person has to search — which is the dead end the owner reported in November.
    """
    k = kind(key)
    wf = _wfi.workflow(_s((k or {}).get("workflow"))) if k else None
    if not wf:
        return ""
    want = _s(item_id)
    return f"{wf['board']}?subject={want}" if want else wf["board"]


def relations(key) -> tuple:
    """Every (schema, table) this kind's answer needs read, its own row's table first.

    The caller asks THIS, never the registry's internals, and reads nothing it does not name — which
    is what keeps the request from choosing what gets read.
    """
    k = kind(key)
    if not k:
        return ()
    out = []
    if k.get("table"):
        out.append((k["schema"], k["table"]))
    for s in steps_of(key):
        p = s.get("probe") or {}
        if p.get("type") == RELATED:
            rel = (p["schema"], p["table"])
            if rel not in out:
                out.append(rel)
    return tuple(out)


# ══════════════════════════════════════════════════════════════════════════════════════════════════
# ONE STEP'S ANSWER
# ══════════════════════════════════════════════════════════════════════════════════════════════════
def _own_field_done(probe, item) -> bool:
    """Does the item's own row carry this field?

    `nonzero` is for a field whose empty value is 0 rather than blank: a target of 0.00 is a target
    nobody set, and reading it as set is how a store silently gets a zero gap on every report.
    """
    if item is None:
        return False
    raw = item.get(probe["field"])
    # A BOOLEAN COLUMN IS ITS OWN ANSWER. Without this, `str(False).strip()` is the five-character
    # word "False", which is truthy, so a switch that is OFF read as a step that is DONE — and the
    # one step whose whole job is to say "this is not switched on yet" was the step that could not
    # say it. Measured on a live mailbox 2027-01-02, saved and disabled.
    if isinstance(raw, bool):
        return raw
    if probe.get("nonzero"):
        try:
            return float(raw or 0) != 0.0
        except (TypeError, ValueError):
            return False
    return bool(_s(raw))


def _list_field_done(probe, item) -> bool:
    """Does the list this item's own row carries hold enough COMPLETE entries?

    An entry is complete when it carries every one of `entry_fields` with something in it. A list of
    half-written entries is not a shorter list — it is a list of rules that do nothing, and reading
    it as done is the plausible-looking finish this module exists to refuse. The column arrives as a
    real list from the data API and as its JSON text from anything that stringified it, so both are
    accepted; anything else is NOT done, never an exception into a person's setup panel.
    """
    if item is None:
        return False
    raw = item.get(probe["field"])
    if isinstance(raw, str):
        try:
            raw = _json.loads(raw or "[]")
        except ValueError:
            return False
    if not isinstance(raw, (list, tuple)):
        return False
    want = tuple(probe.get("entry_fields") or ())
    good = 0
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        if all(_s(entry.get(f)) for f in want):
            good += 1
    return good >= int(probe.get("min") or 1)


def verdicts(key, *, item=None, counts=None) -> dict:
    """One verdict per declared step, from facts the caller read.

    `counts` maps a step key to how many related rows point at the item. A step the caller could not
    count (`None`, or absent) is NOT_STARTED with its sentence, never done: "could not tell" and
    "nothing there" must not both read as finished, and of the two only the second is good news.
    """
    cs = counts or {}
    out = {}
    for s in steps_of(key):
        p = s.get("probe")
        if not p:
            # Unprobed by declaration. Open, with the screen that closes it.
            out[s["key"]] = _gw.verdict(needs_input=[s["missing"]], action=s["screen"])
            continue
        if p["type"] == OWN_FIELD:
            done = _own_field_done(p, item)
        elif p["type"] == LIST_FIELD:
            done = _list_field_done(p, item)
        else:
            n = cs.get(s["key"])
            done = isinstance(n, int) and n >= int(p.get("min") or 1)
        out[s["key"]] = (_gw.verdict(done=True) if done
                         else _gw.verdict(needs_input=[s["missing"]], action=s["screen"]))
    return out


# ══════════════════════════════════════════════════════════════════════════════════════════════════
# THE WHOLE ANSWER A SCREEN RENDERS
# ══════════════════════════════════════════════════════════════════════════════════════════════════
def plan(key, *, item_id="", item_label="", item=None, counts=None) -> dict | None:
    """Everything the after-add panel and its flow chart need, or None for an unknown kind.

    `None` rather than an exception, and rather than an empty chart: a stale link or a kind that has
    not been registered yet must paint nothing, not a confident chart of no steps — which would read
    as "this item is completely set up".
    """
    k = kind(key)
    if not k:
        return None
    steps = steps_of(key)
    if not steps:
        return None
    rows = _gw.rail(steps, verdicts(key, item=item, counts=counts))
    by_key = {s["key"]: s for s in steps}
    for r in rows:
        src = by_key[r["key"]]
        r["fix_key"] = src.get("fix_key", "")
        r["probed"] = bool(src.get("probe"))
    required = [r for r in rows if r["required"]]
    return {
        "kind": k["key"],
        "title": k["title"],
        "subject": k["subject"],
        "item_id": _s(item_id),
        "item_label": _s(item_label) or _s(item_id),
        "workflow": _s(k.get("workflow")),
        "board": board_href(key, item_id),
        "steps": rows,
        "total": len(rows),
        "done": sum(1 for r in rows if r["status"] in _gw.SETTLED_STATUSES),
        "required_total": len(required),
        "required_done": sum(1 for r in required if r["status"] in _gw.SETTLED_STATUSES),
        "complete": all(r["status"] in _gw.SETTLED_STATUSES for r in required),
        "resume": _gw.resume_key(steps, verdicts(key, item=item, counts=counts)),
    }


def own_row_spec(key) -> dict | None:
    """What the caller must read to answer this kind's `own_field` steps, or None when there is
    nothing to read (a kind with no row of its own, or one whose steps are all `related`).

    Returns `{schema, table, id_field, label_field, fields}` — `fields` being exactly the columns the
    declared steps need plus the label, so a read can never widen into a select of everything.
    """
    k = kind(key)
    if not k or not k.get("table"):
        return None
    fields = [k["id_field"]]
    lab = _s(k.get("label_field"))
    if lab and lab not in fields:
        fields.append(lab)
    for s in steps_of(key):
        p = s.get("probe") or {}
        if p.get("type") in (OWN_FIELD, LIST_FIELD) and p["field"] not in fields:
            fields.append(p["field"])
        if p.get("type") == RELATED:
            lv = _s(p.get("link_value")) or "id"
            if lv not in fields:
                fields.append(lv)
    return {"schema": k["schema"], "table": k["table"], "id_field": k["id_field"],
            "label_field": lab, "fields": tuple(fields)}


def count_specs(key) -> tuple:
    """One spec per `related` step: `{step, schema, table, link, link_value, min}`.

    `link_value` names the column of the item's OWN row whose value the link is matched against; for
    a kind with no row of its own the item id IS that value, which `link_value_for` answers so no
    caller has to know the difference.
    """
    out = []
    for s in steps_of(key):
        p = s.get("probe") or {}
        if p.get("type") != RELATED:
            continue
        out.append({"step": s["key"], "schema": p["schema"], "table": p["table"],
                    "link": p["link"], "link_value": _s(p.get("link_value")) or "id",
                    "min": int(p.get("min") or 1)})
    return tuple(out)


#: EVERY related-row count this registry can ask for, flattened and tagged with its kind — a
#: MODULE-LEVEL CONSTANT, derived once from the declarations above and never from a tenant's rows.
#:
#: WHY IT EXISTS AS WELL AS `count_specs`. The reader of this registry loops over these to take one
#: count per RELATION, and `harness_round_trip_ratchet` refuses a query inside a loop on a GET
#: handler unless the loop's cost is fixed by the CODE rather than by the data (its exemption 3, "a
#: module-level constant collection — a list of TABLES"). That is exactly what this is: the number of
#: reads a request makes is bounded by the steps declared here, at most a handful, whatever a tenant
#: holds. Iterating this rather than a per-call result makes that true fact legible to the gate as
#: well as to a reader. `harness_item_setup_flow` §A12 fails the build if the two ever disagree.
COUNT_SPECS = tuple(
    dict(kind=_k, **_c)
    for _k in (_kk["key"] for _kk in KINDS)
    for _c in count_specs(_k)
)


def link_value_for(key, spec, *, item=None, item_id="") -> str:
    """The value a related count matches on: the named column of the item's row, or — for a kind
    that has no row — the item id itself. Empty when it cannot be known, and an empty link must
    never be counted: `.eq(col, '')` would count another item's rows, or every item's."""
    k = kind(key)
    if not k:
        return ""
    if not k.get("table"):
        return _s(item_id)
    return _s((item or {}).get(spec["link_value"]))


def kinds_added_at(screen) -> tuple:
    """Which kinds a screen adds. The add-point asks this rather than hard-coding its own kind, so a
    screen that starts adding a second kind is one registry edit and no page edit."""
    want = _s(screen)
    return tuple(k["key"] for k in KINDS if want in tuple(k.get("added_at") or ()))
