"""Offline proof + BUILD LOCK for "whose helpdesk ticket is this" (index §CORE-78).

FOUND BY THE DAILY ACCESS PROBE, run 346, 2026-12-11, module `helpdesk`. Every ticket-keyed handler
asked the BROWSER two facts it had no business asking it: `agent` (am I a manager) and `requester`
(whose rows are these). The one home is now `app/modules/helpdesk/caller.py`.

WHAT THIS PROVES, and why each part has to be here:

  §A  THE PURE RULE — the bound, the ownership test and the two authority answers, DB-free.
  §B  THE LOCK: every ticket-keyed handler can SEE the header and DOES ask the one home. This is
      the fact that was false, and a rule nobody reaches is not a rule.
  §C  NO SECOND COPY: no file in the module re-derives "is this caller a manager". The registry
      written and not wired is the §19.18 pattern the house rules forbid.
  §D  A NEGATIVE CONTROL: the lock is shown to go RED on a planted regression. Without this the
      sweep could be passing vacuously, which is how §CORE-53 and §CORE-61 both hid.

The source reads are done over the AST, never over raw text: this file's own docstrings quote the
DEFECTIVE code, so a text search would find `agent: bool = False` in the prose and pass itself.
That is [[a-lock-that-reads-prose-is-not-a-lock]], one layer in.

Run: `python3 harness_helpdesk_ticket_identity.py` from backend/.
"""
import ast
import os
import sys
from app.core.source_segment import source_segment  # noqa: E402

sys.path.insert(0, ".")

from app.modules.helpdesk import caller as who                   # noqa: E402
# WHICH FILE IS THE ONE HOME is itself a ruling, and it lives in the module graph (index §50), not
# in a literal here — so `--bless` cannot leave this lock pointing at a file that has moved.
from app.modules.core.module_graph import home_under_app          # noqa: E402

PASS, FAIL = [], []

ROUTER = os.path.join("app", "modules", "helpdesk", "router.py")
HOME = os.path.join("app", *home_under_app("helpdesk_ticket_identity").split("/"))

# Every handler keyed on a TICKET — the ones that must ask whose ticket it is. Hand-listed on
# purpose: a new ticket-keyed route is a deliberate addition to this list, and §B2 below fails the
# build if the router grows a `/tickets...` route that is not in it.
TICKET_HANDLERS = ("create_ticket", "list_tickets", "ticket_detail", "update_ticket",
                   "delete_ticket", "add_comment", "attachment_url", "upload_attachment",
                   "escalate_ticket")


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name if cond else f"{name} :: {detail}")


def _tree(path):
    with open(path) as fh:
        return ast.parse(fh.read()), fh


def _functions(path):
    tree, _ = _tree(path)
    return {n.name: n for n in ast.walk(tree)
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}


def _body_src(path, node):
    """A function's body as source, WITHOUT its docstring — so prose quoting the old defect can
    never satisfy a check about the code."""
    with open(path) as fh:
        src = fh.read()
    body = list(node.body)
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
            and isinstance(body[0].value.value, str):
        body = body[1:]
    return "\n".join(source_segment(src, st) or "" for st in body)


# ══════════════════════════════════════════════════════════════════════════════════════════════
# §A  THE PURE RULE
# ══════════════════════════════════════════════════════════════════════════════════════════════
REP = {"email": "Rep.One@Example.Test", "role": "sales_rep"}
MGR = {"email": "mgr@example.test", "role": "dm"}
OWN = {"requester_email": "rep.one@example.test"}
THEIRS = {"requester_email": "colleague@example.test"}

rep = who.ticket_identity(REP, True, asked_agent=False)
rep_lying = who.ticket_identity(REP, True, asked_agent=True)
mgr = who.ticket_identity(MGR, False, asked_agent=True)
mgr_portal = who.ticket_identity(MGR, False, asked_agent=False)
blank = {"email": "", "authority": False, "is_agent": False}

check("A1 a confined caller never gains authority", rep["authority"] is False)
check("A2 a confined caller claiming agent is still not one",
      rep_lying["authority"] is False and rep_lying["is_agent"] is False)
check("A3 a manager carries authority", mgr["authority"] is True and mgr["is_agent"] is True)
check("A4 the client's word NARROWS: a manager asking for the employee view gets it, and keeps "
      "authority", mgr_portal["is_agent"] is False and mgr_portal["authority"] is True)
check("A5 an email is folded to one case before it is compared",
      rep["email"] == "rep.one@example.test")
check("A6 no token at all is unrestricted (in-process / cron / harness)",
      who.ticket_identity(None, True) is None)

check("B1 a rep owns their own ticket", who.owns(rep, OWN) is True)
check("B2 a rep does not own a colleague's", who.owns(rep, THEIRS) is False)
check("B3 a blank identity owns nothing", who.owns(blank, {"requester_email": ""}) is False)
check("B4 a ticket with no requester is owned by nobody",
      who.owns(rep, {"requester_email": None}) is False)

check("C1 a rep may reach their own ticket", who.may_reach(rep, OWN) is True)
check("C2 a rep may not reach a colleague's", who.may_reach(rep, THEIRS) is False)
check("C3 a rep claiming agent may not reach a colleague's", who.may_reach(rep_lying, THEIRS) is False)
check("C4 a manager may reach any ticket", who.may_reach(mgr, THEIRS) is True)
check("C5 ★ NO LOCKOUT: a manager whose browser sent no `agent` still reaches a colleague's ticket",
      who.may_reach(mgr_portal, THEIRS) is True)
check("C6 an unidentifiable token reaches nothing", who.may_reach(blank, THEIRS) is False)
check("C7 no token is unrestricted", who.may_reach(None, THEIRS) is True)

check("D1 a confined caller is bound to their own address",
      who.requester_bound(rep, "") == "rep.one@example.test")
check("D2 ★ the bound ignores the client's word — a typed colleague cannot widen it",
      who.requester_bound(rep, "colleague@example.test") == "rep.one@example.test")
check("D3 a rep whose browser sent nothing is still bound to themselves, not to NOTHING",
      who.requester_bound(rep, "") == "rep.one@example.test")
check("D4 an agent view has no bound", who.requester_bound(mgr, "") == "")
check("D5 a manager asking for the employee view is bound to their own",
      who.requester_bound(mgr_portal, "") == "mgr@example.test")
check("D6 an unidentifiable token is bound to a blank, which matches no row",
      who.requester_bound(blank, "colleague@example.test") == "")
check("D7 no token keeps the caller's own word (today's in-process behaviour)",
      who.requester_bound(None, "sweep@example.test") == "sweep@example.test")

check("D8 a confined caller files a new ticket as THEMSELVES, not as the address they typed",
      who.requester_stamp(rep, "colleague@example.test") == "rep.one@example.test")
check("D9 an agent may still file one on somebody's behalf (a manager taking a phone call)",
      who.requester_stamp(mgr, "colleague@example.test") == "colleague@example.test")
check("D10 an unidentifiable token files as nobody",
      who.requester_stamp(blank, "colleague@example.test") == "")
check("D11 no token keeps its own word", who.requester_stamp(None, "s@e.test") == "s@e.test")


# ══════════════════════════════════════════════════════════════════════════════════════════════
# §B  THE LOCK — the handlers can ask, and do ask
# ══════════════════════════════════════════════════════════════════════════════════════════════
fns = _functions(ROUTER)

for name in TICKET_HANDLERS:
    node = fns.get(name)
    check(f"E:{name} exists", node is not None)
    if node is None:
        continue
    args = [a.arg for a in node.args.args] + [a.arg for a in node.args.kwonlyargs]
    check(f"E:{name} can see the authorization header", "authorization" in args,
          f"args={args}")
    body = _body_src(ROUTER, node)
    check(f"E:{name} asks the one home who the caller is", "_who.identity(" in body,
          "the gate exists and this handler does not dereference it")
    gated = any(f"_who.{f}(" in body
                for f in ("may_reach", "requester_bound", "requester_stamp"))
    check(f"E:{name} binds or gates on the one home's answer", gated)
    check(f"E:{name} does not decide the bound on the client's `agent` word",
          "if not agent" not in body and "if agent" not in body, body[:160])

# A ticket-keyed route the list above does not name would be gated by nobody and noticed by nobody.
tree, _ = _tree(ROUTER)
routed = []
for node in ast.walk(tree):
    if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        continue
    for dec in node.decorator_list:
        if not (isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute)):
            continue
        for a in dec.args:
            if isinstance(a, ast.Constant) and isinstance(a.value, str) \
                    and a.value.startswith("/tickets"):
                routed.append(node.name)
missing = sorted(set(routed) - set(TICKET_HANDLERS))
check("F1 every /tickets route is in the gated set", not missing,
      f"ungated ticket routes: {missing}")


# ══════════════════════════════════════════════════════════════════════════════════════════════
# §C  NO SECOND COPY
# ══════════════════════════════════════════════════════════════════════════════════════════════
MODULE_DIR = os.path.join("app", "modules", "helpdesk")
others = [os.path.join(MODULE_DIR, f) for f in sorted(os.listdir(MODULE_DIR))
          if f.endswith(".py") and f != "caller.py"]
copies = []
for path in others:
    for node in _functions(path).values():
        if "role_is_self_scoped" in _body_src(path, node):
            copies.append(f"{path}:{node.name}")
check("G1 only the one home asks §6j whether this caller is an individual contributor", not copies,
      f"second copies: {copies}")

home_fns = _functions(HOME)
check("G2 the one home dereferences §6j rather than naming a role",
      any("role_is_self_scoped" in _body_src(HOME, n) for n in home_fns.values()))
check("G3 the one home holds no role, tenant or carrier literal (RULE TWO)",
      not any(tok in open(HOME).read().split('"""')[-1]
              for tok in ("sales_rep", "== 'dm'", '== "dm"', "Luxelink", "NY LOGISTICS")))


# ══════════════════════════════════════════════════════════════════════════════════════════════
# §D  THE NEGATIVE CONTROL — the lock is shown to go red
# ══════════════════════════════════════════════════════════════════════════════════════════════
# Each planted regression is one of the two ways this fix can un-wire: the handler stops taking the
# header, or it takes it and stops asking. If either plant passes, this file is decoration.
PLANTS = {
    "the handler stops taking the header":
        'def list_tickets(org_id="x", agent: bool = False):\n'
        '    ident = _who.identity(c, a, org_id)\n'
        '    return _who.requester_bound(ident, "")\n',
    "the handler takes the header and stops asking":
        'def list_tickets(org_id="x", authorization: str = ""):\n'
        '    if not agent:\n'
        '        return []\n',
}
for label, src in PLANTS.items():
    node = list(_functions_src := {})  # noqa: F841  (placeholder so the name reads in a traceback)
    tree2 = ast.parse(src)
    fn = tree2.body[0]
    args = [a.arg for a in fn.args.args] + [a.arg for a in fn.args.kwonlyargs]
    body = "\n".join(source_segment(src, st) or "" for st in fn.body)
    saw_header = "authorization" in args
    asked = "_who.identity(" in body
    clean = ("if not agent" not in body and "if agent" not in body)
    check(f"H:{label} would FAIL the lock", not (saw_header and asked and clean),
          "the planted regression passed — the lock proves nothing")


print()
for p in PASS:
    print(f"  ok   {p}")
for f in FAIL:
    print(f"  FAIL {f}")
print("\n" + "=" * 78)
print(f"helpdesk ticket identity: {len(PASS)} passed, {len(FAIL)} failed")
sys.exit(1 if FAIL else 0)
