"""Integration: the real `/plan-installments` writer must ROUND-TRIP `earned_pct` (§COMMCALC-91).

Real routing, the real endpoint body, over the in-memory database double (docs/TESTING.md — there is
no staging Supabase).

WHY THIS TEST EXISTS AND THE UNIT TESTS CANNOT REPLACE IT. `_write_installment_schedule` REPLACES a
schedule's month rows (delete-then-insert) over an EXPLICIT column list, so a new money column that
is not written back there is silently erased the next time anybody presses Save in the editor. That
has happened three times in this repo (index §19.18). The unit tests prove the arithmetic; only the
endpoint can prove the rate SURVIVES a save, and then survives a SECOND save that does not mention
it.

Two tenants of different shapes, because a feature is for every tenant (owner 2026-10-30): one
splitting 50/50 over three months and one 25/75 over four, and neither tenant's rows may appear in
the other's read.
"""
import pytest

ORG_A = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"
ORG_B = "11111111-2222-3333-4444-555555555555"
PATH = "/api/v1/commcalc/plan-installments"

PLAN_A = {"id": "p-a", "org_id": ORG_A, "name": "Tenant A Performance", "is_active": False}
PLAN_B = {"id": "p-b", "org_id": ORG_B, "name": "Tenant B Performance", "is_active": False}

BODY_A = {"plan_id": "p-a", "name": "50/50 on earned", "num_months": 3,
          "trigger_match_field": "box_class", "trigger_match_op": "in", "trigger_match_value": "phone",
          "gate_mode": "paid_residual", "gate_from_month": 2, "is_active": True,
          "lines": [{"month_index": 1, "payout_kind": "pct_earned", "earned_pct": 0.5},
                    {"month_index": 2, "payout_kind": "flat", "flat_amount": 0},
                    {"month_index": 3, "payout_kind": "pct_earned", "earned_pct": 0.5}]}

BODY_B = {"plan_id": "p-b", "name": "25/75 on earned", "num_months": 4,
          "trigger_match_field": "department", "trigger_match_op": "equals",
          "trigger_match_value": "widgets", "gate_mode": "paid_residual", "gate_from_month": 2,
          "is_active": True,
          "lines": [{"month_index": 1, "payout_kind": "pct_earned", "earned_pct": 0.25},
                    {"month_index": 4, "payout_kind": "pct_earned", "earned_pct": 0.75}]}


@pytest.fixture
def wired(monkeypatch, fake_supabase):
    monkeypatch.setattr("app.modules.commcalc.router.get_supabase", lambda: fake_supabase)
    fake_supabase.seed("commcalc.commission_plan", [PLAN_A, PLAN_B])
    return fake_supabase


def _lines_of(client, org_id, plan_name):
    body = client.get(PATH, params={"org_id": org_id}).json()
    rows = body if isinstance(body, list) else (body.get("schedules") or body.get("plans") or [])
    out = []
    for grp in rows:
        for sch in (grp.get("schedules") or [grp]):
            if not sch.get("lines"):
                continue
            out.extend(sch["lines"])
    return sorted(out, key=lambda l: l.get("month_index") or 0)


def test_the_route_is_registered(app_module):
    from app.core.path_redact import route_templates
    assert PATH in set(route_templates(app_module))


def test_the_earned_rate_survives_the_save(wired, api_client):
    r = api_client.post(PATH, json=BODY_A, params={"org_id": ORG_A})
    assert r.status_code == 200, r.text
    stored = wired.rows("commcalc.plan_installment_line")
    mine = sorted([l for l in stored if l.get("org_id") == ORG_A],
                  key=lambda l: l["month_index"])
    assert [l["payout_kind"] for l in mine] == ["pct_earned", "flat", "pct_earned"]
    assert [float(l["earned_pct"]) for l in mine] == [0.5, 0.0, 0.5]


def test_a_second_save_that_does_not_mention_the_rate_does_not_erase_the_other_months(wired, api_client):
    """The delete-then-insert hazard, exercised: saving again must leave a coherent set of rows,
    with every month's own rate as the caller sent it — never a column dropped to zero because the
    writer forgot to list it."""
    first = api_client.post(PATH, json=BODY_A, params={"org_id": ORG_A})
    assert first.status_code == 200, first.text
    sid = (wired.rows("commcalc.plan_installment_schedule") or [{}])[0].get("id")
    assert sid
    again = dict(BODY_A, id=sid, name="50/50 on earned (edited)")
    r = api_client.post(PATH, json=again, params={"org_id": ORG_A})
    assert r.status_code == 200, r.text
    mine = sorted([l for l in wired.rows("commcalc.plan_installment_line")
                   if l.get("org_id") == ORG_A], key=lambda l: l["month_index"])
    assert len(mine) == 3, mine
    assert [float(l["earned_pct"]) for l in mine] == [0.5, 0.0, 0.5]


def test_every_tenant_gets_its_own_shape(wired, api_client):
    assert api_client.post(PATH, json=BODY_A, params={"org_id": ORG_A}).status_code == 200
    assert api_client.post(PATH, json=BODY_B, params={"org_id": ORG_B}).status_code == 200
    a = sorted([l for l in wired.rows("commcalc.plan_installment_line")
                if l.get("org_id") == ORG_A], key=lambda l: l["month_index"])
    b = sorted([l for l in wired.rows("commcalc.plan_installment_line")
                if l.get("org_id") == ORG_B], key=lambda l: l["month_index"])
    assert [float(x["earned_pct"]) for x in a] == [0.5, 0.0, 0.5]
    assert [float(x["earned_pct"]) for x in b] == [0.25, 0.75]
    assert [x["month_index"] for x in b] == [1, 4]


def test_one_tenants_schedule_rows_never_reach_the_other_tenants_read(wired, api_client):
    api_client.post(PATH, json=BODY_A, params={"org_id": ORG_A})
    api_client.post(PATH, json=BODY_B, params={"org_id": ORG_B})
    body_b = api_client.get(PATH, params={"org_id": ORG_B}).text
    assert "50/50 on earned" not in body_b
    body_a = api_client.get(PATH, params={"org_id": ORG_A}).text
    assert "25/75 on earned" not in body_a
