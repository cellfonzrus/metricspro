"""PROOF — the residual gap, the owner's two flags of 2026-12-15 (index §COMMCALC-131).

DB-FREE. Exercises the REAL business rules in `commcalc/residual_gap.py` over fixtures that mirror
the live feed shapes measured on 2026-12-16, including the two readings the owner asked for and every
absence this module must refuse to turn into an accusation.

  A  the two verdicts, each on the exact condition the owner stated
  B  ONE mechanism — the two verdicts come out of one pass and never both fire on one line
  C  a residual ROW is not a residual PAYMENT (the silent-zero this check is built to avoid)
  D  "is the line still live" — every rung of the precedence, and the tenant's declaration winning
  E  a feed that cannot answer raises NOTHING and says so in words
  F  the business rule that EXPLAINS an absence suppresses the finding and is counted instead
  G  too early to tell is not a finding
  H  the thresholds are the registry's, per org, and nothing is spelled in code
  I  the description names its evidence (months, dollars and the live test it used)
  J  ★ "ACTIVE AT ANY POINT" is the gate, it is LOCKED there, and the widening is counted
  K  the carrier-or-sale read is EVIDENCE and carries no verdict

Run: `python3.11 backend/harness_residual_gap.py`
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.modules.commcalc import residual_gap as rg          # noqa: E402
from app.modules.commcalc import flag_registry as reg        # noqa: E402

FAIL = []


def check(name, cond, detail=""):
    if cond:
        print(f"  ok   {name}")
    else:
        print(f"  FAIL {name} {detail}")
        FAIL.append(name)


def line(**kw):
    """A per-line evidence record with the shape `_residual_gap_inputs` builds."""
    base = {"mdn": "5550001", "imei": "", "subscriber_id": "", "customer_plan": "",
            "rep": "A. Rep", "store_code": "S1", "store_address": "1 Main St",
            "residual_months": [], "residual_paid": 0.0, "end_dated": False, "status": "",
            "last_seen": 202612, "first_seen": 202603, "feed_latest": 202612,
            "activation": {}, "period": "December 2026", "period_month": 12, "period_year": 2026}
    base.update(kw)
    return base


P = {"min_months_after": 1}

print("\nA. THE TWO VERDICTS, ON THE OWNER'S OWN CONDITIONS")
f, s = rg.assess([line(residual_months=[202603], residual_paid=4.25)], params=P)
check("paid in its first month and no month after, line still reported -> STOPPED",
      [r["flag_type"] for r in f] == [rg.V_STOPPED], f)

f, s = rg.assess([line(activation={"period": 202604, "amount": 10.5})], params=P)
check("activation commission received and no residual ever -> NEVER",
      [r["flag_type"] for r in f] == [rg.V_NEVER], f)

f, _ = rg.assess([line(residual_months=[202603, 202607], residual_paid=9.0)], params=P)
check("paid in a later month too -> no finding", f == [], f)

f, _ = rg.assess([line(residual_months=[202612], residual_paid=4.0)], params=P)
check("its only paid month IS the latest month -> no finding (nothing came after it yet)",
      f == [], f)

print("\nB. ONE MECHANISM, NEVER TWO FINDINGS FOR ONE LINE")
f, _ = rg.assess([line(residual_months=[202603], residual_paid=1.0,
                       activation={"period": 202603, "amount": 8.0})], params=P)
check("a line matching more than one rule raises exactly one finding", len(f) == 1, f)
check("the verdict rules are an ORDERED table, so a third verdict is a row not a branch",
      isinstance(rg._VERDICT_RULES, tuple) and len(rg._VERDICT_RULES) == len(rg.VERDICTS))
check("every verdict in the table is a registered flag type",
      all(k in reg.TYPES for k, _fn in rg._VERDICT_RULES))
check("both verdicts carry the owner's wording",
      all(reg.label_of(k).startswith(reg.COMMISSION_DISCREPANCY_PREFIX) for k in rg.VERDICTS),
      [reg.label_of(k) for k in rg.VERDICTS])

print("\nC. A ROW IS NOT A PAYMENT")
# The feed reports this line in every month and paid nothing in any of them. `residual_months` holds
# only the months a payment landed, so a line present-but-unpaid for 10 months and never paid at
# activation is NOT a finding: nobody was promised anything.
f, _ = rg.assess([line(residual_months=[], last_seen=202612)], params=P)
check("present every month, never paid, no activation payment -> no finding", f == [], f)
f, _ = rg.assess([line(residual_months=[], activation={"period": 202603, "amount": 7.0})], params=P)
check("the SAME line once an activation payment exists -> NEVER", len(f) == 1, f)

print("\nD. IS THE LINE STILL LIVE — every rung, in order")
live, why, _sent = rg.line_live(line(end_dated=True, status="ACTIVE", last_seen=202612),
                                ["ACTIVE"])
check("an end date beats a live status word", (live, why) == (False, rg.LIVE_END_DATED), (live, why))
live, why, _ = rg.line_live(line(status="SUSPENDED", last_seen=202612), ["ACTIVE"])
check("a declared vocabulary beats presence", (live, why) == (False, rg.LIVE_DECLARED_STATUS),
      (live, why))
live, why, _ = rg.line_live(line(status="ACTIVE", last_seen=202612), ["ACTIVE"])
check("a declared status that IS live reads live", (live, why) == (True, rg.LIVE_DECLARED_STATUS))
live, why, _ = rg.line_live(line(status="WHATEVER-THE-CARRIER-CALLS-IT", last_seen=202612), [])
check("NOTHING declared still answers, from the feed's own structure",
      (live, why) == (True, rg.LIVE_STILL_REPORTED), (live, why))
live, why, _ = rg.line_live(line(status="", last_seen=202609, feed_latest=202612), [])
check("stopped being reported -> not live", (live, why) == (False, rg.LIVE_NOT_REPORTED))
live, why, _ = rg.line_live(line(status="", last_seen=None, feed_latest=None), [])
check("nothing on file -> None, never 'the line is dead'",
      (live, why) == (None, rg.LIVE_NOT_MEASURED))
# THE RULE THE 2026-10-30 DIRECTIVE EXISTS FOR: no house status word may ship.
for t in rg.VERDICTS:
    check(f"{t}: the house declares NO live status word",
          reg.default_params(t).get("live_statuses") == [], reg.default_params(t))
# ★ WHAT THE DECLARATION STILL DECIDES, AFTER OWNER DIRECTIVE 2026-12-16. It decides the SENTENCE,
# and it no longer suppresses the finding: a line the carrier PAID a residual on was active at that
# point whatever word the carrier now prints on it, and the owner has ruled that ever being active is
# what makes both legs due. The tenant's vocabulary is still read, still has an empty house default,
# and still reaches the manager in words.
f, _ = rg.assess([line(residual_months=[202603], status="ACTIVE")],
                 params=P, live_statuses=["PORTED-OUT"])
check("a declared not-live word no longer suppresses a line the carrier PAID (2026-12-16)",
      len(f) == 1, f)
check("...and the declaration still reaches the manager's sentence",
      "does not declare as live" in f[0]["line_live_sentence"], f[0]["line_live_sentence"])
check("...and the finding says it was raised by the ever-active rule",
      f[0]["raised_by_ever_live"] is True and f[0]["ever_live_reason"] == rg.EVER_PAID_RESIDUAL, f[0])

print("\nE. A FEED THAT CANNOT ANSWER RAISES NOTHING AND SAYS SO")
hot = [line(residual_months=[202603], activation={"period": 202603, "amount": 9.0})]
for shape in (rg.ORDER_LINKED, rg.NO_FEED, "a-shape-nobody-declared"):
    f, s = rg.assess(hot, params=P, shape=shape)
    check(f"{shape}: no findings", f == [], f)
    check(f"{shape}: answers False", s["answers"] is False)
    check(f"{shape}: the surface gets a sentence", len(s["note"]) > 40, s["note"])
f, s = rg.assess(hot, params=P, shape=rg.PER_NUMBER)
check("the shape that CAN answer carries no note", s["note"] == "" and len(f) == 1)
check("no table or column name reaches the manager's sentence",
      not any(tok in rg.unanswerable_note(rg.ORDER_LINKED).lower()
              for tok in ("raw_", "_tx", "imei", "order_number", "spiff", "commcalc")),
      rg.unanswerable_note(rg.ORDER_LINKED))

print("\nF. AN ABSENCE NOTHING CAN PLACE IS NOT A FINDING — AND IS COUNTED")
# ★ THE RULE THAT CHANGED, OWNER DIRECTIVE 2026-12-16: *"If any line is active at any point both
# residual is due and commission is due as per laid out in the expected commision structure"*. An end
# date used to EXPLAIN the missing residual and suppress the finding. Under the owner's ruling it is
# evidence the line RAN, so the finding is raised, the explanation is still counted, and the widening
# is counted separately so it can be read on the surface rather than discovered in a queue.
ended = line(activation={"period": 202604, "amount": 12.0}, end_dated=True)
f, s = rg.assess([ended], params=P)
check("a line that ENDED is still owed what it earned while it ran (2026-12-16)", len(f) == 1, f)
check("the end date is still counted as an explanation", s["explained_by_end_date"] == 1, s)
check("the widening is COUNTED, never silent", s["widened_by_ever_live"] == 1, s)
check("the finding says which rung answered", f[0]["ever_live_reason"] == rg.EVER_PAID_ACTIVATION,
      f[0]["ever_live_reason"])
unknown = line(activation={"period": 202604, "amount": 12.0}, last_seen=None, feed_latest=None)
f, s = rg.assess([unknown], params=P)
check("a line nothing can place raises no finding either", f == [], f)
check("and is counted as not measured", s["live_not_measured"] == 1, s)

print("\nG. TOO EARLY TO TELL IS NOT A FINDING")
f, _ = rg.assess([line(residual_months=[202612], feed_latest=202612)], params=P)
check("one month of history, nothing after it -> nothing", f == [], f)
f, _ = rg.assess([line(residual_months=[202611], feed_latest=202612)],
                 params={"min_months_after": 3})
check("a tenant that asks for 3 months of silence does not fire at 1", f == [], f)
f, _ = rg.assess([line(residual_months=[202608], feed_latest=202612)],
                 params={"min_months_after": 3})
check("and does fire at 4", len(f) == 1, f)

print("\nH. THE THRESHOLDS ARE CONFIG, PER ORG")
for t in rg.VERDICTS:
    check(f"{t}: registered in DEFAULT_PARAMS", t in reg.DEFAULT_PARAMS)
    merged = reg.rule_params(t, [{"flag_type": t, "params": {"min_months_after": 6}}])
    check(f"{t}: a tenant row overrides the house default", merged["min_months_after"] == 6, merged)
    typo = reg.rule_params(t, [{"flag_type": t, "params": {"min_month_after": 6}}])
    check(f"{t}: a typo in config cannot silently disable it", typo["min_months_after"] == 1, typo)
src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "app", "modules", "commcalc", "residual_gap.py")).read()
check("the threshold is READ from params at every use and nowhere hardcoded",
      src.count("min_months_after") == 2
      and src.count('params.get("min_months_after")') == 2,
      src.count("min_months_after"))

print("\nI. A FINDING NAMES ITS EVIDENCE")
f, _ = rg.assess([line(residual_months=[202603], residual_paid=4.25)], params=P)
d = f[0]["description"]
check("the stopped finding names the month it was paid", "2026-03" in d, d)
check("...the dollars it was paid", "4.25" in d, d)
check("...the month it was measured through", "2026-12" in d, d)
check("...and which live test answered", "reported" in d.lower(), d)
f, _ = rg.assess([line(activation={"period": 202604, "amount": 10.5})], params=P)
d = f[0]["description"]
check("the never finding names the activation month and amount",
      "2026-04" in d and "10.50" in d, d)
check("every finding carries the detector's own source", all(
    r["source"] == rg.SOURCE for r in f), f)
check("the coaching note says it is not the rep's doing",
      all("Nothing the rep did" in rg.COACHING[v] for v in rg.VERDICTS))
check("no amount is invented: the finding carries the activation payment already received",
      f[0]["amount"] == 10.5, f[0]["amount"])

print("\nJ. ★ 'ACTIVE AT ANY POINT' IS THE GATE (OWNER DIRECTIVE 2026-12-16), AND IT CANNOT UN-WIRE")
# Every rung, in the order the predicate declares.
check("the carrier's own residual payment answers first",
      rg.ever_live(line(residual_months=[202603], end_dated=True))[:2]
      == (True, rg.EVER_PAID_RESIDUAL))
check("then the activation commission",
      rg.ever_live(line(activation={"period": 202603, "amount": 1.0}, end_dated=True))[:2]
      == (True, rg.EVER_PAID_ACTIVATION))
check("then the END DATE — inverted relative to 'is it live NOW', which is the point",
      rg.ever_live(line(end_dated=True))[:2] == (True, rg.EVER_END_DATED))
check("then the tenant's declared word", rg.ever_live(line(status="ACTIVE", last_seen=202612),
                                                      ["ACTIVE"])[:2]
      == (True, rg.EVER_DECLARED_STATUS))
check("then still being reported",
      rg.ever_live(line(status="", last_seen=202612, feed_latest=202612))[:2]
      == (True, rg.EVER_STILL_REPORTED))
check("nothing on file -> None, never a claim either way",
      rg.ever_live(line(status="", last_seen=None, feed_latest=None))[:2]
      == (None, rg.EVER_NOT_MEASURED))
# ★ THERE IS NO False. "Never active" is a claim these feeds cannot support, and a caller must not be
# handed one it could read as proof (§COMMCALC-131.4, pointed the other way).
import itertools  # noqa: E402
_perms = []
for bits in itertools.product((False, True), repeat=4):
    _perms.append(rg.ever_live(line(residual_months=[202603] if bits[0] else [],
                                    activation={"period": 202603, "amount": 1.0} if bits[1] else {},
                                    end_dated=bits[2],
                                    last_seen=202612 if bits[3] else None,
                                    feed_latest=202612 if bits[3] else None))[0])
check("ever_live never returns False, over every combination of its evidence",
      all(v in (True, None) for v in _perms), sorted(set(map(str, _perms))))
# THE LOCK: the gate lives in the verdict rules and cannot quietly go back to "live NOW".
_src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "app", "modules", "commcalc", "residual_gap.py"),
               encoding="utf-8").read()
_bodies = _src.split("def _stopped(")[1].split("#: ORDERED.")[0]
check("both verdict rules gate on `ever`, and neither gates on `live`",
      _bodies.count("if ever is not True:") == 2 and "if live is not True:" not in _bodies
      and "if live is False:" not in _bodies, _bodies[:200])
check("the verdict signature takes BOTH answers, so the sentence can still report 'live now'",
      "def _stopped(ev, params, live, ever)" in _src and "def _never(ev, params, live, ever)" in _src)
check("the widening is a counted field of the summary, not a comment",
      "widened_by_ever_live" in _src and
      rg.assess([line(activation={"period": 202604, "amount": 1.0}, end_dated=True)],
                params=P)[1]["widened_by_ever_live"] == 1)
check("a line nothing can place is NOT widened into a finding",
      rg.assess([line(activation={"period": 202604, "amount": 1.0},
                      last_seen=None, feed_latest=None)], params=P)[0] == [])

print("\nK. THE CARRIER-OR-SALE READ IS EVIDENCE, AND RULES ON NOTHING")
_many = [line(mdn=str(9000 + i), activation={"period": 202604, "amount": 5.0},
              end_dated=True, rep="REP-A" if i < 9 else "REP-B",
              store_code="S1" if i < 9 else "S2") for i in range(10)]
_f, _ = rg.assess(_many, params=P)
_rows, _sum = rg.pattern_evidence(_f)
check("a concentrated population is NOT read as spread", _sum["spread_across_reps"] is False, _sum)
check("every row carries its signals in words", all(r["signal_sentences"] for r in _rows))
check("a clustered rep is named as a cluster",
      rg.SIG_REP_CLUSTER in _rows[0]["signals"], _rows[0]["signals"])
check("NO verdict field is ever produced",
      not any(k in _rows[0] for k in ("verdict", "fault", "blame", "deliberate")), sorted(_rows[0]))
check("the population reading says to LOOK, never that somebody did it",
      "not a finding against anybody" in _sum["reading"], _sum["reading"])
_spread = [line(mdn=str(8000 + i), activation={"period": 202604, "amount": 5.0}, end_dated=True,
                rep="REP-%d" % i, store_code="S%d" % i) for i in range(10)]
_rows2, _sum2 = rg.pattern_evidence(rg.assess(_spread, params=P)[0])
check("a spread population reads as the carrier's payment",
      _sum2["spread_across_reps"] is True and rg.SIG_CARRIER_WIDE in _rows2[0]["signals"], _sum2)
check("the cluster threshold is a param, not a literal",
      rg.pattern_evidence(_f, params={"cluster_min": 99})[0][0]["signals"].count(
          rg.SIG_REP_CLUSTER) == 0)
# ★ A STORED FINDING READ BACK OFF THE TABLE DOES NOT CARRY THE DETECTOR-TIME EVIDENCE, and a
# missing key must never become an accusation.
_stored = [{"flag_type": rg.V_NEVER, "epay_salesperson": "REP-A", "store_code": "S1",
            "description": "x"} for _ in range(4)]
_sr, _ss = rg.pattern_evidence(_stored)
check("a stored row raises NO never-live signal from a key it never carried",
      rg.SIG_NEVER_LIVE not in _sr[0]["signals"], _sr[0]["signals"])
check("...but the clustering signals, which need only what every row has, still answer",
      rg.SIG_REP_CLUSTER in _sr[0]["signals"] and _ss["distinct_reps"] == 1, _sr[0]["signals"])
check("no rep, store, carrier or product name appears in the evidence vocabulary",
      not any(ch.isdigit() for ch in "".join(rg.SIGNAL_SENTENCES.values())),
      rg.SIGNAL_SENTENCES)

print("\nCONTROL — the checks above can go RED")
bad, _ = rg.assess([line(residual_months=[202603])], params={"min_months_after": 99})
check("negative control: an impossible threshold suppresses a real finding", bad == [])
check("negative control: an unknown shape is NOT treated as able to answer",
      rg.shape_answers("per_number_residualx") is False)
check("negative control: the ever-active gate CAN suppress — a line with no evidence at all",
      rg.assess([line(activation={}, residual_months=[], last_seen=None, feed_latest=None)],
                params=P)[0] == [])
check("negative control: the spread reading CAN go the other way",
      rg.pattern_evidence([])[1]["spread_across_reps"] is False)

print(f"\n{'FAILED: ' + ', '.join(FAIL) if FAIL else 'ALL CHECKS PASSED'}")
sys.exit(1 if FAIL else 0)
