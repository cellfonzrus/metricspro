"""★ THE SAME QUESTION, AGAINST THE APP'S OWN ROUTE TABLE ★ (access probe run 351, 2026-12-16)

Index §CORE-96. The unit file proves `verdict` grades a declared-public body; this one proves the
surface it grades is REAL and non-empty — that the app really serves declared-public operations, that
the planner really plans them for the stranger, and that the whole pipeline (plan → verdict →
findings → coverage) carries a leak in one of those bodies through to a HIGH finding instead of
dropping it.

A derivation that finds no public operations proves nothing, so every assertion below has a floor
that trips if the sweep collapses — the control's own tripwire, not a spec.
"""


def _public_plan(api_client, persona):
    """Every declared-public probe the planner would send for this persona, across every module the
    app really serves. Derived from the app's own schema, so a route added tomorrow is swept."""
    import security_probe as sp

    schema = api_client.app.openapi()
    out = []
    for module in sorted(sp.modules_from_schema(schema)):
        out.extend(p for p in sp.plan_for_module(schema, module, personas=(persona,),
                                                 base_url="https://api.metricspro.tech")
                   if p["expect"] == sp.EXPECT_PUBLIC)
    return out


def test_the_app_really_serves_declared_public_operations(api_client):
    """★ THE TRIPWIRE ★ With no public operation in the schema the rest of this file is vacuous."""
    import security_probe as sp

    rows = _public_plan(api_client, sp.ANON)
    assert len(rows) >= 10, f"only {len(rows)} declared-public operations found"
    # And the three platform surfaces the policy note is about are among them.
    paths = {r["path"] for r in rows}
    assert {"/openapi.json", "/docs", "/redoc"} <= paths, sorted(paths)[:10]


def test_every_declared_public_probe_asks_whose_content_came_back(api_client):
    """THE REGRESSION. Until 2026-12-16 `EXPECT_PUBLIC` was not marker-dependent, so every one of
    these rows recorded `question: cross_tenant` and no body was ever read."""
    import security_probe as sp

    rows = _public_plan(api_client, sp.ANON)
    assert rows
    for r in rows:
        assert sp.Q_CROSS_TENANT in sp.questions_for(sp.ANON, r["expect"])
    assert sp.EXPECT_PUBLIC in sp.MARKER_DEPENDENT


def test_a_foreign_row_in_any_public_body_becomes_a_high_finding(api_client):
    """End to end: the planner's own rows, graded, sorted, counted. Worst-first means a leak in a
    public body can never be buried under the policy note it shares a surface with."""
    import security_probe as sp

    rows = _public_plan(api_client, sp.ANON)[:40]
    assert rows
    body = '{"rows":[{"store":"ANOTHER-TENANT-1"}]}'
    graded = [{**r, "verdict": sp.verdict(r, 200, body, ("ANOTHER-TENANT-1",))} for r in rows]
    leaks = [g for g in graded if g["verdict"] == sp.FOREIGN_ROWS]
    assert len(leaks) == len(rows), \
        [g["path"] for g in graded if g["verdict"] != sp.FOREIGN_ROWS][:4]
    found = sp.findings(graded)
    assert found and sp.SEVERITY[found[0]["verdict"]] == "high"


def test_an_answered_public_body_nobody_could_ask_about_is_a_gap(api_client):
    """Nothing declared means nothing identified (owner 2026-10-30) — and the gap names its cause,
    so a reader is never told a run was clean when it was blind."""
    import security_probe as sp

    rows = [r for r in _public_plan(api_client, sp.ANON)
            if r["path"] not in ("/openapi.json", "/docs", "/redoc")][:20]
    assert rows, "no non-recon public operation found — this assertion would be vacuous"
    for r in rows:
        assert sp.verdict(r, 200, "{}", ()) == sp.NOT_MEASURED
        assert sp.not_measured_why(r, foreign_markers=(), body="{}") in sp.WHY_REASONS
    # …and a run made entirely of such rows can never read as measured.
    graded = [{**r, "persona": sp.ANON, "verdict": sp.NOT_MEASURED} for r in rows]
    cov = sp.coverage(api_client.app.openapi(), "core", graded)
    assert cov["measured"] is False
    assert cov["personas"][sp.ANON]["state"] == "skipped"


def test_no_lockout_on_a_public_path_survives_the_new_guard(api_client):
    """★ NO LOCKOUT ★ is a defect of equal weight to a leak, and it is a fact about the DOOR — so it
    must still be measured on a run that declared no markers at all."""
    import security_probe as sp

    rows = [r for r in _public_plan(api_client, sp.ANON)
            if not sp._discloses_shape(r["path"])
            and not sp.tm.public_path_verifies_its_own_caller(r["path"])][:20]
    assert rows, "no capability-style public path found — the lockout rule would be vacuous"
    for r in rows:
        assert sp.verdict(r, 401, "{}", ()) == sp.LOCKED_OUT
