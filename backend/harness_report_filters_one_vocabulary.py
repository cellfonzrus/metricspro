"""ONE STORE VOCABULARY ON EVERY REPORT — DB-free, drives the real fold and reads the real pages.

OWNER REPORT 2026-12-12: *"ALSO THE store filter in p&l should be same as in the gross profit and
account module should have the store picker and market filters"*. Index §58.10.

MEASURED READ-ONLY BEFORE A LINE WAS WRITTEN, house org October 2026 — the three surfaces offered
three different store lists, built from three different things:

    surface              where its picker's options came from        options
    P&L report           the stored statements of THIS month         29 (store scopes)
    Gross Profit report  the rows of THIS report                     31 (feed rows)
    Account module       nothing — it had no store or market filter   0

So a store the owner could pick on one report did not exist on the next, and the lists moved every
month, because *a picker built from a month's data can only offer what that month happened to
contain, and a store that sold nothing is exactly the store you went looking for.* The roster
(`/core/filter-options`, 31 stores and 4 markets) is the one list that does not move.

THE SECOND HALF, and the harder one: THE THREE SURFACES KEY ON DIFFERENT SPELLINGS OF THE SAME
STORE. The roster says `1 S 60th St, Philadelphia`, the GP rows and the stored statements say
`1 S 60th street`, and the mapping rows say `B-1` / `B-60TH`. The old GP page matched a picked store
against its rows by LEADING STREET NUMBER (`r.store.includes(s.split(' ')[0])`), which binds
`1 S 60th street` to any other store whose address starts with `1`. So the shared list arrives with
the shared vocabulary: `statement_filter.store_filter_keys` answers "every spelling this org's
pickers may offer for THIS store" from the one union index, the GP rows carry their own
`filter_keys`, and the browser matches on the key space instead of guessing.

MEASURED LIVE, all three tenants x October 2026, after:
    cellfonz  70 spellings · 31 GP rows · a picked roster spelling binds a differently-spelled row
              for 39 of 70 spellings · store filter 6,568.73 / market LI -33,890.58
    luxelink  85 spellings · 24 GP rows · 61 of 85 · store -7,379.52 / market Chicago 9,567.88
    third      3 spellings ·  1 GP row  ·  2 of 3  · store -26,054.79 = its consolidated figure
The Account module's filtered figures equal the P&L's filtered figures to the cent, because they
are the same read: `statement_filter.filtered_statement`.

WHAT THIS SECTION LOCKS:
  §L0      the subject exists. A LOCK MUST FAIL, NOT RAISE.
  §L1-L4   the vocabulary fold is real: every spelling of a store maps to every OTHER spelling of
           the SAME store and to no other store's, a store the roster does not know yields nothing
           rather than a guess, and the fold is case-folded in ONE direction only (UPPER).
  §L5-L8   ONE OPTION SOURCE. All three pages read `/core/filter-options`; none of them builds its
           store list out of the data rows on screen; and no page matches a store by a leading
           street number ever again.
  §L9-L11  ONE SERVER-SIDE MECHANISM. The Account hub's filter is `filtered_statement` — the P&L's
           own — and the hub grows no second filtered read of `account_statements`.
  §L12-L15 A FILTER THAT BINDS NOTHING PUBLISHES NO FIGURES AND SAYS SO. `bound_nothing` with a
           sentence, `statement` absent, never a statement of zeros: a store the books place no
           money at has not earned $0.00, and the two must not be the same pixel.
  §L16     the negative controls — the sweep can go red.
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

# §CORE-32's one home for "the code of a source, without its comments and strings".
import harnesslib as _hl  # noqa: E402

code_only = _hl.py_code_only
js_code_only = _hl.js_code_only

# A LOCK MUST FAIL, NOT RAISE.
try:
    from app.modules.account import statement_filter as sf   # noqa: E402
except Exception as _e:                                      # pragma: no cover - the red path
    sf = None
    _IMPORT_ERROR = str(_e)
else:
    _missing = [n for n in ("store_filter_keys", "filtered_statement", "scope_snapshot")
                if not hasattr(sf, n)]
    _IMPORT_ERROR = ("statement_filter has no " + ", ".join(_missing)) if _missing else ""

CHECKS = []


def ok(name, cond, detail=""):
    CHECKS.append((name, bool(cond), detail))
    print(("  PASS  " if cond else "  FAIL  ") + name + (f"   [{detail}]" if detail and not cond else ""))


def section(t):
    print(f"\n── {t} " + "─" * max(0, 92 - len(t)))


def src(rel):
    try:
        return open(os.path.join(HERE, rel), encoding="utf-8", errors="replace").read()
    except Exception:
        return ""


SF = src("app/modules/account/statement_filter.py")
AROUTER = src("app/modules/account/router.py")
CROUTER = src("app/modules/commcalc/router.py")
GP_PAGE = src("../frontend/src/app/(platform)/commcalc/gp/page.tsx")
PL_PAGE = src("../frontend/src/app/(platform)/accounts/pl/page.tsx")
ACC_PAGE = src("../frontend/src/app/(platform)/accounts/page.tsx")

SF_CODE = code_only(SF)
AROUTER_CODE = code_only(AROUTER)
CROUTER_CODE = code_only(CROUTER)
PAGES = {"commcalc/gp": js_code_only(GP_PAGE) if GP_PAGE else "",
         "accounts/pl": js_code_only(PL_PAGE) if PL_PAGE else "",
         "accounts": js_code_only(ACC_PAGE) if ACC_PAGE else ""}

section("§L0 THE SUBJECT EXISTS — a lock must FAIL, not raise")
ok("L0a statement_filter imports and carries store_filter_keys / filtered_statement / "
   "scope_snapshot", _IMPORT_ERROR == "", _IMPORT_ERROR)
ok("L0b all three report pages were read", all(bool(v) for v in PAGES.values()),
   str({k: len(v) for k, v in PAGES.items()}))
if _IMPORT_ERROR:
    print("\n" + "=" * 96)
    print("  0 passed, 1 failed — the subject could not be imported")
    sys.exit(1)

# ── A FAKE ORG VOCABULARY, shaped exactly like `core.scope.market_index`. Two stores, each known by
# a code, an address and a POS alias, plus a THIRD store whose row names no alias — the shape a
# tenant that has declared less than the house org actually has.
IDX = {
    "stores": [{"store_code": "B-1", "address": "1 S 60th St, Philadelphia", "market": "pa"},
               {"store_code": "LUX-KED", "address": "18226 Kedzie Ave", "market": "chicago"},
               {"store_code": "", "address": "228 N Wood Ave", "market": "nj"}],
    "addr_keys": {"B-1": {"1 S 60TH ST, PHILADELPHIA", "1 S 60TH STREET", "1 S 60TH ST"},
                  "LUX-KED": {"18226 KEDZIE AVE", "18226 KEDZIE HAZEL CREST"}},
    "alias_keys": {"B-1": {"B-60TH"}, "LUX-KED": {"KEDZIE"}},
    "by_market": {}, "key_index": {}, "code_groups": {},
}
_real_vocab = sf._org_store_vocabulary
sf._org_store_vocabulary = lambda client, org_id: IDX
try:
    KEYS = sf.store_filter_keys(None, "org-1")
finally:
    sf._org_store_vocabulary = _real_vocab

SIXTIETH = {"B-1", "B-60TH", "1 S 60TH ST", "1 S 60TH STREET", "1 S 60TH ST, PHILADELPHIA"}
KEDZIE = {"LUX-KED", "KEDZIE", "18226 KEDZIE AVE", "18226 KEDZIE HAZEL CREST"}

section("§L1–L4 THE VOCABULARY FOLD IS REAL")
ok("L1 every spelling of a store resolves to every spelling of THAT store — the roster's address, "
   "the statements' address, the mapping code and the POS alias are one key space",
   all(set(KEYS.get(k) or ()) == SIXTIETH for k in SIXTIETH),
   str({k: KEYS.get(k) for k in sorted(SIXTIETH)}))
ok("L2 and to NO other store's spellings — a picker that binds two stores to one pick is worse "
   "than one that binds none",
   all(set(KEYS.get(k) or ()) == KEDZIE for k in KEDZIE)
   and not (SIXTIETH & KEDZIE)
   and all(not (set(KEYS.get(k) or ()) & KEDZIE) for k in SIXTIETH))
ok("L3 a store the roster does not know yields NOTHING, never a near miss: absence is absence",
   not KEYS.get("1 S 61ST STREET") and not KEYS.get("") and not KEYS.get("18226"))
ok("L4a a store whose row names no code is still offerable by its address — a tenant that has "
   "declared less must not lose its stores from the picker",
   "228 N WOOD AVE" in KEYS and set(KEYS["228 N WOOD AVE"]) == {"228 N WOOD AVE"})
ok("L4b the key space is folded in ONE direction (UPPER) — a mixed-case roster spelling and a "
   "mixed-case feed row must land on the same key, and §store-code-case-phantom-store is the "
   "defect that happens when they do not",
   all(k == k.upper() for k in KEYS)
   and all(v == v.upper() for vs in KEYS.values() for v in vs))

section("§L5–L8 ONE OPTION SOURCE — the roster, on all three pages")
for _name, _code in PAGES.items():
    ok(f"L5 {_name}: the store/market options come from the org roster "
       f"(`/core/filter-options`), not from the month on screen",
       "core/filter-options" in _code)
    ok(f"L6 {_name}: the shared control renders them (RULE FIVE §3d) — a bespoke picker is a "
       f"second answer to 'which stores may I pick'",
       "StandardFilterBar" in _code and "cascadeStores" in _code)
    ok(f"L7 {_name}: no store list is BUILT from the data rows on screen",
       not re.search(r"(store_rows|data\.stores|rows)\s*[\s\S]{0,40}?\.map\s*\([^)]{0,40}"
                     r"=>\s*[\s\S]{0,40}(storeOptions|setStoreOpts)", _code))
    ok(f"L8 {_name}: NO store is matched by a leading street number — "
       f"`store.includes(pick.split(' ')[0])` binds '1 S 60th street' to every address "
       f"beginning with a 1",
       not re.search(r"split\(\s*['\"] ['\"]\s*\)\s*\[\s*0\s*\]", _code))

section("§L9–L11 ONE SERVER-SIDE MECHANISM — the P&L's own filtered read")
ok("L9 the Account hub's overview takes the standard store and market arguments",
   re.search(r"def overview\([^)]*stores[^)]*markets", AROUTER_CODE, re.S))
ok("L10 and answers them through `filtered_statement` — the same function the P&L page calls, so "
   "a hub tile and the report it links to cannot disagree on one filtered question",
   re.search(r"def _overview_filtered\b[\s\S]{0,2000}?\.filtered_statement\s*\(", AROUTER_CODE))
ok("L11 the hub grows NO second filtered read of its own: no `account_statements` select inside "
   "the filtered branch",
   not re.search(r"def _overview_filtered\b[\s\S]{0,2500}?table\(\s*['\"]account_statements",
                 AROUTER_CODE))
ok("L11b the Gross Profit rows are stamped with the SHARED vocabulary, dereferenced — a second "
   "copy of 'which spellings name this store' is the \u00a719.18 defect in a picker",
   "store_filter_keys(" in CROUTER_CODE and "def store_filter_keys" not in CROUTER_CODE)
# ANCHORED ON THE ENDPOINT THAT SERVES THE PAGE, NOT ON THE FILE. The first draft of §L11b asked
# only whether `commcalc/router.py` names the vocabulary anywhere, and it passed while the stamping
# loop sat in a DIFFERENT endpoint entirely (`get_dlar_store_kpis`) — reading a `result` that
# function does not have. CI's undefined-name lock caught it; this check is why it must not need to.
# A SOURCE-TEXT LOCK ANCHORED ON A NAME CAN MATCH THE DECLARATION AND PASS WHILE UN-WIRED.
_gp_ep = re.search(r"def get_gp_report\b[\s\S]*?(?=\ndef |\nasync def |\Z)", CROUTER_CODE)
ok("L11b2 and the stamping happens INSIDE `get_gp_report` — the endpoint whose rows the page "
   "filters — not merely somewhere in the module",
   bool(_gp_ep) and "store_filter_keys(" in _gp_ep.group(0)
   and "filter_keys" in _gp_ep.group(0),
   "get_gp_report was not found" if not _gp_ep else "the endpoint does not stamp its rows")
ok("L11c and the page matches on those keys rather than on the row's own spelling alone",
   "filter_keys" in PAGES["commcalc/gp"])

section("§L12–L15 A FILTER THAT BINDS NOTHING PUBLISHES NO FIGURES AND SAYS SO")
ok("L12 `filtered_statement` has a bound-nothing answer at all",
   "bound_nothing" in SF_CODE)
ok("L13 it returns NO statement on that path — a statement of zeros over a store the books place "
   "no money at is a measurement nobody made",
   re.search(r"bound_nothing[\s\S]{0,400}?['\"]statement['\"]\s*:\s*None", SF_CODE)
   or re.search(r"['\"]statement['\"]\s*:\s*None[\s\S]{0,400}?bound_nothing", SF_CODE))
ok("L14 and it carries a SENTENCE saying which filter bound nothing, not a bare flag",
   re.search(r"bound_nothing[\s\S]{0,600}?filter_note", SF_CODE)
   or re.search(r"filter_note[\s\S]{0,600}?bound_nothing", SF_CODE))
for _name in ("accounts/pl", "accounts"):
    ok(f"L15 {_name}: the page RENDERS that sentence — a refusal that exists only in the payload "
       f"has not been delivered, and the reader sees an empty report instead",
       "bound_nothing" in PAGES[_name] and "filter_note" in PAGES[_name])
# The guard is matched on the RAW page, not the code-only fold: "Filtered to" is JSX text, and the
# two pages spell the same guard differently (`!data.bound_nothing &&` on one, `bound_nothing ?
# null :` on the other). WHAT IS LOCKED IS THAT THE COUNT IS GUARDED AT ALL, not which spelling —
# a check anchored on one page's wording answers "did this line survive", not "is the rule kept".
for _name, _raw in (("accounts/pl", PL_PAGE), ("accounts", ACC_PAGE)):
    _m = re.search(r"Filtered to", _raw)
    ok(f"L15b {_name}: the 'Filtered to N store(s)' count is GUARDED by `bound_nothing` — a store "
       f"count of 0 printed as a filter result reads as a measurement",
       bool(_m) and "bound_nothing" in _raw[max(0, _m.start() - 300):_m.start()],
       "no guard within 300 chars before the count" if _m else "the count was not found")

section("§L16 NEGATIVE CONTROLS — the sweep can go red")
ok("L16a the fold really is doing work: at least one store is reachable under a spelling that is "
   "neither its code nor its roster address",
   "1 S 60TH STREET" in KEYS and set(KEYS["1 S 60TH STREET"]) == SIXTIETH)
ok("L16b §L8's pattern catches the real line it was written for",
   bool(re.search(r"split\(\s*['\"] ['\"]\s*\)\s*\[\s*0\s*\]",
                  "r.store?.includes(s.split(' ')[0])")))
ok("L16c an empty vocabulary yields an empty key space — never every store",
   (lambda: (setattr(sf, "_org_store_vocabulary", lambda c, o: {}),
             sf.store_filter_keys(None, "org-x") == {},
             setattr(sf, "_org_store_vocabulary", _real_vocab))[1])())

print("\n" + "=" * 96)
bad = [n for n, o, _d in CHECKS if not o]
print(f"  {len(CHECKS) - len(bad)} passed, {len(bad)} failed")
if bad:
    print("FAILED:")
    for n in bad:
        print("  - " + n)
    sys.exit(1)
print("ONE STORE VOCABULARY ON EVERY REPORT — all green")
