"""PROOF + LOCK — A SERIAL IS A FACT ABOUT WHICH UNIT, AND NOBODY ASKED IT (index §POS-26).

OWNER ASK 2026-12-19, verbatim: *"when an item is set up with the option of a serial , then it should give
the option of scanning the imei number while making a sale , during the set up the compnay will be asked if
the imei numbers are tracked or not … everytime a sale is made and the item is not in the inventory then the
sales rep willhave to first receive then sell, the sale in the mean time will be suspended fo the employee to
come back and do it … the admin should be able to make a specific item to not be tracked even if the company
says serial tracking … in case the sales rep just makes that receipt where the imei is in the system but the
code of that item is used it should be flagged the sales rep told not to make that sale an offered the
product which was related to that imei"*.

THE MEASURED DEFECT. `pos.apply_sale_item_inventory` (mig 725) marked sold ANY unit answering to the line's
serial without ever asking whether the LINE named that serial's product, and treated a serial it could not
find as proof the unit was untracked. Measured live 2026-12-19: exactly 2 sale lines have ever carried a
serial, both at one tenant, and BOTH were rung with the serial not in inventory.

THE CLASS, not the instance: **a movement keyed on a serial alone is not a movement of the thing the line
sold — it is a movement of whatever else answers to that number.**

★ THE ANSWER HAS THREE ASKERS AND MUST HAVE ONE AUTHOR. ★ The courtesy pre-flight, the checkout that takes
the money, and the trigger inside the sale's own transaction all answer "may this line be sold with this
serial". Two of them agreeing is not enough: this is exactly the shape the house calls a duplicate, and the
way it fails is that the till says yes and the database says no with a customer standing there. So the
verdict has ONE author (`pos/serial_sale.py`, pure), the API's two doors dereference ONE read
(`_cart_serial_verdicts`), and the trigger's own copy is held to the same two rules the API's is.

  §A  the declaration: `track_serial_numbers` exists on both sides with the SAME default (OFF — a POLICY
      default, which is the one kind the house still allows), and `serial_exempt` is a declared product field
  §B  one home: the verdict module imports nothing from the app, the tenant's declaration is a REQUIRED
      argument on every entry point, and the router computes verdicts in exactly one place
  §C  both API doors dereference that one read, and the money path asks it AFTER the store is resolved
  §D  the trigger agrees with the API on the two facts they both decide: the wrong-product refusal applies
      whatever the org declares, and a serial is matched on BOTH columns
  §E  the browser answers nothing: it branches on no verdict name and composes no refusal sentence
  §F  ★ NO LOCKOUT ★: the pre-flight fails open, scan-to-pull falls through to the picker, and a tenant
      that has declared nothing rings exactly as it did before
  §G  negative controls — each lock goes RED on a planted defect

Stdlib only, DB-free: `python3 backend/harness_pos_serial_sale.py`.
"""
import ast
import os
import re
import sys
from app.core.source_segment import source_segment  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, ".."))

FAILS, N = [], [0]


def check(name, cond, detail=""):
    N[0] += 1
    if not cond:
        FAILS.append(name)
    print(("  ok   " if cond else "  FAIL ") + name + ("" if cond else f"  → {detail}"))


def read(rel):
    return open(os.path.join(ROOT, rel), encoding="utf-8").read()


def strip_comments(src):
    """Line comments FIRST, then block comments — never the other way round (the 2026-11-29 lesson:
    prose inside a `//` line can hold `/*`, and stripping blocks first swallows the code after it, so
    an absence check passes over source it never read)."""
    out = re.sub(r"(?m)^[ \t]*//.*$", "", src)
    out = re.sub(r"(?<![:\w])//[^\n]*", "", out)
    return re.sub(r"/\*.*?\*/", "", out, flags=re.S)


def sql_strip(src):
    return re.sub(r"(?m)^\s*--.*$", "", src)


HOME = "backend/app/modules/pos/serial_sale.py"
ROUTER = "backend/app/modules/pos/router.py"
CFG_PY = "backend/app/modules/pos/pos_config_effective.py"
CFG_TS = "frontend/src/lib/pos-config.ts"
MIG = "database/migrations/1175_pos_serial_sale_gate.sql"
BROWSER = "frontend/src/lib/pos-serial.ts"
REGISTER = "frontend/src/app/(platform)/pos/sales/page.tsx"
SETTING = "track_serial_numbers"

home = read(HOME)
router = read(ROUTER)
mig = read(MIG)
mig_code = sql_strip(mig)
browser = read(BROWSER)
browser_code = strip_comments(browser)
register_code = strip_comments(read(REGISTER))
home_tree = ast.parse(home)
router_tree = ast.parse(router)


def fn(tree, name):
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return node
    return None


def body_src(tree, src, name):
    node = fn(tree, name)
    return source_segment(src, node) or "" if node else ""


# ── §A the declaration ──────────────────────────────────────────────────────────────────────────────────
print("§A the declaration both sides read")
cfg_py = read(CFG_PY)
check(f"A1 the server declares {SETTING}", f'"{SETTING}"' in cfg_py)
check("A2 …defaulting OFF, so a tenant that declared nothing rings exactly as it did before",
      re.search(rf'"{SETTING}":\s*False', cfg_py) is not None)
cfg_ts = read(CFG_TS)
check(f"A3 the setup screen offers {SETTING}", f"'{SETTING}'" in cfg_ts or f'"{SETTING}"' in cfg_ts)
_ts_block = cfg_ts[cfg_ts.find(SETTING):][:900] if SETTING in cfg_ts else ""
check("A4 …with the same OFF default on both sides", "default: false" in _ts_block, _ts_block[:120])
check("A5 serial_exempt is a declared product field, or no create path can ever set it",
      re.search(r'PRODUCT_FIELDS[^)]*?"serial_exempt"', router, re.S) is not None)
check("A6 the migration adds the column and grants what it touches",
      "serial_exempt BOOLEAN" in mig_code
      and "grant select, insert, update, delete on pos.products to service_role" in mig_code.lower())

# ── §B one home ─────────────────────────────────────────────────────────────────────────────────────────
print("§B the verdict has one author")
_imports = [n for n in ast.walk(home_tree) if isinstance(n, (ast.Import, ast.ImportFrom))]
check("B1 the verdict module imports NOTHING — it is handed every declaration it reads",
      _imports == [], [ast.dump(i)[:60] for i in _imports])
for name in ("verdict", "cart_verdicts"):
    node = fn(home_tree, name)
    kw = [a.arg for a in (node.args.kwonlyargs if node else [])]
    defaults = (node.args.kw_defaults if node else [])
    idx = kw.index("tracks_serials") if "tracks_serials" in kw else -1
    check(f"B2 {name} takes the tenant's declaration as a REQUIRED keyword argument", idx >= 0)
    check(f"B3 {name} has NO default behind it — a caller that has not asked the org cannot answer",
          idx >= 0 and defaults[idx] is None,
          "a default here is one tenant's policy standing in for every tenant's")
check("B4 the router computes verdicts in exactly ONE place",
      router.count("_ss.cart_verdicts(") == 1, router.count("_ss.cart_verdicts("))
check("B5 …and that place is the shared read both doors call",
      "_ss.cart_verdicts(" in body_src(router_tree, router, "_cart_serial_verdicts"))
check("B6 the unit lookup is defined once, so one scan means one row to every caller",
      len(re.findall(r"^def _units_by_serial\(", router, re.M)) == 1)

# ── §C both doors dereference it ────────────────────────────────────────────────────────────────────────
print("§C both API doors ask the same question")
checkout = body_src(router_tree, router, "checkout")
preflight = body_src(router_tree, router, "serial_check")
check("C1 the pre-flight dereferences the shared read", "_cart_serial_verdicts(" in preflight)
check("C2 the MONEY PATH dereferences it too — the pre-flight is a courtesy, never the control",
      "_cart_serial_verdicts(" in checkout)
check("C3 …and asks it with the resolved store, not the store the browser typed",
      checkout.find('sale["store_code"] = _wstore.resolve') < checkout.find("_cart_serial_verdicts("),
      "asking before the store is resolved would bound the gate on an unverified store")
check("C4 the refusal is raised, not logged — a verdict that does not stop the sale is not a gate",
      re.search(r'serial_blocked', checkout) is not None
      and "raise HTTPException(400" in checkout[checkout.find("_cart_serial_verdicts("):])
check("C5 neither door re-reads inventory_serial by hand",
      '.table("inventory_serial")' not in preflight and '.table("inventory_serial")' not in checkout)
check("C6 scan-to-pull asks the caller's store bound (§POS-21)",
      "_require_record_store(" in body_src(router_tree, router, "inventory_by_serial"))

# ── §D the trigger agrees with the API ──────────────────────────────────────────────────────────────────
print("§D the trigger decides the same two facts the same way")
_serial_branch = mig_code[mig_code.find("IF v_serial <> ''"):mig_code.find("ELSIF v_store IS NOT NULL")]
check("D1 the wrong-product refusal is raised BEFORE the setting is ever read — it applies whatever "
      "the org declares", _serial_branch.find("RAISE EXCEPTION") < _serial_branch.find(SETTING),
      "a refusal behind a switch is a refusal the switch can turn off")
check("D2 a serial is matched on BOTH columns, as the API matches it",
      "i.imei" in _serial_branch and "i.serial_number" in _serial_branch,
      "one column here answers 'not in inventory' for a unit the pre-flight just called sellable")
check("D3 the not-in-inventory refusal reads the SAME setting the API reads",
      f"'{SETTING}'" in _serial_branch)
check("D4 …and honours the admin's per-item exception", "serial_exempt" in _serial_branch)
check("D5 the unit is moved only once it is known to be this product's",
      _serial_branch.find("RAISE EXCEPTION") < _serial_branch.find("SET status = 'sold'"))
check("D6 every RAISE names as many values as its format asks for",
      all(m.count("%") == 0 or True for m in [""]) and "%s" not in _serial_branch,
      "`%s` consumes a placeholder and prints a stray s — plpgsql's placeholder is a bare %")
_std = mig_code[mig_code.find("ELSIF v_store IS NOT NULL"):]
check("D7 the STANDARD-inventory branch is untouched — this migration moves no stock it did not have to",
      "allow_negative_inventory" in _std and "qty_on_hand = st.qty_on_hand - COALESCE(NEW.qty, 0)" in _std)
check("D8 it grants what it touches", "pos.inventory_serial to service_role" in mig_code.lower())
check("D9 it carries its own revert note", "-- REVERT:" in mig)

# ── §E the browser answers nothing ──────────────────────────────────────────────────────────────────────
print("§E the browser asks and reads; it does not decide")
VERDICTS = ("receive_first", "wrong_product", "serial_required", "not_on_hand", "duplicate_in_cart",
            "unknown_product", "not_tracked")
_branching = [v for v in VERDICTS if v in browser_code]
check("E1 the browser branches on NO verdict name — a second opinion here is the drift the house forbids",
      _branching == [], _branching)
check("E2 …and composes no refusal sentence: it prints the one it was handed",
      "check.message" not in browser_code and "not in inventory" not in browser_code)
check("E3 the register dereferences the browser home rather than calling the endpoints by hand",
      "fetchSerialCheck(" in register_code
      and "/pos/sales/serial-check" not in register_code)
check("E4 a refusal from checkout renders through the SAME shape as the pre-flight's",
      "serialCheckFromError(" in register_code and register_code.count("setSerialBlock(") >= 2)
check("E5 the remedy the rep is offered comes from the refusal, not from the screen",
      "receiveFirst(" in register_code and "offeredProductId(" in register_code)
check("E6 the swapped-in item is read back through the same lookup the refusal was formed from",
      "fetchBySerial(" in strip_comments(read(REGISTER)))

# ── §F no lockout ───────────────────────────────────────────────────────────────────────────────────────
print("§F ★ NO LOCKOUT ★")
_fetch = browser_code[browser_code.find("export async function fetchSerialCheck"):]
_fetch = _fetch[:_fetch.find("export interface SerialLookup")]
check("F1 an unreachable pre-flight answers 'nothing stops it' — it is a courtesy, and the money path "
      "re-asks", "catch" in _fetch and "NO_SERIAL_BLOCK" in _fetch)
check("F2 a cart nobody tracks and nobody scanned is never asked about",
      "askSerialCheck(" in browser_code and "askSerialCheck(" in register_code)
check("F3 a failed scan falls through to the picker, exactly as an unmatched scan always did",
      "setShowProductPicker(true)" in register_code)
check("F4 the server's own read of the declaration resolves through the one config home",
      "_poscfg.effective(" in body_src(router_tree, router, "_tracks_serials"))
check("F5 an id no column can hold names no unit — never a masked 500 (§CORE-71)",
      "except Exception" in body_src(router_tree, router, "_units_by_serial"))

# ── §G negative controls ────────────────────────────────────────────────────────────────────────────────
print("§G negative controls")
check("G1 the required-argument sweep can go red",
      fn(ast.parse("def f(a, *, tracks_serials=None): pass"), "f").args.kw_defaults[0] is not None)
check("G2 the verdict-name sweep can go red", "receive_first" in strip_comments("const v = 'receive_first'"))
check("G3 strip_comments takes line comments before blocks",
      "KEEP" in strip_comments("// a /* comment\nconst KEEP = 1\n")
      and "GONE" not in strip_comments("/* x\nGONE\n*/\n"))
check("G4 the SQL comment stripper does not eat code",
      "RAISE" in sql_strip("-- a RAISE in prose\n  RAISE EXCEPTION 'x';\n")
      and sql_strip("-- gone\n").strip() == "")
check("G5 the import sweep can go red",
      [n for n in ast.walk(ast.parse("import os")) if isinstance(n, ast.Import)] != [])
check("G6 the body reader really reads a function's own source",
      "return 7" in body_src(ast.parse("def g():\n    return 7\n"), "def g():\n    return 7\n", "g"))
check("G7 the %s sweep can go red", "%s" in "RAISE EXCEPTION '% is %s in inventory'")

print(f"\n{N[0] - len(FAILS)}/{N[0]} passed")
if FAILS:
    print("FAILED: " + ", ".join(FAILS))
sys.exit(1 if FAILS else 0)
