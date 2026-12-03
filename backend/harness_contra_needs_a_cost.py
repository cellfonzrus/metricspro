"""PROOF — A CREDIT IN A COST SECTION MUST HAVE A COST TO OFFSET, OR THE STATEMENT SAYS SO.

OWNER REPORT 2026-12-03, verbatim: *"teh p&l is showing sept as 295000 gross profit which is
wrong"*.

WHAT WAS ON SCREEN, measured live before a line of this was written
──────────────────────────────────────────────────────────────────
`account/statement_engine.statement(..., 'September 2026', scope='consolidated')` for the reporting
org, read against production on 2026-12-03:

    Carrier commissions & incentives          72,497.61
    every other revenue line                       0.00
    REVENUE                                   72,497.61
    Device cost                                    0.00
    Device purchase rebates (contra-COGS)   −229,055.80
    Distributor fees paid                      6,781.78
    COGS                                    −222,274.02
    GROSS PROFIT                             294,771.63      ← four times all revenue

The *data* reason the cost is missing is a tenant feed gap (the line-level sales feed holds no row
for that org after 2026-08-31), which is REPORTED to the owner and is not fixed here and not hidden
here. What this proof is about is the MECHANISM that presented the result as a margin.

THE CLASS, not the instance
───────────────────────────
A contra line is a CREDIT that only means anything as a reduction of a cost. The platform booked
that credit, subtotalled it into the cost section, and published the difference as gross profit
WITHOUT EVER ASKING WHETHER THE COST IT OFFSETS WAS THERE. So a month whose cost side never landed
and a genuinely profitable month render identically. The general fact that was wrong is not "the
device rebate is too big for this org in September"; it is *"a derived total was published without
its own meaning being tested"*, and it is true of EVERY contra line, EVERY cost section and EVERY
tenant.

It has surfaced twice before in its instance form (index §ACCOUNT-08.2): `device_cogs`'s
`unpriced_handsets_note` exists because an order-type allowlist dropped 77 handsets' COST while
their REBATE booked anyway. That note can only speak when a handset was priced-and-dropped; here
NOTHING activated, so nothing was dropped and nothing spoke.

WHAT THIS PROVES (DB-free: pure dicts in, pure dicts out — no client, no network)
  A  REGRESSION — the reported September shape is FOUND, and said out loud on the line and on the
     statement. Red before the fix, by construction: the module did not exist.
  B  A GENUINE MONTH IS SILENT — a rebate smaller than the cost it nets against adds no note.
  C  CREDIT EXCEEDS ITS COST — the §ACCOUNT-08.2 shape (rebate larger than a cost that IS there)
     is a finding too, with the shortfall named.
  D  THE REBATE-AS-INCOME ROUTE IS NOT A CONTRA LINE — an org on `pl_rebate_presentation='income'`
     books the same dollars POSITIVE in revenue, which is not a credit in a cost section and must
     never be flagged.
  E  AN UNDECLARED CREDIT IS STILL CAUGHT — a journal-appended negative cost line nobody declared
     is judged against its own section, so coverage does not depend on a list anybody maintains.
  F  CROSS-TENANT — four tenants' own section shapes, each judged against ITS OWN statement, and no
     tenant's declaration can reach another tenant's read.
  G  BOTH ASSEMBLERS AGREE — `engine._assemble` (the statement) and `statement_filter.aggregate`
     (the market/store-filtered statement) are the two paths that publish a gross profit, and they
     produce the SAME verdict for the same figures.
  H  NOT ONE DOLLAR MOVES — every amount, subtotal, gross profit, net income is byte-identical
     before and after annotation. This change diagnoses; it never rebooks.
  I  "NOT JUDGED" IS NOT "JUDGED FINE" — a payload with no sections returns ok=None, the same
     distinction `analysis.statement_crosscheck` already draws.

  cd backend && python3 harness_contra_needs_a_cost.py
"""
import copy
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from app.modules.account import contra_integrity as ci        # noqa: E402
from app.modules.account import engine as eng                 # noqa: E402
from app.modules.account import statement_filter as sf         # noqa: E402

PASS, FAIL = [], []


def ok(name, cond, detail=""):
    (PASS if cond else FAIL).append(name if cond else f"{name}{(' — ' + detail) if detail else ''}")


def eq(name, got, want):
    ok(name, got == want, f"got {got!r}, want {want!r}")


# ── fixtures: section payloads in the EXACT shape `engine._assemble` emits ───────────────────────
def pl(revenue, cogs, opex=(), gross_profit=None, net_income=None):
    """A P&L payload: revenue/cogs/opex are [(key, label, amount), ...]."""
    def sec(name, typ, lines):
        lns = [{"key": k, "label": lbl, "amount": a, "kind": "auto", "detail": {}}
               for k, lbl, a in lines]
        return {"name": name, "type": typ, "lines": lns,
                "subtotal": round(sum(l["amount"] for l in lns), 2)}
    secs = [sec("Revenue", "revenue", revenue), sec("Cost of Goods Sold", "cogs", cogs),
            sec("Operating Expenses", "opex", opex), sec("Other", "other", ())]
    rev = secs[0]["subtotal"]
    cg = secs[1]["subtotal"]
    out = {"statement_type": "pl", "sections": secs,
           "gross_profit": round(rev - cg, 2) if gross_profit is None else gross_profit}
    out["net_operating_income"] = round(out["gross_profit"] - secs[2]["subtotal"], 2)
    out["net_income"] = out["net_operating_income"] if net_income is None else net_income
    return out


# The reported month, to the cent (Vzone, September 2026, consolidated — read live 2026-12-03).
SEPT = pl(revenue=[("carrier_comm", "Carrier commissions & incentives", 72497.61),
                   ("device_rev", "Device sales revenue", 0.0),
                   ("accessory_rev", "Accessory sales revenue", 0.0)],
          cogs=[("vip_device_pay", "Distributor device payments (PayGo, paid)", 0.0),
                ("accessory_cost", "Accessory cost", 0.0),
                ("device_cost", "Device cost", 0.0),
                ("device_rebate", "Device purchase rebates (contra-COGS)", -229055.80),
                ("vip_fees", "Distributor fees paid (shipping / SIM kit / processing)", 6781.78)],
          opex=[("wages", "Wages / hourly payroll", 28790.85)])

# A month whose cost side IS there: the rebate nets against a bigger cost, which is the normal case
# and must stay silent (Cellfonz-shaped).
GOOD = pl(revenue=[("carrier_comm", "Carrier commissions & incentives", 300000.00),
                   ("device_rev", "Device sales revenue", 42000.00)],
          cogs=[("device_cost", "Device cost", 260206.80),
                ("device_rebate", "Device purchase rebates (contra-COGS)", -251946.31),
                ("vip_fees", "Distributor fees paid (shipping / SIM kit / processing)", 9800.00)],
          opex=[("wages", "Wages / hourly payroll", 51000.00)])

# The §ACCOUNT-08.2 shape: the cost is there but SHORT of the credit (LuxeLink September 2026,
# Chicago company, as recorded in `device_cogs`' own header).
SHORT = pl(revenue=[("carrier_comm", "Carrier commissions & incentives", 210000.00),
                    ("device_rev", "Device sales revenue", 23289.18)],
           cogs=[("accessory_cost", "Accessory cost", 30000.00),
                 ("device_cost", "Device cost", 164730.35),
                 ("device_rebate", "Device purchase rebates (contra-COGS)", -180191.91),
                 ("vip_fees", "Distributor fees paid (shipping / SIM kit / processing)", 4000.00)],
           opex=[("wages", "Wages / hourly payroll", 60000.00)])

print("── A. REGRESSION: the reported September shape ──────────────────────────────────────────")
sept = ci.annotate(copy.deepcopy(SEPT))
integ = sept.get("integrity") or {}
f_lines = [f for f in integ.get("findings", []) if f.get("scope") == "line"]
eq("A1 the statement is NOT ok", integ.get("ok"), False)
eq("A2 the verdict names the class", integ.get("verdict"), ci.VERDICT_CONTRA_WITHOUT_COST)
eq("A3 exactly one offending line", [f["key"] for f in f_lines], ["device_rebate"])
eq("A4 the credit is reported to the cent", f_lines[0]["credit"], 229055.80)
eq("A5 the cost it offsets is $0.00", f_lines[0]["basis"], 0.0)
eq("A6 the state is 'no cost at all'", f_lines[0]["state"], ci.STATE_NO_COST)
eq("A7 the basis came from the DECLARATION, naming the cost lines",
   (f_lines[0]["basis_source"], "device_cost" in f_lines[0]["basis_keys"]), (ci.BASIS_DECLARED, True))
line = [l for s in sept["sections"] if s["type"] == "cogs"
        for l in s["lines"] if l["key"] == "device_rebate"][0]
ok("A8 the offending LINE carries the note a reader sees", bool(line.get("note")))
ok("A9 the note says the credit is not margin and names the dollars",
   "229,055.80" in (line.get("note") or "") and "not margin" in (line.get("note") or "").lower(),
   line.get("note"))
notes = ci.statement_notes(sept)
ok("A10 the STATEMENT carries a note of its own", len(notes) >= 1)
ok("A11 it says gross profit is not a margin and quotes both figures",
   any("294,771.63" in n and "72,497.61" in n for n in notes), json.dumps(notes))
ok("A12 the cost section's own credit is reported too",
   any(f.get("state") == ci.STATE_SECTION_IS_A_CREDIT for f in integ.get("findings", [])))
ok("A13 the note points at the missing cost, never at the reader",
   all("cost" in n.lower() for n in notes), json.dumps(notes))
ok("A14 no tenant, carrier or feed table is named in any note",
   not any(w in (" ".join(notes) + (line.get("note") or "")).lower()
           for w in ("vzone", "luxelink", "cellfonz", "logistics", "boost", "raw_sales")))

ok("A15 the note reaches the `notes` the P&L renders even on the on-demand path, which sets none",
   sept.get("notes") == notes and bool(notes))

print("── B. a genuine month stays silent ─────────────────────────────────────────────────────")
good = ci.annotate(copy.deepcopy(GOOD))
eq("B1 verdict ok", (good["integrity"]["verdict"], good["integrity"]["ok"]), (ci.VERDICT_OK, True))
eq("B2 no findings", good["integrity"]["findings"], [])
eq("B3 no statement note", ci.statement_notes(good), [])
ok("B4 no line note anywhere",
   not any(l.get("note") for s in good["sections"] for l in s["lines"]))

print("── C. the credit exceeds a cost that IS there ──────────────────────────────────────────")
short = ci.annotate(copy.deepcopy(SHORT))
cf = [f for f in short["integrity"]["findings"] if f.get("scope") == "line"]
eq("C1 found", [f["key"] for f in cf], ["device_rebate"])
eq("C2 the state is 'exceeds the cost'", cf[0]["state"], ci.STATE_EXCEEDS_COST)
eq("C3 the cost it offsets is named to the cent", cf[0]["basis"], 164730.35)
eq("C4 the shortfall is the overhang", cf[0]["shortfall"], round(180191.91 - 164730.35, 2))
ok("C5 the cost section is NOT itself a credit here, so only the line speaks",
   not any(f.get("state") == ci.STATE_SECTION_IS_A_CREDIT for f in short["integrity"]["findings"]))
_cl = [l for l in short["sections"][1]["lines"] if l["key"] == "device_rebate"][0]
ok("C6 the line note quotes both sides",
   "180,191.91" in (_cl.get("note") or "") and "164,730.35" in (_cl.get("note") or ""),
   _cl.get("note"))

print("── D. the rebate-as-INCOME route is not a contra line ──────────────────────────────────")
income_route = pl(revenue=[("carrier_comm", "Carrier commissions & incentives", 72497.61),
                           ("rebate_income", "Rebates (device purchase)", 229055.80)],
                  cogs=[("device_cost", "Device cost", 0.0),
                        ("vip_fees", "Distributor fees paid", 6781.78)],
                  opex=[("wages", "Wages / hourly payroll", 28790.85)])
inc = ci.annotate(copy.deepcopy(income_route))
eq("D1 nothing is flagged — a positive revenue line is not a credit in a cost section",
   (inc["integrity"]["verdict"], inc["integrity"]["findings"]), (ci.VERDICT_OK, []))
ok("D2 and the contra line of record is the route's OWN contra line, dereferenced",
   ci.contra_line_keys() and all(k in ci.CONTRA_BASIS for k in ci.contra_line_keys()))

print("── E. an UNDECLARED credit is still caught ─────────────────────────────────────────────")
undeclared = pl(revenue=[("carrier_comm", "Carrier commissions & incentives", 10000.00)],
                cogs=[("device_cost", "Device cost", 500.00),
                      ("je_vendor_credit", "Vendor credit (manual)", -40000.00)],
                opex=[("wages", "Wages / hourly payroll", 5000.00)])
und = ci.annotate(copy.deepcopy(undeclared))
uf = [f for f in und["integrity"]["findings"] if f.get("scope") == "line"]
eq("E1 the undeclared credit is found", [f["key"] for f in uf], ["je_vendor_credit"])
eq("E2 judged against its own SECTION, not a declaration", uf[0]["basis_source"], ci.BASIS_SECTION)
eq("E3 the basis is the cost actually in that section", uf[0]["basis"], 500.00)
ok("E4 the note says which cost it was weighed against",
   "500.00" in (uf[0] and und["sections"][1]["lines"][1]["note"]))

# A declared basis this org's chart does not carry falls back to the section, not to "no cost".
no_spec = pl(revenue=[("carrier_comm", "Carrier commissions & incentives", 10000.00)],
             cogs=[("accessory_cost", "Accessory cost", 90000.00),
                   ("device_rebate", "Device purchase rebates (contra-COGS)", -1000.00)],
             opex=[("wages", "Wages / hourly payroll", 1000.00)])
_ns = ci.annotate(copy.deepcopy(no_spec))["integrity"]
eq("E5 a declared basis absent from THIS org's chart falls back to the section, and a credit well "
   "inside that section's cost is not a finding", (_ns["verdict"], _ns["findings"]),
   (ci.VERDICT_OK, []))

print("── F. CROSS-TENANT: each tenant judged against its OWN statement ───────────────────────")
# Four tenants, four shapes. Only the one whose cost side is missing may speak.
TENANTS = {
    # house org — device cost present, rebate nets against it
    "org_a": (GOOD, ci.VERDICT_OK),
    # the reporting org's September — cost absent
    "org_b": (SEPT, ci.VERDICT_CONTRA_WITHOUT_COST),
    # a services tenant with no device feed at all: every cost line zero, nothing to flag
    "org_c": (pl(revenue=[("service_sales", "Service sales", 18000.00),
                          ("shipping_sales", "Shipping & postage sales", 9000.00)],
                 cogs=[("accessory_cost", "Accessory cost", 0.0)],
                 opex=[("store_opex", "Store operating expenses", 7000.00)]), ci.VERDICT_OK),
    # a tenant on the margin-block presentation: one net line, no contra line in sight
    "org_d": (pl(revenue=[("carrier_comm", "Carrier commissions & incentives", 120000.00),
                          ("device_margin", "Device margin", -8179.68)],
                 cogs=[("vip_fees", "Distributor fees paid", 2200.00)],
                 opex=[("wages", "Wages / hourly payroll", 30000.00)]), ci.VERDICT_OK),
}
for org, (payload, want) in sorted(TENANTS.items()):
    got = ci.annotate(copy.deepcopy(payload))["integrity"]["verdict"]
    eq(f"F1 {org}: judged by its own sections", got, want)
ok("F2 a zero cost line with NO credit against it is never a finding "
   "(nothing declared means nothing identified, not a flag)",
   ci.annotate(copy.deepcopy(TENANTS['org_c'][0]))["integrity"]["findings"] == [])
# the declaration is keyed by the house SPEC line, so it cannot carry one tenant's vocabulary
ok("F3 the declaration holds spec line keys only — no tenant word can enter it",
   all(isinstance(k, str) and k.islower() and " " not in k for k in ci.CONTRA_BASIS))
ok("F4 one tenant's contra declaration cannot reach another tenant's read: a statement without "
   "that line is untouched",
   not any(l.get("note") for s in ci.annotate(copy.deepcopy(TENANTS['org_d'][0]))["sections"]
           for l in s["lines"]))

print("── G. both assemblers agree ────────────────────────────────────────────────────────────")
# G1 — the FILTERED statement (statement_filter.aggregate) over two per-store snapshots whose sum
# is the reported September shape. Pure function, no client.
def store_payload(frac):
    p = copy.deepcopy(SEPT)
    for s in p["sections"]:
        for l in s["lines"]:
            l["amount"] = round(l["amount"] * frac, 2)
        s["subtotal"] = round(sum(l["amount"] for l in s["lines"]), 2)
    for k in ("gross_profit", "net_operating_income", "net_income"):
        p[k] = round(p[k] * frac, 2)
    return p


agg = sf.aggregate([store_payload(0.5), store_payload(0.5)], "pl")
eq("G1 the filtered statement reaches the SAME verdict",
   agg["integrity"]["verdict"], ci.VERDICT_CONTRA_WITHOUT_COST)
ok("G2 and carries the same line note", any(l.get("note") for s in agg["sections"]
                                            for l in s["lines"] if l["key"] == "device_rebate"))
_halves = [store_payload(0.5), store_payload(0.5)]
eq("G3 the filtered gross profit is still the sum of its stores' own",
   agg["gross_profit"], round(sum(h["gross_profit"] for h in _halves), 2))

# G2 — the STATEMENT assembler (engine._assemble) over hand-built inputs, no DB.
SPEC = [("carrier_comm", "Carrier commissions & incentives", "revenue", "auto", "store"),
        ("device_cost", "Device cost", "cogs", "auto", "store"),
        ("device_rebate", "Device purchase rebates (contra-COGS)", "cogs", "auto", "company"),
        ("vip_fees", "Distributor fees paid", "cogs", "auto", "store"),
        ("wages", "Wages / hourly payroll", "opex", "auto", "store")]
AMOUNTS = {"carrier_comm": 72497.61, "device_cost": 0.0, "device_rebate": -229055.80,
           "vip_fees": 6781.78, "wages": 28790.85}
inputs = {k: {"by_store": {"S1": v}, "detail": {}, "detail_by_store": {}, "company_wide": 0.0,
              "detail_company_wide": {}} for k, v in AMOUNTS.items()}
asm = eng._assemble(inputs, [], SPEC, {}, [("Revenue", "revenue"), ("Cost of Goods Sold", "cogs"),
                                           ("Operating Expenses", "opex"), ("Other", "other")],
                    "consolidated", None, True)
eq("G4 engine._assemble reaches the same verdict",
   asm["integrity"]["verdict"], ci.VERDICT_CONTRA_WITHOUT_COST)
eq("G5 …over the same gross profit", asm["gross_profit"], 294771.63)
eq("G6 …and the two assemblers' findings are the same finding",
   [(f.get("scope"), f.get("key"), f.get("state")) for f in asm["integrity"]["findings"]],
   [(f.get("scope"), f.get("key"), f.get("state")) for f in agg["integrity"]["findings"]])

print("── H. not one dollar moves ─────────────────────────────────────────────────────────────")
for name, payload in (("September", SEPT), ("a genuine month", GOOD), ("the short month", SHORT)):
    before = copy.deepcopy(payload)
    after = ci.annotate(copy.deepcopy(payload))

    def money(p):
        return {"gp": p.get("gross_profit"), "noi": p.get("net_operating_income"),
                "ni": p.get("net_income"),
                "sections": [(s["type"], s["subtotal"],
                              [(l["key"], l["amount"]) for l in s["lines"]]) for s in p["sections"]]}

    eq(f"H1 {name}: every figure byte-identical after annotation", money(after), money(before))
ok("H2 annotation adds ONLY `integrity` and line `note` keys",
   set(ci.annotate(copy.deepcopy(GOOD))) - set(GOOD) == {"integrity"})

print("── I. 'not judged' is not 'judged fine' ────────────────────────────────────────────────")
empty = ci.annotate({"statement_type": "pl", "sections": []})
eq("I1 ok is None, never True", empty["integrity"]["ok"], None)
eq("I2 the verdict says so", empty["integrity"]["verdict"], ci.VERDICT_NOT_MEASURED)
eq("I3 a balance sheet is not a P&L and is left alone",
   ci.annotate({"statement_type": "balance_sheet", "sections": [],
                "assets_total": 1.0}).get("integrity"), None)
ok("I4 a $0.00 everywhere month is judged, and judged fine",
   ci.annotate(pl(revenue=[("carrier_comm", "Carrier commissions & incentives", 0.0)],
                  cogs=[("device_cost", "Device cost", 0.0)]))["integrity"]["verdict"]
   == ci.VERDICT_OK)

print(f"\nPASS {len(PASS)}")
for p in PASS:
    print(f"  [PASS] {p}")
if FAIL:
    print(f"\n❌ {len(FAIL)} failure(s):")
    for f in FAIL:
        print(f"  [FAIL] {f}")
    sys.exit(1)
print("\n✅ harness_contra_needs_a_cost: ALL PASS")
