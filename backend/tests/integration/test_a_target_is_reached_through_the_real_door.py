"""Integration (§COMMCALC-124): the goal seek through the REAL endpoint, for MORE THAN ONE TENANT.

The unit proof pins the composition. What only the WIRING can prove, and a unit test over a pure
function cannot:

  · ★ THE DOOR IS SELF-ONLY. The goal endpoint is the simulator's door read backwards, so a caller
    naming another rep must be refused by the SERVER and not by a hidden input. A new question on an
    old door is exactly where an audience gets widened by accident.
  · ★ EACH TENANT'S ROUTES ARE BUILT FROM ITS OWN DECLARATION, and one tenant's items never appear in
    another's answer (OWNER DIRECTIVE 2026-10-30). Two orgs here declare DIFFERENT plans with
    different item labels and different rates; each must get its own, and the cross-read is asserted
    in both directions.
  · ★ A TENANT THAT DECLARES NOTHING IS TOLD SO. Zero is a plausible-looking answer, which is why an
    empty plan must produce a reason and not an empty list.
  · ★ EVERY DOLLAR IN THE REPLY CAME FROM THE PRICING PATH, proved by moving the engine's answer and
    watching the endpoint's figures move with it — the reply cannot be a formula over the rates.
  · ★ THE REPLY CARRIES WHAT THE SCREEN NEEDS to render honestly: the baseline, the gap, the
    per-item measured value, the excluded items with reasons, and the engine-call count.
"""
import pytest

# Two tenants, deliberately unlike each other. Neither id is read as a vocabulary anywhere — they are
# only the keys the fixture answers under.
ORG_A = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"
ORG_B = "f4f1c16e-2acf-4221-854a-c29a605754a7"

# Each tenant's OWN plan, in its OWN words, with its own rates. A route for one may never name an
# item of the other.
PLANS = {
    ORG_A: {"id": "plan-a", "name": "Plan A", "rules": [
        {"id": "a1", "label": "Widget sale", "payout_kind": "flat_per_unit",
         "match_field": "contract_type", "match_value": "WidgetSale", "amount": 20.0,
         "pct": 0.0, "tiered": False, "qualifies": True},
        {"id": "a2", "label": "Gadget sale", "payout_kind": "flat_per_unit",
         "match_field": "contract_type", "match_value": "GadgetSale", "amount": 5.0,
         "pct": 0.0, "tiered": False, "qualifies": True},
    ]},
    ORG_B: {"id": "plan-b", "name": "Plan B", "rules": [
        {"id": "b1", "label": "Sprocket sale", "payout_kind": "flat_per_unit",
         "match_field": "contract_type", "match_value": "SprocketSale", "amount": 50.0,
         "pct": 0.0, "tiered": False, "qualifies": True},
    ]},
    "empty": {"id": "plan-e", "name": "Plan E", "rules": []},
}
RATES = {"a1": 20.0, "a2": 5.0, "b1": 50.0}
PERIOD = "December 2026"
ME = "rep, self"


@pytest.fixture
def wired(monkeypatch):
    """The real endpoint over plans we control, with ONE stand-in for the engine.

    `state['multiplier']` scales what the engine answers, so a test can move the engine and watch
    the endpoint's dollars move — which is how "no formula lives above the engine" is proved through
    the wiring rather than asserted.
    """
    from app.modules.commcalc import pay_simulator as ps
    from app.modules.commcalc import router as R

    state = {"org": ORG_A, "multiplier": 1.0, "engine_calls": 0, "plan_key": None}

    def _require_self(_client, _authorization, requested_rep, period="", requested_org=""):
        # The REAL refusal shape, kept: a caller naming anybody but themselves is a 403.
        if (requested_rep or "").strip() and (requested_rep or "").strip().lower() != ME:
            from fastapi import HTTPException
            raise HTTPException(status_code=403, detail="You can only simulate your own pay.")
        return {"org_id": state["org"], "rep_name": ME, "display_name": "Self Rep",
                "store": "STORE", "market": "MKT", "employee_id": "E1",
                "privileged": False, "impersonated": False}

    def _plan(_client, org_id, *a, **k):
        key = state["plan_key"] or org_id
        return (PLANS.get(key) or PLANS["empty"]), True, None

    def _simulate(_client, _org, _period, _rep, _store, _market, inputs, *, plan=None):
        state["engine_calls"] += 1
        total = 0.0
        for key, v in (inputs or {}).items():
            total += RATES.get(key.split(":")[-1], 0.0) * float((v or {}).get("units") or 0)
        total *= state["multiplier"]
        return {"ok": True, "result": {"this_month_total": round(total, 2),
                                       "total_payout": round(total, 2), "rules": []}}

    monkeypatch.setattr(ps, "require_self", _require_self, raising=True)
    monkeypatch.setattr(ps, "_resolve_my_plan", _plan, raising=True)
    monkeypatch.setattr(ps, "simulate", _simulate, raising=True)
    monkeypatch.setattr(ps, "_carrier_mode", lambda *a, **k: "plan", raising=True)
    monkeypatch.setattr(ps, "current_actuals", lambda *a, **k: {}, raising=True)
    monkeypatch.setattr(ps, "build_multimonth_levers", lambda *a, **k: [], raising=True)
    monkeypatch.setattr(R, "sb", lambda: object(), raising=False)
    return state


def _goal(client, target, *, org=ORG_A, rep="", period=PERIOD):
    return client.post("/api/v1/commcalc/pay-simulator/goal",
                       params={"org_id": org},
                       json={"period": period, "target": target, "rep": rep})


# ══ ★ the door is self-only ════════════════════════════════════════════════════════════════════
def test_naming_another_rep_is_refused_by_the_server(api_client, wired):
    r = _goal(api_client, 500.0, rep="somebody, else")
    assert r.status_code == 403, r.text
    assert "own" in r.text.lower()


def test_the_caller_s_own_question_is_answered(api_client, wired):
    r = _goal(api_client, 500.0)
    assert r.status_code == 200, r.text
    assert r.json()["ok"] is True


# ══ ★ each tenant's routes are its own, in both directions ═════════════════════════════════════
@pytest.mark.parametrize("org,mine,theirs", [
    (ORG_A, {"Widget sale", "Gadget sale"}, {"Sprocket sale"}),
    (ORG_B, {"Sprocket sale"}, {"Widget sale", "Gadget sale"}),
])
def test_a_tenant_sees_only_its_own_declared_items(api_client, wired, org, mine, theirs):
    wired["org"] = org
    r = _goal(api_client, 1000.0, org=org)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True
    labels = {i["label"] for rt in body["routes"] for i in rt["items"]}
    assert labels, "a reachable target must name at least one item"
    assert labels <= mine, f"{org} was offered items it never declared: {labels - mine}"
    assert not (labels & theirs), "another tenant's vocabulary leaked into this answer"
    # the measured values are this tenant's too
    assert {u["label"] for u in body["unit_values"]} <= mine


# ══ ★ nothing declared means nothing identified ════════════════════════════════════════════════
def test_a_tenant_with_no_declared_items_is_told_so(api_client, wired):
    wired["plan_key"] = "empty"
    r = _goal(api_client, 1000.0)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is False
    assert body["routes"] == []
    assert body["reason"], "an empty answer with no reason reads as 'you are already there'"
    assert not body.get("reached")


# ══ ★ the dollars are the engine's — move it and they move ═════════════════════════════════════
def test_moving_the_engine_moves_every_figure_in_the_reply(api_client, wired):
    first = _goal(api_client, 400.0).json()
    assert first["ok"] is True
    base_units = {u["key"]: u["unit_value"] for u in first["unit_values"]}
    wired["multiplier"] = 3.0
    second = _goal(api_client, 400.0).json()
    now_units = {u["key"]: u["unit_value"] for u in second["unit_values"]}
    assert now_units, "the second run produced no measured values"
    for k, v in base_units.items():
        if v > 0:
            assert now_units[k] == pytest.approx(v * 3.0), \
                "a unit value did not follow the engine — something above it is pricing"
    # and the route needs a THIRD of the sales once each one pays three times as much
    a1 = [i for rt in first["routes"] for i in rt["items"] if i["key"] == "rule:a1"]
    a2 = [i for rt in second["routes"] for i in rt["items"] if i["key"] == "rule:a1"]
    if a1 and a2:
        assert a2[0]["extra_units"] < a1[0]["extra_units"]


# ══ ★ the reply carries what the screen needs ══════════════════════════════════════════════════
def test_the_reply_carries_the_baseline_the_gap_and_the_engine_cost(api_client, wired):
    body = _goal(api_client, 400.0).json()
    for key in ("baseline", "gap", "target", "routes", "unit_values", "excluded",
                "engine_calls", "probe_budget", "period", "plan"):
        assert key in body, f"the screen cannot render honestly without {key}"
    assert body["engine_calls"] >= 1
    assert body["engine_calls"] <= body["max_engine_calls"]
    for rt in body["routes"]:
        assert set(("pay", "reaches", "shortfall", "items", "why", "title")) <= set(rt)
        # SHORT IS SAID: reaches and shortfall can never both claim success
        assert (rt["shortfall"] == 0) == bool(rt["reaches"])


def test_a_target_of_zero_is_refused_with_a_reason(api_client, wired):
    body = _goal(api_client, 0).json()
    assert body["ok"] is False
    assert body["reason"]
    assert body["routes"] == []


def test_a_target_already_met_is_said_rather_than_routed(api_client, wired):
    # Seed the rep with real figures so the baseline is above the target.
    from app.modules.commcalc import pay_simulator as ps
    import app.modules.commcalc.pay_simulator as _ps
    _ps.current_actuals = lambda *a, **k: {"rule:a1": {"units": 10, "amount": 0.0,
                                                       "month_total": 0.0, "payout": 200.0,
                                                       "from_actuals": True}}
    try:
        body = _goal(api_client, 50.0).json()
        assert body["already_there"] is True
        assert body["baseline"] == pytest.approx(200.0)
        assert body["reached"] is True
    finally:
        _ps.current_actuals = ps.current_actuals
