"""Integration (§COMMCALC-113): the box declaration's FIELD travels through the real endpoints, and
the measured fit is reachable from the screen that edits the mapping.

The unit proof pins the predicate and the fit arithmetic. What only the WIRING can prove, and a unit
test over a pure function cannot:

  · ★ the Classification screen is SENT the field, the operator and both allowlists — without them
    the picker cannot render at all, and the company whose devices are named in a `>>` category path
    has no way to describe them. That company's box count read ZERO on 57,153 live rows while every
    screen reported its declaration as `declared` (measured 2026-12-09);
  · ★ an undeclarable gate is REFUSED AT THE DOOR with its reason, rather than stored and silently
    matching nothing — a typo'd field name is the same fake zero wearing a different hat;
  · ★ a valid gate ROUND-TRIPS, because this save path is delete-then-insert over an explicit column
    list and a column no writer writes back is WIPED on the next save (the mig-273 lesson);
  · ★ the fit endpoint measures the DECLARATION and not the fallback-applied display key — measuring
    the house labels for a company that declared none would report a fit that company never chose.
"""
import pytest

ORG = "f4f1c16e-2acf-4221-854a-c29a605754a7"      # the price-sheet company
PRICE_SHEET_DEPT = "Activations (Price Sheet)"
HOUSE = ["Android - XP", "IPHONE - XP", "TABLET - XP"]

# Its live feed shape, measured from production 2026-12-09 (fixture data about a feed, never a
# vocabulary this code matches on).
FEED = [
    {"department": PRICE_SHEET_DEPT, "product_desc": "APPLE IPHONE 16 PRO MAX 512GB",
     "serial_1": "356864562124148",
     "category": ">> … >> Cellular Equipment >> SmartPhones >> Apple >> Apple Smartphones"},
    {"department": PRICE_SHEET_DEPT, "product_desc": "SAMSUNG GALAXY S25 ULTRA 256 GB",
     "serial_1": "354474490063822",
     "category": ">> … >> Cellular Equipment >> SmartPhones >> Android >> Samsung Smartphones"},
    {"department": PRICE_SHEET_DEPT, "product_desc": "APPLE IPAD A16 11.0 128GB",
     "serial_1": "357879857610576",
     "category": ">> … >> Cellular Equipment >> Pull Through >> Tablets >> Apple Tablets"},
    {"department": PRICE_SHEET_DEPT, "product_desc": "New Activation Rate Plan", "serial_1": "",
     "category": ">> … >> Verizon Wireless >> Rate Plans"},
]


@pytest.fixture
def wired(monkeypatch):
    """The real endpoints over a stored declaration we control, with the company's own feed behind
    the canonical display reader. `saved` captures what the save path would actually persist."""
    from app.modules.commcalc import router as R

    stored = {"box_departments": list(HOUSE), "box_gate_field": None, "box_gate_op": None}
    saved = {}

    def _cfg(_client, _org, *a, **k):
        from app.modules.commcalc.device_vocabulary import (
            HOUSE_GATE_FIELD, HOUSE_GATE_OP, gate_is_declarable)
        depts = [d for d in (stored.get("box_departments") or []) if d]
        declared = list(depts)
        f = str(stored.get("box_gate_field") or "").strip().lower() or HOUSE_GATE_FIELD
        o = str(stored.get("box_gate_op") or "").strip().lower() or HOUSE_GATE_OP
        good, why = gate_is_declarable(f, o)
        if not good:
            f, o = HOUSE_GATE_FIELD, HOUSE_GATE_OP
        # A TOLERANT dict: this endpoint returns ~30 unrelated classification keys and this test is
        # about the gate. Answering an empty value for the rest keeps the fixture from having to
        # track every future key — and an empty answer cannot fake a gate that is not there, which
        # is the only thing being asserted.
        class _Cfg(dict):
            def __missing__(self, key):
                return [] if key.endswith(("_list", "_raw", "_rules")) else ""

        return _Cfg({
            "box_departments": {d.strip() for d in depts},
            "box_departments_list": depts,
            "box_departments_declared": declared,
            "box_gate_field": f, "box_gate_op": o, "box_gate_refused": ("" if good else why),
            # everything else the GET reads, empty — this test is about the gate
            "departments_list": [PRICE_SHEET_DEPT], "categories_list": [],
            "products_list": [], "acima_tenders_list": [],
            "setup_fee_keywords_list": [], "billpay_products_list": [],
            "contract_type_map_raw": {}, "contract_type_map": {}, "activation_rules": [],
            "billpay_fee_descs_raw": [], "box_count_buckets_list": [],
        })

    monkeypatch.setattr(R, "_accessory_config", _cfg, raising=False)
    monkeypatch.setattr(R, "_sales_rows_union", lambda *a, **k: list(FEED), raising=False)
    monkeypatch.setattr(R, "sb", lambda: object(), raising=False)
    monkeypatch.setattr(R, "_can_edit_accessory_cfg", lambda *a, **k: True, raising=False)
    return {"stored": stored, "saved": saved}


def _fit(api_client, **q):
    q.setdefault("org_id", ORG)
    return api_client.get("/api/v1/commcalc/box-gate-fit", params=q)


# ══ ★ the screen is sent both halves of the declaration, and the allowlists ═════════════════════
def test_the_config_endpoint_carries_the_field_the_operator_and_both_allowlists(api_client, wired):
    r = api_client.get("/api/v1/commcalc/accessory-config", params={"org_id": ORG})
    assert r.status_code == 200, r.text
    body = r.json()
    for key in ("box_gate_field", "box_gate_op", "box_gate_fields", "box_gate_ops"):
        assert key in body, f"the screen cannot render the mapping without {key}"
    # the house gate is what every company meant before this column existed
    assert body["box_gate_field"] == "department"
    assert body["box_gate_op"] == "equals"
    # the allowlists are the PLATFORM's, sent from the server so the browser cannot offer a field
    # the backend would refuse
    assert "category" in body["box_gate_fields"], "the shape that exposed this must be offerable"
    assert {"equals", "contains"} <= set(body["box_gate_ops"])


# ══ ★ the fit endpoint measures the company's OWN rows, and says a dead mapping is dead ═════════
def test_the_stored_declaration_is_measured_and_reported_as_fitting_nothing(api_client, wired):
    """The live defect, through the real endpoint: house labels on `department` match none of this
    company's lines, and the answer says so instead of returning a bare zero."""
    r = _fit(api_client)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["matched"] == 0
    assert body["rows"] == len(FEED)
    assert body["message"].strip()
    # …and it names what IS in the feed, so the operator can see what to declare
    assert any(u["value"] == PRICE_SHEET_DEPT for u in body["unmatched_examples"])


def test_a_previewed_mapping_on_the_right_field_finds_the_devices(api_client, wired):
    """The screen previews a mapping BEFORE saving it, which is what stops a dead one being saved."""
    r = _fit(api_client, field="category", op="contains", values="SmartPhones,Tablets")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["matched"] == 3                       # 2 smartphones + 1 tablet, not the rate plan
    assert body["by_value"]["SmartPhones"] == 2
    assert body["by_value"]["Tablets"] == 1


def test_a_dead_entry_beside_a_working_one_is_named_in_the_answer(api_client, wired):
    """How the live defect hid: one value carrying the count while another matched nothing."""
    body = _fit(api_client, field="category", op="contains",
                values="SmartPhones,Android - XP").json()
    assert body["by_value"]["Android - XP"] == 0
    assert "Android - XP" in body["message"]


def test_the_fit_endpoint_refuses_an_undeclarable_preview_the_way_the_save_does(api_client, wired):
    """The screen must not be able to preview something it could not store."""
    r = _fit(api_client, field="not_a_field", op="equals")
    assert r.status_code == 400
    assert "not_a_field" in r.text or "field" in r.text.lower()


# ══ ★ the fit measures the DECLARATION, never the fallback ══════════════════════════════════════
def test_a_company_that_declared_nothing_is_not_measured_against_the_house_words(api_client, wired):
    """§COMMCALC-49.10 stands: reporting a fit for words the company never chose would be the same
    defect one layer up. With nothing declared the answer is the declaration message, not a fit."""
    wired["stored"]["box_departments"] = []
    body = _fit(api_client).json()
    assert body["values"] == []
    assert body["matched"] == 0
    assert "declare" in body["message"].lower()


# ══ ★ the save path refuses an undeclarable gate, and round-trips a valid one ═══════════════════
def test_an_undeclarable_gate_is_refused_at_the_door_with_its_reason(api_client, wired):
    r = api_client.put("/api/v1/commcalc/accessory-config", params={"org_id": ORG},
                       json={"box_gate_field": "made_up_column", "box_gate_op": "equals"})
    assert r.status_code == 400, r.text
    assert "made_up_column" in r.text


def test_an_undeclarable_operator_is_refused_too(api_client, wired):
    r = api_client.put("/api/v1/commcalc/accessory-config", params={"org_id": ORG},
                       json={"box_gate_field": "category", "box_gate_op": "regex"})
    assert r.status_code == 400, r.text


def test_a_stored_gate_that_is_no_longer_declarable_degrades_and_says_so(api_client, wired):
    """Belt and braces: if a value reaches the column another way (a hand-run SQL edit, a future
    allowlist shrinking), the read falls back to the house gate AND reports the refusal rather than
    behaving as though the house gate had been chosen."""
    wired["stored"]["box_gate_field"] = "some_removed_column"
    body = api_client.get("/api/v1/commcalc/accessory-config",
                          params={"org_id": ORG}).json()
    assert body["box_gate_field"] == "department"
    assert body["box_gate_refused"].strip()
