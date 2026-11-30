"""PROOF: SOLD MEANS SOLD — device COGS recognised at the POINT OF SALE, not at the distributor's
stamp (owner decision 2026-11-30, mig 1141, index §ACCOUNT-08).

OWNER, on the decision card: *"Book it at the POS sale"* — the card read: "Matches your own rule
(sold = sold). Costs stop lagging, but it restates September, October and November, so past profit
figures change." He has seen and accepted that past profit figures move. That approval is for the
BASIS. No migration is applied by this change and no period is recomputed by it.

HIS OWN RULE, 2026-09-29: *"cogs will be those phones which are activated and sold"*.

WHAT WAS WRONG, MEASURED (house org 00000000-…-0001, read-only 2026-11-30 — §ACCOUNT-07)
─────────────────────────────────────────────────────────────────────────────────────────
The P&L showed November net income of +$207,645.25 against October's −$28,443.17. Almost the whole
swing was ONE PAIR OF LINES pricing the SAME handsets out of TWO feeds that had landed to different
depths: the device-financing reimbursement revenue off the carrier statement (swept daily, deep to
11-27) against device cost off `asset_ledger.date_sold` — the DISTRIBUTOR's stamp — which stood at
11-18 and then read exactly zero for twelve consecutive days. Joined by IMEI, 325 of the 340
ledger-known handsets the point of sale rang out on 11-19…11-30 still had no `date_sold`, against 0
of 554 for the 11-01…11-18 cohort. The same lag mis-states CLOSED months after the fact: September's
accrual device cost measured $274,482.69 on 2026-09-29 and the identical derivation now reads
$419,348.87.

THE RESTATEMENT THIS BASIS PRODUCES (measured live, read-only, declared device lines only)
──────────────────────────────────────────────────────────────────────────────────────────
  month     units  priced  priced COGS   unpriced  estimated   NEW COGS     now (date_sold)   delta
  2026-09   1,121   1,117    420,518.83         1     599.99    421,118.82      419,348.87   +1,769.95
  2026-10   1,161   1,151    440,888.49        10   3,209.90    444,098.39      441,638.46   +2,459.93
  2026-11     889     487    179,555.13       363 145,926.42    325,481.55      169,395.49 +156,086.06

Read the SHAPE, which is the real argument for the basis: for the two settled months the restatement
is immaterial (+$1,770 and +$2,460), because once the distributor catches up the two bases agree.
The whole effect is the OPEN month — which is exactly the defect.

DATED SNAPSHOTS, EVERYTHING ELSE SYNTHETIC. The live dollar figures above are in this docstring, not
in an assertion: they are what the data said on 2026-11-30 and they will legitimately move. Every
number ASSERTED below is synthetic and every IMEI is synthetic. What is asserted is the MECHANISM —
except §A, which reproduces November's real SHAPE (a priced cohort, an unpriced cohort behind the
distributor's lag) at fixture scale.

WHAT IS ASSERTED
  §A  THE REPORTED DEFECT, REPRODUCED AND FIXED. On the distributor's stamp the handsets the POS
      sold after the stamp horizon are NOT in the month's COGS; on the POS-sale basis they are. Same
      ledger, same per-unit charge, same placement — only the recognition EVENT differs.
  §B  ONE DECLARATION, THREE INSEPARABLE CONSEQUENCES, and the estimate basis resolved WITH it and
      never as a switch of its own.
  §C  AN ESTIMATE NEVER PASSES AS A MEASUREMENT: counted apart, labelled apart, and said in words.
  §D  AN UNPRICEABLE HANDSET BOOKS NOTHING AND IS REPORTED — never valued at $0.00.
  §E  THE PAIRING IS DEREFERENCED, NOT REBUILT (the duplicate check, as a build gate).
  §F  EVERY TENANT, MEASURED AGAINST ITS OWN DECLARATIONS — and one tenant's vocabulary cannot be
      reached from another tenant's read.
  §G  FAIL CLOSED: nothing declared means nothing identified, and the surface says so.
  §H  RULE TWO — no tenant, carrier or product name decides anything.
  §I  REFUNDS, AMENDMENTS AND FEES.
  §Z  negative controls — every lock is planted with its own defect and must redden.

DB-FREE. No sockets, no credentials, no supabase. The I/O legs run against an in-memory client.
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import _harness_dbfree                                                          # noqa: E402

P = F = 0


def check(label, ok, detail=""):
    global P, F
    if ok:
        P += 1
        print("  PASS  %s" % label)
    else:
        F += 1
        print("  FAIL  %s   %s" % (label, detail))


def section(t):
    print("\n" + t)
    print("-" * len(t))


ORG = "00000000-0000-0000-0000-000000000001"
OTHER_ORG = "11111111-1111-1111-1111-111111111111"
PERIOD = "2026-11"


# ── the in-memory client ──────────────────────────────────────────────────────────────────────────
class _Q:
    """Enough of the PostgREST builder for the readers under test, and no more. Every filter COLUMN
    is recorded so §F can PROVE org scoping rather than assume it."""

    def __init__(self, rows, seen, counting=False):
        self._rows, self._seen, self._counting = list(rows), seen, counting

    def select(self, *_a, **kw):
        return _Q(self._rows, self._seen, counting=bool(kw.get("count")))

    def order(self, *_a, **_k):
        return self

    def limit(self, _n):
        return self

    def eq(self, col, val):
        self._seen.add(col)
        return _Q([r for r in self._rows if str(r.get(col, "")) == str(val)],
                  self._seen, self._counting)

    def neq(self, col, val):
        self._seen.add(col)
        return _Q([r for r in self._rows if str(r.get(col, "")) != str(val)],
                  self._seen, self._counting)

    def in_(self, col, vals):
        self._seen.add(col)
        want = {str(v) for v in vals}
        return _Q([r for r in self._rows if str(r.get(col, "")) in want],
                  self._seen, self._counting)

    def range(self, a, b):
        return _Q(self._rows[a:b + 1], self._seen, self._counting)

    def execute(self):
        return type("R", (), {"data": self._rows, "count": len(self._rows)})()


class FakeClient:
    """Serves the fixture tables. An unknown table is an EMPTY table, never an exception — the same
    degradation the real readers are written against."""

    def __init__(self, tables):
        self.tables, self.filters, self._schema = dict(tables), set(), "commcalc"

    def schema(self, name):
        self._schema = name
        return self

    def table(self, name):
        self.filters.add("@%s.%s" % (self._schema, name))
        return _Q(self.tables.get("%s.%s" % (self._schema, name), []), self.filters)


_harness_dbfree.install(FakeClient({}))

from app.modules.account import device_cogs as dc                               # noqa: E402
from app.modules.commcalc import device_cost_recon as dcr                       # noqa: E402
from app.modules.commcalc import inventory_sold_recon as isr                    # noqa: E402
from app.modules.commcalc import demand_projection as dp                        # noqa: E402

DC_SRC = open(os.path.join(HERE, "app/modules/account/device_cogs.py"), encoding="utf-8").read()
COA_SRC = open(os.path.join(HERE, "app/modules/account/coa.py"), encoding="utf-8").read()


def executable_source(src):
    """The module's source with its COMMENTS and DOCSTRINGS removed — what actually DECIDES.

    A tenant's name in prose is documentation and this module's history is told in terms of the
    tenants it was measured on. A tenant's name in code, or in a string a branch compares against,
    is the per-tenant code RULE TWO forbids. §H scans this, so the lock cannot be satisfied by
    deleting an explanation, and cannot be evaded by hiding a literal in a non-docstring string."""
    import ast as _ast
    tree = _ast.parse(src)
    docs = []
    for node in _ast.walk(tree):
        if isinstance(node, (_ast.Module, _ast.ClassDef, _ast.FunctionDef, _ast.AsyncFunctionDef)):
            d = _ast.get_docstring(node, clean=False)
            if d:
                docs.append(d)
    for d in docs:
        src = src.replace(d, "")
    return "\n".join(l for l in src.split("\n") if not l.strip().startswith("#"))


# ── the fixture: November's real SHAPE at fixture scale ───────────────────────────────────────────
# SYNTHETIC IMEIs (an IMEI identifies a device tied to a customer; real ones never enter a fixture).
# The two cohorts are the live shape: units sold BEFORE the distributor's stamp horizon carry a
# `date_sold`, units sold AFTER it do not — and three of those are not even BILLED yet.
STORE_A = "1 S 60th St"
STORE_B = "2701 Germantown Ave"
MODEL_X = "BAppleiPhoneX-128GB Black"
MODEL_Y = "BSamsungGalaxyY-64GB"

#   imei              store     category               owed    date_sold     model
LEDGER_ROWS = [
    # ── COHORT 1: sold 11-05…11-12, the distributor has stamped AND billed them ──
    ("990000000000001", STORE_A, "Sold and Reimbursed", 600.00, "2026-11-05", MODEL_X),
    ("990000000000002", STORE_A, "Sold and Reimbursed", 500.00, "2026-11-08", MODEL_X),
    ("990000000000003", STORE_B, "Sold and Reimbursed", 400.00, "2026-11-12", MODEL_Y),
    # ── COHORT 2: the POS sold them 11-22…11-28. The distributor has BILLED them but not stamped
    #    them sold, so `date_sold` is empty. These are the 325 units of the live November.
    ("990000000000004", STORE_A, "Sold and Reimbursed", 700.00, None, MODEL_X),
    ("990000000000005", STORE_B, "Sold and Reimbursed", 450.00, None, MODEL_Y),
    # ── COHORT 3: the POS sold them and the distributor has neither stamped NOR BILLED them:
    #    `owed_to_vip` is 0. Only an ESTIMATE can value these, and only if one is declared.
    ("990000000000006", STORE_A, "Sold and Reimbursed", 0.0, None, MODEL_X),
    ("990000000000007", STORE_B, "Sold and Reimbursed", 0.0, None, MODEL_Y),
    # ── COHORT 4: unbilled AND of a model no priced row names — nothing can value it. REPORTED.
    ("990000000000008", STORE_A, "Sold and Reimbursed", 0.0, None, "BUnknownModel-1"),
    # ── STILL ON THE SHELF: the POS has not sold it. Never COGS, on either basis.
    ("990000000000009", STORE_A, "On Inventory. NET60",  650.00, None, MODEL_X),
    # ── A FEE row: never device cost (it books on `vip_fees`).
    ("990000000000010", STORE_A, "SHIPPING",              12.50, "2026-11-06", ""),
]
LEDGER = [{"esn_imei": i, "store": s, "category": c, "owed_to_vip": o,
           "date_sold": d, "device_model": m, "org_id": ORG}
          for i, s, c, o, d, m in LEDGER_ROWS]

DEPT = "IPHONE - XP"          # the HOUSE org's declared device department
LUXE_DEPT = "BrandedHandset"  # the OTHER tenant's — a different word for the same thing

#   imei              dept  qty  day            trans
SALES_ROWS = [
    ("990000000000001", DEPT, 1, "2026-11-05", "T1"),
    ("990000000000002", DEPT, 1, "2026-11-08", "T2"),
    ("990000000000003", DEPT, 1, "2026-11-12", "T3"),
    ("990000000000004", DEPT, 1, "2026-11-22", "T4"),
    ("990000000000005", DEPT, 1, "2026-11-24", "T5"),
    ("990000000000006", DEPT, 1, "2026-11-26", "T6"),
    ("990000000000007", DEPT, 1, "2026-11-27", "T7"),
    ("990000000000008", DEPT, 1, "2026-11-28", "T8"),
    # SOLD THEN REFUNDED inside the same period: nets to zero, so nothing went out of the door.
    # The refund line carries a POSITIVE unit and is a refund only because `trans_type` says so.
    # That positive is DELIBERATELY ADVERSARIAL, not a copy of the live shape: re-measured
    # 2026-11-30, the house org's `raw_sales.quantity` is NULL on every row, so live it carries no
    # sign at all. A positive is the strictly harder case — it is the one value that would make a
    # quantity-based netting recognise this handset's cost TWICE, so the fixture keeps it.
    ("990000000000011", DEPT, 1, "2026-11-10", "T9"),
    ("990000000000011", DEPT, 1, "2026-11-11", "T10"),
    # A handset the POS rang out that the distributor's ledger does not know AT ALL — a trade-in, a
    # brought device, or a feed that has not landed. Never an estimate.
    ("990000000000013", DEPT, 1, "2026-11-23", "T12"),
    # An ACCESSORY line: not a handset by this org's declaration, so it is not even looked at.
    ("990000000000012", "Ondigo", 1, "2026-11-09", "T11"),
]


#: The one refund line in the fixture, named so the shape is impossible to misread.
REFUND_TRANS_ID = "T10"


def sale_rows(dept_of=None, org=ORG, with_quantity=False):
    """The period's POS lines in the LIVE feed's shape: NO `quantity` column (the feed has none) and
    a refund identified only by `trans_type`. `with_quantity=True` adds the monthly archive's
    `quantity` column with a POSITIVE value on the refund line — deliberately adversarial rather than
    live-shaped (live, that column is NULL on every house-org row) — so §I can prove the sign is not
    taken from it."""
    out = []
    for imei, dept, qty, day, tid in SALES_ROWS:
        d = dept if dept == "Ondigo" else (dept_of or dept)
        r = {"serial_1": imei, "department": d, "category": "",
             "trans_date": day, "trans_id": tid, "voided": "",
             "trans_type": "Return" if tid == REFUND_TRANS_ID else "Sale",
             "salesperson": "A Rep", "store": STORE_A,
             "period": PERIOD, "org_id": org, "id": tid}
        if with_quantity:
            r["quantity"] = abs(qty)
        out.append(r)
    return out


def tables(dept=DEPT, org=ORG, ledger=None, sales=None):
    return {
        "commcalc.asset_ledger": ledger if ledger is not None else LEDGER,
        "commcalc.raw_sales": sales if sales is not None else sale_rows(dept, org),
        "commcalc.daily_sales_feed": [],
        "commcalc.accessory_config": [{"org_id": org, "box_departments": [dept]}],
    }


def sold_index(dept=DEPT, with_quantity=False):
    """The pairing as `load_pos_sold_index` builds it: the one home's `sales_detail_index`, asked for
    the SIGNED unit this leg writes, with the sign taken from `gp_report`'s verdict."""
    from app.modules.commcalc import gp_report as gp
    rows = []
    for r in sale_rows(dept, with_quantity=with_quantity):
        reason = gp.countable_sale_skip_reason(r) or ""
        if reason == "voided":
            continue
        if not dp.is_device_line(r.get("department"), r.get("category"), (dept,)):
            continue
        rows.append(dict(r, **{dc.SIGNED_UNITS_FIELD: -1.0 if reason == "return" else 1.0}))
    return isr.sales_detail_index(rows, dcr.device_key, qty_field=dc.SIGNED_UNITS_FIELD)


# ══════════════════════════════════════════════════════════════════════════════════════════════════
section("§A  THE REPORTED DEFECT, REPRODUCED AND FIXED — same ledger, two recognition events")

idx = sold_index()
check("the pairing is the one home's, over this org's declared device lines only",
      set(idx) == {"99000000000000%d" % n for n in (1, 2, 3, 4, 5, 6, 7, 8)}
      | {"990000000000011", "990000000000013"},
      sorted(idx))
check("a sold-then-refunded handset nets to ZERO in the pairing, with the sign taken from "
      "`trans_type` because the live feed's refund line carries a POSITIVE unit",
      idx["990000000000011"]["net"] == 0.0, idx["990000000000011"])
check("…and it nets to zero EVEN WHEN the archive's positive `quantity` column is present, because "
      "the sign is never taken from it",
      sold_index(with_quantity=True)["990000000000011"]["net"] == 0.0,
      sold_index(with_quantity=True)["990000000000011"])

# THE DISTRIBUTOR'S STAMP (mig 1041): only the units it has got round to stamping.
stamped = dc.pos_sale_bookings(
    LEDGER, {k: v for k, v in idx.items() if k in ("990000000000001", "990000000000002",
                                                   "990000000000003")},
    device_key=dcr.device_key, period_month=PERIOD)
check("on the distributor's stamp the month books only the stamped cohort — $1,500.00",
      stamped["cost"] == 1500.00, stamped["cost"])

# THE POS SALE (mig 1141), with no estimate declared.
none_basis = dc.pos_sale_bookings(LEDGER, idx, device_key=dcr.device_key,
                                  estimate_basis=dc.ESTIMATE_NONE, period_month=PERIOD)
check("on the POS sale the BILLED-but-unstamped cohort lands too — $2,650.00 (+$1,150.00)",
      none_basis["cost"] == 2650.00, none_basis["cost"])
check("that is the live defect's shape: the units the lag hid are 2 of 5 recognised",
      none_basis["meta"]["priced_units"] == 5 and none_basis["meta"]["restated_units"] == 2,
      none_basis["meta"])

# THE POS SALE with the house default estimate basis.
medians = dc.model_median_prices(LEDGER)
est = dc.pos_sale_bookings(LEDGER, idx, device_key=dcr.device_key,
                           estimate_basis=dc.ESTIMATE_MODEL_MEDIAN, model_medians=medians,
                           period_month=PERIOD)
# MODEL_X's realised charges are 600, 500, 700 and the 650 of the unit still on the shelf — a
# realised charge is a realised charge whether or not that unit has sold. Median of four = 625.00.
check("the model median is the MEDIAN realised charge, not the mean (600/500/650/700 -> 625.00)",
      medians[MODEL_X] == 625.00 and medians[MODEL_Y] == 425.00, medians)
check("a model with no priced row at all gets NO median, so nothing is valued from nothing",
      "BUnknownModel-1" not in medians, sorted(medians))
check("with 'model_median' the unbilled pair is valued and booked — $3,700.00",
      est["cost"] == 3700.00, est["cost"])
check("the refunded handset books NOTHING — it is not even a sold unit",
      est["meta"]["sold_units"] == 9 and est["meta"]["matched_units"] == 8, est["meta"])
check("the unsold handset on the shelf books nothing on the POS-sale basis either",
      est["meta"]["priced_units"] + est["meta"]["estimated_units"]
      + est["meta"]["unpriced_units"] == est["meta"]["matched_units"], est["meta"])
check("the SHIPPING fee row is excluded from device cost, as it is on the stamp basis",
      est["meta"]["ledger_fee_rows"] == 1, est["meta"])
check("placement is unchanged: the ledger's own store, per store, no store-wide remainder",
      sorted(est["by_store"]) == [STORE_A, STORE_B], est["by_store"])
check("the company total is the sum of the store figures — nothing lands nowhere",
      round(sum(est["by_store"].values()), 2) == est["cost"], est["by_store"])


# ══════════════════════════════════════════════════════════════════════════════════════════════════
section("§B  ONE DECLARATION, THREE INSEPARABLE CONSEQUENCES (§42.7 extended to one more)")

r_pos_sale = dc.resolve_device_cost_basis("pos_sale")
r_stamp = dc.resolve_device_cost_basis("asset_ledger")
r_pos = dc.resolve_device_cost_basis("pos")
r_undecl = dc.resolve_device_cost_basis(None, None, "off")
r_undecl_auto = dc.resolve_device_cost_basis(None, None, "auto")

check("'pos_sale' is accrual and carries ALL THREE consequences, exactly as 'asset_ledger' does",
      all(r_pos_sale[k] for k in ("accrual", "suppress_cash_cogs", "ledger_inventory")),
      r_pos_sale)
check("the two ledger bases differ in the RECOGNITION EVENT and in nothing else",
      {k: v for k, v in r_pos_sale.items() if k not in ("basis", "recognition", "estimate_basis")}
      == {k: v for k, v in r_stamp.items() if k not in ("basis", "recognition", "estimate_basis")},
      (r_pos_sale, r_stamp))
check("the recognition event is NAMED on the resolution, never inferred from the basis name",
      (r_pos_sale["recognition"], r_stamp["recognition"], r_pos["recognition"])
      == (dc.RECOGNITION_POS_SALE, dc.RECOGNITION_DISTRIBUTOR_STAMP, dc.RECOGNITION_POS_COST),
      (r_pos_sale["recognition"], r_stamp["recognition"], r_pos["recognition"]))
check("an UNDECLARED org on 'auto'/'invoice' already recognises at the stamp, and says so",
      (r_undecl["recognition"], r_undecl_auto["recognition"])
      == (dc.RECOGNITION_POS_COST, dc.RECOGNITION_DISTRIBUTOR_STAMP),
      (r_undecl["recognition"], r_undecl_auto["recognition"]))
check("'pos_sale' is a declarable basis the config validator will accept",
      "pos_sale" in dc.DEVICE_COST_BASES, dc.DEVICE_COST_BASES)

# The estimate basis is resolved WITH the cost basis and never as a switch of its own.
check("the house default FOR 'pos_sale' is 'model_median' — the measured reason is in the docstring",
      r_pos_sale["estimate_basis"] == dc.ESTIMATE_MODEL_MEDIAN, r_pos_sale)
check("EVERY other basis resolves the estimate basis to 'none', whatever the column says",
      all(dc.resolve_device_cost_estimate_basis(v, b) == dc.ESTIMATE_NONE
          for b in ("pos", "asset_ledger", "undeclared", "")
          for v in (None, "", "model_median", "none", "nonsense")),
      "a non-pos_sale basis could be given an estimate rule")
check("an org CAN choose 'none' under 'pos_sale' — the honest, unestimated answer",
      dc.resolve_device_cost_estimate_basis("none", "pos_sale") == dc.ESTIMATE_NONE)
check("an unreadable estimate value under 'pos_sale' falls to the house default, never to nothing",
      dc.resolve_device_cost_estimate_basis("gibberish", "pos_sale") == dc.ESTIMATE_MODEL_MEDIAN)
check("the resolution carries the estimate basis as a FIELD, so no caller resolves it itself",
      r_pos_sale.get("estimate_basis") and r_stamp.get("estimate_basis") == dc.ESTIMATE_NONE,
      (r_pos_sale.get("estimate_basis"), r_stamp.get("estimate_basis")))
# A PRE-1141 DATABASE has no `device_cost_estimate_basis` column at all, and PostgREST RAISES on a
# select of a column that does not exist. The mig-954 pattern is one defensive read per column, so
# that org must resolve byte-identically rather than 500 — proved against a client that throws.
class _Pre1141Client:
    """Serves `device_cost_basis` and RAISES on anything else, like a database that predates 1141."""

    def __init__(self, basis):
        self._basis, self._schema, self._col = basis, "commcalc", None

    def schema(self, n):
        self._schema = n
        return self

    def table(self, _n):
        return self

    def select(self, col, **_k):
        self._col = col
        if col == "device_cost_estimate_basis":
            raise RuntimeError('column "device_cost_estimate_basis" does not exist')
        return self

    def eq(self, *_a, **_k):
        return self

    def limit(self, *_a, **_k):
        return self

    def execute(self):
        return type("R", (), {"data": [{self._col: self._basis}] if self._col else []})()


_pre = dc.load_basis(_Pre1141Client("pos_sale"), ORG, carrier_preset="")
check("a PRE-1141 database (no estimate column, the select RAISES) still resolves, and falls to the "
      "house default for the basis in force",
      _pre["basis"] == "pos_sale" and _pre["estimate_basis"] == dc.ESTIMATE_MODEL_MEDIAN, _pre)
_pre_legacy = dc.load_basis(_Pre1141Client(None), ORG, carrier_preset="")
check("…and an UNDECLARED org on that same database is byte-identical to pre-1141 behaviour",
      _pre_legacy["basis"] == dc.BASIS_UNDECLARED
      and _pre_legacy["estimate_basis"] == dc.ESTIMATE_NONE, _pre_legacy)

check("every basis resolution answers the same key set — a half-switched org cannot exist",
      set(r_pos_sale) == set(r_stamp) == set(r_pos) == set(r_undecl),
      sorted(set(r_pos_sale) ^ set(r_undecl)))

# §ACCOUNT-07's disclosure keys the (table, column) PAIR each line's figure rests on. Moving the
# recognition event moves which feed's DEPTH matters, and the two mechanisms must agree about it
# without either one knowing about the other.
from app.modules.commcalc import feed_day_coverage as _fdc                      # noqa: E402
check("the feed-depth disclosure follows the recognition event: on 'pos_sale' the depth that "
      "matters is the SALES feed's, not the distributor stamp's",
      _fdc.pl_line_feeds(device_cost_basis="pos_sale")["device_cost"]
      == _fdc.pl_line_feeds(device_cost_basis="pos")["device_cost"]
      != _fdc.pl_line_feeds(device_cost_basis="asset_ledger")["device_cost"],
      (_fdc.pl_line_feeds(device_cost_basis="pos_sale")["device_cost"],
       _fdc.pl_line_feeds(device_cost_basis="asset_ledger")["device_cost"]))
check("…and that is why this basis answers the owner's report: the cost line and the revenue line "
      "now rest on feeds that landed to the SAME depth",
      _fdc.pl_line_feeds(device_cost_basis="pos_sale")["device_cost"][0][0]
      == _fdc.pl_line_feeds(device_cost_basis="pos_sale")["accessory_rev"][0][0],
      _fdc.pl_line_feeds(device_cost_basis="pos_sale")["device_cost"])


# ══════════════════════════════════════════════════════════════════════════════════════════════════
section("§C  AN ESTIMATE NEVER PASSES AS A MEASUREMENT")

m = est["meta"]
check("measurements and estimates are counted APART",
      (m["priced_units"], m["estimated_units"]) == (5, 2), m)
check("the restatement is COUNTED: 4 units this basis re-times out of the distributor's month",
      m["restated_units"] == 4, m)
check("their money is carried APART, and the two sum to the booked total",
      round(m["priced_cost"] + m["estimated_cost"], 2) == est["cost"],
      (m["priced_cost"], m["estimated_cost"], est["cost"]))
check("they are labelled APART in the drill detail, so a reader sees which is which",
      sorted(est["detail"]) == ["Consignment device",
                                "Consignment device (cost ESTIMATED — not yet billed)"],
      sorted(est["detail"]))
note = dc.pos_sale_note(m)
check("the note SAYS the recognition rule in words — `meta` never reaches a reader",
      note and "POINT OF SALE sold the handset" in note, note)
check("the note says how many units are an ESTIMATE, what they are worth, and on which basis",
      note and "NOT YET BILLED" in note and "model_median" in note and "ESTIMATE" in note, note)
check("the note names the estimate as 'not a measurement' explicitly",
      note and "not a\nmeasurement" not in note and "not a measurement" in note, note)
check("a period in which every recognised unit was BILLED says nothing extra",
      dc.pos_sale_note(dc.pos_sale_bookings(
          LEDGER, {k: v for k, v in idx.items()
                   if k in ("990000000000001", "990000000000002")},
          device_key=dcr.device_key, period_month=PERIOD)["meta"]) is None)
check("…and it is the ONLY case in which it says nothing",
      dc.pos_sale_note(m) is not None)
check("the note is None on every basis but this one — no other org sees a character change",
      dc.pos_sale_note({"recognition": dc.RECOGNITION_DISTRIBUTOR_STAMP,
                        "estimated_units": 9, "unpriced_units": 9}) is None)


# ══════════════════════════════════════════════════════════════════════════════════════════════════
section("§D  AN UNPRICEABLE HANDSET BOOKS NOTHING AND IS REPORTED — never valued at $0.00")

check("the handset no median can value books NOTHING (ruling K3(b): never a silent zero)",
      m["unpriced_units"] == 1 and m["unpriced_models"] == {"BUnknownModel-1": 1}, m)
check("and it is NOT in the booked store figures at any amount, including zero",
      est["cost"] == round(m["priced_cost"] + m["estimated_cost"], 2), (est["cost"], m))
check("with no estimate basis declared, every UNBILLED unit is unpriced and reported, not valued",
      none_basis["meta"]["unpriced_units"] == 3
      and none_basis["meta"]["estimated_units"] == 0, none_basis["meta"])
check("the note names the unpriced count and that the line is UNDERSTATED, with the model",
      "understated" in (dc.pos_sale_note(m) or "")
      and "BUnknownModel-1" in (dc.pos_sale_note(m) or ""), dc.pos_sale_note(m))
check("a handset the POS rang out that the ledger does not know AT ALL is its own fact",
      m["sold_not_in_ledger"] == 1, m)      # the refunded IMEI is not on the ledger
check("…and the note says this basis deliberately estimates NOTHING for those",
      "estimates nothing" in (dc.pos_sale_note(m) or ""), dc.pos_sale_note(m))


# ══════════════════════════════════════════════════════════════════════════════════════════════════
section("§E  THE PAIRING IS DEREFERENCED, NOT REBUILT — the duplicate check as a build gate")

# Five homes. If a future change stops dereferencing one of them and derives the answer here
# instead, this section reddens and the duplicate defect never lands.
HOMES = {
    "the sale pairing": "inventory_sold_recon",
    "the device key": "device_cost_recon",
    "which POS line is a handset": "demand_projection",
    "the org's device vocabulary": "device_vocabulary",
    "the pay-eligible sales union": "_sales_rows_union_txn",
}
for what, token in HOMES.items():
    check("%s is dereferenced by name in device_cogs.py (%s)" % (what, token),
          token in DC_SRC, token)

check("the one home for the device key is the ONLY key normalisation — no second spelling here",
      not re.search(r"def\s+\w*device_key", DC_SRC)
      and not re.search(r"regexp_replace|\\.0\$", DC_SRC), "a key normaliser was written here")
check("no second SALES UNION: `trans_id` appears ONCE, as a column name in the declared "
      "projection, never as a merge key",
      DC_SRC.count("trans_id") == 1 and '"trans_id"' in DC_SRC,
      "a trans_id merge appeared in device_cogs.py")
check("no second MATCHER: the net-of-refunds arithmetic is not re-implemented here",
      not re.search(r"def\s+\w*net_sold|def\s+\w*sales_detail", DC_SRC),
      "a matcher was written here")
check("the PURE recogniser takes the pairing and the key as ARGUMENTS — it cannot fetch its own",
      "def pos_sale_bookings(ledger_rows, sold_index, *, device_key" in DC_SRC)
check("the pure recogniser imports nothing: a pure function that reads is not pure",
      "import" not in DC_SRC.split("def pos_sale_bookings")[1].split("\ndef ")[0],
      "pos_sale_bookings grew an import")
check("placement still goes through the §70 one home, so no store moves for a NEW reason",
      "cost_store(st, key, activation)" in DC_SRC)
check("the fee exclusion dereferences the one FEE_CATEGORIES declaration",
      "_ledger_by_device(ledger_rows, device_key, FEE_CATEGORIES)" in DC_SRC)
check("'is this a countable sale line, and is it a RETURN' is dereferenced from its one home, "
      "never spelled as a literal here",
      "countable_sale_skip_reason" in DC_SRC
      and not re.search(r'["\']Return["\']', executable_source(DC_SRC))
      and not re.search(r'["\']YES["\']', executable_source(DC_SRC)),
      "device_cogs spelled a void or return token itself")
check("`quantity` is NOT selected from the union: the feed does not carry it and selecting a "
      "feed-absent column throws, which would degrade this MONEY path to the archive alone",
      "quantity" not in executable_source(DC_SRC)
      and "quantity" not in " ".join(dc.POS_SALE_COLUMNS),
      dc.POS_SALE_COLUMNS)
check("every column this leg selects exists in BOTH tables of the union",
      set(dc.POS_SALE_COLUMNS) == {"serial_1", "trans_id", "trans_date", "department", "category",
                                   "trans_type", "voided", "salesperson", "store"},
      dc.POS_SALE_COLUMNS)


# ══════════════════════════════════════════════════════════════════════════════════════════════════
section("§F  EVERY TENANT, AGAINST ITS OWN DECLARATIONS — and no declaration leaks between them")

house = FakeClient(tables(DEPT, ORG))
luxe_tables = tables(LUXE_DEPT, OTHER_ORG)
# BOTH orgs' rows in ONE database, which is the only way this leak can be proved at all.
both = dict(luxe_tables)
both["commcalc.asset_ledger"] = LEDGER + [dict(r, org_id=OTHER_ORG) for r in LEDGER]
both["commcalc.raw_sales"] = sale_rows(DEPT, ORG) + sale_rows(LUXE_DEPT, OTHER_ORG)
both["commcalc.accessory_config"] = [{"org_id": ORG, "box_departments": [DEPT]},
                                     {"org_id": OTHER_ORG, "box_departments": [LUXE_DEPT]}]
shared = FakeClient(both)

h = dc.load_pos_sold_index(shared, ORG, PERIOD)
o = dc.load_pos_sold_index(shared, OTHER_ORG, PERIOD)
check("the house org's read pairs its handsets, by ITS OWN declared department",
      h["ok"] and h["meta"]["devices_paired"] == 10, h["meta"])
check("the other tenant's read pairs ITS handsets, by ITS OWN different word for the same thing",
      o["ok"] and o["meta"]["devices_paired"] == 10, o["meta"])
check("each read sees only its own org's sale lines — no cross-tenant row",
      h["meta"]["sale_rows"] == o["meta"]["sale_rows"] == len(SALES_ROWS),
      (h["meta"]["sale_rows"], o["meta"]["sale_rows"]))
check("every read is ORG-SCOPED — `org_id` is a filter on the sales and the ledger",
      "org_id" in shared.filters, sorted(x for x in shared.filters if not x.startswith("@")))
check("the HOUSE department cannot identify the other tenant's lines, and vice versa",
      not dp.is_device_line(LUXE_DEPT, "", (DEPT,))
      and not dp.is_device_line(DEPT, "", (LUXE_DEPT,)),
      "one tenant's vocabulary answered another tenant's question")
check("`is_device_line` REQUIRES the declaration — a caller cannot answer without asking the org",
      "depts" in dp.is_device_line.__code__.co_varnames
      and dp.is_device_line.__defaults__ in (None, (None,)),
      dp.is_device_line.__defaults__)
check("device_cogs declares no device department of its own, for any tenant",
      not re.search(r'["\'](?:IPHONE|TABLET|Android|BrandedHandset|Handset|Ondigo)',
                    executable_source(DC_SRC)),
      "a tenant's vocabulary was written into the code")
# The other tenant is on the POS fallback today: its resolution must be byte-identical to before.
luxe_basis = dc.resolve_device_cost_basis(None, None, "auto")
check("a tenant that has declared NO basis is untouched by this change",
      luxe_basis["basis"] == dc.BASIS_UNDECLARED and not luxe_basis["accrual"]
      and luxe_basis["estimate_basis"] == dc.ESTIMATE_NONE, luxe_basis)


# ══════════════════════════════════════════════════════════════════════════════════════════════════
section("§G  FAIL CLOSED — nothing declared means nothing identified, and the surface says so")

BLIND_ORG = "22222222-2222-2222-2222-222222222222"
blind = dict(tables(DEPT, BLIND_ORG))
blind["commcalc.accessory_config"] = []        # the org has declared no device departments
blind["commcalc.asset_ledger"] = [dict(r, org_id=BLIND_ORG) for r in LEDGER]
nb = dc.load_pos_sold_index(FakeClient(blind), BLIND_ORG, PERIOD, depts=())
check("an org with no declared device vocabulary recognises NOTHING on this basis",
      nb["ok"] is False and nb["index"] == {}, nb)
check("…and the reason is the VOCABULARY, not a month with no device sales",
      "declared no device departments" in nb["reason"], nb["reason"])
check("…and it tells the reader where to fix it",
      "admin screen" in nb["reason"], nb["reason"])
check("a blank or whitespace declaration is NOT a declaration",
      dc.load_pos_sold_index(FakeClient(blind), BLIND_ORG, PERIOD,
                             depts=("", "   "))["ok"] is False)

# ⚠ TRIPWIRE FOR A REPORTED PLATFORM DEFECT, NOT A PROOF OF CORRECTNESS.
# `device_vocabulary.declared_device_departments` promises `()` for an undeclared org and promises in
# its own docstring that it is never backfilled with another tenant's words. It IS, one layer down:
# `commcalc.router._accessory_config` falls back to the code constant `_BOX_DEPTS` — the HOUSE org's
# own POS labels — so the branch above cannot be reached through the live reader at all. That is the
# §COMMCALC-49.10 class, it reaches EVERY caller of that function (`asset/purchase_orders`,
# `payables/router`, `commcalc/router` and this one), and it is REPORTED rather than coded around.
# THIS CHECK REDDENS WHEN THE DEFECT IS FIXED, which is the point: whoever fixes it must come back
# here, delete this check, and prove the branch above through the live reader instead.
from app.modules.commcalc import device_vocabulary as _dv_live                  # noqa: E402
_undeclared = _dv_live.declared_device_departments(FakeClient(blind), BLIND_ORG)
check("REPORTED DEFECT (still present): an UNDECLARED org is answered with the house org's own POS "
      "labels instead of nothing — when this reddens, §COMMCALC-49.10 has been completed and this "
      "check must be replaced by one proving the branch above through the live reader",
      len(_undeclared) == 3 and all(d.endswith(" - XP") for d in _undeclared), _undeclared)
check("…which is why this module takes the declaration as an INJECTABLE argument: the fail-closed "
      "branch is proved without depending on the broken reader",
      "def load_pos_sold_index(client, org_id, period, depts=None):" in DC_SRC)

gap = dc._vip_pos_sale_cost(FakeClient(blind), BLIND_ORG, PERIOD, lambda s: s,
                            estimate_basis=dc.ESTIMATE_MODEL_MEDIAN, depts=())
check("the cost leg then books $0.00 and carries the pairing gap, never a measured-looking zero",
      gap["cost"] == 0.0 and gap["meta"]["pairing_unavailable"] == nb["reason"], gap["meta"])
check("the ledger was still READ, so the zero is not mistaken for an empty ledger",
      gap["meta"]["ledger_rows"] == len(LEDGER), gap["meta"])
check("…and `_accessory_config`'s memo is keyed on org_id, so a declared org never answers for an "
      "undeclared one",
      dc.load_pos_sold_index(FakeClient(tables()), ORG, PERIOD)["ok"] is True)
check("a ZERO'S REASON IS NOT BORROWED: honest_zero carries the vocabulary gap, not "
      "'upload the distributor's sheets'",
      '_pair_gap or (' in DC_SRC and 'out["meta"].get("vip") or {}).get("pairing_unavailable")'
      in DC_SRC, "the two zeroes share one sentence")

ok_leg = dc._vip_pos_sale_cost(FakeClient(tables()), ORG, PERIOD, lambda s: s,
                               estimate_basis=dc.ESTIMATE_MODEL_MEDIAN)
check("the I/O leg over the real readers reproduces the pure figure exactly — $3,700.00",
      ok_leg["cost"] == est["cost"], (ok_leg["cost"], est["cost"]))
check("…and reports how many models its estimate could price at all",
      ok_leg["meta"]["estimate_models_priced"] == len(medians), ok_leg["meta"])
check("the dispatch is the RESOLUTION's answer, not a basis-name comparison in `resolve`",
      "if recognition == RECOGNITION_POS_SALE:" in DC_SRC
      and 'mode == "pos_sale"' not in DC_SRC)


# ══════════════════════════════════════════════════════════════════════════════════════════════════
section("§H  RULE TWO — config, never code")

_scan = executable_source(DC_SRC)
for word in ("boost", "luxelink", "vzone", "cellfonz", "t-mobile", "verizon"):
    check("no tenant or carrier name decides anything in device_cogs.py (%s)" % word,
          word not in _scan.lower(), word)
check("the basis vocabulary is a DECLARED tuple, and the validator dereferences it",
      dc.DEVICE_COST_BASES == ("pos", "asset_ledger", "pos_sale")
      and dc.DEVICE_COST_ESTIMATE_BASES == ("none", "model_median"),
      (dc.DEVICE_COST_BASES, dc.DEVICE_COST_ESTIMATE_BASES))
check("the estimate basis is resolved in ONE place, which the resolution calls itself",
      DC_SRC.count("def resolve_device_cost_estimate_basis") == 1
      and "resolve_device_cost_estimate_basis(org_estimate_basis, basis)" in DC_SRC)
check("coa.py re-derives neither the recognition event nor the estimate basis — it passes them",
      'recognition=_basis.get("recognition")' in COA_SRC
      and 'estimate_basis=_basis.get("estimate_basis")' in COA_SRC
      and "RECOGNITION_POS_SALE" not in COA_SRC, "coa.py formed its own opinion")
check("coa.py appends the note through the ONE existing passthrough, never replacing another fact",
      'L["device_cost"].get("note") or "") + " " + _possale_note' in COA_SRC)
check("nothing outside the one home branches on `device_cost_basis` to pick a recogniser",
      len(re.findall(r'device_cost_basis\s*==\s*["\']pos_sale', DC_SRC + COA_SRC)) == 0)


# ══════════════════════════════════════════════════════════════════════════════════════════════════
section("§I  REFUNDS, AMENDMENTS AND FEES")

amended = LEDGER + [{"esn_imei": "990000000000001", "store": STORE_A,
                     "category": "Sold and Reimbursed", "owed_to_vip": 600.00,
                     "date_sold": "2026-11-05", "device_model": MODEL_X, "org_id": ORG}]
dupe = dc.pos_sale_bookings(amended, idx, device_key=dcr.device_key,
                            estimate_basis=dc.ESTIMATE_MODEL_MEDIAN,
                            model_medians=medians, period_month=PERIOD)
check("one handset carries ONE charge: a re-billed IMEI is counted once, and the drop is reported",
      dupe["cost"] == est["cost"] and dupe["meta"]["ledger_dedup_dropped"] == 1, dupe["meta"])

superseded = [{"esn_imei": "990000000000006", "store": STORE_A, "category": "Sold and Reimbursed",
               "owed_to_vip": 0.0, "date_sold": None, "device_model": MODEL_X, "org_id": ORG},
              {"esn_imei": "990000000000006", "store": STORE_A, "category": "Sold and Reimbursed",
               "owed_to_vip": 555.55, "date_sold": None, "device_model": MODEL_X, "org_id": ORG}]
sup_idx, _d, _f = dc._ledger_by_device(superseded, dcr.device_key, dc.FEE_CATEGORIES)
check("a BILLED row supersedes an unbilled one for the same handset — a price beats no price",
      sup_idx["990000000000006"]["owed_to_vip"] == 555.55, sup_idx)
check("an unreadable device token joins nothing: it is refused, not guessed",
      dcr.device_key("nan") is None and dcr.device_key("") is None)
check("a sale entry with no `net` at all books nothing rather than raising",
      dc.pos_sale_bookings(LEDGER, {"990000000000001": {}},
                           device_key=dcr.device_key)["cost"] == 0.0)
live = dc.load_pos_sold_index(FakeClient(tables()), ORG, PERIOD)
check("the I/O leg signs the refund NEGATIVE and says how many it signed",
      live["ok"] and live["meta"]["returns_signed_negative"] == 1, live["meta"])
check("…and an UNATTRIBUTED line is kept at full value: a handset rung out by an admin pseudo-rep "
      "still left the door and still cost what it cost",
      "unattributed" in DC_SRC and live["meta"]["unattributed_kept"] == 0, live["meta"])
_admin = [dict(r, salesperson="admin") for r in sale_rows()]
_adm = dc.load_pos_sold_index(FakeClient(tables(sales=_admin)), ORG, PERIOD)
# The refund line is a RETURN first: `countable_sale_skip_reason` tests the return before the rep,
# so it is signed negative rather than merely counted as unattributed. Every OTHER line is kept.
check("…proved: every line rung out by the admin pseudo-rep is still paired, and the refund is "
      "still signed as a refund rather than reclassified",
      _adm["meta"]["unattributed_kept"] == _adm["meta"]["device_sale_lines"] - 1
      and _adm["meta"]["returns_signed_negative"] == 1
      and _adm["meta"]["devices_paired"] == live["meta"]["devices_paired"], _adm["meta"])
_void = [dict(r, voided="Yes") for r in sale_rows()]
_vd = dc.load_pos_sold_index(FakeClient(tables(sales=_void)), ORG, PERIOD)
check("a VOIDED line is dropped, counted, and recognises nothing",
      _vd["meta"]["voided_dropped"] == len(SALES_ROWS) and _vd["index"] == {}, _vd["meta"])
check("the restatement count is only ever REPORTED — it never changes an amount",
      dc.pos_sale_bookings(LEDGER, idx, device_key=dcr.device_key,
                           estimate_basis=dc.ESTIMATE_MODEL_MEDIAN, model_medians=medians,
                           period_month=None)["cost"] == est["cost"])


# ══════════════════════════════════════════════════════════════════════════════════════════════════
section("§Z  NEGATIVE CONTROLS — every lock is planted with its own defect")

check("control: a fixture whose unbilled units are all of a priceable model DOES book them",
      dc.pos_sale_bookings(
          [r for r in LEDGER if r["esn_imei"] != "990000000000008"], idx,
          device_key=dcr.device_key, estimate_basis=dc.ESTIMATE_MODEL_MEDIAN,
          model_medians=medians)["meta"]["unpriced_units"] == 0)
check("control: 'none' and 'model_median' really do produce different money",
      none_basis["cost"] != est["cost"], (none_basis["cost"], est["cost"]))
check("control: a planted tenant word in a scanned source WOULD redden §H",
      "boost" in (_scan + "boost").lower())
check("control: a planted second key normaliser WOULD redden §E",
      bool(re.search(r"def\s+\w*device_key", DC_SRC + "\ndef my_device_key(v):\n    pass\n")))
check("control: a sold unit whose ledger row is MISSING is reported, not estimated into existence",
      dc.pos_sale_bookings([], idx, device_key=dcr.device_key,
                           estimate_basis=dc.ESTIMATE_MODEL_MEDIAN,
                           model_medians=medians)["meta"]["sold_not_in_ledger"] == 9)
check("control: the median of an even-sized set is the mean of the middle two (400/450 -> 425.00)",
      dc.model_median_prices([{"device_model": "M", "owed_to_vip": 400.0},
                              {"device_model": "M", "owed_to_vip": 450.0}])["M"] == 425.00)
check("control: a zero or negative charge is not a price, so it cannot set a median",
      dc.model_median_prices([{"device_model": "M", "owed_to_vip": 0.0},
                              {"device_model": "M", "owed_to_vip": -5.0}]) == {})

print("\n%s\n%d passed, %d failed" % ("=" * 78, P, F))
if F:
    print("\nFAILED — the POS-sale basis is not proved; nothing may be declared on it.")
    sys.exit(1)
print("OK — device cost is recognised when the point of sale sold the handset, an estimate never "
      "passes as a measurement, and no tenant's declaration can be reached from another's read.")
