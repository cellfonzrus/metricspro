"""THE ONE HOME for "how many units does this per-unit spiff pay on, and WHICH RECORD said so".

Index §COMMCALC-123, migration 1163. PURE — rows in, dicts out, no DB, no network.

OWNER ASK 2026-12-14. Two new things join the commission mix at a flat rate a unit, their per-person
counts join the daily closing sheet, and one sentence decides this module: *"if tehre is no dataa
vaialel in repporting then use teh one entered by the sales rep to calculate commision"*.

THE HALF THAT ALREADY EXISTED, AND IS THEREFORE NOT BUILT AGAIN (the duplicate check, owner
directive 2026-09-02). Everything about declaring a thing and counting it per person is already here:

  · `payout_config.custom_spiffs` — rate x the rep's units of a NAMED sales category, monthly, on
    the flat-spiff engine. The right money shape, and the only one that reaches `rep_commissions.custom_comm`.
  · `closing/metric_catalog` (mig 1072) — THE one home for what a business declares at the end of a
    day, including per-EMPLOYEE categories. New countable things are config rows there, never fields.
  · `commcalc/metric_authority` (mig 1078) — THE one home for whether a store-day is answered by the
    reps' declaration or by the store's own report. A tenant's declared choice, never a default.
  · `declared_feed_recon` (mig 1102) / `goal_measure` (mig 1144) — the two existing pointers from a
    declared category to another record. Both COMPARE or REPLACE; neither pays.

So this module adds exactly ONE fact to the registries that exist: WHICH RECORD a per-unit spiff
counts from, as an ordered declaration, with the answer carrying the record that gave it.

THE CLASS THIS FIXES, named as a class and not as an instance. "How many units of a declared thing
did this rep do this month" had two answers in two places, and each was WIRED TO ONE RECORD with no
way to say otherwise:

  * the spiff engine could only read the sales feed, by matching a sale LINE's category or
    department to the spiff's own name;
  * the daily incentive could only read what a rep typed, until `metric_authority` made the source a
    tenant-wide either/or SWITCH — so a tenant with one thing its report covers and one thing it does
    not cannot answer both. Flip the switch to the feed and the second pays nobody; leave it on the
    declaration and the first throws away a record it has.

The fix is not a third counter. It is a DECLARED LADDER on the spiff: the sources it may be counted
from, in order, the first that can ANSWER winning outright.

ONE AUTHORITY, NEVER A SUM (§ACCOUNT-03 at the spiff grain, where it cost $86,369.22 at the labour
grain). Where a record answers, it IS the figure and the other record is DROPPED, not added. A feed
that saw two and a rep who typed five pays two.

AN ANSWER OF ZERO IS AN ANSWER. This is the half that makes the ladder safe, and it is the inverse of
"a missed gate is not a zero". A rep who traded all month and sold none of the thing HAS been
answered, with zero, and the ladder stops there — falling through would pay a rep's own typed number
over a record that contradicts it, which is the one direction a fallback must never run. A record
falls through only when it has NO OPINION: the feed holds no row for this rep at all, or the tenant
has not declared the category the spiff points at.

NOTHING ANSWERED PAYS NOTHING, AND SAYS SO. `record` is `none`, `answered` is False and `why` names
the reason, because a silent 0.00 is indistinguishable from "we checked and they sold none" — the
absence-needs-the-right-reason doctrine (`recon_drilldown`, §CORE-17), in the place it decides money.

A PRODUCT IS COUNTED ONCE PER SALE. `product:` counts DISTINCT TRANSACTIONS, the dedupe the acima and
trade-in spiffs already carry for the same reason: one sale is one payment and this codebase's feeds
are line-grain. The legacy `name:` match keeps counting lines, byte-for-byte, because changing what
an existing declaration pays is a money move and this change makes none.

RULE TWO, ASSERTED. No product, plan, category, carrier or tenant word appears in this file — the
test suite and `harness_spiff_units.py` both read the source and fail the build if one does. The
owner's own words are cited by index section above for exactly that reason.

MONEY POSTURE: this counts, and `pay` multiplies. It writes nothing; the engine stores and the router
persists.
"""

# ── Vocabulary. These constants ARE the vocabulary; nothing else may spell them. ─────────────────

#: Which record a spiff may be counted from. A kind is added HERE and in `_count`, never by a caller
#: inventing a prefix. Deliberately NOT `recon_class:` or `device_class:` — those are
#: `declared_feed_recon`'s and `goal_measure`'s own kinds, answering different questions about the
#: same category, and a second home for either is the duplicate defect.
SOURCE_KINDS = ("name", "product", "metric")

#: Which record answered. Three words, so no caller may coin a fourth.
RECORD_FEED = "feed"                # the store's own sales report
RECORD_DECLARATION = "declaration"  # what the rep typed at closing
RECORD_NONE = "none"                # nothing could answer, and nothing is paid
RECORDS = (RECORD_FEED, RECORD_DECLARATION, RECORD_NONE)

#: Which record each source kind reads. One map, so a surface cannot label a paid line with the wrong
#: record.
SOURCE_RECORD = {"name": RECORD_FEED, "product": RECORD_FEED, "metric": RECORD_DECLARATION}

#: What a human is told each record IS. One map, so a screen cannot name a record differently from
#: the engine that stamped it. Mirrors `metric_authority.SOURCE_LABELS`, whose two words these are.
RECORD_LABELS = {
    RECORD_FEED: "The store's own sales report",
    RECORD_DECLARATION: "What the rep declared at closing",
    RECORD_NONE: "Not measured — nothing could answer",
}


def _s(v) -> str:
    return str(v if v is not None else "").strip()


def _f(v, default=0.0) -> float:
    try:
        if v is None or (isinstance(v, str) and not _s(v)):
            return float(default)
        return float(v)
    except (TypeError, ValueError):
        return float(default)


def _txn(row) -> str:
    """A sale's transaction key, spelled as the rest of this engine spells it (the `.0` an Excel
    export leaves on an integer id is stripped, exactly as the acima dedupe does)."""
    return _s(row.get("trans_id")).replace(".0", "")


# ── §A  the source: which record counts this spiff ───────────────────────────────────────────────

def parse_source(value):
    """`'product:internet'` → `{'kind': 'product', 'ref': 'internet'}`, else None.

    An unknown kind and a blank ref are REFUSED rather than guessed, for the reason
    `declared_feed_recon.parse_counterpart` gives: a prefix this module does not serve would
    otherwise count against nothing and read as "the rep sold none", which is a plausible-looking
    answer and therefore the worst one."""
    raw = _s(value)
    if ":" not in raw:
        return None
    kind, _, ref = raw.partition(":")
    kind, ref = _s(kind).lower(), _s(ref)
    if kind not in SOURCE_KINDS or not ref:
        return None
    return {"kind": kind, "ref": ref.lower() if kind in ("name", "product") else ref}


def source_key(parsed) -> str:
    """The canonical string a paid line is stamped with — the same spelling the declaration carries,
    so the editor, the engine and the report cannot drift."""
    return "" if not parsed else "%s:%s" % (parsed["kind"], parsed["ref"])


def sources_of(spiff) -> list:
    """The ordered records this spiff may be counted from.

    An EMPTY declaration is the legacy name match, expressed as `name:<the spiff's own name>` so
    there is one code path and not two. That is what every live declaration resolves to, which is why
    this change moves no money until a tenant declares a source."""
    out = []
    for raw in ((spiff or {}).get("unit_sources") or []):
        p = parse_source(raw)
        if p and source_key(p) not in [source_key(q) for q in out]:
            out.append(p)
    if out:
        return out
    name = _s((spiff or {}).get("name"))
    return [{"kind": "name", "ref": name.lower()}] if name else []


def is_payable(spiff) -> bool:
    """Can this declaration pay at all? A spiff with no name or no rate is UNFINISHED: it withholds
    nothing and pays nothing, and the engine reports it rather than guessing at it."""
    s = spiff or {}
    return bool(_s(s.get("name"))) and _f(s.get("rate")) != 0.0


# ── §B  the count, one source at a time ──────────────────────────────────────────────────────────

def _count(parsed, *, sale_rows, declared_units, catalog_keys):
    """(units, answered, why) for ONE source. The only place a kind is turned into a number."""
    kind, ref = parsed["kind"], parsed["ref"]

    if kind in ("name", "product"):
        # THE FEED HAS NO OPINION ABOUT A REP IT HOLDS NO ROW FOR. That is the owner's "no data
        # available in reporting", and it is the ONLY thing that lets the ladder move on: a rep the
        # feed does know, who sold none of this, is answered with a real zero.
        if not sale_rows:
            return 0.0, False, "the sales report holds no row for this person in this period"
        if kind == "name":
            # LEGACY, BYTE-FOR-BYTE: a LINE whose category or department EQUALS the name. Equality
            # and not containment — a longer label that merely starts with the same word is a
            # different thing being sold, and containment would pay it.
            n = sum(1 for r in sale_rows
                    if _s(r.get("category")).lower() == ref or _s(r.get("department")).lower() == ref)
            return float(n), True, "counted from the sales report, one line at a time"
        txns = {_txn(r) or "\x00%d" % i
                for i, r in enumerate(sale_rows)
                if ref in _s(r.get("product_desc")).lower()}
        return float(len(txns)), True, "counted from the sales report, once per sale"

    # kind == 'metric' — what the rep declared at closing.
    if ref not in (catalog_keys or set()):
        return 0.0, False, ("this company does not declare that category on its closing sheet, so "
                            "the catalog cannot answer it")
    if ref not in (declared_units or {}):
        return 0.0, False, "nobody declared that category for this person in this period"
    return _f((declared_units or {}).get(ref)), True, "counted from what the rep declared at closing"


# ── §C  THE LADDER ───────────────────────────────────────────────────────────────────────────────

def units_for(spiff, *, sale_rows, declared_units, catalog_keys):
    """How many units this spiff pays on for ONE rep in ONE period, and which record said so.

    `sale_rows` are THIS REP's already-resolved sale rows for the period — the engine's own rep map
    is the resolver, so no second salesperson→rep mapping is introduced here. `declared_units` is
    `{metric_key: units}` for this rep, folded by `closing/metric_catalog.by_employee` across the
    period's days. `catalog_keys` is what the TENANT declares.

    All three are REQUIRED and there is no house list behind any of them — the 2026-10-30 directive's
    one banned default. A caller that has not asked the org cannot answer: a tenant that declares
    nothing identifies nothing, and the surface says so rather than reaching for another tenant's
    words.

    Returns `{units, record, source, answered, why, considered}`. `considered` carries every source
    the ladder looked at with its own verdict, so a surface can show the owner why a figure came from
    where it did without re-deciding anything.
    """
    considered = []
    if not is_payable(spiff):
        return {"units": 0.0, "record": RECORD_NONE, "source": "", "answered": False,
                "why": "this spiff has no name or no rate yet, so it pays nothing",
                "considered": considered}

    for p in sources_of(spiff):
        units, answered, why = _count(p, sale_rows=sale_rows, declared_units=declared_units,
                                      catalog_keys=catalog_keys)
        key = source_key(p)
        considered.append({"source": key, "record": SOURCE_RECORD[p["kind"]], "units": units,
                           "answered": answered, "why": why})
        if answered:
            return {"units": units, "record": SOURCE_RECORD[p["kind"]], "source": key,
                    "answered": True, "why": why, "considered": considered}

    return {"units": 0.0, "record": RECORD_NONE, "source": "", "answered": False,
            "why": ("not measured — " + (considered[-1]["why"] if considered
                    else "this spiff names no record to count from")),
            "considered": considered}


# ── §D  the record ON the pay row ────────────────────────────────────────────────────────────────

#: WHERE the per-spiff record lands on a `rep_commissions` row (mig 1163). One name, so the engine,
#: the probe, the report and the employee's own statement cannot spell it three ways.
# NAMED FOR WHAT IT HOLDS, not `ROW_DETAIL`. `kpi_gate.py` owns that token as the marker for
# "a module reads INTO the stored gate verdict", and harness_kpi_gate_lock (a) reports any other
# module that spells it — a generic name here would have read as a second reader of ANOTHER
# mechanism's reasoning. `achievement_bonus.py` names its own the same descriptive way.
ROW_SPIFF_DETAIL = "custom_spiff_detail"
ROW_FIELDS = (ROW_SPIFF_DETAIL,)


def drop_unsupported_fields(rows, supported=None):
    """Remove this module's stamp from rows whose table does not carry it yet (in place).

    THE DROP IS `column_tolerant.drop_optional` — the one home, shared with the KPI gate and the
    achievement award, which have the identical need. The MONEY is not dropped with it: `custom_comm`
    and `total_payout` already carry the spiff, because the engine added it before any column was
    probed. Only the record of WHICH record counted it waits for its column."""
    from app.core import column_tolerant as _ct
    return _ct.drop_optional(rows, ROW_FIELDS, supported)


def pay(answer, rate) -> float:
    """The money. Rate x units, and nothing else — a spiff nothing answered pays 0.00 because its
    units are 0.0, never because this rounds an unmeasured figure down."""
    return round(_f((answer or {}).get("units")) * _f(rate), 2)
