"""PROOF + LOCK — the tenant VERTICAL (mig 1020, index §35): what kind of business a tenant is, and what that hides.

THE CLASS: the platform had no business-type axis; every gate was carrier-shaped, and a tenant with NO carrier
saw everything (carrierOK hides nothing on an empty list, defaultActiveCarrier fell back to a named carrier,
generic wireless pages were never tagged). ONE declaration (storeops.tenants.vertical over core.tenant_vertical)
now feeds the EXISTING gates, and this file fails the build if a gate stops asking it or a second copy appears.

  §A  the code mirror (core/verticals.HOUSE_VERTICALS / HOUSE_MODULE_VERTICALS) equals the mig-1020 seed
  §B  the pure rules: default, unknown value, module scope, hidden modules, href hiding ('x$' exact, 'x' subtree)
  §C  every nav_hidden entry is a real NAV page (no stale), and no page a non-carrier store runs on is hidden
  §D  behaviour over a fake client: module_enabled / effective_modules drop out-of-vertical modules; existing
      tenants (no vertical) are unchanged; me_payload; an unreadable registry degrades to the mirror
  §E  wiring lock: every gate dereferences the one fact (backend entitlements + /core/me + wizard + provisioning;
      frontend sidebar, hub, compliance, route guard, safe home, login redirect, active carrier)
  §F  RULE TWO: no vertical key is spelled outside the mirror + the migration
  §G  negative controls: each lock goes RED on a planted defect

Stdlib only: `python backend/harness_tenant_vertical.py`.
"""
import os
import re
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, ".."))
sys.path.insert(0, HERE)

# entitlements imports fastapi + the DB client at module load; stub them so this stays stdlib-only.
if "fastapi" not in sys.modules:
    try:
        import fastapi  # noqa: F401
    except Exception:
        fa = types.ModuleType("fastapi")

        class HTTPException(Exception):
            def __init__(self, status_code=500, detail=""):
                super().__init__(detail)
                self.status_code, self.detail = status_code, detail
        fa.HTTPException = HTTPException
        sys.modules["fastapi"] = fa
try:
    import app.core.database  # noqa: F401
except Exception:
    for name in ("app.core", "app.core.database"):
        sys.modules.setdefault(name, types.ModuleType(name))
    sys.modules["app.core.database"].get_supabase = lambda: None

from app.modules.core import verticals as V  # noqa: E402

FAILS, N = [], [0]


def check(name, cond, detail=""):
    N[0] += 1
    if not cond:
        FAILS.append(name)
    print(("  ok   " if cond else "  FAIL ") + name + ("" if cond else f"  → {detail}"))


def read(rel):
    return open(os.path.join(ROOT, rel), encoding="utf-8").read()


MIG = "database/migrations/1020_tenant_vertical.sql"
UPS, WL = "ups_store", "wireless_retail"      # the harness is the one other place allowed to name them

# ── §A mirror = seed ────────────────────────────────────────────────────────────────────────────────────
print("§A mirror = seed")


def parse_seed(sql):
    body = sql.split("INSERT INTO core.tenant_vertical", 1)[1].split("ON CONFLICT", 1)[0]
    rows = []
    for m in re.finditer(r"\(\s*'([a-z_]+)',\s*'([^']*)',\s*(true|false),\s*(true|false),\s*'\{([^}]*)\}',\s*(\d+),", body):
        rows.append({"key": m.group(1), "label": m.group(2), "is_default": m.group(3) == "true",
                     "uses_carriers": m.group(4) == "true",
                     "nav_hidden": [h for h in m.group(5).split(",") if h], "sort_order": int(m.group(6))})
    mods = {}
    mb = sql.split("INSERT INTO core.module_catalog", 1)[1].split("ON CONFLICT", 1)[0]
    for m in re.finditer(r"\(\s*'([a-z_]+)',\s*'[^']*',\s*\d+,\s*'\{([^}]*)\}'\)", mb):
        mods[m.group(1)] = [x for x in m.group(2).split(",") if x]
    for m in re.finditer(r"SET applies_to_vertical = '\{([^}]*)\}'\s*WHERE key = '([a-z_]+)'", sql.split("-- REVERT", 1)[0]):
        mods[m.group(2)] = [x for x in m.group(1).split(",") if x]
    return rows, mods


MIG_CLOSING = "database/migrations/1024_vertical_closing_sections.sql"


def parse_closing(sql):
    body = sql.split("-- REVERT", 1)[0]
    return {m.group(2): [x for x in m.group(1).split(",") if x]
            for m in re.finditer(r"SET closing_hidden = '\{([^}]*)\}'\s*WHERE key = '([a-z_]+)'", body)}


seed_rows, seed_mods = parse_seed(read(MIG))
# Later migrations re-scope modules with the same statement; fold them in, in migration order, so the mirror is
# checked against what the database holds after EVERY applied migration (mig 1032 opened supply_ordering).
_mig_dir = os.path.join(ROOT, "database", "migrations")
for _fn in sorted((f for f in os.listdir(_mig_dir) if re.match(r"^\d+_.*\.sql$", f) and int(f.split("_", 1)[0]) > 1020),
                  key=lambda f: int(f.split("_", 1)[0])):
    for _m in re.finditer(r"SET applies_to_vertical = '\{([^}]*)\}'\s*WHERE key = '([a-z_]+)'",
                          re.sub(r"(?m)^\s*--.*$", "", read(f"database/migrations/{_fn}"))):   # statements only
        seed_mods[_m.group(2)] = [x for x in _m.group(1).split(",") if x]
seed_mods = {k: v for k, v in seed_mods.items() if v}      # '{}' = any vertical = absent from the mirror
# A later migration may also re-declare a vertical's nav_hidden (mig 1134 made the Daily Targets entry EXACT
# and gave three group hubs back — §CORE-06.5). Fold those the same way, in migration order, so the mirror is
# checked against what the database holds after EVERY applied migration and not against the 1020 seed alone.
for _fn in sorted((f for f in os.listdir(_mig_dir) if re.match(r"^\d+_.*\.sql$", f) and int(f.split("_", 1)[0]) > 1020),
                  key=lambda f: int(f.split("_", 1)[0])):
    for _m in re.finditer(r"SET nav_hidden = '\{([^}]*)\}'\s*WHERE key = '([a-z_]+)'",
                          re.sub(r"(?m)^\s*--.*$", "", read(f"database/migrations/{_fn}"))):   # statements only
        for _r in seed_rows:
            if _r["key"] == _m.group(2):
                _r["nav_hidden"] = [h for h in _m.group(1).split(",") if h]
_closing = parse_closing(read(MIG_CLOSING))
for _r in seed_rows:
    _r["closing_hidden"] = _closing.get(_r["key"], [])
check("A1 seed parsed (2 verticals)", len(seed_rows) == 2, seed_rows)
check("A2 vertical rows byte-equal", seed_rows == [dict(r) for r in V.HOUSE_VERTICALS],
      [(a == b, a["key"]) for a, b in zip(seed_rows, V.HOUSE_VERTICALS)])
check("A3 module scopes equal", seed_mods == V.HOUSE_MODULE_VERTICALS, (seed_mods, V.HOUSE_MODULE_VERTICALS))
check("A4 exactly one default", sum(r["is_default"] for r in seed_rows) == 1)
check("A6 mig 1024 closing_hidden parsed", _closing.get(UPS) == ["acc_sale", "bill_payments", "activation_counts", "tender:acima"], _closing)
ent_src = read("backend/app/modules/core/entitlements.py")
check("A5 every scoped module is in the entitlement catalog",
      all(f'"{k}":' in ent_src for k in V.HOUSE_MODULE_VERTICALS), [k for k in V.HOUSE_MODULE_VERTICALS if f'"{k}":' not in ent_src])

# ── §B pure rules ───────────────────────────────────────────────────────────────────────────────────────
print("§B pure rules")
vocab = [dict(r) for r in V.HOUSE_VERTICALS]
check("B1 unset → default", V.resolve_vertical(None, vocab)["key"] == WL and V.resolve_vertical(None, vocab)["source"] == "default")
check("B2 declared", V.resolve_vertical(UPS, vocab)["key"] == UPS and V.resolve_vertical(UPS, vocab)["source"] == "tenant")
u = V.resolve_vertical("nonsense", vocab)
check("B3 unknown → default, reported", u["key"] == WL and u["source"] == "unknown_value" and u["declared"] == "nonsense")
check("B4 '{}' = any", V.module_applies([], UPS) and V.module_applies(None, WL))
check("B5 scoped", V.module_applies([UPS], UPS) and not V.module_applies([UPS], WL))
check("B6 hidden modules (wireless)", V.hidden_modules(V.HOUSE_MODULE_VERTICALS, WL) == ["franchise_ops", "royalty"])
check("B7 hidden modules (franchise)", V.hidden_modules(V.HOUSE_MODULE_VERTICALS, UPS) == ["vip"])
nh = ["/commcalc$", "/commcalc/asset$", "/closing/epay-recon", "/employee"]
check("B8 exact '$' hides only itself", V.href_hidden("/commcalc", nh) and not V.href_hidden("/commcalc/upload", nh))
check("B9 subtree", V.href_hidden("/closing/epay-recon", nh) and V.href_hidden("/closing/epay-recon/x", nh))
check("B10 no prefix bleed", not V.href_hidden("/employees", nh) and not V.href_hidden("/commcalc/asset/purchase-orders", nh))
check("B11 query + trailing slash", V.href_hidden("/employee/?x=1", nh))
check("B12 valid_choice", V.valid_choice(UPS, vocab) and not V.valid_choice("Robert'); DROP", vocab) and not V.valid_choice("", vocab))
p = V.payload(V.resolve_vertical(UPS, vocab), V.HOUSE_MODULE_VERTICALS, vocab)
check("B13 payload", p["uses_carriers"] is False and "vip" in p["hidden_modules"] and len(p["choices"]) == 2 and p["nav_hidden"])
check("B14 payload carries closing_hidden", "bill_payments" in p["closing_hidden"]
      and V.payload(V.resolve_vertical(None, vocab), V.HOUSE_MODULE_VERTICALS, vocab)["closing_hidden"] == [])

# ── §C nav_hidden vs the real NAV ───────────────────────────────────────────────────────────────────────
print("§C nav_hidden vs NAV")
rbac = read("frontend/src/lib/rbac.ts")
nav_block = rbac.split("export const NAV: NavGroup[] = [", 1)[1]
nav_hrefs = set(re.findall(r"href: '([^']+)'", nav_block.split("\n]\n", 1)[0]))
check("C0 NAV parsed", len(nav_hrefs) > 150, len(nav_hrefs))
ups_hidden = next(r for r in V.HOUSE_VERTICALS if r["key"] == UPS)["nav_hidden"]
stale = [h for h in ups_hidden if not any(n == h.rstrip("$") or n.startswith(h.rstrip("$") + "/") for n in nav_hrefs)]
check("C1 no stale entry (each names a real page or subtree)", not stale, stale)
KEEP = ["/franchise", "/closing", "/closing/submit", "/closing/pickup", "/closing/deposit-recon",
        "/closing/external-credit-recon", "/closing/tender-recon-3way", "/closing/imports", "/commcalc/upload",
        "/commcalc/email-imports", "/commcalc/ftp-imports", "/commcalc/connectors", "/commcalc/onboarding",
        "/commcalc/asset/purchase-orders", "/commcalc/payables", "/commcalc/expenses", "/commcalc/tax-collected",
        "/accounts/pl", "/accounts/journal", "/storeops/payroll", "/storeops/schedule", "/storeops/employees",
        "/pos/sales", "/pos/inventory", "/pos/products", "/commcalc/store-match", "/commcalc/column-mapping"]
wrongly = [k for k in KEEP if V.href_hidden(k, ups_hidden)]
check("C2 no page a non-carrier store runs on is hidden", not wrongly, wrongly)
check("C3 the dashboard group exists in NAV with its module",
      "href: '/franchise'" in rbac and "module: 'franchise_ops'" in rbac)

# ── §D behaviour over a fake client ─────────────────────────────────────────────────────────────────────
print("§D behaviour (fake client)")


class Q:
    def __init__(self, db, schema, table):
        self.db, self.key, self.filters = db, (schema, table), []

    def select(self, *_a, **_k): return self
    def order(self, *_a, **_k): return self
    def limit(self, *_a, **_k): return self

    def eq(self, col, val):
        self.filters.append((col, val))
        return self

    def upsert(self, rows, **_k):
        self.db.setdefault(self.key, [])
        for r in rows:
            self.db[self.key] = [x for x in self.db[self.key] if not (x["org_id"] == r["org_id"] and x["module_key"] == r["module_key"])] + [r]
        return self

    def execute(self):
        if self.key in self.db.get("_broken", ()):
            raise RuntimeError("table missing")
        rows = [r for r in self.db.get(self.key, []) if all(r.get(c) == v for c, v in self.filters)]
        return types.SimpleNamespace(data=rows)


class S:
    def __init__(self, db, schema): self.db, self.schema_ = db, schema
    def table(self, t): return Q(self.db, self.schema_, t)
    def rpc(self, *_a, **_k): return types.SimpleNamespace(execute=lambda: None)


class Client:
    def __init__(self, db): self.db = db
    def schema(self, s): return S(self.db, s)


A, B = "org-a", "org-b"
cat = [{"key": k, "label": k, "sort_order": i, "applies_to_vertical": V.HOUSE_MODULE_VERTICALS.get(k, [])}
       for i, k in enumerate(["commissions", "closing", "vip", "marketing", "franchise_ops", "supply_ordering", "royalty"])]
db = {("core", "tenant_vertical"): [dict(r, is_active=True) for r in V.HOUSE_VERTICALS],
      ("core", "module_catalog"): cat,
      ("storeops", "tenants"): [{"org_id": A, "vertical": None}, {"org_id": B, "vertical": UPS}],
      ("storeops", "tenant_modules"): [{"org_id": o, "module_key": m["key"], "is_enabled": True} for o in (A, B) for m in cat],
      ("storeops", "billing_plan"): []}
c = Client(db)
from app.modules.core import entitlements as E  # noqa: E402
check("D1 existing tenant: every module it had stays enabled",
      all(E.module_enabled(A, k, c) for k in ("commissions", "closing", "vip", "marketing")))
check("D2 existing tenant: franchise modules off", not any(E.module_enabled(A, k, c) for k in ("franchise_ops", "royalty")))
check("D2b supply ordering is open to every business type (mig 1032)", E.module_enabled(A, "supply_ordering", c)
      and E.module_enabled(B, "supply_ordering", c))
check("D3 franchise tenant: its modules on, vip off",
      all(E.module_enabled(B, k, c) for k in ("franchise_ops", "supply_ordering", "royalty")) and not E.module_enabled(B, "vip", c))
db2 = dict(db, _broken={("storeops", "tenant_modules")})
check("D4 tenant_modules unreachable still never opens a module to the wrong vertical",
      not E.module_enabled(A, "royalty", Client(db2)) and E.module_enabled(A, "closing", Client(db2)))
check("D5 effective_modules", "vip" in E.effective_modules(c, A) and "royalty" not in E.effective_modules(c, A)
      and "royalty" in E.effective_modules(c, B) and "vip" not in E.effective_modules(c, B))
db3 = dict(db, _broken={("core", "tenant_vertical"), ("core", "module_catalog")})
check("D6 registry unreadable → the mirror answers identically",
      V.tenant_vertical(Client(db3), B)["key"] == UPS and not V.module_applies_to_tenant(Client(db3), A, "royalty"))
class _No1024(Q):
    def select(self, cols="", **_k):
        if "closing_hidden" in cols and self.key == ("core", "tenant_vertical"):
            self.db = dict(self.db, _broken={("core", "tenant_vertical")})
        return self


class _S1024(S):
    def table(self, t): return _No1024(self.db, self.schema_, t)


class _C1024(Client):
    def schema(self, s): return _S1024(self.db, s)


db4 = dict(db)
db4[("core", "tenant_vertical")] = [{k: v for k, v in r.items() if k != "closing_hidden"} for r in db[("core", "tenant_vertical")]]
v4, ready4 = V.load_vocab(_C1024(db4))
check("D9 1020 applied, 1024 not: registry read, closing_hidden from the mirror",
      ready4 and next(r for r in v4 if r["key"] == UPS)["closing_hidden"] == ["acc_sale", "bill_payments", "activation_counts", "tender:acima"])
mp = V.me_payload(c, B)
check("D7 me_payload", mp["key"] == UPS and mp["uses_carriers"] is False and "vip" in mp["hidden_modules"] and mp["registry_ready"])
# The default vertical hides the UPS-store counter job and nothing else (mig 1136) — a wireless store
# does not take carrier drop-offs, and that one entry is the whole wireless hide-list.
check("D8 me_payload existing tenant hides only new modules and the UPS counter job",
      V.me_payload(c, A)["hidden_modules"] == ["franchise_ops", "royalty"]
      and V.me_payload(c, A)["nav_hidden"] == ["/storeops/dropoff-barcode"])

# ── §E wiring lock ──────────────────────────────────────────────────────────────────────────────────────
print("§E wiring lock")
core_src = read("backend/app/modules/core/router.py")
wiz_src = read("backend/app/modules/commcalc/router.py")
WIRES = [
    ("entitlements.module_enabled asks the vertical", ent_src, r"def module_enabled[\s\S]{0,900}?module_applies_to_tenant"),
    # Layer 1 was split out of effective_modules on 2026-11-10 (§CORE-41) so the gating dashboard can
    # show the rules' answer and a human's decision separately instead of re-deriving the first. The
    # vertical drop lives in that layer now, so BOTH halves are pinned: the drop where it happens, and
    # effective_modules dereferencing it. Pinning only the first would let the second stop asking.
    ("entitlements.effective_modules_by_rule drops out-of-vertical", ent_src,
     # 1550: the function itself is 1554 chars, so the window cannot reach into the next one.
     r"def effective_modules_by_rule[\s\S]{0,1550}?hidden_modules"),
    ("entitlements.effective_modules still goes through that layer", ent_src,
     r"def effective_modules\(client[\s\S]{0,1600}?effective_modules_by_rule\(client, org_id\)"),
    ("/core/me carries tenant.vertical", core_src, r'tenant\["vertical"\] = _vert\.me_payload'),
    ("provisioning writes the vertical before sync_tenant", core_src, r"_set_tenant_vertical\(client, new_org, vertical\)[\s\S]{0,1500}?sync_tenant\(client, new_org\)"),
    ("the vertical write validates against the vocabulary", core_src, r"def _set_tenant_vertical[\s\S]{0,400}?valid_choice"),
    ("wizard profile drops carrier questions by the vertical flag", wiz_src, r"_onboarding_profile_step\(carrier_rows,\s*uses_carriers="),
]
layout = read("frontend/src/app/(platform)/layout.tsx")
hub = read("frontend/src/app/(platform)/hub/[group]/page.tsx")
comp = read("frontend/src/app/(platform)/compliance/page.tsx")
# The viewer gate for a TILED HUB moved to its own home on 2026-10-14 (index §CORE-06) because four
# surfaces needed it and the two CURATED hubs had none. So the vertical filter is pinned IN that home,
# and every hub is pinned to dereference it — a strictly wider net than the two pages checked before.
hubgate = read("frontend/src/lib/hub-gate.ts")
wf_hub = read("frontend/src/app/(platform)/storeops/page.tsx")
pay_hub = read("frontend/src/app/(platform)/payroll/page.tsx")
auth = read("frontend/src/lib/auth-context.tsx")
login = read("frontend/src/app/login/page.tsx")
WIRES += [
    ("sidebar filters by verticalOK", layout, r"verticalOK\(it, tenant\?\.vertical, caps\)"),
    ("route guard asks verticalPathOK", layout, r"verticalPathOK\(pathname, tenant\?\.vertical\)"),
    ("guard's safe home skips vertical-hidden pages", layout, r"safeHomeFor\(permissions, tenant\?\.vertical\)"),
    ("the hub viewer gate filters by verticalOK", hubgate, r"verticalOK\(it, tenant\?\.vertical, caps\)"),
    ("hub dashboards go through that gate", hub, r"useHubGate\(\)"),
    ("compliance dashboard goes through that gate", comp, r"useHubGate\(\)"),
    ("the Workforce hub goes through that gate", wf_hub, r"useHubGate\(\)"),
    ("the Payroll hub goes through that gate", pay_hub, r"useHubGate\(\)"),
    ("active carrier honours uses_carriers", auth, r"defaultActiveCarrier\(carriers, tenant\?\.vertical\?\.uses_carriers\)"),
    ("login redirect skips vertical-hidden pages", login, r"safeHomeFor\(permissions, tenant\?\.vertical\)"),
    ("closing form reads closing_hidden", read("frontend/src/components/ClosingSubmitForm.tsx"),
     r"tenant\?\.vertical\?\.closing_hidden"),
    ("closing form gates the accessory box", read("frontend/src/components/ClosingSubmitForm.tsx"),
     r"!closingHidden\.has\('acc_sale'\)"),
    ("closing form gates the bill-payments section", read("frontend/src/components/ClosingSubmitForm.tsx"),
     r"!closingHidden\.has\('bill_payments'\)"),
    ("closing form gates the built-in activation counts", read("frontend/src/components/ClosingSubmitForm.tsx"),
     r"closingHidden\.has\('activation_counts'\)"),
    ("closing form filters built-in tenders", read("frontend/src/components/ClosingSubmitForm.tsx"),
     r"closingHidden\.has\('tender:'"),
    ("defaultActiveCarrier returns no carrier when the vertical uses none", rbac, r"if \(usesCarriers === false\) return ''"),
    ("safeHomeFor consults verticalPathOK", rbac, r"export function safeHomeFor\(perms: Permissions, vertical\?[\s\S]{0,500}?verticalPathOK"),
]


def wired(src, pat):
    return re.search(pat, src) is not None


for name, src, pat in WIRES:
    check("E " + name, wired(src, pat))

# ── §H PROGRAMMABLE (owner 2026-09-25 "no hard coded — all should be programmable platform based") ─────────
print("§H programmable business types")
secs = [c["key"] for c in V.closing_sections()]
check("H1 closing inputs = the 3 form sections + one per built-in tender (derived)",
      secs[:3] == ["acc_sale", "bill_payments", "activation_counts"] and "tender:acima" in secs and "tender:cash" in secs, secs)
try:
    from app.modules.closing.tender_config import STANDARD_DEFS as _SD
    check("H2 tender inputs are DERIVED from tender_config.STANDARD_DEFS (none re-listed)",
          [k for k in secs if k.startswith("tender:")] == [f"tender:{d[0]}" for d in _SD])
except Exception as _e:
    check("H2 tender inputs are DERIVED from tender_config.STANDARD_DEFS", False, _e)
row, errs = V.validate_vertical({"key": "print_shop", "label": "Print shop", "nav_hidden": ["/pos/activations", "/commcalc$"],
                                 "closing_hidden": ["tender:acima", "acc_sale"], "uses_carriers": False},
                                secs, {WL, UPS}, creating=True)
check("H3 a valid new type validates", not errs and row["key"] == "print_shop" and row["closing_hidden"] == ["acc_sale", "tender:acima"]
      and row["nav_hidden"] == ["/commcalc$", "/pos/activations"] and row["uses_carriers"] is False, (row, errs))
check("H4 bad key / duplicate / missing label refused",
      V.validate_vertical({"key": "Bad Key", "label": "x"}, secs, set(), True)[1]
      and V.validate_vertical({"key": UPS, "label": "x"}, secs, {UPS}, True)[1]
      and V.validate_vertical({"key": "ok_key"}, secs, set(), True)[1])
check("H5 unknown closing input / non-page address refused",
      V.validate_vertical({"closing_hidden": ["nope"]}, secs)[1] and V.validate_vertical({"nav_hidden": ["javascript:alert(1)"]}, secs)[1])
ALLV = [WL, UPS, "print_shop"]
check("H6 excluding from 'any' lists the others", V.next_module_scope([], UPS, False, ALLV) == ["print_shop", WL])
check("H7 including the last missing one collapses to any", V.next_module_scope([WL], UPS, True, [WL, UPS]) == [])
check("H8 include / exclude on a list", V.next_module_scope([UPS], "print_shop", True, ALLV) == ["print_shop", UPS]
      and V.next_module_scope([UPS, "print_shop"], UPS, False, ALLV) == ["print_shop"])
ap = V.admin_payload(c)
check("H9 admin payload: verticals with tenant counts, modules with scopes, closing inputs",
      {v["key"]: v["tenants"] for v in ap["verticals"]} == {WL: 1, UPS: 1}
      and any(m["key"] == "royalty" and m["applies_to_vertical"] == [UPS] for m in ap["modules"]) and ap["closing_sections"])
check("H10 me_payload offers the closing inputs a company may override", V.me_payload(c, B)["closing_sections"] == V.closing_sections())
_ep = {name: re.search(r"def %s\([\s\S]*?\n(?=@router|\Z)" % name, core_src) for name in
       ("verticals_admin", "create_vertical", "update_vertical", "set_module_vertical")}
check("H11 every Business Types endpoint is super-admin gated",
      all(m and "_require_super_admin(authorization, x_active_org)" in m.group(0) for m in _ep.values()),
      [k for k, m in _ep.items() if not (m and "_require_super_admin" in m.group(0))])
check("H12 the default type can't be deactivated and a type in use can't be retired",
      bool(_ep["update_vertical"]) and "cannot be deactivated" in _ep["update_vertical"].group(0)
      and "Companies still use this business type" in _ep["update_vertical"].group(0))
_cc = read("backend/app/modules/commcalc/router.py")
# The prefixes a tenant may NOT re-grant for itself got ONE home on 2026-11-10 (§CORE-41), because the
# inline enumeration here had omitted `connector:` and would have omitted `module:` — a tenant admin
# could have turned a gated module back on for its own org. So the rule is pinned where it now lives
# (feature_gate.PLATFORM_WIDEN_PREFIXES, derived from the kind→prefix map so a new kind cannot be
# forgotten), AND this writer is pinned to dereference it, AND `vertical:`/`closing:` — the two
# prefixes THIS harness is about — are pinned to be in that list.
_fg_src = read("backend/app/modules/core/feature_gate.py")
check("H13 re-showing a business-type-hidden page / closing input is super-admin only (cap re-grant rule)",
      "_feature_gate.widening_is_platform_only(scope, key, label)" in _cc
      and 'not gc["super_admin"]' in _cc
      and "def widening_is_platform_only(" in _fg_src
      and re.search(r"PLATFORM_WIDEN_PREFIXES = [\s\S]{0,200}?\"vertical:\"[\s\S]{0,80}?\"closing:\"", _fg_src))
_csf = read("frontend/src/components/ClosingSubmitForm.tsx")
check("H14 the closing form applies the company's 'closing:<input>' cap overrides over the business type's list",
      "k.startsWith('closing:')" in _csf and "tenant?.vertical?.closing_hidden" in _csf)
_dash = read("frontend/src/app/(platform)/franchise/page.tsx")
check("H15 the dashboard's links come from the Dashboard Designer layout (default only as fallback) and are access-filtered",
      "/api/v1/commcalc/tile-layout?module=" in _dash and "DEFAULT_LINKS" in _dash and "verticalPathOK(href" in _dash
      and "canAccessPath(" in _dash)
# A page's route group is not part of its address, so WHERE a screen lives moves while its
# address does not (OWNER DIRECTIVE 2026-12-16, index §CORE-94: the platform's own screens
# moved out of the company application). Resolve it through the one home rather than
# spelling a group here — a lock holding its own copy of that cannot witness the move, it
# just dies with FileNotFoundError, and a dead harness proves nothing.
from harnesslib import page_source  # noqa: E402
_bt = page_source(ROOT, "/admin/business-types")
check("H16 the Business Types editor reads everything from the backend + NAV and names no business type",
      "/api/v1/core/verticals/admin" in _bt and not re.search(r"['\"](%s|%s)['\"]" % (UPS, WL), _bt))
_lb = read("frontend/src/app/(platform)/admin/labels/page.tsx")
check("H17 a company edits its business-type exceptions on Display Labels (vertical: / closing: caps)",
      "setCap(sec.key" in _lb and "'closing')" in _lb and "'vertical')" in _lb)

# ── §F RULE TWO ─────────────────────────────────────────────────────────────────────────────────────────
print("§F no vertical key spelled in code")
ALLOWED = {os.path.normpath("backend/app/modules/core/verticals.py")}
spelled = []
for base in ("backend/app", "frontend/src"):
    for root, dirs, files in os.walk(os.path.join(ROOT, base)):
        dirs[:] = [d for d in dirs if d not in ("node_modules", ".next", "__pycache__")]
        for fn in files:
            if not fn.endswith((".py", ".ts", ".tsx")):
                continue
            rel = os.path.normpath(os.path.relpath(os.path.join(root, fn), ROOT))
            if rel in ALLOWED:
                continue
            txt = open(os.path.join(root, fn), encoding="utf-8", errors="ignore").read()
            if re.search(r"['\"](%s|%s)['\"]" % (UPS, WL), txt):
                spelled.append(rel)
check("F1 vertical keys appear only in the mirror", not spelled, spelled)

# ── §G negative controls ────────────────────────────────────────────────────────────────────────────────
print("§G negative controls")
check("G1 removing the sidebar gate goes RED", not wired(layout.replace("verticalOK(it, tenant?.vertical, caps)", "true"),
                                                         r"verticalOK\(it, tenant\?\.vertical, caps\)"))
check("G1b removing the vertical filter from the hub viewer gate goes RED",
      not wired(hubgate.replace("verticalOK(it, tenant?.vertical, caps)", "true"),
                r"verticalOK\(it, tenant\?\.vertical, caps\)"))
check("G1c a hub that stops dereferencing that gate goes RED",
      not wired(wf_hub.replace("useHubGate()", "noGate()"), r"useHubGate\(\)"))
check("G2 dropping the entitlement ask goes RED",
      not wired(ent_src.replace("module_applies_to_tenant", "nothing"), WIRES[0][2]))
check("G3 a drifted mirror goes RED", parse_seed(read(MIG).replace("'Wireless retail'", "'Wireless'"))[0] != [dict(r) for r in V.HOUSE_VERTICALS])
check("G4 a stale nav_hidden entry is caught",
      bool([h for h in ["/commcalc/no-such-page"] if not any(n == h or n.startswith(h + "/") for n in nav_hrefs)]))
check("G5 hiding a kept page is caught", bool([k for k in KEEP if V.href_hidden(k, ups_hidden + ["/closing/submit"])]))
check("G6 a spelled key is caught", bool(re.search(r"['\"](%s|%s)['\"]" % (UPS, WL), "if (v === '%s')" % UPS)))

print(f"\n{N[0] - len(FAILS)}/{N[0]} passed")
sys.exit(1 if FAILS else 0)
