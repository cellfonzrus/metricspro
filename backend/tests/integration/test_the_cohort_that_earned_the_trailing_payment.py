"""Integration: the Commission Received report ties every trailing payment back to the ACTIVATION
MONTH that earned it, with the EXPECTED figure beside the RECEIVED one (index §COMMCALC-140).

OWNER, 2026-12-22, reading the per-store report: *"i need to see in teh m2-m6 columns the amount of
money paid for the activations done in the previous months, for a given store, the actiuvaiton done
in january are m1 and the commisison recd for the same nunmber in feb is m2 and so forth"*.

WHY A UNIT PROOF IS NOT ENOUGH. Every fact this view needs already existed and was already correct —
the rung convention, the store identity, the declared ladder, the list-MRC conversion. What was
missing was a surface that ASKED. A defect that lives in the wiring has to be asserted on what the
ENDPOINT answers, so every assertion below goes through real routing, the real middleware and the
real handler body over the in-memory database double.

MULTI-TENANT (directive 2026-10-30) — FOUR tenants, each measured against its OWN declaration, and
every tenant's feed carrying rows a LEAK would show up in as money rather than as an absence:
  • CASH  — trailing rungs on the cash feed, first month on the sheet, and a DECLARED ladder
            (M2–M6 at 75% of list, net basis grossed up). Production's MA-fed tenant's shape.
  • SHEET — every rung on the sheet, and a DIFFERENT declared ladder (M1–M3 at 40%, LIST basis).
            Its expected figures must come out of its own contract, never the cash tenant's.
  • WORDS — its own spiff vocabulary and NO declared ladder at all: received money, expected blank,
            and the payload says why.
  • MUTE  — has declared no spiff vocabulary, so it identifies no month spiff and shows no cohort.
"""
import pytest

PATH = "/api/v1/commcalc/commission-received-cohort"
BREAKOUT = "/api/v1/commcalc/commission-received-breakout"
PERIOD = "October 2026"

CASH = "00000000-0000-0000-0000-0000000000e5"
SHEET = "00000000-0000-0000-0000-0000000000f6"
WORDS = "00000000-0000-0000-0000-000000000a07"
MUTE = "00000000-0000-0000-0000-000000000b18"

CASH_FAMILIES = ["PostPaid Additional Spiff", "Retroactive Postpaid Spiff"]
WORDS_FAMILIES = ["Loyalty Bonus Payout"]

STORE = {CASH: ("2414 W Cermak Rd", "170075", "Chicago"),
         SHEET: ("103 Fulton Ave", "170082", "LI"),
         WORDS: ("2723 Ave U Brooklyn", "170090", "NY"),
         MUTE: ("5601 W Belmont Ave", "170099", "Chicago")}

#: What the carrier pays as cash rows, the rung written into the product label.
CASH_RUNGS = ((2, -2060.95), (3, -1953.44), (4, -1802.28), (5, -1294.46), (6, -1136.95))

#: The activation statement. 20 lines a month at a NET monthly price of $45.75, which is exactly
#: $50.00 of LIST once the carrier's own 8.5% bill-pay commission is added back — the gross-up this
#: report must apply and must not apply twice. Σ list for a month = $1,000.00.
ACT_MONTHS = ("2026-08", "2026-09", "2026-10")
ACT_LINES = 20
ACT_NET = 45.75                           # exactly 50.00 x 0.915
ACT_LIST_SUM = 1000.00

#: The two contracts. Nothing like each other, on purpose.
#: CASH declares its window as money the agreement OWES (§COMMCALC-141's `commission_kind`), exactly
#: as production's rungs 1-3 do.
CASH_LADDER = {"first_month": 2, "duration_months": 6, "rate_type": "pct_mrc", "value": 0.75,
               "payout_day_convention": "anniversary", "mrc_gross_up": 0.915,
               "commission_kind": "contractual"}
#: ... and ONE rung of it as incentive funding it may WITHDRAW on five days' written notice — the
#: shape the carrier's own manual declares and the thing this view must not report as owed.
CASH_RUNG_3 = {"rung": 3, "first_month": 3, "duration_months": 3, "rate_type": "pct_mrc",
               "value": 0.75, "payout_day_convention": "anniversary", "mrc_gross_up": 0.915,
               "commission_kind": "spf", "spf_notice_days": 5}
SHEET_LADDER = {"first_month": 1, "duration_months": 3, "rate_type": "pct_mrc", "value": 0.40,
                "payout_day_convention": "month_end", "mrc_gross_up": 0.95}


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    monkeypatch.setattr("app.modules.commcalc.router.get_supabase", lambda: fake_supabase,
                        raising=False)
    from app.core import scope as core_scope
    core_scope.invalidate_market_index()

    mapping, ful, comm, tx, carriers, ladders = [], [], [], [], [], []
    for org, (store, account, market) in STORE.items():
        tag = org[-3:]
        mapping.append({"org_id": org, "id": f"M{tag}", "store_code": f"C{tag}",
                        "store_address": store, "market": market, "is_active": True})
        ful.append({"org_id": org, "id": f"F{tag}", "tspid": account, "business_address": store})
        carriers.append({"org_id": org, "id": f"K{tag}", "name": "Total", "code": "total",
                         "engine_mode": "plan", "is_default": True})
        # THE ACTIVATION STATEMENT — one row per line, each dated and priced, exactly as the feed
        # the lineage registry names for this fact carries them.
        for mi, ym in enumerate(ACT_MONTHS):
            for i in range(ACT_LINES):
                comm.append({"org_id": org, "id": f"A{tag}-{mi}-{i}",
                             "period": PERIOD, "merchant_account_id": account,
                             "tx_date": f"{ym}-1{i % 9}", "mrc_net_discount": ACT_NET,
                             "spiff_m1": -120.0 if i == 0 else 0.0})
        for n, amt in CASH_RUNGS:
            tx.append({"org_id": org, "id": f"T{tag}-{n}", "period": PERIOD, "account_id": account,
                       "order_type": "PostPaid Additional Spiff",
                       "product_name": f"TBV MONTH {n} New Activation SPF",
                       "merchant_discount": 0.0, "retail_cost": amt})
            tx.append({"org_id": org, "id": f"W{tag}-{n}", "period": PERIOD, "account_id": account,
                       "order_type": "Loyalty Bonus Payout",
                       "product_name": f"TBV MONTH {n} Bonus",
                       "merchant_discount": 0.0, "retail_cost": amt})
        tx.append({"org_id": org, "id": f"U{tag}", "period": PERIOD, "account_id": account,
                   "order_type": "PostPaid Additional Spiff", "product_name": "Premium Store Spiff",
                   "merchant_discount": 0.0, "retail_cost": -50.0})

    cfgs = [
        {"org_id": CASH, "id": "G1", "pl_ma_store_attribution": True,
         "pl_ma_month_spiff_source": "daily_tx", "pl_ma_spiff_order_types": CASH_FAMILIES,
         "pl_ma_month_spiff_source_by_rung": {"m1": "commission_sheet"}},
        {"org_id": SHEET, "id": "G2", "pl_ma_store_attribution": True,
         "pl_ma_month_spiff_source": "commission_sheet",
         "pl_ma_spiff_order_types": CASH_FAMILIES},
        {"org_id": WORDS, "id": "G3", "pl_ma_store_attribution": True,
         "pl_ma_month_spiff_source": "daily_tx", "pl_ma_spiff_order_types": WORDS_FAMILIES},
        {"org_id": MUTE, "id": "G4", "pl_ma_store_attribution": True,
         "pl_ma_month_spiff_source": "daily_tx", "pl_ma_spiff_order_types": []},
    ]
    # ONLY two tenants have declared a contract, and the two contracts differ in every field.
    for i, (org, lad) in enumerate(((CASH, CASH_LADDER), (SHEET, SHEET_LADDER),
                                    (CASH, CASH_RUNG_3))):
        ladders.append({"org_id": org, "id": f"L{org[-3:]}-{i}", "carrier_id": None,
                        "component_key": "trailing", "product_key": None, "plan_category": None,
                        "effective_date": "2026-01-01", "notes": "", **lad})

    fake_supabase.seed("commcalc.store_mapping", mapping)
    fake_supabase.seed("commcalc.raw_ma_fulfillment", ful)
    fake_supabase.seed("commcalc.raw_ma_commission", comm)
    fake_supabase.seed("commcalc.raw_ma_daily_tx", tx)
    fake_supabase.seed("commcalc.carrier", carriers)
    fake_supabase.seed("commcalc.commission_org_config", cfgs)
    fake_supabase.seed("commcalc.carrier_expected_comp", ladders)
    return fake_supabase


def _get(api_client, org, path=PATH, **params):
    r = api_client.get(path, params={"period": PERIOD, "months": 1, "org_id": org, **params})
    assert r.status_code == 200, r.text
    return r.json()


def _cell(out, rung, store=None):
    return next((c for c in out["cells"]
                 if c["rung"] == rung and (store is None or c["store"] == store)), None)


def test_the_route_is_registered_at_its_documented_path(app_module):
    from app.core.path_redact import route_templates
    assert PATH in set(route_templates(app_module))


# ── THE OWNER'S ASK ──────────────────────────────────────────────────────────────────────────────
def test_every_trailing_payment_names_the_activation_month_that_earned_it(wired, api_client):
    """THE REGRESSION. Before this view the M2..M6 columns named no month at all."""
    out = _get(wired_client := api_client, CASH)
    assert {c["rung"]: c["activation_month"] for c in out["cells"] if c["rung"].isdigit()} == {
        "1": "2026-10",          # the first month, which arrives in the activation month itself
        "2": "2026-09", "3": "2026-08", "4": "2026-07", "5": "2026-06", "6": "2026-05"}
    assert wired_client is api_client


def test_the_received_side_is_the_reports_own_money_to_the_cent(wired, api_client):
    """It re-partitions; it does not re-derive. Σ(cohort cells) must equal the per-store rung cells
    the Commission Received report already shows, which the payload asserts for itself."""
    out = _get(api_client, CASH)
    assert out["ties"]["ok"] is True, out["ties"]
    axis = _get(api_client, CASH, path=BREAKOUT, by_store=1)["stores"]["commission"]
    shown = round(sum(v for r in axis["rows"] for m in r["months"].values()
                      for v in m["ladder"].values()), 2)
    assert out["ties"]["shown"] == shown


def test_the_expected_figure_comes_from_this_companys_own_contract(wired, api_client):
    """M3 of October is the AUGUST cohort: 20 lines at $50 list = $1,000, at the declared 75%
    = $750.00. The $45.7725 the statement states is NET and must be grossed up exactly once."""
    cell = _cell(_get(api_client, CASH), "3")
    assert cell["activation_month"] == "2026-08"
    assert cell["cohort_lines"] == ACT_LINES
    assert cell["cohort_list_mrc"] == ACT_LIST_SUM
    assert cell["expected"] == 750.00
    assert cell["realisation"] == round(cell["received"] / 750.00 * 100, 1)


def test_a_rung_outside_the_declared_ladder_is_unknown_and_says_so(wired, api_client):
    """This tenant declares M2–M6. Its first month is real money on the sheet and has NO declared
    rate, so M1's expectation is blank with a reason — never 0.00."""
    out = _get(api_client, CASH)
    m1 = _cell(out, "1")
    assert m1 is not None and m1["received"] > 0
    assert m1["expected"] is None
    assert m1["why"] == "no_schedule_declared"
    assert "own contract" in out["why_text"][m1["why"]]


# ── EVERY TENANT ANSWERS FROM ITS OWN DECLARATION ───────────────────────────────────────────────
def test_the_sheet_tenant_is_priced_by_its_own_different_contract(wired, api_client):
    """M1–M3 at 40%, and its own declared gross-up is 0.95 rather than 0.915 — so its list price is
    $48.16 a line, $963.20 for the cohort, and its expectation is $385.28. BOTH of the cash tenant's
    numbers would be visible as money if either leaked: its 0.915 would give $400.00 and its 75%
    would give $722.40."""
    out = _get(api_client, SHEET)
    m1 = _cell(out, "1")
    assert m1 is not None
    assert m1["cohort_list_mrc"] == 963.20
    assert m1["expected"] == 385.28
    assert m1["expected"] not in (400.00, 722.40, 750.00)


def test_one_tenants_schedule_never_reaches_another(wired, api_client):
    """WORDS has declared no contract at all. It has received money and must say that the expected
    side is undeclared — never borrow the neighbour's 75%."""
    out = _get(api_client, WORDS)
    assert out["declaration"]["declared"] is False
    assert out["totals"]["received"] > 0
    assert out["totals"]["expected"] is None and out["totals"]["realisation"] is None
    assert all(c["expected"] is None for c in out["cells"])
    assert "own contract" in (out["declaration"]["note"] or "")
    # AND the honest reason the price could not be recovered either: this feed states a NET monthly
    # price and nothing is declared to gross it back up, which the registry has words for.
    assert any("already taken out" in n for n in out["notes"]), out["notes"]


def test_a_tenant_with_no_declared_vocabulary_identifies_no_cohort(wired, api_client):
    out = _get(api_client, MUTE)
    assert [c for c in out["cells"] if c["rung"].isdigit()] == []


def test_each_tenant_answers_for_its_own_store_only(wired, api_client):
    for org, (store, _acct, _mkt) in STORE.items():
        out = _get(api_client, org)
        others = {s for o, (s, _a, _m) in STORE.items() if o != org}
        assert not ({c["store"] for c in out["cells"]} & others), (org, out["cells"])


# ── THE LIMITS ARE ON THE PAYLOAD, IN WORDS, NAMING THE CELLS ───────────────────────────────────
def test_a_cohort_older_than_the_statement_cannot_be_completed(wired, api_client):
    """The statement starts 2026-08, so October's M4, M5 and M6 sit on cohorts that are not in the
    data. Their payments are shown; their expectation is refused and the limit names them."""
    out = _get(api_client, CASH)
    assert out["first_activation_month"] == "2026-08"
    for rung in ("4", "5", "6"):
        c = _cell(out, rung)
        assert c["expected"] is None
        assert c["why"] == "before_the_activation_statement"
    lim = {l["limit"]: l for l in out["limits"]}
    assert lim["before_the_activation_statement"]["cells"] == 3
    assert lim["before_the_activation_statement"]["months"] == ["2026-05", "2026-06", "2026-07"]


def test_the_statements_first_month_is_flagged_as_part_loaded(wired, api_client):
    lim = {l["limit"]: l for l in _get(api_client, CASH)["limits"]}
    assert lim["activation_statement_first_month"]["months"] == ["2026-08"]
    assert "part-loaded" in lim["activation_statement_first_month"]["note"]


def test_the_payment_cannot_be_matched_to_a_line_and_the_payload_says_so(wired, api_client):
    assert "different order numbers" in _get(api_client, CASH)["line_match_note"]


def test_a_payment_naming_no_month_belongs_to_no_cohort(wired, api_client):
    out = _get(api_client, CASH)
    un = [c for c in out["cells"] if not c["rung"].isdigit()]
    assert un and un[0]["activation_month"] is None
    assert un[0]["received"] == 50.0
    assert un[0]["why"] == "the_rung_names_no_month"


# ── THE FILTERS ARE THE REPORT'S OWN ────────────────────────────────────────────────────────────
def test_a_store_pick_selects_the_cohort_view_too(wired, api_client):
    out = _get(api_client, CASH, store=STORE[CASH][0])
    assert out["filtered"] is True
    assert out["totals"]["received"] > 0
    assert {c["store"] for c in out["cells"]} == {STORE[CASH][0]}


def test_a_pick_that_binds_no_declared_store_shows_no_cohort_and_names_itself(wired, api_client):
    out = _get(api_client, CASH, store="9999 Nowhere")
    assert out["cells"] == []
    assert out["store_picks"]["unbound"] == ["9999 Nowhere"]


def test_a_market_filter_selects(wired, api_client):
    out = _get(api_client, CASH, market=STORE[CASH][2].upper())
    assert out["totals"]["received"] > 0
    out_other = _get(api_client, CASH, market="NOWHERE")
    assert out_other["cells"] == []


# ── BOTH SHAPES, ONE FOLD ───────────────────────────────────────────────────────────────────────
def test_the_two_shapes_carry_the_same_money(wired, api_client):
    out = _get(api_client, CASH)
    assert round(sum(r["received"] for r in out["cohort_rows"]), 2) == out["totals"]["received"]
    assert round(sum(r["received"] for r in out["payment_rows"]), 2) == out["totals"]["received"]


def test_the_rung_columns_come_from_the_data(wired, api_client):
    out = _get(api_client, CASH)
    assert [r for r in out["rungs"] if r.isdigit()] == ["1", "2", "3", "4", "5", "6"]


def test_nothing_here_moves_the_report_it_reads(wired, api_client):
    """The breakout must answer byte-identically whether or not the cohort view has been asked for —
    this view adds no money and writes nothing."""
    before = _get(api_client, CASH, path=BREAKOUT, by_store=1)
    _get(api_client, CASH)
    after = _get(api_client, CASH, path=BREAKOUT, by_store=1)
    assert before["groups"] == after["groups"]
    assert before["stores"] == after["stores"]


# ── HOW MUCH OF THE EXPECTED FIGURE THE CARRIER MAY SIMPLY STOP PAYING (§COMMCALC-141) ───────────
def test_the_expected_figure_says_how_much_of_itself_is_owed(wired, api_client):
    """THE DEFECT: one 'expected' figure mixed money the agreement obliges the carrier to pay with
    money it may withdraw on notice. Measured live 1 Nov-18 Dec 2026 on the tenant with a trailing
    ladder: $65,743.68 contractual against $70,955.74 of incentive funding."""
    out = _get(api_client, CASH)
    t = out["totals"]
    assert t["contractual_total"] == 750.00          # M2, the September cohort — owed
    assert t["withdrawable_total"] == 750.00         # M3, the August cohort — withdrawable
    assert t["unstated_total"] == 0.0
    assert t["expected"] == 1500.00
    assert t["withdrawable_share"] == 50.0
    assert round(t["contractual_total"] + t["withdrawable_total"]
                 + t["unstated_total"], 2) == t["expected"]


def test_each_cell_names_the_promise_its_figure_rests_on(wired, api_client):
    out = _get(api_client, CASH)
    owed, withdrawable = _cell(out, "2"), _cell(out, "3")
    assert owed["contractual"] == 750.00 and owed["withdrawable"] == 0.0
    assert owed["kinds"] == ["contractual"]
    assert withdrawable["withdrawable"] == 750.00 and withdrawable["contractual"] == 0.0
    assert withdrawable["kinds"] == ["withdrawable"]


def test_the_notice_the_carrier_must_give_is_named_in_plain_words(wired, api_client):
    """The owner reads this report, so it says what the money IS — withdrawable on five days'
    written notice — and the five is the DECLARATION'S, not the code's."""
    out = _get(api_client, CASH)
    assert out["withdrawable_notice_days"] == 5
    assert "5 days' written notice" in out["withdrawable_note"]
    assert "spf" not in out["withdrawable_note"].lower()


def test_a_rung_whose_promise_nobody_stated_is_counted_as_neither(wired, api_client):
    """SHEET declares a rate and says nothing about whether it is owed — a THIRD state, never a
    default (§STOREOPS-22). Its expectation is real and is reported apart from both sides."""
    out = _get(api_client, SHEET)
    t = out["totals"]
    assert t["expected"] and t["unstated_total"] == t["expected"]
    assert t["contractual_total"] == 0.0 and t["withdrawable_total"] == 0.0
    assert out["unstated_kind_note"] and "nobody has stated" in out["unstated_kind_note"]
    assert out["withdrawable_note"] is None
    assert _cell(out, "1")["kinds"] == ["unstated"]


def test_a_tenant_with_no_declaration_reads_not_declared_rather_than_zero(wired, api_client):
    """WORDS has declared nothing, and the HOUSE org declares no such ladder either: a blank split,
    never '$0.00 owed', which would be a statement about a contract nobody has made."""
    out = _get(api_client, WORDS)
    t = out["totals"]
    assert t["contractual_total"] is None and t["withdrawable_total"] is None
    assert t["unstated_total"] is None and t["withdrawable_share"] is None
    assert out["withdrawable_note"] is None and out["unstated_kind_note"] is None
    assert all(c["contractual"] is None and c["withdrawable"] is None for c in out["cells"])


def test_the_mute_tenant_has_no_cohort_and_so_no_promise(wired, api_client):
    out = _get(api_client, MUTE)
    assert [c for c in out["cells"] if c["rung"].isdigit()] == []
    assert out["totals"]["withdrawable_total"] is None


def test_one_tenants_promise_never_reaches_another(wired, api_client):
    """CASH's withdrawable rung and its five days must not colour SHEET's figures, and SHEET's
    silence must not erase CASH's split."""
    cash, sheet = _get(api_client, CASH), _get(api_client, SHEET)
    assert cash["withdrawable_notice_days"] == 5
    assert sheet["withdrawable_notice_days"] is None
    assert sheet["totals"]["withdrawable_total"] == 0.0


def test_the_declaration_block_carries_the_rung_and_the_promise(wired, api_client):
    """The screen is told which rows declared what, with each kind's wording SERVED rather than
    typed into the browser."""
    lads = _get(api_client, CASH)["declaration"]["ladders"]
    spf = next(l for l in lads if l["commission_kind"] == "spf")
    assert spf["rung"] == 3 and spf["spf_notice_days"] == 5 and spf["withdrawable"] is True
    owed = next(l for l in lads if l["commission_kind"] == "contractual")
    assert owed["withdrawable"] is False and owed["commission_kind_label"]


def test_the_split_travels_onto_both_row_shapes(wired, api_client):
    out = _get(api_client, CASH)
    for shape in ("cohort_rows", "payment_rows"):
        assert round(sum(r["contractual"] or 0 for r in out[shape]), 2) == 750.00, shape
        assert round(sum(r["withdrawable"] or 0 for r in out[shape]), 2) == 750.00, shape


def test_the_received_side_is_untouched_by_the_split(wired, api_client):
    """A promise is a statement about the EXPECTED side only; not one cent of received money moves."""
    out = _get(api_client, CASH)
    assert out["ties"]["ok"] is True, out["ties"]
