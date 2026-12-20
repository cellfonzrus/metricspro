"""Unit tests for the in-memory Supabase double (tests/fakes/supabase.py).

WHY THIS FILE IS A UNIT TEST AND NOT AN AFTERTHOUGHT. Every integration test in this repo runs the
REAL FastAPI app against this double, because there is no staging database and a test must never
reach production Supabase. So the double is load-bearing: if its chain semantics drift from
postgrest's, every integration test built on it is asserting against a fiction. These tests pin the
semantics the double promises.
"""
import pytest

from tests.fakes.supabase import FakeSupabase, OutboundWriteRefused


ORG = "00000000-0000-0000-0000-000000000001"


def _sb():
    return FakeSupabase({
        "commcalc.store_mapping": [
            {"id": 1, "org_id": ORG, "store_code": "B-1115", "address": "1 S 60th"},
            {"id": 2, "org_id": ORG, "store_code": "B-1598", "address": "1598 Mount Ephraim"},
            {"id": 3, "org_id": "other-org", "store_code": "X-1", "address": "elsewhere"},
        ],
    })


def test_select_eq_filters_rows():
    rows = _sb().schema("commcalc").table("store_mapping").select("*").eq("org_id", ORG).execute().data
    assert [r["store_code"] for r in rows] == ["B-1115", "B-1598"]


def test_select_returns_a_copy_so_a_caller_cannot_mutate_the_store():
    sb = _sb()
    rows = sb.schema("commcalc").table("store_mapping").select("*").execute().data
    rows[0]["store_code"] = "MUTATED"
    again = sb.schema("commcalc").table("store_mapping").select("*").execute().data
    assert again[0]["store_code"] == "B-1115"


def test_schema_is_part_of_the_table_identity():
    # commcalc.store_mapping and storeops.store_mapping are DIFFERENT relations, exactly as in
    # postgrest. A double that ignored the schema would let a test pass against the wrong table.
    sb = FakeSupabase({"commcalc.t": [{"a": 1}], "storeops.t": [{"a": 2}]})
    assert sb.schema("commcalc").table("t").select("*").execute().data == [{"a": 1}]
    assert sb.schema("storeops").table("t").select("*").execute().data == [{"a": 2}]


def test_default_schema_is_public():
    sb = FakeSupabase({"public.t": [{"a": 1}]})
    assert sb.table("t").select("*").execute().data == [{"a": 1}]


def test_insert_then_read_back():
    sb = _sb()
    sb.schema("commcalc").table("store_mapping").insert({"id": 9, "org_id": ORG, "store_code": "B-9"}).execute()
    codes = [r["store_code"] for r in
             sb.schema("commcalc").table("store_mapping").select("*").eq("org_id", ORG).execute().data]
    assert "B-9" in codes


def test_update_only_touches_matching_rows():
    sb = _sb()
    sb.schema("commcalc").table("store_mapping").update({"address": "new"}).eq("store_code", "B-1115").execute()
    rows = {r["store_code"]: r["address"]
            for r in sb.schema("commcalc").table("store_mapping").select("*").execute().data}
    assert rows["B-1115"] == "new"
    assert rows["B-1598"] == "1598 Mount Ephraim"


def test_delete_without_a_filter_is_refused():
    # A delete+insert rebuild that loses its filter emptied 11,000 live payable rows once
    # (index PAYABLES-01). The double refuses the unfiltered shape so a test can PROVE a caller
    # never issues it.
    sb = _sb()
    with pytest.raises(OutboundWriteRefused):
        sb.schema("commcalc").table("store_mapping").delete().execute()


def test_delete_with_a_filter_removes_only_those_rows():
    sb = _sb()
    sb.schema("commcalc").table("store_mapping").delete().eq("store_code", "B-1115").execute()
    assert [r["store_code"] for r in
            sb.schema("commcalc").table("store_mapping").select("*").eq("org_id", ORG).execute().data] == ["B-1598"]


def test_in_gte_lte_order_and_limit():
    sb = FakeSupabase({"public.n": [{"v": i} for i in range(1, 6)]})
    q = sb.table("n").select("*").gte("v", 2).lte("v", 4).order("v", desc=True).execute().data
    assert [r["v"] for r in q] == [4, 3, 2]
    assert [r["v"] for r in sb.table("n").select("*").in_("v", [1, 5]).execute().data] == [1, 5]
    assert len(sb.table("n").select("*").limit(2).execute().data) == 2


def test_single_returns_the_row_itself_not_a_list():
    sb = _sb()
    row = sb.schema("commcalc").table("store_mapping").select("*").eq("store_code", "B-1115").single().execute().data
    assert row["address"] == "1 S 60th"


def test_an_unknown_relation_reads_empty_rather_than_raising():
    # postgrest 404s, but a test that reads a table it never seeded is almost always asserting
    # "nothing is there" — raising would make the double harder to use than the thing it doubles.
    assert FakeSupabase({}).schema("commcalc").table("nope").select("*").execute().data == []


# ── or_ : the shape a per-store setting is read with ─────────────────────────────────────────────
# `pos/router._pos_settings_rows` asks for "this store's rows OR the org-wide ones" as PostgREST's
# own `or=(store_code.is.null,store_code.eq.S1)` string. Until the double understood it the call
# raised, the router's `except` swallowed it, and a receipt integration test saw an org with no
# settings at all — the suite agreeing with the defect instead of catching it.
def _settings():
    return FakeSupabase({"pos.pos_settings": [
        {"org_id": ORG, "store_code": None, "key": "brand_company_name", "value": "Org Co"},
        {"org_id": ORG, "store_code": "S1", "key": "brand_company_name", "value": "Store Co"},
        {"org_id": ORG, "store_code": "S2", "key": "brand_company_name", "value": "Other Co"},
    ]})


def test_or_reads_this_store_s_rows_and_the_org_wide_ones():
    rows = (_settings().schema("pos").table("pos_settings").select("*").eq("org_id", ORG)
            .or_("store_code.is.null,store_code.eq.S1").execute().data)
    assert sorted(r["value"] for r in rows) == ["Org Co", "Store Co"]


def test_or_is_anded_with_the_filters_around_it():
    rows = (_settings().schema("pos").table("pos_settings").select("*").eq("org_id", "other-org")
            .or_("store_code.is.null,store_code.eq.S1").execute().data)
    assert rows == []


def test_an_or_term_the_double_cannot_read_raises_rather_than_matching_nothing():
    # `cs` (contains) is a real PostgREST operator this codebase does not compose. The control used
    # to plant `like`, which the double LEARNED with the §POS-25 product-code search — a control
    # whose needle becomes supported stops controlling anything, so the needle moved rather than the
    # check being dropped.
    with pytest.raises(NotImplementedError):
        _settings().table("pos_settings").select("*").or_("store_code.cs.{S1}").execute()


# ── the or= forms the product search composes (§POS-25) ──────────────────────────────────────────
# `GET /pos/products` sends `or=(short_name.ilike.%1212%,…,product_code.eq.1212,
# and(product_code.gte.12120,product_code.lte.12129),…)`. Until the double could read a nested
# `and(...)` group it raised on every product search, so no integration test could reach the path
# production actually takes; and until it coerced a filter's TEXT value to the column's type it
# compared the string "1212" to the bigint 1212 and answered False for a filter that works live.
def _coded():
    return FakeSupabase({"pos.products": [
        {"org_id": ORG, "id": "p1", "product_code": 1212, "short_name": "Phone bundle"},
        {"org_id": ORG, "id": "p2", "product_code": 12125, "short_name": "Deeper code"},
        {"org_id": ORG, "id": "p3", "product_code": 7863, "short_name": "SIM Card # ...1212 40"},
    ]})


def _codes(resp):
    return sorted(r["product_code"] for r in resp.data)


def test_an_or_term_matches_a_numeric_column_against_a_text_value():
    got = (_coded().schema("pos").table("products").select("*").eq("org_id", ORG)
           .or_("product_code.eq.1212").execute())
    assert _codes(got) == [1212]


def test_a_nested_and_group_is_read_as_all_of_its_terms():
    got = (_coded().schema("pos").table("products").select("*").eq("org_id", ORG)
           .or_("and(product_code.gte.12120,product_code.lte.12129)").execute())
    assert _codes(got) == [12125]


def test_a_top_level_comma_inside_a_group_is_not_a_term_separator():
    """A plain `split(",")` tears `and(a.gte.1,a.lte.9)` in half and reads the halves as broken."""
    got = (_coded().schema("pos").table("products").select("*").eq("org_id", ORG)
           .or_("short_name.ilike.%bundle%,and(product_code.gte.12120,product_code.lte.12129)")
           .execute())
    assert _codes(got) == [1212, 12125]


def test_the_real_product_search_clause_runs_through_the_double():
    from app.modules.pos import product_filters as pf
    got = (_coded().schema("pos").table("products").select("*").eq("org_id", ORG)
           .or_(pf.search_clause("1212")).execute())
    # The coded product, the SIM whose NAME carries the digits, and the deeper code that BEGINS with
    # them: the clause widens, never narrows. Which of the three a till shows first is `rank`'s job.
    assert _codes(got) == [1212, 7863, 12125]


# ── `.not_` — PostgREST's negation ───────────────────────────────────────────────────────────────
# Added 2026-10-31 with the Productivity Insights fix. `commcalc/router._tx` composes
# `.not_.is_("trans_ts", "null")` to read only timestamped sales lines. The double had no `not_` at
# all, so the attribute lookup raised, the endpoint's broad `except` turned it into "no
# transaction-time data yet", and the report's busy hours silently fell back to the staffing proxy
# — a test could have asserted the proxy and called it correct. Semantics pinned here, in the one
# home, so no test file has to grow a stub of its own.
def _ts():
    return FakeSupabase({"commcalc.daily_sales_feed": [
        {"org_id": ORG, "trans_id": "T-1", "trans_ts": "2026-10-05T11:30:00-04:00", "voided": None},
        {"org_id": ORG, "trans_id": "T-2", "trans_ts": None, "voided": None},
        {"org_id": ORG, "trans_id": "T-3", "voided": "Y"},                    # column absent entirely
    ]})


def test_not_is_null_keeps_only_the_rows_that_have_a_value():
    rows = (_ts().schema("commcalc").table("daily_sales_feed").select("*").eq("org_id", ORG)
            .not_.is_("trans_ts", "null").execute().data)
    assert [r["trans_id"] for r in rows] == ["T-1"]


def test_not_returns_the_query_so_filters_keep_chaining_after_it():
    q = (_ts().schema("commcalc").table("daily_sales_feed").select("*")
         .not_.is_("trans_ts", "null").eq("org_id", "other-org").limit(5))
    assert q.execute().data == [], "the filter chained AFTER not_ was dropped"


def test_only_the_negated_term_is_inverted():
    rows = (_ts().schema("commcalc").table("daily_sales_feed").select("*")
            .not_.eq("trans_id", "T-1").eq("org_id", ORG).execute().data)
    assert sorted(r["trans_id"] for r in rows) == ["T-2", "T-3"]


def test_a_not_operator_the_double_cannot_read_raises_rather_than_matching_everything():
    # `cs` (contains) is a PostgREST operator nothing in this codebase composes yet. `like` and
    # `ilike` were the example here until 2026-11-29, when the aging report's `ilike` turned out to
    # be a read that works in production and 500s under the double — so they are implemented now,
    # and asserted below rather than used as the stand-in for "not implemented".
    with pytest.raises(NotImplementedError):
        _ts().table("daily_sales_feed").select("*").not_.cs("tags", ["x"])


def test_like_and_ilike_match_the_pattern_and_nothing_else():
    """`asset/router.get_aging` composes `.ilike("category", "%On Inventory%")`; the double used to
    raise AttributeError, which the endpoint surfaced as a 500."""
    q = _ts().schema("commcalc").table("daily_sales_feed").select("*")
    assert sorted(r["trans_id"] for r in q.eq("org_id", ORG).ilike("trans_id", "t-%").execute().data
                  ) == ["T-1", "T-2", "T-3"]
    assert (_ts().schema("commcalc").table("daily_sales_feed").select("*")
            .eq("org_id", ORG).like("trans_id", "t-%").execute().data) == []
    assert [r["trans_id"] for r in _ts().schema("commcalc").table("daily_sales_feed").select("*")
            .eq("org_id", ORG).like("trans_id", "T-1").execute().data] == ["T-1"]


def test_a_like_pattern_treats_only_percent_as_a_wildcard():
    """A glob matcher would read `*` and `?` as wildcards too, which PostgREST does not."""
    rows = (_ts().schema("commcalc").table("daily_sales_feed").select("*")
            .eq("org_id", ORG).like("trans_id", "T-?").execute().data)
    assert rows == []


# ── A CREATE GETS A KEY, because the column it lands in has one ──────────────────────────────────
# Every `id` in this schema carries `default gen_random_uuid()`, and the backend's save paths read
# the new key back out of the insert response to attach children to it (`router.save_commission_plan`
# does exactly that). A double that returned a row with no id would make a create look broken in a
# test and work in production — the direction nobody is looking.
def test_an_inserted_row_with_no_id_is_given_one():
    from tests.fakes.supabase import FakeSupabase
    fake = FakeSupabase()
    written = fake.schema("commcalc").table("commission_plan").insert(
        {"org_id": ORG, "name": "A plan"}).execute().data
    assert written[0]["id"]
    stored = fake.rows("commcalc.commission_plan")
    assert stored[0]["id"] == written[0]["id"]


def test_an_id_the_caller_supplied_is_left_alone():
    from tests.fakes.supabase import FakeSupabase
    fake = FakeSupabase()
    fake.schema("commcalc").table("commission_plan").insert(
        {"id": "chosen-id", "org_id": ORG, "name": "A plan"}).execute()
    assert fake.rows("commcalc.commission_plan")[0]["id"] == "chosen-id"


def test_two_inserts_do_not_collide():
    from tests.fakes.supabase import FakeSupabase
    fake = FakeSupabase()
    t = fake.schema("commcalc").table("commission_plan")
    a = t.insert({"org_id": ORG, "name": "one"}).execute().data[0]["id"]
    b = fake.schema("commcalc").table("commission_plan").insert(
        {"org_id": ORG, "name": "two"}).execute().data[0]["id"]
    assert a != b
