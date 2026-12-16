"""WHAT A TENANT HAS DECLARED ABOUT ITS PORTAL REPORTS, AS ONE EDITABLE THING (index §COMMCALC-48).

WHY THIS MODULE EXISTS. A pulled report is declared, never coded (§COMMCALC-07 / -37 / -39). The
declaration lives in TWO columns of `commcalc.data_source`, because each answers a different question
and each already has readers:

  • `portal_reports`     — WHICH reports: `[{key, label, nav[], export, line_map}]` (`pos_report_sweep.report_specs`)
  • `portal_calibration` — HOW to run one: `{<key>: {params: [{selector, kind, value, label}], …}}` (`portal_report_pull.report_params`)

Nothing could WRITE them. There is no screen, so a tenant's reports could only be declared by someone
with SQL access — which makes "config, not code" true on paper and false in practice, and is exactly
what the owner objected to on 2026-10-29: *"start definig the reports fromt eh back end again not
hardpcded but consumer defined editable once you build them"*.

An editor needs the declaration as ONE list of rows, one row per report, with its filters attached.
That is a THIRD shape, and a third shape is where this platform has been bitten before — so it is a
shape this module DERIVES and never stores:

    two columns  --rows(src_row)-->  editable rows  --columns(rows)-->  two columns

`columns(rows(src_row))` is the identity on anything the pull can read, which is the property that
makes an editor safe: a tenant who opens the editor and saves without touching anything has changed
nothing. The lock pins that round trip, because the alternative — an editor that quietly rewrites a
working declaration into its own dialect — is worse than no editor.

WHAT IT REUSES rather than rebuilds:
  • `pos_report_sweep.spec_key` — THE rule for "which report is this" (§COMMCALC-39). A second rule is
    the defect that made fourteen declared reports resolve to none.
  • `portal_report_pull.PARAM_KINDS` / `DATE_TOKENS` — the declared-filter vocabulary (§COMMCALC-37).
    A kind this platform cannot apply must not be offerable in an editor.
  • `report_columns.norm` (§COMMCALC-38) for comparing words.

It names no portal, no tenant and no report (RULE TWO): the fourteen reports one tenant wants are rows
in their database, and this module could not tell you one of them.

Proof: `backend/harness_report_declaration.py` — DB-free and browser-free.
"""
import re as _re

from app.modules.commcalc import report_landing as _landing
from app.modules.commcalc import pos_report_sweep as _sweep
from app.modules.commcalc import portal_report_pull as _prp
from app.modules.commcalc import pos_report_feed as _feed
from app.modules.commcalc import report_columns as _rc

# The fields an editor row carries. Everything here is either stored or DERIVED from what is stored —
# `per_day` is derived (§COMMCALC-37: a report whose filters mention {date} IS a per-day report, and a
# flag beside that could disagree with it), and `problems` is advice, never stored.
ROW_FIELDS = ("key", "label", "nav", "export", "params", "line_map",
              "report_url", "run_selector", "export_selector",
              "column_bindings", "unit_basis", "amount_sign", "metric_columns", "pull")
# THE CONTROLS THE PULL PRESSES, and the address it may go to instead of clicking menu words
# (owner, 2026-11-04: "How to get the filters right"). `portal_report_pull` reads FOUR facts per
# report off `portal_calibration` — `params`, `run_selector`, `export_selector` and one of
# `nav_selector` / `report_url` — and until now this editor could write exactly ONE of them. So a
# capture that correctly read a portal's Run and Export buttons had nowhere to put them
# (`suggest_params` returns both; `merge_suggestion` read only `params`), and the pull fell back to
# hunting for a button whose words happen to be "Export" / "Download" / "CSV". On a portal that
# spells its button anything else, that finds nothing and imports zero rows while the declaration
# looks complete. Measured on the owner's own fourteen UPS Store reports, 2026-11-04: every one of
# them `params 0 | run None | export None | address None`.
#
# `nav_selector` stays out on purpose: nothing suggests it and no human would hand-write a framework's
# generated selector. It is still folded through untouched, so a capture that sets it keeps working.
CONTROL_FIELDS = ("report_url", "run_selector", "export_selector")
EXPORTS = ("csv", "excel", "xlsx", "pdf", "print")
MAX_ROWS = 60                 # a portal with more declared reports than this is a mistake, not a tenant
MAX_PARAMS = 24               # per report

# DEREFERENCED, not copied: the kinds of filter this platform can actually apply and the tokens that
# mean "the day this run covers" are §COMMCALC-37's vocabulary, and an editor that offered a kind the
# pull cannot apply would be offering a filter that is silently ignored.
PARAM_KINDS = _prp.PARAM_KINDS
DATE_TOKENS = _prp.DATE_TOKENS

# WHETHER THIS REPORT IS PULLED AT ALL (owner ask 2026-11-20: "pull the required reports"). The name
# and the meaning of an absent value are `portal_report_pull`'s, dereferenced — the pull loop is the
# reader, and an editor that invented its own spelling or its own default would be declaring a
# different switch from the one that decides anything.
PULL_FIELD = _prp.PULL_FIELD

# HOW TO READ THIS REPORT once it has been downloaded (owner 2026-11-17). Three facts about a
# tenant's own export that nothing could declare, so no export could answer a declared category:
# which COLUMN is which fact when two could be (`column_bindings`), whether a line states its own
# quantity or IS one (`unit_basis`), and which SIGN is a sale (`amount_sign`). Every one of them is
# DEREFERENCED from the home that owns it — this editor adds no vocabulary of its own, and the
# defaults are what every existing tenant already reads by, so a report nobody has declared these on
# is parsed byte-identically to before.
READING_FIELDS = ("column_bindings", "unit_basis", "amount_sign", "metric_columns")
UNIT_BASES = _feed.UNIT_BASES
UNIT_BASIS_LABELS = dict(_feed.UNIT_BASIS_LABELS)
AMOUNT_SIGNS = _feed.AMOUNT_SIGNS
AMOUNT_SIGN_LABELS = dict(_feed.AMOUNT_SIGN_LABELS)
#: The fields a binding may name — the AXES `pos_report_feed` reads, never a category.
BINDABLE_FIELDS = tuple(_feed.COLUMN_SYNONYMS)
# A FOURTH READING FACT (§COMMCALC-07.7, owner 2026-12-03): on a WIDE export each measure sits in its
# own COLUMN, so which columns those are — and whether each holds money or a count — is a declaration
# about this tenant's own file. Dereferenced from the reader, like the three above; a column list
# typed here with house words behind it would be the 2026-10-30 class in its worst place.
MEASURES = _feed.MEASURES
MEASURE_LABELS = dict(_feed.MEASURE_LABELS)
MAX_METRIC_COLUMNS = 80       # a report declaring more measures than this is a mistake, not a tenant


def _clean_bindings(value):
    """{field: the export's own column header} for the axes this feed reads. A binding naming a
    field the feed does not read is dropped — it could never be honoured and storing it would look
    like a declaration that works. PURE."""
    out = {}
    for field, header in (dict(value) if isinstance(value, dict) else {}).items():
        f, h = str(field or "").strip(), str(header or "").strip()
        if f in BINDABLE_FIELDS and h:
            out[f] = h[:120]
    return out


def _clean_metric_columns(value):
    """`[{column, measure, label}]` for a WIDE export's declared measures. PURE.

    A MEASURELESS COLUMN IS KEPT, deliberately. The reader reports it and reads nothing from it
    (§COMMCALC-07.7), which is a half-declared state worth keeping on the screen — dropping it here
    would silently delete what somebody typed and leave them with no record of the column they were
    part-way through declaring. A measure that is not one of the reader's own two is dropped, because
    it could never be honoured; a column with no NAME is not a declaration at all.
    """
    out, seen = [], set()
    for item in (value if isinstance(value, (list, tuple)) else []):
        if isinstance(item, str):
            item = {"column": item}
        if not isinstance(item, dict):
            continue
        col = str(item.get("column") or item.get("header") or "").strip()[:120]
        if not col or col.casefold() in seen:
            continue
        seen.add(col.casefold())
        row = {"column": col, "measure": _clean_choice(item.get("measure"), MEASURES)}
        label = str(item.get("label") or "").strip()[:120]
        if label and label.casefold() != col.casefold():
            # The category this column is MAPPED AS, when the file's own header is not the words the
            # tenant declared its category under. Omitted when it adds nothing, so the stored
            # declaration says only what was actually decided.
            row["label"] = label
        out.append(row)
        if len(out) >= MAX_METRIC_COLUMNS:
            break
    return out


def _clean_choice(value, allowed):
    v = str(value or "").strip().lower()
    return v if v in allowed else ""


def _clean_words(v):
    """A nav hint list from whatever the editor sent: a list, or one string split on commas / arrows.

    Typing "Reporting > POS > Item Sales" is what a human does when asked for the menu words that reach
    a report, so it is accepted and split rather than stored as one unusable hint."""
    if isinstance(v, str):
        parts = [p for chunk in v.split(">") for p in chunk.split(",")]
    elif isinstance(v, (list, tuple)):
        parts = [str(p) for p in v]
    else:
        return ()
    return tuple(p.strip() for p in parts if str(p).strip())


def clean_params(raw):
    """The declared filters of ONE report, normalized to what `portal_report_pull.report_params` reads.

    A step whose kind this platform cannot apply, or that names no control, is DROPPED — the same rule
    the reader applies, so the editor cannot save a filter the pull would silently ignore. `value` is
    kept verbatim, date tokens included: substituting one here would freeze a per-day report onto the
    day it was edited."""
    if isinstance(raw, dict):
        raw = [raw]
    out = []
    for item in (raw or []):
        if not isinstance(item, dict):
            continue
        sel = str(item.get("selector") or "").strip()
        kind = str(item.get("kind") or "").strip().lower()
        if not sel or kind not in _prp.PARAM_KINDS:
            continue
        val = item.get("value")
        out.append({"selector": sel, "kind": kind,
                    "value": None if val is None else str(val),
                    "label": str(item.get("label") or sel)[:80]})
        if len(out) >= MAX_PARAMS:
            break
    return out


def _clean_control(v):
    """One control the pull presses, from whatever the editor sent: a trimmed string, or "" .

    A selector is typed by a human from what a page shows, so it is taken as written and never
    normalised — a CSS selector is case-sensitive and a portal's generated id depends on it."""
    if v is None or isinstance(v, (dict, list, bool)):
        return ""
    return str(v).strip()[:300]


#: The platform's OWN upload-type vocabulary, which a declared report's key may not shadow. Read
#: from `BUILTIN_UPLOAD_TYPES`'s home rather than restated: a second list would drift the moment a
#: feed is added, and this module cannot import the router (cycle), so the names are declared in the
#: router and this tuple is asserted equal to them by `harness_report_declaration.py`.
RESERVED_KEYS = ("sales", "daily_sales", "payment_detail", "mi_report", "dlar_rep", "dlar_store",
                 "catalog", "master_cats", "comp_report", "inventory_aging", "x_report",
                 "ma_commission", "ma_daily_tx", "ma_fulfillment", "ma_overview")

#: The floor a single-word name must clear before a filename rule can be derived from it. The rule
#: itself lives in the router (`_report_name_glob`, the one home); this is the same number so the
#: editor's advice and the router's behaviour cannot disagree, and the harness asserts they match.
MIN_SINGLE_WORD_NAME = 10


def _name_is_distinctive(name) -> bool:
    """Whether a filename rule can be derived from this name — the editor's side of
    `router._report_name_glob`'s rule, asserted identical to it by the harness."""
    words = [w for w in _re.split(r"[^a-z0-9]+", str(name or "").lower()) if w]
    if not words:
        return False
    return len(words) > 1 or len(words[0]) >= MIN_SINGLE_WORD_NAME


def row_problems(row):
    """What a human must fix about one row, in their words. Advice — never stored, never a refusal.

    A row with problems is still saved: a declaration captured halfway is worth keeping, and
    §COMMCALC-37 already refuses to EXPORT a report whose declared filters could not be set, so a
    half-declared report cannot quietly produce figures."""
    out = []
    if not row.get("key"):
        out.append("give this report a name")
    else:
        # THE TWO THINGS A REPORT'S NAME CAN COLLIDE WITH, said where a person can still change it
        # (security pass 2026-12-03, §CORE-67). Both are advice, like everything else here — the row
        # is still saved — but the sweep's own refusals are silent to the person who DECLARED the
        # report, and this is the screen they are looking at when the name is still a choice.
        if row["key"] in RESERVED_KEYS:
            out.append("rename this report — %r is the name of one of the platform's own feeds, so "
                       "an emailed file matching it would be taken away from that feed" % row["key"])
        elif not _name_is_distinctive(row.get("label") or row["key"]):
            out.append("this name is too short to become a filename rule, so an emailed file will "
                       "not be matched to it automatically — add a filename rule under Email "
                       "imports, or give the report a longer name")
    if not row.get("pull", True):
        # EVERY problem below is about reaching and running the page. None of them is a problem for a
        # report nobody pulls — and one such report is not a mistake: a tenant may map a report
        # precisely so a file they export by hand can be read, which needs the reading fields and no
        # address, no filters and no export button at all.
        return out + ["not pulled — only files you upload by hand are read through this report"]
    if not (row.get("nav") or row.get("report_url")):
        # EITHER answer reaches the page: `navigate_to_report` tries the declared address before the
        # menu words, and on a portal whose reports all live on ONE page the address is the only one
        # of the two that means anything.
        out.append("say which menu words reach it on the portal, or paste the report page's address")
    params = row.get("params") or []
    if not params:
        out.append("no filters are declared, so it will export whatever the page happens to show")
    else:
        tokens = " ".join(str(p.get("value") or "") for p in params)
        if not any(t in tokens for t in _prp.DATE_TOKENS):
            out.append("no date filter mentions a day, so every run exports the same page")
    # THE CONTROLS, in the operator's words. Said as advice and not a refusal for the same reason the
    # rest of this is: a half-declared report is still worth keeping. But an undeclared Export control
    # is the one omission that reads as working and is not — the pull guesses at the words "Export",
    # "Download" and "CSV", and a portal that spells its button differently imports nothing.
    if not row.get("export_selector"):
        out.append("no export control is declared, so the pull has to guess which button downloads "
                   "the file")
    return out + _measure_problems(row)


def _measure_problems(row):
    """What a human must fix about a WIDE export's declared measures, in their words.

    Said here, beside the rest of the advice, because this is the one declaration whose omission
    reads as a working report: a column with no measure is simply not read, and the only other place
    that says so is a warning on the import itself, after the fact. Advice and not a refusal — a
    half-declared report is still worth keeping (see `row_problems`).
    """
    cols = row.get("metric_columns") or []
    if not cols:
        return []
    out = []
    blank = [c.get("column") for c in cols if not c.get("measure")]
    if blank:
        out.append("these columns do not say whether they hold money or a count, so nothing is read "
                   "from them: " + ", ".join(blank))
    if not (row.get("column_bindings") or {}).get("business_date"):
        out.append("measures are declared as columns, but nothing says which column is the day — "
                   "without it a figure cannot reach a day")
    return out


def row(item, calibration=None, processor=""):
    """ONE editor row from one declared report plus its calibration entry. PURE.

    Accepts both declared shapes `pos_report_sweep.report_specs` accepts — the object and the bare
    string — because a tenant who declared bare keys must be able to open the editor too.

    `processor` is the connector this login belongs to, and it decides which landing targets are
    legal (§COMMCALC-85). Omitted, no target is legal and the row reads as having none declared —
    which is the honest answer to "which landings does an unnamed connector have", and is why the
    callers that know the connector pass it.
    """
    cal = dict(calibration or {})
    if isinstance(item, str):
        key = _sweep.spec_key(item)
        label, nav, export, line_map = item.strip(), (), "csv", {}
    elif isinstance(item, dict):
        key = _sweep.spec_key(item)
        label = str(item.get("label") or key)
        nav = _clean_words(item.get("nav") or item.get("nav_hints"))
        export = str(item.get("export") or "csv").strip().lower() or "csv"
        line_map = item.get("line_map") if isinstance(item.get("line_map"), dict) else {}
    else:
        return None
    if not key:
        return None
    if not nav:
        # The same fallback the pull derives, shown rather than hidden: a tenant looking at the editor
        # should see the hint their declaration actually gives the navigation.
        nav = tuple(w for w in key.split("_") if len(w) > 2)
    out = {"key": key, "label": label, "nav": list(nav),
           # WHERE ITS ROWS LAND (§COMMCALC-85). Read back through the one cleaner, so a target the
           # connector no longer lands shows as undeclared on the screen rather than as a setting
           # that works. Until 2026-11-26 this field was not carried at all and every save dropped
           # it, which is why no report on the platform had one.
           "target": _landing.clean_target(processor, (item.get("target")
                                                       if isinstance(item, dict) else "")),
           # Absence is YES, read through the pull's own reader so the tick box can never show one
           # answer while the loop acts on another.
           "pull": _prp.report_requested({"portal_reports": [item]}, key),
           "export": export if export in EXPORTS else "csv",
           "params": clean_params(cal.get("params")),
           "line_map": dict(line_map),
           "column_bindings": _clean_bindings(cal.get("column_bindings")),
           "unit_basis": _clean_choice(cal.get("unit_basis"), UNIT_BASES),
           "amount_sign": _clean_choice(cal.get("amount_sign"), AMOUNT_SIGNS),
           "metric_columns": _clean_metric_columns(cal.get("metric_columns"))}
    # DEREFERENCED from the one declaration of which controls the pull presses, so a field added
    # there reaches the editor without a second list here.
    for field in CONTROL_FIELDS:
        out[field] = _clean_control(cal.get(field))
    out["per_day"] = any("{date}" in str(p.get("value") or "") for p in out["params"])
    out["problems"] = row_problems(out)
    # Advice, in the operator's words, from the home that owns the fact — never a second opinion
    # here about which landings exist.
    landing_said = _landing.target_problem(processor, out["target"])
    if landing_said:
        out["problems"] = list(out["problems"]) + [landing_said]
    return out


def rows(src_row):
    """EVERY declared report of one source as editor rows, in declared order. PURE.

    Deduped by key, first one wins — two rows claiming one key is the ambiguity §COMMCALC-39 exists to
    stop, and the editor must not present it as two independent reports.
    """
    src = src_row or {}
    declared = src.get("portal_reports") or []
    if isinstance(declared, dict):
        declared = [declared]
    cal = src.get("portal_calibration") if isinstance(src.get("portal_calibration"), dict) else {}
    out, seen = [], set()
    processor = str(src.get("processor") or "")
    for item in declared:
        r = row(item, (cal or {}).get(_sweep.spec_key(item)), processor)
        if not r or r["key"] in seen:
            continue
        seen.add(r["key"])
        out.append(r)
        if len(out) >= MAX_ROWS:
            break
    return out


def columns(editor_rows, existing_calibration=None, *, processor):
    """The two stored columns from editor rows. PURE. The inverse of `rows`.

    `processor` IS REQUIRED, with no default (§COMMCALC-85). A default would be one connector's
    vocabulary standing in for every other's, which is the one place the house-default pattern is
    banned — and the specific failure it would cause is silent: a caller that had not said which
    connector it was saving would write every target away as illegal and the declaration would look
    saved while its rows had nowhere to land.

    `existing_calibration` is folded through UNTOUCHED for every key it carries beyond `params`, and
    for keys the editor did not show. A calibration entry may hold things this editor does not edit
    (the login declaration of §COMMCALC-46, a capture's notes), and an editor that dropped what it did
    not understand would delete a tenant's working configuration on a save that looked like a no-op.
    """
    keep = dict(existing_calibration or {}) if isinstance(existing_calibration, dict) else {}
    reports, cal, seen = [], {}, set()
    for item in (editor_rows or []):
        if not isinstance(item, dict):
            continue
        key = _sweep.spec_key(item)
        if not key or key in seen:
            continue
        seen.add(key)
        nav = _clean_words(item.get("nav"))
        export = str(item.get("export") or "csv").strip().lower()
        spec = {"key": key, "label": str(item.get("label") or key)[:120],
                "nav": list(nav), "export": export if export in EXPORTS else "csv"}
        # WRITTEN ONLY WHEN DECLARED, so `columns(rows(src)) == src` still holds for every
        # declaration written before this field existed. "" is nothing declared, and the key is
        # dropped rather than stored empty — the readers already treat absence as "do not store
        # these rows, and say so".
        target = _landing.clean_target(processor, item.get("target"))
        if target:
            spec["target"] = target
        # WRITTEN ONLY WHEN SWITCHED OFF. Absence already means "pull it", so storing `pull: true`
        # on every report would rewrite every declaration written before this field existed — and
        # `columns(rows(src))` being the identity is the property that makes this editor safe to
        # open. Ticked on is the absence of a declaration, not a declaration of yes.
        if not item.get(PULL_FIELD, True):
            spec[PULL_FIELD] = False
        lm = item.get("line_map")
        if isinstance(lm, dict) and lm:
            spec["line_map"] = lm
        reports.append(spec)
        entry = dict(keep.get(key) or {})
        entry["params"] = clean_params(item.get("params"))
        # Cleared on the screen means cleared in the declaration — the key is DROPPED rather than
        # stored empty, so the parser reads "nothing declared" exactly as it did before this editor
        # could write it, and the house default applies instead of an empty string.
        for field, cleaner in (("column_bindings", _clean_bindings),
                               ("unit_basis", lambda v: _clean_choice(v, UNIT_BASES)),
                               ("amount_sign", lambda v: _clean_choice(v, AMOUNT_SIGNS)),
                               ("metric_columns", _clean_metric_columns)):
            val = cleaner(item.get(field))
            if val:
                entry[field] = val
            else:
                entry.pop(field, None)
        for field in CONTROL_FIELDS:
            val = _clean_control(item.get(field))
            # A field CLEARED on the screen is cleared in the declaration — the key is dropped rather
            # than stored empty, so `calibrated()` reads "nothing declared" exactly as it did before
            # this editor could write it.
            if val:
                entry[field] = val
            else:
                entry.pop(field, None)
        cal[key] = entry
        if len(reports) >= MAX_ROWS:
            break
    for key, entry in keep.items():
        if key not in cal:
            cal[key] = entry
    return reports, cal


def merge_suggestion(editor_rows, key, suggestion):
    """Fold a capture's suggestion (§COMMCALC-39 `capture_report_calibration`) into one row. PURE.

    The capture READS a page and suggests; it never decides. So a selector a human has already edited
    is kept, and only a filter the row does not have yet is added — a capture that overwrote the
    declaration a tenant had corrected would make the editor untrustworthy on exactly the pages that
    needed correcting. Returns new rows; nothing is mutated in place.

    THE CONTROLS FOLD THE SAME WAY (owner, 2026-11-04). `suggest_params` has always returned
    `run_selector` and `export_selector` under their OWN keys — deliberately, because the loop presses
    them at a fixed point in its order and a param pressing Run early would export the previous run's
    grid — and this function read only `params`, so both were discarded on every capture since
    §COMMCALC-48 shipped. A control the row ALREADY declares is kept, for the same reason a corrected
    selector is: the human who typed it was looking at the page.
    """
    want = _sweep.spec_key(key)
    sent = suggestion or {}
    sug = clean_params(sent.get("params"))
    out = []
    for item in (editor_rows or []):
        r = dict(item or {})
        if _sweep.spec_key(r) != want:
            out.append(r)
            continue
        have = clean_params(r.get("params"))
        by_sel = {p["selector"] for p in have}
        by_label = {_rc.norm(p["label"]) for p in have}
        for p in sug:
            if p["selector"] in by_sel or _rc.norm(p["label"]) in by_label:
                continue
            have.append(p)
        r["params"] = have
        for field in CONTROL_FIELDS:
            if _clean_control(r.get(field)):
                continue                      # a human's answer stands
            got = _clean_control(sent.get(field))
            if got:
                r[field] = got
        out.append(r)
    return out


# ── WHAT A §COMMCALC-39 CAPTURE FOUND, IN ONE SENTENCE (§COMMCALC-128, owner report 2026-12-15) ────
#
# OWNER, of the trade-in portal: *"live login is not shwoing me anything"*.
#
# MEASURED FIRST. His live login worked — `core.access_log` holds `POST …/live-login/start` 200 and
# eighteen `…/frame` 200s on 2026-12-10 23:07, then two `…/live-login/calibrate` **200** at 23:10 —
# and the row signed in ("Live session closed after inactivity (post-login)."). What was missing was
# the DECLARATION: `portal_reports` on that login is NULL. The capture therefore read zero pages,
# because zero were asked for, and said *"Reached 0 of 0 report pages and added 0 filters. Nothing
# was saved, and no new filter was found to add."*
#
# THE CLASS, for the fifth time in this module: ONE ABSENCE, TWO FACTS. `added == 0` meant BOTH
# "the pages were read and offered nothing new" AND "there were no pages to read at all", and only
# the first was ever spelled. The count that separates them, `pages`, was already in the payload and
# no sentence read it. An operator who has declared nothing is told his portal gave nothing.
#
# AND A SECOND SPELLING OF ONE SENTENCE. The router composed a `note` and the browser composed its
# own counts in front of it, so "what did this capture find" had two homes — the divergence class the
# house rules forbid. This is now the ONE home; the browser displays what it returns.
def capture_note(*, declared, pages, reached, added):
    """The one sentence a capture answers with. PURE — every count is handed in.

    `declared` is how many reports the login declares, `pages` how many the capture came back with,
    `reached` how many of those it could open, `added` how many filters were folded in. All four are
    REQUIRED keywords: a default would let a caller that never counted the declaration answer the
    question, which is the 2026-10-30 rule in its smallest form — and it is precisely the count this
    sentence used to be missing.

    THREE ABSENCES, THREE ANSWERS, and nothing is summed away:
      · nothing DECLARED → there was no page to read, and the next step is to declare one;
      · declared but no page came BACK → the capture itself produced nothing for them;
      · pages read and none reached → the portal did not open them.
    Only once a page was actually reached does "no new filter was found" become the honest answer.
    """
    declared, pages = int(declared or 0), int(pages or 0)
    reached, added = int(reached or 0), int(added or 0)
    if declared <= 0:
        return ("This login declares no report yet, so there was no page to read. Add a report, give "
                "it the menu words that reach it on the portal, then press Read this page again. "
                "Nothing was saved.")
    if pages <= 0:
        return (f"This login declares {declared} report{'' if declared == 1 else 's'}, and the "
                f"capture came back with no page at all. Nothing was saved.")
    found = (f"Reached {reached} of {pages} report page{'' if pages == 1 else 's'} and added "
             f"{added} filter{'' if added == 1 else 's'}.")
    if added:
        return found + " Nothing was saved. Check what was added, then press Save."
    if reached <= 0:
        # DO NOT GUESS THE CAUSE HERE. §COMMCALC-44's per-report panel, directly below this sentence,
        # already names it page by page in the portal's own terms ("Could not reach this report —
        # declare its menu words or its address first."). A guess in the summary would be a second,
        # vaguer answer to a question that already has a precise one.
        return found + " Nothing was saved, and no page could be opened — each report below says why."
    return found + " Nothing was saved, and no new filter was found to add."
