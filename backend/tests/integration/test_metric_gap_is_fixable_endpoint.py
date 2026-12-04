"""Integration: the metric-definition warning carries its own fix, through the REAL app (§COMMCALC-99).

Real routing, real middleware, the real endpoint bodies — over the in-memory database double, with
conftest blocking every outbound socket. There is no staging Supabase, so "integration" here means
the app, not a real database (docs/TESTING.md).

WHAT ONLY THE APP CAN PROVE. `harness_metric_gap_fixable.py` proves the pure pieces: the verdict is
one home, a measured word carries its count, an unmeasurable bucket proposes nothing, the two
readings of "matched" may not disagree. Every one of the things below is a way this could be live and
still useless:

  * `GET /commcalc/exec-mtd/{period}` must actually SERVE the fix with the warning. The measurement
    existed for months inside the onboarding wizard and was reachable only with a file key — a
    recurring report cannot be repaired through a first-time door, so a payload that carries the
    warning without the fix is the defect the owner reported.
  * `PUT /commcalc/exec-metric-config` must accept and PERSIST `applicable`. The column has existed
    since migration 963 with no writer and no UI: "this tenant has no such line" could be said only
    in SQL, which is why the tenant that reported this had exactly one reachable answer and it was
    the wrong one. A registry its callers cannot write is not a fix (CLAUDE.md §19.18).
  * applying the served proposal must CLOSE the gap and make the column count — a button whose write
    the report does not then read is a button that lies.
  * answering "we have no bill payment" must silence the WARNING without hiding a line that does
    arrive later, which is the one thing the flag must never do.

MULTI-TENANT (project rule 2026-10-30): asserted for FOUR orgs, each with its own feed shape, and
every assertion is made per tenant rather than on the house org alone.
  * RETAIL  — bill payments present, spelled in its own words. Word-fixable.
  * SHEET   — a carrier price-sheet export: ONE department, and not one bill-payment or
    activation-fee word in any column. Measured live 2026-12-04 on the tenant that reported this:
    57,153 lines over 23 months, same shape. NOTHING here is word-fixable, which is the whole point.
  * SHARER  — uses the SAME store code and the SAME period as RETAIL, so only the org scope separates
    them: a dropped `.eq("org_id", …)` fails these tests instead of hiding behind another filter.
  * QUIET   — no sales rows at all. An empty month is not a broken definition and must raise no
    warning and offer no fix.
"""
import pytest

PERIOD = "November 2026"
MTD = f"/api/v1/commcalc/exec-mtd/{PERIOD.replace(' ', '%20')}"
CFG = "/api/v1/commcalc/exec-metric-config"

RETAIL = "00000000-0000-0000-0000-000000000001"      # the house org
SHEET = "00000000-0000-0000-0000-0000000000c1"
SHARER = "00000000-0000-0000-0000-0000000000c2"
QUIET = "00000000-0000-0000-0000-0000000000c3"
ORGS = (RETAIL, SHEET, SHARER, QUIET)

#: RETAIL and SHARER deliberately share a store code: store codes are not globally unique, and a test
#: where every tenant owns a distinct one proves nothing about org scoping.
STORE = {RETAIL: "7710", SHEET: "VZ-01", SHARER: "7710", QUIET: "Q-1"}
WHO = {RETAIL: "Hajra", SHEET: "Imran", SHARER: "Bo", QUIET: "Ana"}

#: (department, category, product name, how many lines) per tenant. Recognisably different counts, so a
#: leak reads as the wrong NUMBER as well as the wrong tenant.
LINES = {
    RETAIL: [("bill payments", "boost rtr", "monthly refill 25", 6),
             ("bill payments", "xfinity refill", "xfinity bill pay", 3),
             ("iphone - xp", "apple", "iphone 15 128gb", 4)],
    SHEET: [("activations (price sheet)",
             ">> activations (price sheet) >> verizon wireless >> rate plans", "unlimited plus", 8),
            ("activations (price sheet)",
             ">> activations (price sheet) >> verizon wireless >> vz kickers", "vz kicker", 5)],
    #: the same concept as RETAIL's, spelled a third way, in half the volume. The other lines are not
    #: padding: a word naming ≥80% of a month's lines is a DEPARTMENT word rather than a type, and the
    #: suggester refuses to propose one (line_class.BROAD_RATIO). A fixture where one concept is the
    #: whole month would therefore test the refusal, not the proposal.
    SHARER: [("walk in payments", "carrier top up", "top up 40", 11),
             ("iphone - xp", "apple", "iphone 14", 2),
             ("acc", "phone cases", "clear case", 6)],
    QUIET: [],
}


def _sale(org, dept, cat, pdesc, i):
    return {"org_id": org, "id": f"{org[-2:]}-{dept[:3]}-{i}", "period": PERIOD,
            "store": STORE[org], "store_code": STORE[org], "salesperson": WHO[org],
            "trans_date": "2026-11-12", "trans_id": f"T{org[-2:]}{i}",
            "department": dept, "category": cat, "product_desc": pdesc,
            "quantity": 1, "ext_price": 25.0}


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    from app.modules.commcalc import router as commcalc_router
    for attr in ("get_supabase", "sb"):
        monkeypatch.setattr(f"{commcalc_router.__name__}.{attr}", lambda: fake_supabase, raising=False)
    fake_supabase.seed("commcalc.raw_sales", [
        _sale(org, d, c, p, i)
        for org in ORGS for d, c, p, n in LINES[org] for i in range(n)])
    fake_supabase.seed("commcalc.store_mapping", [
        {"org_id": org, "store_code": STORE[org], "store_address": STORE[org],
         "market": "M1", "is_active": True} for org in ORGS])
    #: NOT ONE exec_metric_config row is seeded for any tenant. That is the reported situation: the
    #: buckets fall through to the built-in default, which is one carrier's spelling by history.
    return fake_supabase


def mtd(api_client, org, period=PERIOD):
    r = api_client.get(f"/api/v1/commcalc/exec-mtd/{period}", params={"org_id": org, "today": "2026-11-30"})
    assert r.status_code == 200, r.text
    return r.json()


def gap(body, bucket):
    return next((g for g in (body.get("metric_coverage") or {}).get("gaps") or []
                 if g["bucket"] == bucket), None)


# ═════ the report SERVES the fix beside the warning ═══════════════════════════════════════════════

def test_the_warning_arrives_with_a_fix_for_every_gap(wired, api_client):
    for org in (RETAIL, SHEET, SHARER):
        body = mtd(api_client, org)
        gaps = (body.get("metric_coverage") or {}).get("gaps") or []
        assert gaps, f"{org}: the built-in default matches nothing here, so a gap is expected"
        for g in gaps:
            assert g.get("fix", {}).get("kind") in ("tokens", "declare_absent", "disagreement"), \
                f"{org}/{g['bucket']}: a warning with no fix is the message the owner called meaningless"


def test_a_tenant_whose_own_words_exist_is_offered_its_own_words(wired, api_client):
    for org, word in ((RETAIL, "refill"), (SHARER, "top up")):
        g = gap(mtd(api_client, org), "bill_payment")
        assert g["fix"]["kind"] == "tokens", f"{org}: these lines ARE here, spelled differently"
        tokens = {c["token"] for c in g["fix"]["candidates"]}
        assert word in tokens, f"{org}: expected its own word {word!r}, got {sorted(tokens)}"
        assert all(c["lines"] > 0 for c in g["fix"]["candidates"]), "each word carries its line count"
        assert g["fix"]["preview"], "and the proposal carries what it would count, before saving"


def test_no_tenants_words_are_offered_to_another_tenant(wired, api_client):
    retail = {c["token"] for c in gap(mtd(api_client, RETAIL), "bill_payment")["fix"]["candidates"]}
    sharer = {c["token"] for c in gap(mtd(api_client, SHARER), "bill_payment")["fix"]["candidates"]}
    sheet = gap(mtd(api_client, SHEET), "bill_payment")["fix"]["candidates"]
    assert "refill" in retail and "refill" not in sharer, \
        "two tenants on the same store code must not be offered each other's spelling"
    assert "top up" in sharer and "top up" not in retail
    assert sheet == [], "and the tenant with no such line is offered nobody's words at all"


def test_the_price_sheet_tenant_is_told_no_token_can_be_right(wired, api_client):
    body = mtd(api_client, SHEET)
    for bucket in ("bill_payment", "activation_fee"):
        g = gap(body, bucket)
        assert g is not None and g["fix"]["kind"] == "declare_absent", \
            f"{bucket}: no word for it occurs anywhere in this tenant's data"
        assert g["fix"]["proposal"] is None, "nothing is proposed that would count nothing"
    absent = set((body["metric_coverage"] or {}).get("absent") or [])
    assert {"bill_payment", "activation_fee"} <= absent


def test_an_empty_month_raises_no_warning_and_offers_no_fix(wired, api_client):
    cov = mtd(api_client, QUIET).get("metric_coverage") or {}
    assert (cov.get("gaps") or []) == [], "an empty month is not a broken definition"


# ═════ answer (a): applying the served words closes the gap and the column counts ═════════════════

def test_applying_the_served_proposal_makes_the_column_count(wired, api_client):
    before = mtd(api_client, RETAIL)
    g = gap(before, "bill_payment")
    preview = g["fix"]["preview"]
    r = api_client.put(CFG, params={"org_id": RETAIL},
                       json={"bucket": "bill_payment", "rules": g["fix"]["proposal"], "basis": "count"})
    assert r.status_code == 200 and r.json().get("ok") is True, r.text
    after = mtd(api_client, RETAIL)
    assert gap(after, "bill_payment") is None, "the gap the button was offered for is closed"
    assert (after["metric_coverage"]["matched"] or {})["bill_payment"] == preview, \
        "and the report counts exactly what the preview promised — one predicate, not two estimates"


def test_applying_one_tenants_words_moves_nothing_for_the_tenant_sharing_its_store_code(wired, api_client):
    g = gap(mtd(api_client, RETAIL), "bill_payment")
    api_client.put(CFG, params={"org_id": RETAIL},
                   json={"bucket": "bill_payment", "rules": g["fix"]["proposal"], "basis": "count"})
    other = gap(mtd(api_client, SHARER), "bill_payment")
    assert other is not None and other["fix"]["kind"] == "tokens", \
        "the other tenant's gap is untouched — a definition is per org, and they share a store code"
    assert other["source"] == "default", "and it is still reading the built-in default, not a neighbour's row"


def test_the_saved_words_are_reported_as_this_tenants_own_choice(wired, api_client):
    g = gap(mtd(api_client, RETAIL), "bill_payment")
    api_client.put(CFG, params={"org_id": RETAIL},
                   json={"bucket": "bill_payment", "rules": g["fix"]["proposal"], "basis": "count"})
    cfg = api_client.get(CFG, params={"org_id": RETAIL}).json()["config"]
    assert cfg["bill_payment"]["source"] == "tenant", \
        "an inherited preset or a built-in default must never read as a choice the tenant made"


# ═════ answer (b): 'we have no such line' — reachable at last ═════════════════════════════════════

def test_marking_a_bucket_not_applicable_is_accepted_and_persisted(wired, api_client):
    r = api_client.put(CFG, params={"org_id": SHEET},
                       json={"bucket": "bill_payment", "rules": {}, "basis": "count", "applicable": False})
    assert r.status_code == 200, r.text
    assert r.json().get("ok") is True and r.json().get("applicable") is False, r.text
    cfg = api_client.get(CFG, params={"org_id": SHEET}).json()["config"]
    assert cfg["bill_payment"]["applicable"] is False, \
        "the flag mig 963 added had no writer at all — this is the answer that was unreachable"


def test_marking_it_not_applicable_silences_the_warning(wired, api_client):
    assert gap(mtd(api_client, SHEET), "bill_payment") is not None
    api_client.put(CFG, params={"org_id": SHEET},
                   json={"bucket": "bill_payment", "rules": {}, "basis": "count", "applicable": False})
    body = mtd(api_client, SHEET)
    assert gap(body, "bill_payment") is None, "a warning that fires every month for a correct 0 is unread"
    assert "bill_payment" in (body["metric_coverage"].get("not_applicable") or []), \
        "and it is reported as a DECLARED absence, not as a 0 nobody can explain"
    assert gap(body, "activation_fee") is not None, \
        "one answer answers one bucket — the other gap still stands"


def test_the_flag_never_hides_a_line_that_does_arrive(wired, api_client):
    api_client.put(CFG, params={"org_id": RETAIL},
                   json={"bucket": "bill_payment",
                         "rules": {"department": ["bill payments"]}, "basis": "count", "applicable": False})
    body = mtd(api_client, RETAIL)
    assert gap(body, "bill_payment") is None, "the banner is silenced"
    assert (body["metric_coverage"]["matched"] or {})["bill_payment"] == 9, \
        "but the 9 lines are STILL counted — a flag that hid real money is worse than the banner"


def test_saving_words_later_does_not_quietly_re_declare_the_bucket(wired, api_client):
    api_client.put(CFG, params={"org_id": SHEET},
                   json={"bucket": "bill_payment", "rules": {}, "basis": "count", "applicable": False})
    r = api_client.put(CFG, params={"org_id": SHEET},
                       json={"bucket": "bill_payment", "rules": {"department_contains": ["payment"]},
                             "basis": "count"})
    assert r.status_code == 200, r.text
    cfg = api_client.get(CFG, params={"org_id": SHEET}).json()["config"]
    assert cfg["bill_payment"]["applicable"] is False, \
        "a write that said nothing about applicability must not flip an answer the tenant gave"


def test_a_bucket_can_be_declared_applicable_again(wired, api_client):
    api_client.put(CFG, params={"org_id": SHEET},
                   json={"bucket": "bill_payment", "rules": {}, "basis": "count", "applicable": False})
    api_client.put(CFG, params={"org_id": SHEET},
                   json={"bucket": "bill_payment", "rules": {}, "basis": "count", "applicable": True})
    assert gap(mtd(api_client, SHEET), "bill_payment") is not None, \
        "an answer given by mistake must be revocable from the same place"


def test_one_tenants_declared_absence_does_not_silence_another(wired, api_client):
    api_client.put(CFG, params={"org_id": SHEET},
                   json={"bucket": "bill_payment", "rules": {}, "basis": "count", "applicable": False})
    for org in (RETAIL, SHARER):
        assert gap(mtd(api_client, org), "bill_payment") is not None, \
            f"{org}: another tenant's declaration must never answer this tenant's question"


def test_an_unknown_bucket_is_still_refused(wired, api_client):
    r = api_client.put(CFG, params={"org_id": RETAIL},
                       json={"bucket": "made_up", "rules": {}, "applicable": False})
    assert r.status_code == 400, "the bucket allow-list is unchanged by the new field"
