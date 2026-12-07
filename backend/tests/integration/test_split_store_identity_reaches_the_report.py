"""Integration: the split-store finding travels from the CONFIG ROWS to the report payload.

Owner, 2026-12-07: *"fix the duplicate row issue"*.

The unit tests (`tests/unit/test_one_store_two_spellings.py`) prove what `split_identities` decides.
This file proves the part no pure test can: that the two `commcalc.store_mapping` rows are really
READ through `account.coa.store_resolver`'s PostgREST path, that the resolver built from them really
does answer each spelling for itself, and that the finding really reaches
`GET /gp/{period}`'s payload — because the whole reason this defect lived four months is that the
chain refused to merge and told nobody. A detection nobody is shown is the defect, not the fix.

It also pins the thing the money actually cares about, end to end: with the split rows, the two
spellings of ONE store resolve to TWO keys and the store appears TWICE in `store_rows` with its
money divided between them. Apply the repair runbook's single UPDATE to the same rows and the two
lines become one, with the money added up. That is the owner's report, reproduced and then closed,
against the real read path.

    python3 -m pytest tests/integration/test_split_store_identity_reaches_the_report.py -q
"""
import pytest

from app.modules.account import coa
from app.modules.commcalc.gp_report import calc_gp_report

LUX = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"
OTHER = "00000000-0000-0000-0000-000000000001"
PERIOD = "November 2026"

# The live shapes, read read-only on 2026-12-07: the split store, a HEALTHY duplicate pair (two
# codes, one address — 17 of LuxeLink's 19 look like this) and a plain single-row store.
SPLIT = [
    {"org_id": LUX, "store_code": "LUX-NY-PENN", "store_address": "957 Pennsylvania Avenue",
     "market": "NY", "is_active": True},
    {"org_id": LUX, "store_code": "957", "store_address": "957 Pennsylvania Ave",
     "market": "NY", "is_active": True},
]
HEALTHY = [
    {"org_id": LUX, "store_code": "LUX-NY-UTICA", "store_address": "531 Utica Ave",
     "market": "NY", "is_active": True},
    {"org_id": LUX, "store_code": "Utica", "store_address": "531 Utica Ave",
     "market": "NY", "is_active": True},
]
SINGLE = [
    {"org_id": LUX, "store_code": "Lefferts", "store_address": "104-08 Lefferts Blvd",
     "market": "NY", "is_active": True},
]
# The alias rows that ALREADY declare the merge, and are INERT because step 1 beats step 2.
ALIASES = [
    {"org_id": LUX, "alias": "957 Pennsylvania Avenue", "store_code": "957",
     "source": "mig_511_twin_repair"},
    {"org_id": LUX, "alias": "LUX-NY-PENN", "store_code": "957", "source": "suggested"},
]
# Another tenant's rows, in the same tables, deliberately spelled so that a read which forgot the
# org would both invent a finding and leak a spelling (owner rule 2026-10-30).
FOREIGN = [
    {"org_id": OTHER, "store_code": "B-1", "store_address": "957 Pennsylvania Parkway",
     "market": "NJ", "is_active": True},
    {"org_id": OTHER, "store_code": "B-2", "store_address": "957 Pennsylvania Pkwy",
     "market": "NJ", "is_active": True},
]

# November money, as the two feeds spell the store: the SALE feed carries the long spelling, the
# CLOSING side the short code. That is the live split, and the figures are the shape of it.
SALES_LONG = {"store": "957 Pennsylvania Avenue", "period": PERIOD,
              "ext_price": 1000.0, "gp": 300.0, "qty": 1, "department": "Phones"}
EXP_SHORT = {"store_code": "957", "amount": 250.0, "category": "Rent", "period": PERIOD}


@pytest.fixture
def db(fake_supabase):
    fake_supabase.seed("commcalc.store_mapping", SPLIT + HEALTHY + SINGLE + FOREIGN)
    fake_supabase.seed("commcalc.store_aliases", ALIASES)
    return fake_supabase


def _report(db, mapping, resolve):
    return calc_gp_report([SALES_LONG], [], [], [], [EXP_SHORT], [], mapping, PERIOD,
                          resolve_store_canonical=resolve)


def _mapping(db, org=LUX):
    rows = (db.schema("commcalc").table("store_mapping")
            .select("store_code,store_address,market,is_active").eq("org_id", org).execute().data)
    return rows


class TestTheRowsReallyComeFromTheDatabase:
    """The vacuous-pass control this family of proofs exists for: a resolver handed zero rows echoes
    every string back, under which every assertion in this file would pass while reading nothing."""

    def test_a_code_the_resolver_could_only_know_from_the_table_resolves(self, db):
        resolve = coa.store_resolver(db, LUX)
        assert resolve("Lefferts") == "104-08 Lefferts Blvd"

    def test_and_under_another_org_it_reads_nothing(self, db):
        """So the test above is the difference between reading and echoing, and the read is really
        org-scoped — every sensitive query is (house rule)."""
        resolve = coa.store_resolver(db, "11111111-1111-1111-1111-111111111111")
        assert resolve("Lefferts") == "Lefferts"


class TestTheSplitSurvivesTheRealReadPath:
    def test_each_spelling_answers_for_itself(self, db):
        """THE DEFECT. Step 1 of the chain is EXACT address, so the duplicate row overrules even the
        alias that was written to fold it."""
        resolve = coa.store_resolver(db, LUX)
        assert resolve("957 Pennsylvania Avenue") == "957 Pennsylvania Avenue"
        assert resolve("957 Pennsylvania Ave") == "957 Pennsylvania Ave"

    def test_the_already_declared_alias_is_inert(self, db):
        """Reported, not fixed here: the tenant declared this merge in August and the Store-Matching
        screen reported success. Nothing told anybody it had no effect."""
        resolve = coa.store_resolver(db, LUX)
        assert resolve("957 Pennsylvania Avenue") != "957 Pennsylvania Ave"

    def test_the_healthy_pair_folds_as_it_always_did(self, db):
        """17 of the 19 duplicated stores. Nothing in this change touches them."""
        resolve = coa.store_resolver(db, LUX)
        assert resolve("Utica") == resolve("LUX-NY-UTICA") == "531 Utica Ave"


class TestTheFindingReachesTheReportPayload:
    def test_the_gp_report_publishes_it_beside_its_siblings(self, db):
        rows = _mapping(db)
        out = _report(db, rows, coa.store_resolver(db, LUX))
        found = out["store_identity"]["split_identities"]
        assert [e["street_key"] for e in found] == ["957 PENNSYLVANIA AVE"]
        assert found[0]["addresses"] == ["957 Pennsylvania Ave", "957 Pennsylvania Avenue"]
        assert found[0]["codes"] == ["957", "LUX-NY-PENN"]

    def test_it_sits_in_the_same_evidence_block_as_ambiguous_identities(self, db):
        """One report of identity evidence, not a second home for one question."""
        out = _report(db, _mapping(db), coa.store_resolver(db, LUX))
        assert {"split_identities", "ambiguous_identities"} <= set(out["store_identity"])

    def test_the_healthy_tenant_gets_an_empty_list_not_a_missing_key(self, db):
        """A caller must be able to tell "no split" from "nobody asked"."""
        out = _report(db, HEALTHY + SINGLE, coa.store_resolver(db, LUX))
        assert out["store_identity"]["split_identities"] == []

    def test_another_tenants_rows_neither_appear_nor_invent_a_finding(self, db):
        """The security half of the 2026-10-30 rule: the house org's own `957 Pennsylvania
        Parkway`/`Pkwy` pair is a finding for the HOUSE and must never show up in LuxeLink's."""
        lux = _report(db, _mapping(db), coa.store_resolver(db, LUX))
        assert all("Pkwy" not in a and "Parkway" not in a
                   for e in lux["store_identity"]["split_identities"] for a in e["addresses"])
        house = _report(db, _mapping(db, OTHER), coa.store_resolver(db, OTHER))
        assert [e["street_key"] for e in house["store_identity"]["split_identities"]] \
            == ["957 PENNSYLVANIA PKWY"]
        assert all("957 Pennsylvania Ave" not in a
                   for e in house["store_identity"]["split_identities"] for a in e["addresses"])


class TestTheMoneyIsReallySplitAndTheRepairReallyJoinsIt:
    def _rows(self, db, mapping):
        out = _report(db, mapping, coa.store_resolver(db, LUX))
        return {r["store"]: r for r in out["store_rows"]}

    def test_before_the_repair_one_store_is_two_lines(self, db):
        """THE OWNER'S REPORT, reproduced: the sale feed's money on one line, the books' on the
        other, and nothing on either line adds up to the store."""
        rows = self._rows(db, _mapping(db))
        assert "957 Pennsylvania Avenue" in rows and "957 Pennsylvania Ave" in rows
        long_line, short_line = rows["957 Pennsylvania Avenue"], rows["957 Pennsylvania Ave"]
        assert round(long_line["total_rev"], 2) == 300.0   # the feed's gross profit, alone
        assert round(long_line["exp_total"], 2) == 0.0     # ...with none of the store's rent
        assert round(short_line["total_rev"], 2) == 0.0    # and the rent, alone, on the other line
        assert round(short_line["exp_total"], 2) == 250.0
        # Neither line is the store: one shows a $300 profit, the other a $250 loss.
        assert round(long_line["net_profit"], 2) == 300.0
        assert round(short_line["net_profit"], 2) == -250.0

    def test_after_the_runbooks_update_it_is_one_line_with_the_money_added_up(self, db):
        """The repair is ONE `update commcalc.store_mapping set store_address = '957 Pennsylvania
        Ave'` on the `LUX-NY-PENN` row — the direction `storeops.stores` and migration 511's owner
        ruling both give. Applied to the same rows, through the same read path."""
        (db.schema("commcalc").table("store_mapping")
           .update({"store_address": "957 Pennsylvania Ave"})
           .eq("org_id", LUX).eq("store_code", "LUX-NY-PENN").execute())
        resolve = coa.store_resolver(db, LUX)
        assert resolve("957 Pennsylvania Avenue") == "957 Pennsylvania Ave"
        rows = self._rows(db, _mapping(db))
        assert "957 Pennsylvania Avenue" not in rows
        line = rows["957 Pennsylvania Ave"]
        assert round(line["exp_total"], 2) == 250.0
        # `total_rev` on this report is the GP the feed carries, not the ticket price, so the
        # $300.00 of gross profit and the $250.00 of rent finally meet on ONE line.
        assert round(line["total_rev"], 2) == 300.0
        assert round(line["net_profit"], 2) == 50.0

    def test_and_the_finding_goes_quiet_so_the_report_says_so_too(self, db):
        (db.schema("commcalc").table("store_mapping")
           .update({"store_address": "957 Pennsylvania Ave"})
           .eq("org_id", LUX).eq("store_code", "LUX-NY-PENN").execute())
        out = _report(db, _mapping(db), coa.store_resolver(db, LUX))
        assert out["store_identity"]["split_identities"] == []

    def test_the_repair_keeps_BOTH_codes_so_no_closing_is_stranded(self, db):
        """139 `daily_closing` rows are filed under `'957'` and 76 under `'Ave U'`. The repair
        updates an address; it deletes no row."""
        (db.schema("commcalc").table("store_mapping")
           .update({"store_address": "957 Pennsylvania Ave"})
           .eq("org_id", LUX).eq("store_code", "LUX-NY-PENN").execute())
        resolve = coa.store_resolver(db, LUX)
        assert {r["store_code"] for r in _mapping(db)} >= {"957", "LUX-NY-PENN"}
        assert resolve("957") == resolve("LUX-NY-PENN") == "957 Pennsylvania Ave"

    def test_no_collateral_merge(self, db):
        """Every store the repair does not name keeps the canonical key it already had."""
        before = coa.store_resolver(db, LUX)
        keys_before = {r["store_address"]: before(r["store_address"]) for r in _mapping(db)}
        (db.schema("commcalc").table("store_mapping")
           .update({"store_address": "957 Pennsylvania Ave"})
           .eq("org_id", LUX).eq("store_code", "LUX-NY-PENN").execute())
        after = coa.store_resolver(db, LUX)
        for addr, key in keys_before.items():
            if addr != "957 Pennsylvania Avenue":
                assert after(addr) == key, addr
