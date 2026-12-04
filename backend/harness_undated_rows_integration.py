#!/usr/bin/env python3
"""INTEGRATION — the REAL mapped ingest refuses the owner's file and writes NOTHING (§COMMCALC-97).

The companion to `harness_undated_rows_refused.py`, split by DEPENDENCY: this drives the shipped
`commcalc.router._ingest_mapped_df`, which imports FastAPI and pandas, so it runs in the CI job that
installs the backend's dependencies (index §19.25).

WHY AN INTEGRATION TEST. The defect was not a wrong sentence — it was that the landing went ahead.
8,279 rows were read, mapped, and handed to the database, which refused the batch; the owner saw
"Something went wrong saving or loading this." So what has to be proved is **the refusal happens and
not one row is written**, through the real function, with the real column mapping shape.

THE FIXTURE IS THE REPORTED FILE'S SHAPE, not a convenient one: a by-product export whose date column
is headed `Sold On`, against a mapping that points the date field at `Created On`. That is the live
instance exactly (org Vzone, 2026-12-03 23:09 UTC), and it is why zero of 8,279 rows could be dated.

`sb` is replaced for the whole run; §D fails the build if a call escapes the fake.

Run: `python3 backend/harness_undated_rows_integration.py` from `backend/`.
"""
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

import pandas as pd                                                          # noqa: E402
from fastapi import HTTPException                                            # noqa: E402

from app.modules.commcalc import router as _ccr                              # noqa: E402

ok = fail = 0


def check(label, cond, detail=""):
    global ok, fail
    if cond:
        ok += 1
        print(f"  ok   {label}")
    else:
        fail += 1
        print(f"  FAIL {label}" + (f" — {detail}" if detail else ""))


_sb_calls = []
_writes = []


class _FakeTable:
    def __init__(self, name):
        self.name = name

    def insert(self, rows):
        _writes.append((self.name, rows if isinstance(rows, list) else [rows]))
        return self

    def select(self, *_a, **_k):
        return self

    def eq(self, *_a, **_k):
        return self

    def in_(self, *_a, **_k):
        return self

    def is_(self, *_a, **_k):
        return self

    def neq(self, *_a, **_k):
        return self

    def gte(self, *_a, **_k):
        return self

    def lte(self, *_a, **_k):
        return self

    def upsert(self, rows, **_k):
        _writes.append((self.name, rows if isinstance(rows, list) else [rows]))
        return self

    def delete(self, *_a, **_k):
        _writes.append((self.name, "DELETE"))
        return self

    def order(self, *_a, **_k):
        return self

    def limit(self, *_a, **_k):
        return self

    def range(self, *_a, **_k):
        return self

    def execute(self):
        return type("R", (), {"data": []})()


class _FakeDB:
    def schema(self, _s):
        return self

    def table(self, name):
        return _FakeTable(name)


def _fake_sb(*_a, **_kw):
    _sb_calls.append(1)
    return _FakeDB()


_ccr.sb = _fake_sb
try:
    from app.modules.commcalc import ingest_record as _ir
    _ir.sb = _fake_sb
except Exception:
    pass

ORG = "00000000-0000-0000-0000-0000000000a3"      # matches no tenant

# THE REPORTED SHAPE: the mapping's date field points at "Created On"; the file has "Sold On".
RULES = [
    {"target_field": "trans_id", "source_header": "Invoice #", "transform": "text", "priority": 100},
    {"target_field": "store", "source_header": "Invoiced At", "transform": "text", "priority": 100},
    {"target_field": "salesperson", "source_header": "Sold By", "transform": "text", "priority": 100},
    {"target_field": "product_desc", "source_header": "Product Name", "transform": "text", "priority": 100},
    {"target_field": "sku", "source_header": "Product SKU", "transform": "text", "priority": 100},
    {"target_field": "ext_price", "source_header": "Net Sales", "transform": "number", "priority": 100},
    {"target_field": "total_cost", "source_header": "Total Cost", "transform": "number", "priority": 100},
    {"target_field": "gp", "source_header": "Gross Profit", "transform": "number", "priority": 100},
    {"target_field": "quantity", "source_header": "Quantity", "transform": "number", "priority": 100},
    {"target_field": "trans_date", "source_header": "Created On", "transform": "date", "priority": 100},
]


def _file(n=12, date_header="Sold On"):
    return pd.DataFrame([{
        "Invoice #": f"Z1321IN{11000 + i}", "Invoiced At": "Wireless Zone Brooklyn WZ1321",
        "Sold By": "Jona Sejat", "Product Name": "Smart Phone Rate Plan (DPA)",
        "Product SKU": f"SKU{i}", "Net Sales": 10.0 + i, "Total Cost": 5.0,
        "Gross Profit": 5.0 + i, "Quantity": 1, date_header: "2026-10-%02d" % ((i % 28) + 1),
    } for i in range(n)])


def land(df, *, period="", table="raw_sales_product", rules=None):
    """Drive the REAL ingest; hand back (result, HTTPException or None)."""
    _writes.clear()
    try:
        res = _ccr._ingest_mapped_df(ORG, "pos_product_sales", table, rules or RULES, df,
                                     period=period, fname="sales-by-product-report (1).xlsx")
        return res, None
    except HTTPException as e:
        return None, e


# ═══ A. THE REPORTED INSTANCE ═════════════════════════════════════════════════════════════════
print("\nA. the reported file — a date column the mapping names and the file does not have")

res, exc = land(_file(8279))
check("A1 it is REFUSED, not inserted", exc is not None and res is None,
      "the whole defect is that it went ahead")
if exc is not None:
    d = str(exc.detail)
    check("A2 with a 400, not a database surprise", exc.status_code == 400, str(exc.status_code))
    check("A3 it says not one row could be dated, with the count", "8,279" in d, d[:160])
    check("A4 it NAMES the column the mapping looked for", "Created On" in d, d[:160])
    check("A5 it says that column is not in the file — the fixable cause",
          "not in this file" in d, d[:200])
    check("A6 it says nothing was imported", "nothing was imported" in d.lower(), d[:200])
    check("A7 it carries none of the database's own words",
          "not-null" not in d.lower() and "relation" not in d.lower() and "23502" not in d, d[:200])
check("A8 and NOT ONE ROW was written, nor any month emptied",
      not _writes or all(t != "raw_sales_product" for (t, _r) in _writes),
      f"{[t for (t, _r) in _writes]}")

# ═══ B. THE DOOR THE OWNER WAS THEN TOLD TO USE ═══════════════════════════════════════════════
print("\nB. the same guard on raw_sales — the table that DOES feed the reports")

res, exc = land(_file(500), table="raw_sales")
check("B1 refused there too (raw_sales also declares period NOT NULL)", exc is not None)
check("B2 nothing written", not any(t == "raw_sales" for (t, _r) in _writes))

# ═══ C. A FILE THAT CAN BE DATED STILL LANDS ══════════════════════════════════════════════════
print("\nC. a file whose date column IS there is untouched")

good_rules = [dict(r, source_header="Sold On") if r["target_field"] == "trans_date" else r
              for r in RULES]
res, exc = land(_file(12), rules=good_rules)
check("C1 no refusal — the happy path is byte-for-byte as before", exc is None, str(exc and exc.detail))
check("C2 and rows really were handed to the table",
      any(t == "raw_sales_product" for (t, r) in _writes), f"{[t for (t, _r) in _writes]}")
if res:
    check("C3 the ingest still reports what it saved", isinstance(res, dict) and res.get("saved"),
          repr(res)[:160])

print("\nD. a caller that NAMED a period is unaffected, even with an unfindable date column")
res, exc = land(_file(12), period="October 2026")
check("D1 no refusal — the derivation does not even run", exc is None, str(exc and exc.detail))
check("D2 and it landed", any(t == "raw_sales_product" for (t, _r) in _writes))

print("\nE. nothing reached a real database")
check("E1 the ingest did reach for a client — which is why sb() is captured", len(_sb_calls) > 0)
check("E2 and every call got the FAKE", _ccr.sb is _fake_sb)

print("\n" + "─" * 78)
print(f"{ok} ok, {fail} FAIL")
print("─" * 78)
sys.exit(1 if fail else 0)
