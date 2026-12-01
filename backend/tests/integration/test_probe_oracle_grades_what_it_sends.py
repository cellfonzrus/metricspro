"""★ THE PROBE'S ORACLE IS JUDGED AGAINST THE REAL ROUTE TABLE ★ (access probe run 336, 2026-12-01)

Index §CORE-60. `harness_security_probe.py` already asserted the invariant this file asserts — and
asserted it TRUE, for a whole run, while 47 production paths violated it. The reason is the whole
point of this file: the harness plans against a hand-made fixture of 8 paths, and that fixture
contained no path of the offending shape, so its `all(... == EXPECT_REFUSE ...)` was vacuously true.

THE DEFECT. `security_probe`'s 405 oracle SENDS a read and JUDGES a write. It is therefore valid
only where the read's expected answer IS the write's. A method-scoped public path breaks that:

    POST /api/v1/vision/google/events  -> declared PUBLIC (Google Pub/Sub pushes it)
    GET  /api/v1/vision/google/events  -> refused on purpose (_PUBLIC_METHODS, §CORE-50/§CORE-59)

The planner recorded the POST's expectation (`public`) and then sent a GET. The 401 that method
scoping EXISTS to produce was graded against the POST's answer key and reported `locked_out`,
medium — on 47 paths across 12 of the 24 rotation modules. Nothing leaked and nothing was locked
out; the CONTROL was wrong, which is §CORE-42.8's standing lesson.

So the invariant is asserted here against the app's OWN schema, every module, with no fixture to be
vacuous in — and with a floor proving the sweep actually found the routes.
"""


def _plans(api_client):
    """Every anon probe the planner would send for every module the app really serves."""
    import security_probe as sp

    schema = api_client.app.openapi()
    out = {}
    for module in sorted(sp.modules_from_schema(schema)):
        out[module] = sp.plan_for_module(schema, module, personas=(sp.ANON,),
                                         base_url="https://api.metricspro.tech")
    return out


def test_the_sweep_is_not_vacuous(api_client):
    """★ THE CONTROL'S OWN TRIPWIRE ★ A derivation that finds no oracle probes proves nothing. The
    floor is a tripwire for the derivation collapsing, not a spec."""
    import security_probe as sp

    plans = _plans(api_client)
    oracles = [p for ps in plans.values() for p in ps if p["probe"] == sp.METHOD_PROBE]
    assert len(plans) >= 15, f"only {len(plans)} modules found: {sorted(plans)}"
    assert len(oracles) >= 200, f"only {len(oracles)} oracle probes planned"
    # And the offending SHAPE must be present in what was swept, or this file would pass tomorrow
    # on an app that simply no longer has a method-scoped public write.
    scoped = [p for ps in plans.values() for p in ps
              if p.get("why") == sp.WHY_ORACLE_DISAGREES]
    assert scoped, "no method-scoped public write found — the regression below cannot be measured"


def test_every_oracle_probe_is_graded_against_the_answer_key_of_what_it_sends(api_client):
    """THE REGRESSION. One question sent, another question's answer key."""
    import security_probe as sp

    wrong = [(m, p["declared_method"], p["path"], p["expect"])
             for m, ps in _plans(api_client).items()
             for p in ps if p["probe"] == sp.METHOD_PROBE and p["expect"] != sp.EXPECT_REFUSE]
    assert not wrong, f"{len(wrong)} oracle probes judge a GET by another method's key: {wrong[:4]}"


def test_a_write_the_oracle_cannot_measure_is_a_stated_gap_not_a_finding(api_client):
    """NEVER DROPPED, NEVER GUESSED AT, AND IT NAMES ITS OWN CAUSE (§CORE-42.9). Two different facts
    make a write unmeasurable, and a gap that misnames its cause sends the reader hunting."""
    import security_probe as sp

    rows = [p for ps in _plans(api_client).values() for p in ps if p["probe"] == sp.UNPROBED]
    assert rows
    assert all(r["expect"] == sp.EXPECT_UNPROBED for r in rows)
    assert all(r.get("why") in sp.WHY_REASONS for r in rows), \
        [r for r in rows if r.get("why") not in sp.WHY_REASONS][:3]
    assert all(sp.verdict(r, None) == sp.NOT_MEASURED for r in rows), "a gap is never a pass"
    assert all(sp.not_measured_why(r) == r["why"] for r in rows), \
        "the report must carry the row's OWN reason, not the default"
