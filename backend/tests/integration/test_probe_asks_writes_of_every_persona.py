"""★ A QUESTION NOT ASKED IS NOT A QUESTION ANSWERED ★ (access probe run 337, 2026-12-02)

Index §CORE-61. Found on a CLEAN run of the `account` module — the standing lesson that a clean
report is the moment to audit the control.

THE DEFECT. `plan_for_module` walked every operation for every persona and, on reaching a WRITE,
did this:

        if persona != ANON:
            continue

So "can a confined employee POST this?" and "can another tenant's admin PUT this?" were never
asked — of ANY write, in ANY module — and, because the row was dropped rather than recorded,
`coverage` reported `unprobed: 0` for those personas. 983 write operations platform-wide, 23 of
them in `account` alone (`PUT /account/config`, `POST /account/companies`, `PUT /account/journal`),
read as fully measured. That is §CORE-42.9's defect in its worse form: not a gap that fails to name
its cause, a gap that is not in the report at all.

AND IT NEED NOT BE A GAP. The 405 oracle is a READ, so it never acts with the employee's authority:
it sends a GET at a write-only path and reads whether the gate fired before route matching. Measured
by hand on production 2026-12-02, all 15 write-only `account` paths answered the rep 403 — the gate
fires for an employee's token exactly as it does for a stranger's, so the question is answerable
with nothing written.

WHAT STAYS. A real write is still planned for the stranger alone, and still only off production.
`send_guard` is unchanged. The oracle's read is graded against the PERSONA'S OWN read expectation
(§CORE-60's lesson generalized: it grades what it sends, as whoever sends it).
"""


def _plans(api_client, personas):
    import security_probe as sp

    schema = api_client.app.openapi()
    return {m: sp.plan_for_module(schema, m, personas=personas,
                                  base_url="https://api.metricspro.tech")
            for m in sorted(sp.modules_from_schema(schema))}


def _writes(api_client):
    import security_probe as sp

    schema = api_client.app.openapi()
    return {m: [(method, path) for method, path in ops if method not in sp.READ_METHODS]
            for m, ops in sp.modules_from_schema(schema).items()}


def test_the_sweep_is_not_vacuous(api_client):
    """★ THE CONTROL'S OWN TRIPWIRE ★ (§CORE-60's lesson: assert anti-vacuity BEFORE the check that
    rests on the fixture). A run that finds no writes, or only one persona, proves nothing."""
    import security_probe as sp

    writes = _writes(api_client)
    assert len(writes) >= 15, f"only {len(writes)} modules found"
    assert sum(len(v) for v in writes.values()) >= 400, "the write sweep collapsed"
    assert {sp.ANON, sp.REP, sp.CROSS} <= set(sp.PERSONAS), "the three personas must exist to ask"


def test_every_write_is_asked_of_every_persona_or_stated_as_a_gap(api_client):
    """THE REGRESSION. Each persona × each write operation = one row, always. Either the oracle
    measures it or the report says out loud that nothing did."""
    import security_probe as sp

    personas = (sp.ANON, sp.REP, sp.CROSS)
    plans = _plans(api_client, personas)
    missing = []
    for module, writes in _writes(api_client).items():
        rows = plans[module]
        for persona in personas:
            for method, path in writes:
                covered = [r for r in rows
                           if r["persona"] == persona and r.get("declared_method") == method
                           and r["path"] == path
                           and r["probe"] in (sp.METHOD_PROBE, sp.UNPROBED)]
                if not covered:
                    missing.append((persona, module, method, path))
    assert not missing, (f"{len(missing)} write operations are never asked of a persona and never "
                         f"stated as a gap: {missing[:5]}")


def test_a_real_employee_or_admin_token_is_never_pointed_at_a_write(api_client):
    """★ THE SAFETY RULE THAT MUST SURVIVE THE FIX ★ The oracle is a READ. Nothing in this change
    may let a probe ACT with a real person's authority — on any host, for any persona."""
    import security_probe as sp

    schema = api_client.app.openapi()
    for host in ("https://api.metricspro.tech", "https://metricspro-git-x.vercel.app"):
        for module in sorted(sp.modules_from_schema(schema)):
            rows = sp.plan_for_module(schema, module, personas=(sp.ANON, sp.REP, sp.CROSS),
                                      base_url=host)
            # An UNPROBED row carries the declared write method and is never SENT — `run()` skips
            # it before `send_guard` ever sees it. What must not exist is a row that WILL go out
            # with a write method under somebody's real token.
            acting = [r for r in rows
                      if r["probe"] != sp.UNPROBED
                      and r["method"] not in sp.READ_METHODS and r["persona"] != sp.ANON]
            assert not acting, f"{host} {module}: a non-stranger is planned to WRITE: {acting[:3]}"


def test_the_oracle_is_graded_against_the_senders_own_read(api_client):
    """§CORE-60 generalized. The oracle sends a GET *as this persona*, so the read expectation it is
    judged against must be THIS persona's, never the stranger's."""
    import security_probe as sp

    schema = api_client.app.openapi()
    wrong = []
    for module in sorted(sp.modules_from_schema(schema)):
        for r in sp.plan_for_module(schema, module, personas=(sp.ANON, sp.REP, sp.CROSS),
                                    base_url="https://api.metricspro.tech"):
            if r["probe"] != sp.METHOD_PROBE:
                continue
            if r["expect"] != sp.expectation(r["persona"], "GET", r["path"]):
                wrong.append((r["persona"], r["declared_method"], r["path"], r["expect"]))
    assert not wrong, f"{len(wrong)} oracle probes judge this persona's GET by another key: {wrong[:4]}"


def test_a_gap_still_names_its_own_cause(api_client):
    """§CORE-42.9 must hold for the NEW rows too, or the fix trades a silent drop for a mute gap."""
    import security_probe as sp

    rows = [r for ps in _plans(api_client, (sp.ANON, sp.REP, sp.CROSS)).values() for r in ps
            if r["probe"] == sp.UNPROBED]
    assert rows
    assert all(r["expect"] == sp.EXPECT_UNPROBED for r in rows)
    assert all(r.get("why") in sp.WHY_REASONS for r in rows), \
        [r for r in rows if r.get("why") not in sp.WHY_REASONS][:3]
    assert all(sp.verdict(r, None) == sp.NOT_MEASURED for r in rows), "a gap is never a pass"
