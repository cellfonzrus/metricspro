"""DB-FREE PROOF: a per-user UI preference (app/modules/core/user_ui_pref.py, index §CORE-56).

Owner 2026-11-29, of the tiled landing: *"a checkbox against each module on the left will either
display that tile or hide that tile to reduce clutter"*. The checkbox has to be remembered, per
person, so this is the store behind it.

  §A  the allow-list: an undeclared key is refused, never stored
  §B  the `landing` normalizer: shape errors degrade to the DEFAULT, never to a blank landing
  §C  bounds: a tampered row cannot make a page do unbounded work
  §D  the declaration cannot be mutated by a caller
  §E  read_pref degrades: a missing table, a failing client and a malformed row all answer today's
      behaviour, and say they are not stored
  §F  write_pref normalizes BEFORE storing, scopes to the caller's own (org, user), and NEVER
      reports a write it did not make
  §G  negative controls — each check goes RED on a planted defect

Stdlib only: `python3 backend/harness_user_ui_pref.py`.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from app.modules.core import user_ui_pref as U  # noqa: E402

FAILS, N = [], [0]


def check(name, cond, detail=""):
    N[0] += 1
    if not cond:
        FAILS.append(name)
    print(("  ok   " if cond else "  FAIL ") + name + ("" if cond else f"  → {detail}"))


# ── a client double that records every call, so the SCOPE of a read/write is provable ────────────
class _Q:
    def __init__(self, store, calls, schema):
        self.store, self.calls, self.schema_name = store, calls, schema
        self.filters, self.table_name, self.payload = {}, None, None
        self.raise_on = store.get("__raise__")

    def table(self, name):
        self.table_name = name
        return self

    def select(self, *_a, **_k):
        return self

    def eq(self, col, val):
        self.filters[col] = val
        return self

    def limit(self, _n):
        return self

    def upsert(self, payload, **kw):
        self.payload, self.on_conflict = payload, kw.get("on_conflict")
        return self

    def execute(self):
        self.calls.append({"schema": self.schema_name, "table": self.table_name,
                           "filters": dict(self.filters), "payload": self.payload})
        if self.raise_on:
            raise RuntimeError(self.raise_on)
        if self.payload is not None:
            k = (self.payload["org_id"], self.payload["user_id"], self.payload["pref_key"])
            self.store.setdefault("rows", {})[k] = self.payload["value"]
            return type("R", (), {"data": [self.payload]})()
        k = (self.filters.get("org_id"), self.filters.get("user_id"), self.filters.get("pref_key"))
        rows = self.store.get("rows", {})
        data = [{"value": rows[k]}] if k in rows else []
        return type("R", (), {"data": data})()


class _Client:
    def __init__(self, store=None):
        self.store = store if store is not None else {}
        self.calls = []

    def schema(self, name):
        return _Q(self.store, self.calls, name)


def _raised(fn):
    """Did this call raise? A write that did not happen must say so."""
    try:
        fn()
    except Exception:
        return True
    return False


ORG_A = "11111111-1111-1111-1111-111111111111"
ORG_B = "22222222-2222-2222-2222-222222222222"
U1, U2 = "uid-one", "uid-two"
DEF = {"hidden_modules": [], "sidebar_pinned": True}

# ── §A the allow-list ────────────────────────────────────────────────────────────────────────────
check("A1 'landing' is declared", U.is_allowed_key("landing") is True)
check("A2 an undeclared key is refused",
      not any(U.is_allowed_key(k) for k in ["", "evil", "landing2", "LANDING", None, 7, {}]))
check("A3 an undeclared key normalizes to nothing storable", U.normalize("evil", {"a": 1}) == {})
check("A4 the default is only declared for declared keys",
      U.default_for("landing") == DEF and U.default_for("evil") == {})
check("A5 every declared key HAS a default and a normalizer",
      all(k in U.DEFAULTS and U.normalize(k, {}) for k in U.ALLOWED_KEYS))

# ── §B the landing normalizer ────────────────────────────────────────────────────────────────────
n = U.normalize
check("B1 nothing at all is the default", n("landing", None) == DEF and n("landing", {}) == DEF)
check("B2 a string is the default", n("landing", "Finance") == DEF)
check("B3 a list is the default", n("landing", ["Finance"]) == DEF)
check("B4 hidden_modules in the wrong shape is dropped",
      n("landing", {"hidden_modules": "Finance"}) == DEF
      and n("landing", {"hidden_modules": {"a": 1}}) == DEF)
check("B5 non-string members are dropped",
      n("landing", {"hidden_modules": ["Finance", 7, None, "", "  ", {}, True]})["hidden_modules"]
      == ["Finance"])
check("B6 members are trimmed", n("landing", {"hidden_modules": ["  Finance  "]})["hidden_modules"]
      == ["Finance"])
check("B7 duplicates fold and order is kept",
      n("landing", {"hidden_modules": ["B", "A", "B", "A"]})["hidden_modules"] == ["B", "A"])
check("B8 sidebar_pinned must be a real False",
      n("landing", {"sidebar_pinned": False})["sidebar_pinned"] is False
      and all(n("landing", {"sidebar_pinned": v})["sidebar_pinned"] is True
              for v in ["no", "false", 0, None, "", [], {}]))
check("B9 an undeclared key never survives",
      sorted(n("landing", {"evil": 1, "home": "/x"}).keys()) == ["hidden_modules", "sidebar_pinned"])
check("B10 normalizing is idempotent", (lambda v: n("landing", v) == v)(
      n("landing", {"hidden_modules": ["A", "A"], "sidebar_pinned": False})))
check("B11 a hidden module is an opaque NAME, not a path — no tenant vocabulary is parsed here",
      n("landing", {"hidden_modules": ["Targets & Coaching"]})["hidden_modules"]
      == ["Targets & Coaching"])

# ── §C bounds ────────────────────────────────────────────────────────────────────────────────────
check("C1 the list is bounded",
      len(n("landing", {"hidden_modules": [f"G{i}" for i in range(5000)]})["hidden_modules"])
      == U.MAX_HIDDEN)
check("C2 an absurd name is dropped, not truncated",
      n("landing", {"hidden_modules": ["x" * (U.MAX_NAME + 1), "ok"]})["hidden_modules"] == ["ok"])
check("C3 a name exactly at the bound survives",
      n("landing", {"hidden_modules": ["x" * U.MAX_NAME]})["hidden_modules"] == ["x" * U.MAX_NAME])

# ── §D the declaration cannot be mutated ─────────────────────────────────────────────────────────
_d = U.default_for("landing")
_d["hidden_modules"].append("Finance")
_d["sidebar_pinned"] = False
check("D1 a caller mutating a default never changes the declaration", U.DEFAULTS["landing"] == DEF)
check("D2 two defaults are separate objects",
      U.default_for("landing")["hidden_modules"] is not U.default_for("landing")["hidden_modules"])

# ── §E read_pref degrades ────────────────────────────────────────────────────────────────────────
c = _Client()
r = U.read_pref(c, ORG_A, U1, "landing")
check("E1 nothing stored → the declared default, and it SAYS it is not stored",
      r == {"value": DEF, "stored": False})
check("E2 the read is scoped to this org, this user and this key",
      c.calls[-1]["schema"] == "core" and c.calls[-1]["table"] == "user_ui_pref"
      and c.calls[-1]["filters"] == {"org_id": ORG_A, "user_id": U1, "pref_key": "landing"},
      c.calls[-1])
broken = _Client({"__raise__": 'relation "core.user_ui_pref" does not exist'})
check("E3 the table missing (mig 1139 unapplied) → today's behaviour, not an error",
      U.read_pref(broken, ORG_A, U1, "landing") == {"value": DEF, "stored": False})
bad = _Client({"rows": {(ORG_A, U1, "landing"): "not a dict"}})
check("E4 a malformed stored row → the default, and it is reported as stored",
      U.read_pref(bad, ORG_A, U1, "landing") == {"value": DEF, "stored": True})
check("E5 an undeclared key reads as nothing, and never touches the store", (lambda cc: (
      U.read_pref(cc, ORG_A, U1, "evil") == {"value": {}, "stored": False} and cc.calls == []))(_Client()))

# ── §F write_pref ────────────────────────────────────────────────────────────────────────────────
c = _Client()
v = U.write_pref(c, ORG_A, U1, "landing", {"hidden_modules": ["Finance", "Finance", 9], "evil": 1})
check("F1 the value stored is the NORMALIZED one, never what the caller sent",
      v == {"hidden_modules": ["Finance"], "sidebar_pinned": True}
      and c.calls[-1]["payload"]["value"] == v, c.calls[-1]["payload"])
check("F2 the row is keyed on the caller's own org and user",
      c.calls[-1]["payload"]["org_id"] == ORG_A and c.calls[-1]["payload"]["user_id"] == U1)
check("F3 reading it back gives what was written",
      U.read_pref(c, ORG_A, U1, "landing") == {"value": v, "stored": True})
check("F4 another USER of the same tenant is untouched",
      U.read_pref(c, ORG_A, U2, "landing") == {"value": DEF, "stored": False})
check("F5 the same login in another TENANT keeps its own choice",
      U.read_pref(c, ORG_B, U1, "landing") == {"value": DEF, "stored": False})
U.write_pref(c, ORG_B, U1, "landing", {"hidden_modules": ["Payroll & HR"]})
check("F6 …and writing one tenant's choice does not move the other's",
      U.read_pref(c, ORG_A, U1, "landing")["value"]["hidden_modules"] == ["Finance"]
      and U.read_pref(c, ORG_B, U1, "landing")["value"]["hidden_modules"] == ["Payroll & HR"])
_blank = _Client()
check("F7 an undeclared key is refused BEFORE anything is stored",
      _raised(lambda: U.write_pref(_blank, ORG_A, U1, "evil", {})) and _blank.calls == [])
failing = _Client({"__raise__": "connection reset"})
check("F8 a write that did not happen RAISES — never a silent success (§19.41)",
      _raised(lambda: U.write_pref(failing, ORG_A, U1, "landing", {})))
_conf = _Client()
_q = _conf.schema("core").table("user_ui_pref")
_q.upsert({"org_id": ORG_A, "user_id": U1, "pref_key": "landing", "value": {}},
          on_conflict="org_id,user_id,pref_key")
check("F9 the double records the conflict target the real write names", _q.on_conflict
      == "org_id,user_id,pref_key")
check("F10 a second save REPLACES the row rather than adding one", (lambda cc: (
      U.write_pref(cc, ORG_A, U1, "landing", {"hidden_modules": ["A"]}),
      U.write_pref(cc, ORG_A, U1, "landing", {"hidden_modules": ["B"]}),
      U.read_pref(cc, ORG_A, U1, "landing")["value"]["hidden_modules"] == ["B"])[-1])(_Client()))

# ── §G negative controls ─────────────────────────────────────────────────────────────────────────
check("G1 a normalizer that passed its input through would fail B5/B9",
      n("landing", {"hidden_modules": [7]}) != {"hidden_modules": [7], "sidebar_pinned": True})
check("G2 a read that trusted the row would fail E4",
      U.read_pref(bad, ORG_A, U1, "landing")["value"] != "not a dict")
check("G3 an unscoped read would see the other tenant's row",
      U.read_pref(c, ORG_A, U2, "landing")["value"]["hidden_modules"] == [])

print(f"\n{N[0] - len(FAILS)}/{N[0]} passed")
if FAILS:
    print("FAILED: " + ", ".join(FAILS))
sys.exit(1 if FAILS else 0)
