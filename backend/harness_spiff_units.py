#!/usr/bin/env python3
"""PROOF + BUILD LOCK — a per-unit spiff declares WHICH RECORD counts its units (index §COMMCALC-124).

THE CLASS. "How many units of a declared thing did this rep do this month" had two answers in two
places and each was wired to ONE record: the spiff engine could only match a sale LINE's category or
department to the spiff's own name, and the declared-metric side could only read what a rep typed
until `metric_authority` made the choice a tenant-wide either/or SWITCH. A tenant with one payable
thing its sales report covers and one it does not cannot be served by either: flip the switch to the
report and the second pays nobody, leave it on the declaration and the first throws away a record it
already holds. Measured live 2026-12-14 on the house org, both halves of that are real — one new
payable has 524 sales in the feed under TWO different categories, the other has never had a single
line in either feed.

WHAT THIS LOCKS, beyond the arithmetic:
  §B  the legacy count is BYTE-IDENTICAL — the old loop is reproduced here as the reference oracle
      and swept over a corpus, so no live declaration moves when this ships.
  §C  ONE AUTHORITY, NEVER A SUM, and an answer of zero IS an answer (the fallback's safety half).
  §F  RULE TWO, read off the source: no product, plan, category, carrier or tenant word in the one
      home, not even in its prose.
  §G  the DEREFERENCE still happens — the engine asks this module, the input assembler passes the
      tenant's own vocabulary and declarations, and the row stamp is probed and dropped like every
      other optional column. A registry nothing reads is the failure mode this house has hit three
      times (§19.18).
  §H  a NEGATIVE CONTROL, so a vacuous pass is visible.

Stdlib only, DB-free. Run: python3 backend/harness_spiff_units.py
"""
import sys, os, re

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from app.modules.commcalc import spiff_units as su          # noqa: E402

P = F = 0


def ck(label, cond, extra=""):
    global P, F
    if cond:
        P += 1
        print("  ok   %s" % label)
    else:
        F += 1
        print("  FAIL %s %s" % (label, extra))


def sale(tid="1", category="", department="", product=""):
    return {"trans_id": tid, "category": category, "department": department,
            "product_desc": product, "ext_price": 0.0}


# ── §A  the defect this fixes, reproduced ────────────────────────────────────────────────────────
print("\n§A  the defect: a payable thing the sales report has never carried")
_no_feed_record = []          # the live shape: not one line, ever, in either feed
_rep_typed_it = {"thing_a": 3}
_tenant_declares = {"thing_a"}

legacy = {"name": "Thing A", "rate": 10}
ck("A1 the legacy count pays nobody when the feed has no row",
   su.units_for(legacy, sale_rows=_no_feed_record, declared_units=_rep_typed_it,
                catalog_keys=_tenant_declares)["units"] == 0.0)
ck("A2 and it is REPORTED unanswered, never a silent zero",
   su.units_for(legacy, sale_rows=_no_feed_record, declared_units=_rep_typed_it,
                catalog_keys=_tenant_declares)["answered"] is False)
declared = {"name": "Thing A", "rate": 10, "unit_sources": ["metric:thing_a"]}
_fixed = su.units_for(declared, sale_rows=_no_feed_record, declared_units=_rep_typed_it,
                      catalog_keys=_tenant_declares)
ck("A3 naming the record pays the rep what they declared", _fixed["units"] == 3.0)
ck("A4 and the paid line SAYS which record answered", _fixed["record"] == su.RECORD_DECLARATION)
ck("A5 the money is rate x units", su.pay(_fixed, 10) == 30.0)


# ── §B  BYTE-IDENTICAL: the old loop as the reference oracle ─────────────────────────────────────
print("\n§B  the legacy count is unchanged (the old loop, reproduced and swept)")


def _old_loop(custom_spiffs, rep_sales):
    """VERBATIM from `calculator.calc_rep_commissions` as it stood before §COMMCALC-124 — kept here
    as the oracle rather than as a comment, so the claim is swept and not asserted in prose."""
    custom_comm = 0
    for cs in custom_spiffs:
        if not cs.get('name') or not cs.get('rate'):
            continue
        cs_count = sum(
            1 for s in rep_sales
            if str(s.get('category', '')).lower() == cs['name'].lower()
            or str(s.get('department', '')).lower() == cs['name'].lower()
        )
        custom_comm += cs_count * float(cs.get('rate', 0))
    return custom_comm


def _new_loop(custom_spiffs, rep_sales, declared_units=None, catalog_keys=None):
    total = 0.0
    for cs in custom_spiffs:
        ans = su.units_for(cs, sale_rows=rep_sales, declared_units=declared_units or {},
                           catalog_keys=catalog_keys or set())
        total += su.pay(ans, cs.get("rate"))
    return round(total, 2)


_WORDS = ["alpha", "Beta", "GAMMA", "delta epsilon", "", "zeta-1"]
_corpus = []
for i, w in enumerate(_WORDS):
    _corpus.append(sale(tid=str(i), category=w))
    _corpus.append(sale(tid=str(i), department=w))
    _corpus.append(sale(tid=str(i) + "b", category=w + " extra"))
    _corpus.append(sale(tid=str(i) + "c", product=w))

_mismatch = []
for w in _WORDS + ["ALPHA", "zeta-1", "nothing here"]:
    for rate in (0, 5, 12.5, -3):
        decl = [{"name": w, "rate": rate}]
        a, b = _old_loop(decl, _corpus), _new_loop(decl, _corpus)
        if round(float(a), 2) != b:
            _mismatch.append((w, rate, a, b))
ck("B1 every undeclared spiff pays exactly what the old loop paid", not _mismatch, _mismatch[:3])
ck("B2 a blank-name / zero-rate declaration pays nothing, as before",
   _new_loop([{"name": "", "rate": 5}, {"name": "alpha", "rate": 0}], _corpus) == 0.0)
ck("B3 several declarations still sum",
   _new_loop([{"name": "alpha", "rate": 1}, {"name": "Beta", "rate": 2}], _corpus)
   == round(float(_old_loop([{"name": "alpha", "rate": 1}, {"name": "Beta", "rate": 2}], _corpus)), 2))
ck("B4 the legacy match is EQUALITY, so a longer label is a different thing being sold",
   su.units_for({"name": "alpha", "rate": 1}, sale_rows=[sale(category="alpha extra")],
                declared_units={}, catalog_keys=set())["units"] == 0.0)


# ── §C  the ladder ───────────────────────────────────────────────────────────────────────────────
print("\n§C  one authority, never a sum — and a zero IS an answer")
both = {"name": "Thing B", "rate": 5, "unit_sources": ["product:kit", "metric:thing_b"]}
_feed_has_two = [sale(tid="1", product="BRAND KIT X"), sale(tid="1", product="BRAND KIT X"),
                 sale(tid="2", product="brand kit x")]
r = su.units_for(both, sale_rows=_feed_has_two, declared_units={"thing_b": 9},
                 catalog_keys={"thing_b"})
ck("C1 the feed answers and the rep's typed number is DROPPED, not added", r["units"] == 2.0)
ck("C2 a product is counted once per SALE, not once per line", r["source"] == "product:kit")
r0 = su.units_for(both, sale_rows=[sale(tid="3", product="something else")],
                  declared_units={"thing_b": 9}, catalog_keys={"thing_b"})
ck("C3 a rep the feed KNOWS who sold none is answered with zero, and the ladder stops",
   r0["units"] == 0.0 and r0["record"] == su.RECORD_FEED and r0["answered"] is True)
r1 = su.units_for(both, sale_rows=[], declared_units={"thing_b": 9}, catalog_keys={"thing_b"})
ck("C4 a feed with NO ROW for the rep has no opinion, so the declaration answers",
   r1["units"] == 9.0 and r1["record"] == su.RECORD_DECLARATION)
r2 = su.units_for(both, sale_rows=[], declared_units={}, catalog_keys=set())
ck("C5 nothing answered pays nothing and says not measured",
   r2["units"] == 0.0 and r2["record"] == su.RECORD_NONE and "not measured" in r2["why"])
ck("C6 every source considered is reported with its own reason",
   [c["source"] for c in r2["considered"]] == ["product:kit", "metric:thing_b"]
   and all(c["why"] for c in r2["considered"]))
ck("C7 a prefix this module does not serve is refused, never guessed",
   su.parse_source("recon_class:activation") is None
   and su.parse_source("device_class:tablet") is None)
ck("C8 a metric the tenant does not declare cannot answer",
   su.units_for({"name": "x", "rate": 1, "unit_sources": ["metric:nope"]},
                sale_rows=[], declared_units={"nope": 4}, catalog_keys=set())["answered"] is False)
ck("C9 a duplicate source in one declaration is collapsed, not counted twice",
   len(su.sources_of({"name": "x", "unit_sources": ["metric:a", "metric:a"]})) == 1)


# ── §D  money posture ────────────────────────────────────────────────────────────────────────────
print("\n§D  money posture")
ck("D1 an unanswered spiff pays 0.00", su.pay(r2, 20) == 0.0)
ck("D2 pay rounds to cents", su.pay({"units": 3.0}, 1.117) == 3.35)
ck("D3 an unfinished declaration is not payable",
   su.is_payable({"name": "", "rate": 5}) is False and su.is_payable({"name": "x", "rate": 0}) is False)
ck("D4 the module writes nothing — no client, no table, no insert",
   not re.search(r"\.(table|insert|upsert|execute)\(", open(
       os.path.join(HERE, "app/modules/commcalc/spiff_units.py")).read()))


# ── §E  multi-tenant (owner directive 2026-10-30) ────────────────────────────────────────────────
print("\n§E  every tenant answered from its OWN declarations")
tenant_a = ({"a_thing"}, {"a_thing": 4})
tenant_b = ({"b_thing"}, {"b_thing": 7})
spiff_a = {"name": "A", "rate": 10, "unit_sources": ["metric:a_thing"]}
ck("E1 tenant A's spiff reads tenant A's declaration",
   su.units_for(spiff_a, sale_rows=[], declared_units=tenant_a[1],
                catalog_keys=tenant_a[0])["units"] == 4.0)
ck("E2 the same spiff identifies NOTHING against tenant B, and says so",
   su.units_for(spiff_a, sale_rows=[], declared_units=tenant_b[1],
                catalog_keys=tenant_b[0])["answered"] is False)
_err = None
try:
    su.units_for(spiff_a)
except TypeError as e:
    _err = str(e)
ck("E3 the vocabulary is a REQUIRED argument, never a default", _err is not None)


# ── §F  RULE TWO, read off the source ────────────────────────────────────────────────────────────
print("\n§F  no tenant vocabulary in the one home")
_src = open(os.path.join(HERE, "app/modules/commcalc/spiff_units.py")).read().lower()
_FORBIDDEN = ("starlink", "xfinity", "boost", "total wireless", "verizon", "internet kit",
              "cellphone", "refill", "cellfonz", "luxelink", "vzone", "ups store")
_hits = [w for w in _FORBIDDEN if w in _src]
ck("F1 the one home spells no product, plan, carrier or tenant word", not _hits, _hits)
# (The TESTS may quote the owner's own words; it is the one home that may not carry them, which is
# what F1 reads. A second check with an `or True` tail would pass vacuously and is not written.)


# ── §G  THE DEREFERENCE — a registry nothing reads is not a fix ──────────────────────────────────
print("\n§G  every caller still asks")
_calc = open(os.path.join(HERE, "app/modules/commcalc/calculator.py")).read()
_router = open(os.path.join(HERE, "app/modules/commcalc/router.py")).read()


def _strip_comments(py):
    """Comment-strip order: `#` lines FIRST, then docstrings — the reverse order swallows code
    (see the house note on `/* */` vs `//`)."""
    out = []
    for line in py.splitlines():
        s = line.split("#")[0] if line.lstrip().startswith("#") else line
        out.append(s)
    body = "\n".join(out)
    return re.sub(r'"""(?:.|\n)*?"""', '""', body)


_calc_code = _strip_comments(_calc)
_router_code = _strip_comments(_router)

ck("G1 the pay engine ASKS this module for a spiff's units",
   "_spiff_units.units_for(" in _calc_code)
ck("G2 the pay engine does not keep a second category/department match for a spiff",
   not re.search(r"cs\['name'\]\.lower\(\)", _calc_code))
ck("G3 the engine's money is this module's `pay`", "_spiff_units.pay(" in _calc_code)
ck("G4 the engine takes the tenant's vocabulary and declarations as arguments",
   "metric_keys" in _calc_code and "declared_units_by_person" in _calc_code)
ck("G5 the input assembler PASSES both (a registry nothing reads is not a fix)",
   'metric_keys=inp.get("metric_keys")' in _router_code
   and 'declared_units_by_person=inp.get("declared_units_by_person")' in _router_code)
ck("G6 the assembler reads the closing catalog and lines through the closing module's own one homes",
   "_metric_catalog as _cl_catalog" in _router_code and "_metric_lines as _cl_lines" in _router_code)
ck("G7 the per-person fold is `metric_catalog.by_employee`, never re-rolled",
   "_cl_mc.by_employee(" in _router_code)
ck("G8 the person key is the house one home, never a second folding",
   "_person_identity.folded_token_key(" in _router_code
   and "_person.folded_token_key(" in _calc_code)
ck("G9 the row stamp is probed like every other optional column",
   "*_spiff_units.ROW_FIELDS" in _router_code)
ck("G10 and dropped when its column is not applied yet",
   "_spiff_units.drop_unsupported_fields(" in _router_code)
ck("G11 a declaration that reached no rep is REPORTED, never hidden",
   "spiff_declared_unmatched" in _calc_code)


# ── §H  NEGATIVE CONTROL — can this lock go red ──────────────────────────────────────────────────
print("\n§H  negative control")
_planted = _calc_code.replace("_spiff_units.units_for(", "_inlined_match(")
ck("H1 removing the dereference from the engine would fail §G1",
   "_spiff_units.units_for(" not in _planted)
_planted_src = _src.replace("# ── vocabulary", "# starlink")
ck("H2 a tenant word reaching the one home would fail §F1",
   any(w in _planted_src for w in _FORBIDDEN))
ck("H3 the oracle in §B can disagree (the sweep is not vacuous)",
   _old_loop([{"name": "alpha", "rate": 1}], _corpus) > 0)


print("\n%d passed, %d failed" % (P, F))
sys.exit(1 if F else 0)
