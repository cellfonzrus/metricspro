"""UNIT: one store vocabulary behind every report's store picker.

OWNER REPORT 2026-12-12: *"ALSO THE store filter in p&l should be same as in the gross profit and
account module should have the store picker and market filters"*. Index §58.10.

`statement_filter.store_filter_keys` answers ONE question — "every spelling this org's pickers may
offer for THIS store" — and these tests drive it over a vocabulary shaped exactly as
`core.scope.market_index` returns one. The hard case is the live one: the roster says
`1 S 60th St, Philadelphia`, the stored statements and the Gross Profit rows say
`1 S 60th street`, and the mapping rows say `B-1` / `B-60TH`, so a picker offering the roster
spelling bound NOTHING on two of the three reports before this.

    python3 -m pytest tests/unit/test_report_filters_one_vocabulary.py -q
"""
import pytest

from app.modules.account import statement_filter as SF

SIXTIETH = {"B-1", "B-60TH", "1 S 60TH ST", "1 S 60TH STREET", "1 S 60TH ST, PHILADELPHIA"}
KEDZIE = {"LUX-KED", "KEDZIE", "18226 KEDZIE AVE"}


def _idx():
    return {
        "stores": [{"store_code": "B-1", "address": "1 S 60th St, Philadelphia", "market": "pa"},
                   {"store_code": "LUX-KED", "address": "18226 Kedzie Ave", "market": "chicago"},
                   {"store_code": "", "address": "228 N Wood Ave", "market": "nj"}],
        "addr_keys": {"B-1": {"1 S 60TH ST, PHILADELPHIA", "1 S 60TH STREET", "1 S 60TH ST"},
                      "LUX-KED": {"18226 KEDZIE AVE"}},
        "alias_keys": {"B-1": {"B-60TH"}, "LUX-KED": {"KEDZIE"}},
        "by_market": {}, "key_index": {}, "code_groups": {},
    }


@pytest.fixture
def keys(monkeypatch):
    monkeypatch.setattr(SF, "_org_store_vocabulary", lambda client, org_id: _idx())
    return SF.store_filter_keys(None, "org-1")


class TestEverySpellingOfOneStore:
    def test_the_roster_spelling_reaches_the_statements_spelling(self, keys):
        """THE REPORTED DEFECT, as one assertion: the address the picker offers must bind the row
        key the report holds, even though the two are spelled differently."""
        assert "1 S 60TH STREET" in keys["1 S 60TH ST, PHILADELPHIA"]

    def test_every_spelling_resolves_to_the_same_whole_set(self, keys):
        for k in SIXTIETH:
            assert set(keys[k]) == SIXTIETH, k

    def test_the_mapping_code_and_the_pos_alias_are_in_that_set(self, keys):
        assert {"B-1", "B-60TH"} <= set(keys["1 S 60TH STREET"])


class TestAndNoOtherStores:
    def test_a_pick_never_reaches_a_second_store(self, keys):
        for k in SIXTIETH:
            assert not (set(keys[k]) & KEDZIE), k

    def test_a_store_the_roster_does_not_know_yields_nothing(self, keys):
        """Absence is absence. A near miss would bind the owner's pick to a store he did not pick,
        which is worse than binding none."""
        assert keys.get("1 S 61ST STREET") is None
        assert keys.get("18226") is None
        assert keys.get("") is None

    def test_a_shared_leading_street_number_does_not_bind(self, keys):
        """The old Gross Profit page matched on `store.includes(pick.split(' ')[0])`, so
        `1 S 60th street` bound every address beginning with a 1."""
        assert "1 S 60TH STREET" not in keys.get("228 N WOOD AVE", [])


class TestTheShapesTenantsActuallyHave:
    def test_a_store_with_no_code_is_still_offerable_by_its_address(self, keys):
        """A tenant that has declared less than the house org must not lose stores from the
        picker."""
        assert set(keys["228 N WOOD AVE"]) == {"228 N WOOD AVE"}

    def test_the_key_space_is_folded_one_way_only(self, keys):
        assert all(k == k.upper() for k in keys)
        assert all(v == v.upper() for vs in keys.values() for v in vs)

    def test_an_empty_vocabulary_offers_nothing_never_everything(self, monkeypatch):
        monkeypatch.setattr(SF, "_org_store_vocabulary", lambda client, org_id: {})
        assert SF.store_filter_keys(None, "org-x") == {}

    def test_an_unreadable_vocabulary_offers_nothing_and_does_not_raise(self, monkeypatch):
        monkeypatch.setattr(SF, "_org_store_vocabulary", lambda client, org_id: None)
        assert SF.store_filter_keys(None, "org-x") == {}
