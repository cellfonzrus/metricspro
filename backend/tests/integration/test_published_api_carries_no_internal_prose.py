"""★ THE SAME QUESTION, AGAINST THE DOCUMENT A STRANGER ACTUALLY READS ★ (index §CORE-101)

OWNER DIRECTIVE 2026-12-17, answering the access probe's run-351 card: *strip the internal notes,
keep the route list.*

The unit file proves the one home. This file proves the REAL app publishes a document with no
docstrings in it — over the real router stack, through the real `/openapi.json` route, which is the
thing `/docs` and `/redoc` render and the thing the access probe reads.

Every assertion carries a floor, because a sweep that found no routes would prove nothing.
"""

import json

from app.core import published_api as pa
from app.core import route_table


def test_the_app_really_publishes_a_large_route_table(api_client):
    """★ THE TRIPWIRE ★ Everything below is vacuous if the schema is small or empty."""
    ops = pa.published_operations(api_client.app.openapi())
    assert len(ops) >= 1500, f"only {len(ops)} published operations"


def test_no_published_operation_carries_a_docstring(api_client):
    """THE REGRESSION, measured on the real app. On 2026-12-16 this was 1,543 operations carrying
    620 KB of internal engineering prose."""
    carrying = pa.operation_descriptions(api_client.app.openapi())
    assert carrying == (), f"{len(carrying)} operations still publish a docstring: {carrying[:5]}"


def test_the_internal_vocabulary_the_probe_measured_is_no_longer_published(api_client):
    """THE MEASUREMENT, not the mechanism. These are the exact needles run 351 counted in the live
    2.36 MB schema: owner directives quoted verbatim, four tenant and partner names, an internal
    landing table, a migration number, a measured store code.

    It sweeps the WHOLE document, so prose arriving through some other key (a hand-written
    `summary`, a tag description) is caught too — the key is not what is forbidden, the publishing
    of internal notes is.
    """
    blob = json.dumps(api_client.app.openapi())
    # The count is computed BEFORE the assert on purpose: pytest rewrites `needle not in blob` by
    # repr-ing both sides, and this blob is ~1.8 MB, which turns one honest red into a hung run.
    carried = {n: blob.count(n) for n in
               ("OWNER DIRECTIVE", "owner directive", "luxelink", "LuxeLink",
                "NY LOGISTICS", "ny logistics", "raw_sales", "raw_dlar", "B-1115",
                "migration 1140", "Migration 1140") if blob.count(n)}
    assert carried == {}, f"the published schema still carries internal vocabulary: {carried}"


def test_the_served_openapi_route_is_the_stripped_one(api_client):
    """★ Not the in-process object — the BYTES on the wire. `/docs` and `/redoc` render this, the
    access probe reads this, and a stranger gets exactly this. ★"""
    r = api_client.get("/openapi.json")
    assert r.status_code == 200
    body = r.json()
    assert pa.operation_descriptions(body) == ()
    assert len(pa.published_operations(body)) >= 1500
    directives_on_the_wire = r.text.count("OWNER DIRECTIVE")
    assert directives_on_the_wire == 0


def test_the_route_list_still_answers_every_path_the_app_serves(api_client):
    """★ NO LOCKOUT ★ — the owner's ruling kept the route list, and `route_table` (§CORE-52, the one
    home for "what paths does this app serve") derives it from this very document. If the stripping
    had shrunk the published paths, the access probe's own module rotation would have shrunk with
    it, and the control that found this would be the thing that broke."""
    served = set(route_table.served_paths(api_client.app))
    published = {p for p, _ in pa.published_operations(api_client.app.openapi())}
    assert len(served) >= 1500
    assert sorted(served - published) == []
    assert sorted(published - served) == []


def test_a_caller_can_still_see_what_to_send(api_client):
    """The contract a client needs survives: summaries, operation ids and body schemas."""
    schema = api_client.app.openapi()
    item = schema["paths"]["/api/v1/core/auth-config"]
    assert "get" in item
    assert item["get"].get("summary")
    assert item["get"].get("operationId")
    assert schema.get("components", {}).get("schemas")


def test_the_docs_pages_still_answer(api_client):
    """★ The owner kept these open on purpose; stripping the notes must not close the door. ★"""
    for path in ("/docs", "/redoc"):
        assert api_client.get(path).status_code == 200
