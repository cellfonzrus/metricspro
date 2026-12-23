"""ONE HOME — MAY A CALLER THE PLATFORM COULD NOT IDENTIFY ACT? (index §CORE-109)

Written 2026-12-23 by the daily access pass (§CORE-42), whose rotation landed on `supply`.

WHAT WAS FOUND. `asset/purchase_orders._require_po_admin` answered `if caller is None: return` — it
ALLOWED — and it is the gate on `POST /supply/vendors/{vendor_id}/catalog/read`, the act that opens a
live browser session at the vendor's ordering portal **using the tenant's stored password**. With no
`Authorization` header at all `_uid_from_token` returns None, so `caller` is None, so the gate
permitted; only `TenantScopeMiddleware`'s 401 stood in front of it. Its own sibling three lines away
(`supply/router._require_buyer`) already refuses, and says so in its docstring — one gate strict and
its twin open is, in the house's words, the same defect wearing a hat.

★ THE CLASS, not the instance: whether an unidentified caller may act is a POLICY, and it was
written in code, privately, BOTH WAYS, with nothing comparing an act's risk against its gate's
leniency. ★

AND THE FIX IS NOT "ALWAYS REFUSE". A lockout is a defect of equal weight (★ NO LOCKOUT ★, index
§22): an unreadable roles table must never start refusing requests that worked a second ago, and
`commcalc._require_commission_admin` degrades open on exactly that reasoning, deliberately and
declared (§COMMCALC-120). So what this module provides is that the posture is DECLARED here, once,
with a reason — and that an act which spends a stored credential can never be declared lenient.

THREE STANDINGS, because they were three different facts sharing one answer:

  · NO_TOKEN   no credential was presented. There is nobody to authorise -> 401.
  · UNKNOWN    a credential was presented and names no row here. We know who you say you are and
               you hold nothing in this organisation -> 403.
  · RESOLVED   a row was found. What it may do is the GATE's own question, not this module's.

An EMPTY dict is RESOLVED, not unidentified — a row that was found and holds nothing. Reading an
empty answer as "no answer" is how `may_pick_any({})` became True (§CORE-72), and it is the mistake
this module must not repeat one level up.

WHAT THIS MODULE DOES NOT DECIDE. It never says whether a resolved caller is an administrator, holds
a grant, or is inside a span — `core/data_grant`, `core/scope` and each module's own gate own those.
It answers one question and raises one refusal, and `detail` is a REQUIRED argument on that refusal
(§CORE-55's rule) so a route that has not said how it refuses gets no refusal: a house default would
put one route's wording on another's answer and hand a caller an existence oracle for free.

A RESOLUTION FAILURE IS NOT A STANDING. When the identity lookup itself raises — an unreadable roles
table, a database hiccup — that is §22's declared trade and each gate's own `except` branch keeps it.
This module is asked only once an answer came back.

PURE: no database, no network, no imports of any module. Takes a uid and a dict, raises or returns.
"""
from __future__ import annotations

from collections.abc import Mapping

from fastapi import HTTPException

NO_TOKEN = "no_token"
UNKNOWN = "unknown_caller"
RESOLVED = "resolved"


def standing(uid, caller) -> str:
    """Which of the three standings this caller has. Total — never raises, never guesses."""
    if not uid:
        return NO_TOKEN
    if caller is None:
        return UNKNOWN
    return RESOLVED


def refuse_unknown_caller(uid, caller, *, no_token_detail: str, unknown_detail: str) -> None:
    """Raise unless the caller was identified. Both sentences are the ROUTE'S OWN, never defaulted.

    Returns None for a resolved caller and decides nothing else about it."""
    s = standing(uid, caller)
    if s == NO_TOKEN:
        raise HTTPException(401, no_token_detail)
    if s == UNKNOWN:
        raise HTTPException(403, unknown_detail)
    return None


# ── reading what a PURE caller-predicate answers for an unidentified caller ───────────────────────
# A predicate is asked, not read: a source-text lock over `if caller is None` would be satisfied by
# prose and blinded by a helper (a lock that reads prose is not a lock — the house has paid for that
# three times). So the sweep CALLS each predicate with `None` and reads the answer it gives.
#
# THE ANSWER'S SHAPE IS PART OF THE QUESTION. A predicate may answer `True/False`, a
# `(allowed, why)` pair, or an `{"allow": …}` verdict — three spellings of one fact that already
# ship. Anything else is not a permission answer at all (a label, a list of orgs, a name), and
# reading its truthiness as "permitted" is how an over-catch becomes noise that gets excused.
def permits_unidentified(predicate):
    """True / False / None. None means this function does not answer a permission question.

    A predicate that RAISES on an unidentified caller has refused it, which is False, not an error:
    the caller does not get through either way."""
    try:
        answer = predicate(None)
    except Exception:
        return False
    if isinstance(answer, bool):
        return answer
    if isinstance(answer, Mapping) and "allow" in answer:
        return bool(answer["allow"])
    if isinstance(answer, (tuple, list)) and answer and isinstance(answer[0], bool):
        return bool(answer[0])
    return None


def _reasoned(declared, name) -> bool:
    return bool(str((declared or {}).get(name) or "").strip())


def undeclared_lenient(predicates, *, declared) -> list[str]:
    """Every predicate that PERMITS an unidentified caller without a declared reason. Must be empty.

    `declared` is a required keyword because an absent one would read as "nothing is excused", which
    is the same word this returns for "nothing is wrong"."""
    return sorted(n for n, f in (predicates or {}).items()
                  if permits_unidentified(f) is True and not _reasoned(declared, n))


def stale_declarations(predicates, *, declared) -> list[str]:
    """Every name declared lenient that is no longer lenient. A dead excuse is live permission for
    the next change (§CORE-88) — so the ratchet reads BOTH directions."""
    out = []
    for name in (declared or {}):
        f = (predicates or {}).get(name)
        if f is None:
            continue                       # absence is `test_the_registry_names_...`'s question
        if permits_unidentified(f) is not True:
            out.append(name)
    return sorted(out)


# ── THE DECLARED POSTURES ─────────────────────────────────────────────────────────────────────────
# A ratchet, never a licence: a name belongs here only with a reason somebody can argue with, and the
# map may shrink. RULE TWO — no tenant, carrier or vendor is named.
LENIENT_BY_DESIGN = {
    "app.modules.asset.invoice_due.invoice_due_allowed":
        "a READ of the upcoming-invoice-due report, whose own docstring declares the open degrade so "
        "that RBAC being off never locks the house org out of its own report (§22). It answers a "
        "report, spends nothing and acts at nobody's system.",
    "app.modules.commcalc.payout_accrual.may_record":
        "the money-posture module's declared trade (§COMMCALC-120): every gate here degrades open on "
        "an unresolved caller so the house org is never stranded, and the surfaces behind it are "
        "already refused to a stranger by the middleware's 401.",
}

# Functions over the caller that answer something OTHER than "may you" — a label, a list of orgs, a
# name. They are named rather than dropped, because a sweep that silently ignores what it cannot
# classify is a sweep with a blind spot. Each is stated with what it actually answers.
NOT_A_DECISION = {
    "app.modules.billing.usage_api._actor_email":
        "answers WHAT TO WRITE DOWN beside a usage row, not whether the caller may act — the actor "
        "question has its own home (§CORE-79/§CORE-81).",
    "app.modules.marketing.router._who":
        "the same: a display label for an audit row, not a permission answer.",
    "app.modules.core.training._read_orgs":
        "answers WHICH ORGS, not whether — the scope question (core/scope). Its unidentified answer "
        "is the house org, which is §22's degrade and not a grant.",
    "app.modules.core.whats_new._read_orgs":
        "the same scope answer, in the sibling surface.",
}

# ★ THE SUBSTANTIVE RULE ★ Gates on an act that signs in at somebody else's system with the tenant's
# STORED credential. The cost of letting an unidentified caller through here is not another tenant's
# rows — it is the vendor rate-limiting or locking the company's account, and a person the company
# gated out of buying seeing the vendor's cost catalogue. None of these may ever appear in
# LENIENT_BY_DESIGN, and the lock fails the build if one does.
CREDENTIAL_SPENDING_GATES = (
    "app.modules.asset.purchase_orders._require_po_admin",
    "app.modules.supply.router._require_vendor_admin",
    "app.modules.supply.router._require_buyer",
    "app.modules.commcalc.router._require_import_admin",
)


# ── the predicates that really ship, DERIVED from the tree ───────────────────────────────────────
# Derived, never a hand-kept list: an allowlist cannot name a predicate that never started, which is
# exactly how §CORE-102's sweep stayed blind to five modules. A caller-predicate is a module-level
# function whose FIRST parameter is named `caller` and whose other parameters all have defaults —
# i.e. something that can be asked about a caller and nothing else.
def shipped_predicates(app_root: str | None = None) -> dict:
    """`"<module>.<name>" -> the function`, for every caller-predicate under `app/`."""
    import ast
    import importlib
    import os

    root = app_root or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out = {}
    for dirpath, _dirs, files in os.walk(root):
        if "__pycache__" in dirpath:
            continue
        for fn in sorted(files):
            if not fn.endswith(".py"):
                continue
            path = os.path.join(dirpath, fn)
            try:
                tree = ast.parse(open(path, encoding="utf8").read())
            except Exception:
                continue
            rel = os.path.relpath(path, os.path.dirname(root))
            module = rel[:-3].replace(os.sep, ".")
            for node in tree.body:
                if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                args = [a.arg for a in node.args.args]
                if not args or args[0] != "caller":
                    continue
                if len(args) - len(node.args.defaults) != 1:
                    continue
                try:
                    fnobj = getattr(importlib.import_module(module), node.name)
                except Exception:
                    continue
                out[f"{module}.{node.name}"] = fnobj
    return out


# ── the RAISING gates: a second shape of the same fact ───────────────────────────────────────────
# A pure predicate can be ASKED. A gate cannot: it resolves the caller itself, from a token, against
# the database, so calling it with `None` would need a patched resolver and a lock that patches the
# thing it is checking proves nothing. For these the question is asked of the TREE — but of the
# TREE, not of the prose: `ast`, never a text search (§CORE-105.6c).
#
# A GATE here means a function that both resolves a caller and RAISES somewhere — i.e. something
# whose job is to refuse. A function that merely returns the caller is a resolver and answers
# nothing.
CALLER_RESOLVERS = ("_resolve_caller", "_resolve_caller_safe", "_caller_perms", "_resolve_identity")

# Gates that deliberately let an unidentified caller through. Same ratchet rules as above: a reason
# somebody can argue with, and the map may shrink.
LENIENT_GATES = {
    "app.modules.commcalc.router._require_commission_admin":
        "the money-posture module's declared trade (§COMMCALC-120), stated in its own docstring: "
        "every gate here degrades open on an unresolved caller so RBAC being off never strands the "
        "house org, and a stranger is already refused by the middleware's 401. Changing it is the "
        "commission agent's call, not this pass's.",
}


def lenient_gates_in_tree(app_root: str, *, resolvers=CALLER_RESOLVERS) -> dict:
    """`"<module>.<name>" -> the line of the branch`, for every gate that RETURNS on an unidentified
    caller instead of refusing. `app_root` is required: a default would let a caller that has not
    said which tree to read get an answer, and that answer would be "no gate is lenient"."""
    import ast
    import os

    def _called(node):
        names = set()
        for n in ast.walk(node):
            if isinstance(n, ast.Call):
                f = n.func
                if isinstance(f, ast.Name):
                    names.add(f.id)
                elif isinstance(f, ast.Attribute):
                    names.add(f.attr)
        return names

    out = {}
    for dirpath, _dirs, files in os.walk(app_root):
        if "__pycache__" in dirpath:
            continue
        for fn in sorted(files):
            if not fn.endswith(".py"):
                continue
            path = os.path.join(dirpath, fn)
            try:
                tree = ast.parse(open(path, encoding="utf8").read())
            except Exception:
                continue
            rel = os.path.relpath(path, os.path.dirname(app_root))
            module = rel[:-3].replace(os.sep, ".")
            for node in ast.walk(tree):
                if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                if not (_called(node) & set(resolvers)):
                    continue
                if not any(isinstance(r, ast.Raise) for r in ast.walk(node)):
                    continue                       # a resolver, not a gate
                for sub in ast.walk(node):
                    if not isinstance(sub, ast.If):
                        continue
                    test = ast.dump(sub.test)
                    if "caller" not in test and "perms" not in test:
                        continue
                    if "None" not in test and "Not(" not in test and "UnaryOp" not in test:
                        continue
                    if len(sub.body) == 1 and isinstance(sub.body[0], (ast.Return, ast.Pass)):
                        out[f"{module}.{node.name}"] = sub.lineno
    return out


def undeclared_lenient_gates(found, *, declared) -> list[str]:
    """Every gate that permits an unidentified caller without a declared reason. Must be empty."""
    return sorted(n for n in (found or {}) if not _reasoned(declared, n))


def stale_gate_declarations(found, *, declared) -> list[str]:
    """Every gate declared lenient that no longer is. A dead excuse is live permission."""
    return sorted(n for n in (declared or {}) if n not in (found or {}))
