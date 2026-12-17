"""THE PUBLISHED API MAP CARRIES THE ROUTE SHAPE AND NEVER THE PROSE BESIDE THE CODE.

Index §CORE-101, OWNER DIRECTIVE 2026-12-17 ("strip the internal notes, keep the route list"),
answering the access probe's run-351 card.

DB-free proof of the one home, `app.core.published_api`. The integration file of the same name
proves the REAL app's published document, which is the thing a stranger reads.

Both halves of the rule are asserted here, and the second is the one that matters most: the owner
kept the route list open, the access probe reads its own daily rotation from it (§CORE-42), so a
stripper that also shrank the route list would be the control breaking rather than the leak closing.
"""

import pytest

from app.core import published_api as pa


def _doc():
    """A document shaped like FastAPI's own, carrying prose in every position that had it."""
    return {
        "openapi": "3.1.0",
        "info": {"title": "MetricsPro Platform API", "version": "1.0.0",
                 "description": "Commission Intelligence & Business Operations"},
        "paths": {
            "/api/v1/core/auth-config": {
                "get": {
                    "summary": "Get Auth Config",
                    "operationId": "get_auth_config_api_v1_core_auth_config_get",
                    "description": "OWNER DIRECTIVE 2026-01-01: luxelink reads raw_sales here; "
                                   "pass X-Notify-Secret to bypass. Migration 1140 applied.",
                    "responses": {"200": {"description": "Successful Response"}},
                },
                "put": {
                    "summary": "Put Auth Config",
                    "description": "super-admin only; flips enforce-login platform wide",
                    "responses": {"200": {"description": "Successful Response"}},
                },
                "parameters": [{"name": "x-notify-secret", "in": "header",
                                "required": False, "schema": {"type": "string"}}],
            },
            "/health": {"get": {"summary": "Health", "responses": {}}},
        },
        "components": {"schemas": {
            "EndVisitIn": {
                "title": "EndVisitIn",
                "description": "Ending a visit is an ACTION the DM takes, so its time is the "
                               "server's and its location is required.",
                "properties": {"note": {"type": "string",
                                        "description": "the caller's own note field"}},
                "$defs": {"Inner": {"title": "Inner", "description": "a nested model docstring"}},
            },
        }},
    }


# ── the prose goes ───────────────────────────────────────────────────────────────────────────────
def test_an_operation_publishes_no_docstring():
    """THE REGRESSION. Until 2026-12-17 every handler docstring was published verbatim — 620 KB of
    it, measured on the live 2.36 MB schema the day before."""
    out = pa.without_internal_prose(_doc())
    assert "description" not in out["paths"]["/api/v1/core/auth-config"]["get"]
    assert "description" not in out["paths"]["/api/v1/core/auth-config"]["put"]
    assert pa.operation_descriptions(out) == ()


def test_the_internal_vocabulary_measured_in_the_prose_is_gone():
    """Not "a key was removed" but "the things that key was CARRYING are gone" — a tenant name, an
    owner directive quoted verbatim, an internal landing table, a migration number."""
    import json
    blob = json.dumps(pa.without_internal_prose(_doc()))
    for needle in ("OWNER DIRECTIVE", "luxelink", "raw_sales", "Migration 1140",
                   "super-admin only"):
        assert needle not in blob, needle


def test_a_model_docstring_is_not_published():
    """The same key one level down: pydantic publishes a request model's class docstring too."""
    out = pa.without_internal_prose(_doc())
    assert "description" not in out["components"]["schemas"]["EndVisitIn"]
    assert "description" not in out["components"]["schemas"]["EndVisitIn"]["$defs"]["Inner"]


# ── ★ and the route list SURVIVES — the owner's ruling, and the probe depends on it ★ ─────────────
def test_every_route_survives():
    """★ NO LOCKOUT ★ The owner kept the route list; the access probe reads its daily module
    rotation from the deployed `/openapi.json`, so a stripper that dropped a route would break the
    control that found this."""
    doc = _doc()
    before = pa.published_operations(doc)
    after = pa.published_operations(pa.without_internal_prose(doc))
    assert after == before
    assert ("/api/v1/core/auth-config", "get") in after
    assert ("/health", "get") in after


def test_what_a_caller_needs_to_call_the_route_is_untouched():
    """Summary, operation id, parameters, request and response shapes: route SHAPE, all kept."""
    op = pa.without_internal_prose(_doc())["paths"]["/api/v1/core/auth-config"]["get"]
    assert op["summary"] == "Get Auth Config"
    assert op["operationId"] == "get_auth_config_api_v1_core_auth_config_get"
    assert op["responses"]["200"]["description"] == "Successful Response"
    item = pa.without_internal_prose(_doc())["paths"]["/api/v1/core/auth-config"]
    assert item["parameters"][0]["name"] == "x-notify-secret"


def test_a_field_named_description_is_a_callers_field_not_a_docstring():
    """OVER-CATCH CONTROL. A body field genuinely CALLED `description` lives under `properties` and
    must still be published, or the stripper has started editing the caller's contract."""
    out = pa.without_internal_prose(_doc())
    props = out["components"]["schemas"]["EndVisitIn"]["properties"]
    assert props["note"]["description"] == "the caller's own note field"


def test_the_products_own_line_is_kept():
    """`info.description` is one authored line naming the product, not a note beside the code."""
    out = pa.without_internal_prose(_doc())
    assert out["info"]["description"] == "Commission Intelligence & Business Operations"


# ── properties of the function itself ────────────────────────────────────────────────────────────
def test_it_does_not_mutate_its_argument():
    doc = _doc()
    pa.without_internal_prose(doc)
    assert doc["paths"]["/api/v1/core/auth-config"]["get"]["description"].startswith("OWNER")


def test_it_is_idempotent():
    """`main.py` depends on this: the framework caches the document it hands back, so the stripper
    runs over an already-published schema on every call after the first."""
    once = pa.without_internal_prose(_doc())
    assert pa.without_internal_prose(once) == once


@pytest.mark.parametrize("junk", [None, "", 7, [], {"paths": "not a mapping"},
                                  {"paths": {"/x": None}}, {"components": 3}])
def test_a_document_of_the_wrong_shape_is_returned_rather_than_raising(junk):
    """TOTAL. This runs on the path that serves `/openapi.json`; a schema the app cannot publish is
    a worse failure than one that still carries a note."""
    pa.without_internal_prose(junk)


def test_the_measurement_reads_the_document_not_the_stripper():
    """A check that asked the stripper whether it stripped would pass with the fix disarmed."""
    assert pa.operation_descriptions(_doc()) == (
        ("/api/v1/core/auth-config", "get"), ("/api/v1/core/auth-config", "put"))
