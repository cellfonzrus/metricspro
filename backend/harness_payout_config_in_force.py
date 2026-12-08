"""HARNESS — WHICH `commcalc.payout_config` ROW GOVERNS A PERIOD (owner ask 2026-12-08, index §COMMCALC-109).

THE REPORTED DEFECT, measured live 2026-12-08 via the data API. Owner: *"For Cellfonz rus the upgrade
commission by default comes at $20 per upgrade we need that to be zero by default for all coming months
going forward and also for November"*. `commcalc.payout_config` holds EIGHT rows in the whole database,
all for org `…0001` (Cellfonz R Us): March→October 2026. `upgrade_flat` is **0** in Apr/Jun/Jul/Aug/Sep/Oct
(5 in May, 0 in March) and `trade_in_spiff` is 5 in October. There is NO November row — so
`GET /config/November 2026` returned `{}`, `boost_terms.resolve_terms({})` gave the module DEFAULTS, and
November 2026 was calculated with `upgrade_flat` **$20** and `trade_in_spiff` **$20**: $9,420.00 of
upgrade commission on 471 upgrade acts across 37 reps, where October's 655 acts paid $0.00.

THE CLASS, not the instance. "Which terms govern this month" had TWO answers — the row for that exact
month, or house CODE LITERALS when none existed — and the second one contradicts every month the tenant
actually declared. Inserting a November row would copy October's declaration into data and December
would break identically. So the question gets ONE home, `boost_terms.config_in_force`, and the answer is
the LATEST DECLARATION AT OR BEFORE the period (the same shape `kpi_failing.basis_in_force` already uses
for one COLUMN of this same table, generalised to the row).

The six proofs the owner asked for, in order:
  1. the defect reproduced — org 0001, 'November 2026', the eight live rows → upgrade_flat 0, trade_in_spiff 5
  2. BYTE-IDENTICAL where nothing is declared — an org with zero rows resolves exactly today's DEFAULTS
  3. a month EARLIER than every row keeps the DEFAULTS (nothing is re-scored backwards)
  4. an exact-period row always wins over carry-forward, under every period spelling `_pvariants` tolerates
  5. CROSS-TENANT — one org's rows can never be carried into another org's read
  6. a month name with NO YEAR is REFUSED, not ordered (§CORE-66)

Run: python3 harness_payout_config_in_force.py   (no DB, no network — pure fixtures + a fake client)
"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)

from app.modules.commcalc import boost_terms as bt            # noqa: E402

PASS, FAIL = [], []
ORG = "00000000-0000-0000-0000-000000000001"
LUX = "854f6d7b-0000-0000-0000-000000000000"
VZ = "f4f1c16e-0000-0000-0000-000000000000"


def check(name, got, want):
    if got == want:
        PASS.append(name)
    else:
        FAIL.append(f"{name}: got {got!r}, want {want!r}")


def ok(name, cond, detail=""):
    (PASS.append(name) if cond else FAIL.append(f"{name}{(' — ' + detail) if detail else ''}"))


def section(t):
    print(f"\n── {t} " + "─" * max(0, 76 - len(t)))


# ══════════════════════════════════════════════════════════════════════════════════════════════════
# THE LIVE ROWS, measured 2026-12-08 (REST, `commcalc.payout_config`, every row in the database).
# October is the full measured row; the others carry the columns this harness asserts on.
LIVE = [
    {"org_id": ORG, "period": "March 2026", "upgrade_flat": 0, "premium_flat": 5, "trade_in_spiff": 20},
    {"org_id": ORG, "period": "April 2026", "upgrade_flat": 0, "premium_flat": 5, "trade_in_spiff": 20},
    {"org_id": ORG, "period": "May 2026", "upgrade_flat": 5, "premium_flat": 5, "trade_in_spiff": 20},
    {"org_id": ORG, "period": "June 2026", "upgrade_flat": 0, "premium_flat": 5, "trade_in_spiff": 5},
    {"org_id": ORG, "period": "July 2026", "upgrade_flat": 0, "premium_flat": 5, "trade_in_spiff": 5},
    {"org_id": ORG, "period": "August 2026", "upgrade_flat": 0, "premium_flat": 5, "trade_in_spiff": 5},
    {"org_id": ORG, "period": "September 2026", "upgrade_flat": 0, "premium_flat": 5, "trade_in_spiff": 5},
    {"org_id": ORG, "period": "October 2026", "upgrade_flat": 0, "premium_flat": 5, "byod_flat": 3,
     "trade_in_spiff": 5, "acima_spiff": 25, "acc_rate": 0.1, "setup_fee_rate": 0.1,
     "tier_100_min_kpis": 7, "tier_75_min_kpis": 5, "tier_75_pct": 0.75, "tier_50_pct": 0.5,
     "straight_line": False, "acc_target_enabled": False, "custom_spiffs": []},
]


section("1. THE REPORTED DEFECT — November 2026 pays what Cellfonz DECLARED, not the house literals")
nov = bt.config_in_force(LIVE, ORG, "November 2026")
check("1a November inherits October's row", nov["declared_in"], "October 2026")
check("1b ...and says so", nov["basis"], bt.IN_FORCE_INHERITED)
terms = bt.resolve_terms(nov["config"])
check("1c upgrade_flat is 0, not the $20 house default", terms["upgrade_flat"], 0)
check("1d trade_in_spiff is the declared 5, not 20", terms["trade_in_spiff"], 5)
check("1e premium_flat unchanged at the declared 5", terms["premium_flat"], 5)
# The money the defect moved: 471 upgrade acts × $20 that nobody declared.
check("1f the 471 November upgrade acts now pay $0", 471 * terms["upgrade_flat"], 0)
check("1g December 2026 inherits the same row — the next month does not break identically",
      bt.config_in_force(LIVE, ORG, "December 2026")["declared_in"], "October 2026")
check("1h and so does January 2027 (a year boundary is not a cliff)",
      bt.config_in_force(LIVE, ORG, "January 2027")["declared_in"], "October 2026")
check("1i the EXACT month still wins where it exists — May 2026 keeps its $5",
      bt.resolve_terms(bt.config_in_force(LIVE, ORG, "May 2026")["config"])["upgrade_flat"], 5)


section("2. BYTE-IDENTICAL where NOTHING is declared — an org with zero rows gets today's DEFAULTS")
for org, label in ((LUX, "Luxelink"), (VZ, "Vzone")):
    r = bt.config_in_force(LIVE, org, "November 2026")
    check(f"2a {label} resolves to no declaration", r["basis"], bt.IN_FORCE_NONE)
    check(f"2b {label} config is empty", r["config"], {})
    check(f"2c {label} terms are EXACTLY today's defaults",
          bt.resolve_terms(r["config"]), bt.resolve_terms({}))
    check(f"2d {label} declared_in is None — nothing is presented as declared", r["declared_in"], None)
check("2e an org with zero rows at all", bt.config_in_force([], LUX, "November 2026")["config"], {})
check("2f ...and resolve_terms over it is byte-identical to the DEFAULTS",
      {k: bt.resolve_terms(bt.config_in_force([], LUX, "July 2026")["config"])[k]
       for k in bt.DEFAULTS}, dict(bt.DEFAULTS))


section("3. A month EARLIER than every declared row keeps the DEFAULTS")
for p in ("February 2026", "January 2026", "December 2025", "2026-02"):
    r = bt.config_in_force(LIVE, ORG, p)
    check(f"3a {p} declares nothing", r["basis"], bt.IN_FORCE_NONE)
    check(f"3b {p} is not back-dated into March's row", r["config"], {})
check("3c ...so a closed earlier month is never re-scored",
      bt.resolve_terms(bt.config_in_force(LIVE, ORG, "February 2026")["config"])["upgrade_flat"], 20)


section("4. AN EXACT ROW ALWAYS WINS — under every period spelling")
check("4a '2026-05' finds May's own row, not April's",
      bt.config_in_force(LIVE, ORG, "2026-05")["declared_in"], "May 2026")
check("4b '2026-05' is EXACT, not inherited",
      bt.config_in_force(LIVE, ORG, "2026-05")["basis"], bt.IN_FORCE_EXACT)
check("4c 'May 2026' likewise", bt.config_in_force(LIVE, ORG, "May 2026")["basis"], bt.IN_FORCE_EXACT)
check("4d 'may 2026' (lower case)", bt.config_in_force(LIVE, ORG, "may 2026")["basis"], bt.IN_FORCE_EXACT)
check("4e 'Sept 2026' (the abbreviation §30.15 accepts)",
      bt.config_in_force(LIVE, ORG, "Sept 2026")["declared_in"], "September 2026")
check("4f '2026-5' (one-digit month)", bt.config_in_force(LIVE, ORG, "2026-5")["declared_in"], "May 2026")
# A row STORED under the numeric spelling is the same month as one asked for by name.
NUMERIC = LIVE + [{"org_id": ORG, "period": "2026-11", "upgrade_flat": 7}]
check("4g a row stored as '2026-11' is found by 'November 2026'",
      bt.config_in_force(NUMERIC, ORG, "November 2026")["basis"], bt.IN_FORCE_EXACT)
check("4h ...and its value is used", bt.resolve_terms(
      bt.config_in_force(NUMERIC, ORG, "November 2026")["config"])["upgrade_flat"], 7)
# Both spellings present for one month: the CANONICAL spelling wins, deterministically, in either
# row order — the rule `router._calc_inputs` already applied, now in one place.
DUPES = [{"org_id": ORG, "period": "2026-11", "upgrade_flat": 1},
         {"org_id": ORG, "period": "November 2026", "upgrade_flat": 2}]
check("4i two spellings of one month: the canonical row wins",
      bt.config_in_force(DUPES, ORG, "November 2026")["config"]["upgrade_flat"], 2)
check("4j ...in either row order",
      bt.config_in_force(list(reversed(DUPES)), ORG, "November 2026")["config"]["upgrade_flat"], 2)
check("4k carry-forward also tolerates a numeric stored spelling",
      bt.config_in_force([{"org_id": ORG, "period": "2026-10", "upgrade_flat": 0}], ORG,
                         "November 2026")["declared_in"], "October 2026")
check("4l a row whose period cannot be read never wins a carry",
      bt.config_in_force([{"org_id": ORG, "period": "Q4", "upgrade_flat": 99},
                          {"org_id": ORG, "period": "October 2026", "upgrade_flat": 0}],
                         ORG, "November 2026")["declared_in"], "October 2026")
check("4m ...and junk alone declares nothing",
      bt.config_in_force([{"org_id": ORG, "period": "Q4", "upgrade_flat": 99}], ORG,
                         "November 2026")["basis"], bt.IN_FORCE_NONE)


section("5. CROSS-TENANT — one org's declaration can NEVER be read by another org")
MIXED = LIVE + [{"org_id": LUX, "period": "November 2026", "upgrade_flat": 99},
                {"org_id": VZ, "period": "October 2026", "upgrade_flat": 77}]
r_lux = bt.config_in_force(MIXED, LUX, "November 2026")
check("5a Luxelink reads ITS OWN November row", r_lux["config"].get("upgrade_flat"), 99)
r_cfz = bt.config_in_force(MIXED, ORG, "November 2026")
check("5b Cellfonz does NOT see Luxelink's November row", r_cfz["declared_in"], "October 2026")
check("5c ...and gets its own declared 0", r_cfz["config"].get("upgrade_flat"), 0)
r_vz = bt.config_in_force(MIXED, VZ, "December 2026")
check("5d Vzone carries only its own October", r_vz["config"].get("upgrade_flat"), 77)
ok("5e a row with NO org_id is never claimed by any org",
   bt.config_in_force([{"period": "October 2026", "upgrade_flat": 42}], ORG,
                      "November 2026")["config"] == {},
   "an unscoped row must not become somebody's rates")
import inspect  # noqa: E402
_sig = inspect.signature(bt.config_in_force)
ok("5f org_id is a REQUIRED argument — a caller that has not asked the org cannot answer",
   "org_id" in _sig.parameters and _sig.parameters["org_id"].default is inspect.Parameter.empty,
   f"signature {_sig}")
_rsig = inspect.signature(bt.read_config_in_force)
ok("5f2 ...and so is the reader's",
   "org_id" in _rsig.parameters and _rsig.parameters["org_id"].default is inspect.Parameter.empty,
   f"signature {_rsig}")
check("5g an org with rows only AFTER the period declares nothing",
      bt.config_in_force([{"org_id": LUX, "period": "December 2026", "upgrade_flat": 5}], LUX,
                         "November 2026")["basis"], bt.IN_FORCE_NONE)


section("6. A MONTH NAME WITH NO YEAR IS REFUSED, not ordered (§CORE-66)")
for p in ("november", "November", "nov", "sept"):
    r = bt.config_in_force(LIVE, ORG, p)
    check(f"6a {p!r} is refused", r["basis"], bt.IN_FORCE_REFUSED)
    check(f"6b {p!r} resolves no config", r["config"], {})
    ok(f"6c {p!r} carries the one home's refusal sentence",
       "names a month but no year" in (r["refusal"] or ""), repr(r["refusal"]))
    check(f"6d {p!r} never carries a declaration", r["declared_in"], None)
ok("6e the refusal sentence is the ONE home's, not a second copy",
   bt.config_in_force(LIVE, ORG, "november")["refusal"]
   == __import__("app.modules.account._period", fromlist=["x"]).incomplete_period_reason("november"))
# 'Q3' / '' are NOT month periods: they are left alone (no carry, no refusal) exactly as before.
for p in ("Q3", "", None, "FY26"):
    r = bt.config_in_force(LIVE, ORG, p)
    check(f"6f {p!r} is not a period — no carry, no refusal", (r["basis"], r["config"]),
          (bt.IN_FORCE_NONE, {}))
    check(f"6g {p!r} is not refused either", r["refusal"], "")


section("7. THE READER — one fetch, org-scoped, degrades rather than 500s")
class _FakeQ:
    def __init__(self, rows): self._rows, self._org = rows, None
    def select(self, *_a, **_k): return self
    def eq(self, col, val):
        if col == "org_id":
            self._org = val
        return self
    def limit(self, *_a): return self
    def execute(self):
        class R: pass
        r = R()
        r.data = [x for x in self._rows if self._org is None or x.get("org_id") == self._org]
        return r


class _FakeClient:
    def __init__(self, rows, boom=False): self._rows, self._boom = rows, boom
    def schema(self, _s): return self
    def table(self, name):
        if self._boom:
            raise RuntimeError("relation does not exist")
        assert name == "payout_config", name
        return _FakeQ(self._rows)


r = bt.read_config_in_force(_FakeClient(LIVE + [{"org_id": LUX, "period": "November 2026",
                                                 "upgrade_flat": 99}]), ORG, "November 2026")
check("7a the reader filters org_id in the QUERY", r["config"].get("upgrade_flat"), 0)
check("7b ...and inherits October", r["declared_in"], "October 2026")
check("7c a failing read degrades to no declaration, never raises",
      bt.read_config_in_force(_FakeClient([], boom=True), ORG, "November 2026")["basis"],
      bt.IN_FORCE_NONE)
check("7d cfg_in_force is the same answer's config",
      bt.cfg_in_force(_FakeClient(LIVE), ORG, "November 2026"),
      bt.config_in_force(LIVE, ORG, "November 2026")["config"])
ok("7e the reader never hands back a row that is not the org's",
   all(x.get("org_id") in (None, ORG) for x in [bt.cfg_in_force(_FakeClient(LIVE), ORG, "July 2026")]))


section("8. PROVENANCE — an inherited row is never presented as a declared one")
nov = bt.config_in_force(LIVE, ORG, "November 2026")
ok("8a the answer names the month it came from", nov["declared_in"] == "October 2026")
ok("8b ...and the month that was asked about", nov["period"] == "November 2026")
ok("8c the three bases are distinguishable",
   len({bt.IN_FORCE_EXACT, bt.IN_FORCE_INHERITED, bt.IN_FORCE_NONE, bt.IN_FORCE_REFUSED}) == 4)
ok("8d an EXACT answer names its own month",
   bt.config_in_force(LIVE, ORG, "October 2026")["declared_in"] == "October 2026")
ok("8e the config a surface shows carries no private keys",
   all(not str(k).startswith("_") for k in nov["config"]))
ok("8f the returned config is a COPY — a caller cannot mutate the stored row",
   (lambda c: (c.__setitem__("upgrade_flat", 999),
               bt.config_in_force(LIVE, ORG, "November 2026")["config"]["upgrade_flat"] == 0)[1])(
       bt.config_in_force(LIVE, ORG, "November 2026")["config"]))


section("9. ARMED — the assertions above must be able to fail")
_before = len(FAIL)
check("9-armed carry-forward is real", bt.config_in_force(LIVE, ORG, "November 2026")["config"], {})
check("9-armed the refusal is real", bt.config_in_force(LIVE, ORG, "november")["basis"],
      bt.IN_FORCE_INHERITED)
_fired = len(FAIL) - _before
if _fired == 2:
    FAIL[:] = FAIL[:_before]
    PASS.append("9 both negative controls fired (the assertions above are live)")
else:
    FAIL.append(f"9 ARMING FAILED — {_fired}/2 negative controls were missed.")

print(f"\n{'=' * 78}")
for f in FAIL:
    print(f"  ✗ {f}")
print(f"  PASS {len(PASS)} / {len(PASS) + len(FAIL)}")
print(f"{'=' * 78}")
sys.exit(1 if FAIL else 0)
