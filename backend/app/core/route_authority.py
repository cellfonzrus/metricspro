"""ONE HOME — does a route in ANY module ASK WHO IS CALLING?

Index §CORE-55. Built 2026-11-28 by the daily security pass (§CORE-42), which probed `storevisit`
and found seven visit-lifecycle WRITE routes that take no `authorization` parameter at all — while
the sibling router in the SAME module asks on every one of its writes.

WHY THIS FILE EXISTS, and it is not the same defect as the routes it finds.
`storeops/route_authority.py` asked exactly this question one day earlier (§STOREOPS-07.8, PR #762)
and answered it correctly — for storeops, and only ever for storeops. Its `_module_dir()` returned
`os.path.dirname(__file__)`, so the sweep was NAILED to the directory it happened to live in and
could not be pointed at another module however much a caller wanted to. The lock that reads it has
zero mentions of any other module. So the control that exists to catch "a route that cannot ask who
is calling" could not see the module next door, and the next rotation found the same class there.

★ THE CLASS: a one home the siblings cannot dereference is not a one home. ★ It is a first copy
waiting for a second — exactly the §19.18 pattern the house rules name, in the control rather than
in the code it guards. The mechanism now lives here, takes the module as an ARGUMENT, and storeops
and storevisit both READ it. Neither keeps a copy of the AST walk.

ONE FACT, ONE HOME, DEREFERENCED — AND THE VOCABULARY IS REQUIRED, NEVER DEFAULTED.
`gates` and `secret_gates` have NO default. A module's gate vocabulary is the module's own words,
and the owner's 2026-10-30 directive is explicit that such a vocabulary is "a REQUIRED argument,
never a default with house words behind it": a caller that has not said which gates count must not
be able to answer, because the answer would silently be some other module's. Defaulting them here
would mean storevisit's routes being judged "gated" because they contain a storeops helper's name.
That is the shape that read 1,034 handsets as zero.
"""
from __future__ import annotations

import ast
import os
import re
from app.core.source_segment import line_span_from_lines  # noqa: E402


_WRITE_DECORATORS = (".post(", ".put(", ".patch(", ".delete(")


def _seg(lines: list[str], node: ast.AST) -> str:
    """One node's source text, sliced from the file's lines by line number.

    ★ DEREFERENCED, not copied (index §CORE-116). The arithmetic this used to do by hand now lives in
    `app.core.source_segment.line_span_from_lines`, because 68 callers were each doing their own —
    and this file was the only one that knew WHY. The reason is unchanged and still the measurement:
    `ast.get_source_segment` re-splits the WHOLE file on every call, which made this sweep take
    7m39s over commcalc's 644 routes in a 45,000-line router — too slow to be a CI gate, and a gate
    nobody can afford to run is a gate that gets taken out. Column offsets are ignored because every
    reader here does a NAME search over the text, never a re-parse. ★
    """
    return line_span_from_lines(lines, node)


def _route_decorators(lines: list[str], node: ast.AST) -> list[str]:
    out = []
    for d in getattr(node, "decorator_list", ()) or ():
        seg = _seg(lines, d)
        if "router." in seg:
            out.append(seg.strip())
    return out


def _path_and_methods(dec: str) -> tuple[str, tuple[str, ...]]:
    """("/org/units", ("POST",)) from '@router.post("/org/units")'."""
    verb = dec.split("router.", 1)[-1].split("(", 1)[0].strip().upper()
    path = ""
    for q in ('"', "'"):
        if q in dec:
            parts = dec.split(q)
            if len(parts) > 1:
                path = parts[1]
                break
    return path, (verb,)


def _code_text(lines: list[str], node: ast.AST) -> str:
    """The handler's CODE, with its docstring and its `#` comments removed.

    ★ WHY, and it was measured rather than reasoned (2026-11-29, §CORE-57). ★ This sweep decides
    "does this route ask" by looking for a gate helper's NAME in the handler. The first version read
    the whole source segment, docstring included — so a route whose docstring EXPLAINED which gate it
    asks read as gated even with the call deleted. The disarm test on the very fix this control was
    built for proved it: `_require_vendor_admin(...)` was removed from `read_vendor_catalog` and the
    lock stayed green, because the sentence above it still said the words. A control that a comment
    can satisfy is not a control, and the house has been bitten by this exact shape before (a
    source-text lock anchored on a name matching the declaration and passing while un-wired).

    Comments go before the docstring is dropped and both go before any name search, for the ordering
    reason §19 names: strip in the wrong order and one line of prose can swallow the rest.
    """
    stmts = node.body[1:] if (node.body and isinstance(node.body[0], ast.Expr)
                              and isinstance(getattr(node.body[0], "value", None), ast.Constant)
                              and isinstance(node.body[0].value.value, str)) else node.body
    # The SIGNATURE is code and stays: a route may ask through a `Depends(...)` default, and a
    # module that names that dependency in its vocabulary must still be able to find it. Dropping
    # the signature along with the docstring would quietly unmatch every dependency-gated route —
    # measured, not assumed (tests/unit/test_route_authority_sweep.py).
    sig_end = int(getattr(node.body[0], "lineno", node.lineno)) - 1 if node.body else node.lineno
    parts = ["\n".join(lines[max(int(node.lineno) - 1, 0):max(sig_end, int(node.lineno))])]
    parts += [_seg(lines, st) for st in stmts]
    return "\n".join(ln.split("#", 1)[0] for ln in "\n".join(parts).splitlines())


def _default_text(lines: list[str], node: ast.AST) -> str:
    """The source text of a handler's parameter DEFAULTS only.

    A FastAPI route asks who is calling in one of two shapes: an `authorization` parameter the body
    then passes to a gate, or a `Depends(...)` default that resolves the caller before the body runs.
    Reading the defaults separately keeps the second shape a VOCABULARY-FREE fact — it needs no
    module's gate words — which is what lets `sweep_platform` measure a module that has declared
    nothing without silently answering with another module's words.
    """
    parts = list(getattr(node.args, "defaults", ()) or ())
    parts += [d for d in (getattr(node.args, "kw_defaults", ()) or ()) if d is not None]
    return " ".join(_seg(lines, d) for d in parts)


def classify_routes(module_dir: str, *, gates, secret_gates, skip_files=()) -> list[dict]:
    """Every route defined under `module_dir`, with how (and whether) it asks who is calling.

    Pure AST over the shipped source — no import, no DB, no network, so a lock that reads this is
    DB-free by construction and cannot be fooled by a monkeypatch.

    `module_dir`, `gates` and `secret_gates` are all REQUIRED: see the module docstring. A module
    that has not declared its gate vocabulary gets no answer rather than another module's.
    """
    if not module_dir:
        raise ValueError("route_authority.classify_routes needs the module directory to sweep")
    if gates is None or secret_gates is None:
        raise ValueError("route_authority.classify_routes needs the module's OWN gate vocabulary; "
                         "there is deliberately no default (owner directive 2026-10-30)")
    skip = {os.path.basename(f) for f in (skip_files or ())}
    rows: list[dict] = []
    for fn in sorted(os.listdir(module_dir)):
        if not fn.endswith(".py") or fn in skip:
            continue
        src = open(os.path.join(module_dir, fn), encoding="utf-8").read()
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue
        lines = src.splitlines()
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            decs = _route_decorators(lines, node)
            if not decs:
                continue
            body = _code_text(lines, node)
            args = [a.arg for a in node.args.args] + [a.arg for a in node.args.kwonlyargs]
            takes_auth = "authorization" in args
            has_dep = "Depends(" in _default_text(lines, node)
            found = tuple(g for g in gates if g in body)
            secret = any(s in body or s in args for s in secret_gates)
            for dec in decs:
                path, methods = _path_and_methods(dec)
                for m in methods:
                    rows.append({
                        "file": fn, "line": node.lineno, "func": node.name,
                        "method": m, "path": path, "key": f"{m} {path}",
                        "takes_authorization": takes_auth,
                        "has_dependency": has_dep,
                        "gates": found, "secret_gated": secret,
                        # ADDITIVE (§CORE-72): the handler's own parameter names and body text, so
                        # "whose person does this route answer about" can be asked of the SAME rows
                        # rather than by a second AST walk. Every existing reader indexes these rows
                        # by `key` and reads named fields, so two more fields change no answer.
                        "params": tuple(args), "body": body,
                        "is_write": any(w in dec for w in _WRITE_DECORATORS),
                        "asks": bool(secret or (takes_auth and found)),
                    })
    return rows


def ungated_writes(rows, excused=None) -> list[dict]:
    """Every WRITE route in `rows` that asks nobody and is NOT excused by name.

    `excused` is OPTIONAL here and REQUIRED in `ungated_reads`, and the asymmetry is deliberate: a
    module that passes nothing gets the strict answer (every blind write is reported), which is the
    behaviour `storeops` and `storevisit` were built on and must not change under them. A module may
    instead excuse a write BY NAME — the same grammar as the reads — when the write acts on nobody
    and no row of anybody's, e.g. a pure optimiser that computes a plan and stores nothing. A reason
    is required by the lock that reads the map, so the excuse is a sentence somebody can argue with
    rather than a silent omission.
    """
    skip = excused or {}
    return [r for r in rows if r["is_write"] and not r["asks"] and r["key"] not in skip]


def ungated_reads(rows, excused) -> list[dict]:
    """Every READ route in `rows` that asks nobody and is NOT excused by name.

    `excused` is required for the same reason the gates are: one module's excuse list must never
    silently forgive another module's route.
    """
    if excused is None:
        raise ValueError("route_authority.ungated_reads needs the module's OWN excused-reads map")
    return [r for r in rows
            if (not r["is_write"]) and (not r["asks"]) and r["key"] not in excused]


def sweep_platform(modules_root: str) -> list[dict]:
    """EVERY module under `modules_root`, with how many of its WRITE routes cannot ask who is
    calling — one row per module directory, found by LISTING the root and nothing else.

    Index §CORE-57. §CORE-55 made the AST sweep shareable; this makes it unavoidable. There is no
    list of modules here and no allowlist to keep up to date, so a module that ships tomorrow is in
    tomorrow's answer with no edit — which is the whole point, because the class was being found one
    module per day by a control each module had to volunteer for.

    THE FACT IS VOCABULARY-FREE, ON PURPOSE. "Cannot ask" means the handler takes no
    `authorization` parameter AND carries no `Depends(...)` default: it has no way to reach the
    caller at all, whatever any module calls its gates. That is why this function needs no gate
    words and cannot answer one module's question with another's — the trap the required-argument
    rule in `classify_routes` exists to prevent (owner directive 2026-10-30). Judging whether a
    route that CAN ask actually asks the RIGHT thing stays with the module's own declaration, where
    its own vocabulary lives.

    `declared` is whether the module ships its own `route_authority.py`. A module that does not must
    be pinned in `route_authority_coverage.BOOTSTRAP`; the lock, not this function, enforces that —
    a measurement that refused to measure an undeclared module would be the §CORE-53 defect again.
    """
    if not modules_root or not os.path.isdir(modules_root):
        raise ValueError("route_authority.sweep_platform needs the directory that holds the modules")
    out: list[dict] = []
    for name in sorted(os.listdir(modules_root)):
        d = os.path.join(modules_root, name)
        if not os.path.isdir(d) or name.startswith("_"):
            continue
        # Gates are declared EMPTY here, not defaulted: this sweep asks only the vocabulary-free
        # question, and an empty tuple is the honest way to say "I am not asking about gate words".
        rows = classify_routes(d, gates=(), secret_gates=())
        blind = [r for r in rows if not r["takes_authorization"] and not r["has_dependency"]]
        out.append({
            "module": name,
            "declared": os.path.exists(os.path.join(d, "route_authority.py")),
            "routes": len(rows),
            "writes": len([r for r in rows if r["is_write"]]),
            "writes_cannot_ask": len([r for r in blind if r["is_write"]]),
            "reads_cannot_ask": len([r for r in blind if not r["is_write"]]),
        })
    return out


# ── ONE HOME — WHAT DOES A CRON DOOR DO WHEN THE SECRET SAYS NO? (index §CORE-68) ────────────────
# Added 2026-12-04 by the house security pass, which found `POST /commcalc/data-sources/sweep/run-due`
# reachable with NO CREDENTIAL AT ALL: the `/run-due` paths are allowlisted public so a JWT-less
# pg_cron can reach the handler's own secret check (§CORE-48/50/59), and this handler's second,
# "a person asked for this now" branch called `require_org` — which checks that an org id is
# non-empty and authenticates nobody. Naming any tenant in the query string ran that tenant's portal
# sweep with their stored passwords.
#
# ★ THE CLASS: verifying a credential is not the same as refusing without it. ★
#
# WHY IT LIVES HERE AND NOT IN THE LOCK THAT FOUND IT. Two locks need this same fact and they ask
# opposite halves of it: `harness_public_allowlist_lock.py` §I asks "does the no-secret branch refuse
# or reach the caller", and `harness_commcalc_import_authority.py` §E asks "is the CRON path free of
# a user gate" (a user right on the scheduler's path would stop every tenant's sweep — that is the
# NO LOCKOUT half). Two harnesses walking the same tree with their own copy of the walk is the
# §19.18 divergence the house rules forbid, so the walk is here and both READ it.
#
# THE VERIFIER IS A REQUIRED ARGUMENT, like the gates above. It is the house's own one home
# (`core.run_secret.verify_notify_secret`), not a tenant's vocabulary, but a default here would let a
# caller that has not said what "the secret check" is get an answer anyway — and that answer would be
# "this handler never verifies anything", which reads as a finding rather than as a missing argument.
def secret_branch_verdict(src: str, *, verifier: str, gate_names=()) -> dict:
    """What a cron door does on the path its secret does NOT authenticate.

    `src` is the handler's SOURCE TEXT (not the endpoint): a handler built by `exec` has no file for
    `inspect` to read, and a control that cannot be written is a control that does not run.

    Returns `{"ok", "why", "cron_path_gated", "takes_authorization"}`.

      · `ok` — the no-secret path either REFUSES (raises or returns) or HANDS THE CALLER to a gate.
        Which gate is never read, so this cannot answer one module's question with another's: that
        judgement stays with the module's own declaration, exactly as `sweep_platform` leaves it.
        Declaring an `authorization` parameter and not using it is NOT asking — that un-wired shape
        is what the first spelling of this check missed, and a disarm test caught.
      · `cron_path_gated` — a name from `gate_names` appears OUTSIDE the no-secret branch, i.e. on the
        path the scheduler takes. That is a LOCKOUT, not a fix, and 37 pg_cron jobs depend on it
        being false. Empty `gate_names` (the vocabulary-free call) always answers False.
    """
    if not verifier:
        raise ValueError("route_authority.secret_branch_verdict needs the name of the secret "
                         "verifier; there is deliberately no default (see the note above)")
    fn = ast.parse(__import__("textwrap").dedent(src)).body[0]
    args = [a.arg for a in fn.args.args] + [a.arg for a in fn.args.kwonlyargs]
    defaults = list(fn.args.defaults or []) + [d for d in (fn.args.kw_defaults or []) if d]
    takes_auth = "authorization" in args
    out = {"takes_authorization": takes_auth, "cron_path_gated": False}
    # Names bound from the verifier, e.g. `cron = verify_notify_secret(x)`.
    truths = {t.id for n in ast.walk(fn) if isinstance(n, ast.Assign) and verifier in ast.unparse(n.value)
              for t in n.targets if isinstance(t, ast.Name)}

    def _is_negative(test: str) -> bool:
        return (("not " in test and (any(t in test for t in truths) or verifier in test))
                or any(f"{t} is False" in test for t in truths))

    negative_bodies = [ast.unparse(n.body) for n in ast.walk(fn)
                       if isinstance(n, ast.If) and _is_negative(ast.unparse(n.test))]
    if gate_names:
        # THE DOCSTRING IS NOT CODE. A handler that explains in prose which gate its interactive
        # branch now asks would otherwise read as gating the SCHEDULER's path — the same
        # own-prose trap that reddened `harness_upload_container` §B and `harness_commcalc_import_
        # authority` §F5 on the sentences written to explain them. Dropped by NODE, not by value:
        # `ast.get_docstring` returns a CLEANED copy, so an identity test on the text misses it.
        body_nodes = list(fn.body)
        if (body_nodes and isinstance(body_nodes[0], ast.Expr)
                and isinstance(getattr(body_nodes[0], "value", None), ast.Constant)
                and isinstance(body_nodes[0].value.value, str)):
            body_nodes = body_nodes[1:]
        whole = "\n".join(ast.unparse(n) for n in body_nodes)
        for g in gate_names:
            outside = whole.count(g) - sum(b.count(g) for b in negative_bodies)
            if outside > 0:
                out["cron_path_gated"] = True
    # A `Depends(...)` default resolves the caller BEFORE the body runs, so no branch escapes it.
    if any("Depends(" in ast.unparse(d) for d in defaults):
        return {**out, "ok": True,
                "why": "a Depends(...) default resolves the caller before any branch runs"}
    for n in ast.walk(fn):
        if not isinstance(n, ast.If):
            continue
        test = ast.unparse(n.test)
        if not _is_negative(test):
            continue
        body = ast.unparse(n.body)
        if "raise" in body or body.strip().startswith("return"):
            return {**out, "ok": True, "why": f"refuses on `{test}`"}
        if takes_auth and "authorization" in body:
            return {**out, "ok": True, "why": f"hands the caller to a gate on `{test}`"}
        return {**out, "ok": False,
                "why": (f"the `{test}` branch neither refuses nor uses the caller"
                        + ("" if takes_auth else " (and the handler cannot reach one)"))}
    if not truths and verifier not in ast.unparse(fn):
        return {**out, "ok": False, "why": "never verifies the secret at all"}
    return {**out, "ok": False, "why": "verifies the secret but no branch REFUSES when it is false"}


# ── WHOSE PERSON DOES THIS ROUTE ANSWER ABOUT (index §CORE-72) ───────────────────────────────────
# Added 2026-12-07 by the daily access pass (§CORE-42, run 342), which measured a confined sales rep
# in NY LOGISTICS reading a COLLEAGUE's closing state and coaching banner by typing their name into
# the query string. Both routes were reachable, both answered, and neither asked who held the token.
#
# ★ THE CLASS: a route keyed on a person NAMED IN THE REQUEST is answering about somebody the caller
# has not been shown to be, or to have authority over. That is a different question from "does this
# route ask who is calling" (`classify_routes.asks`, §CORE-55/§CORE-57) — a route can ask perfectly
# well who is calling and still hand back a stranger's row, which is exactly what §STOREOPS-07.65's
# actual-hours drill-down did. So it lives HERE, beside that question, rather than in a second
# sweeper of its own: both read the same AST rows, and a module that ships tomorrow is in tomorrow's
# answer with no edit.
#
# THE VOCABULARY IS REQUIRED, NEVER DEFAULTED (owner directive 2026-10-30), for the same reason the
# gates are: which parameter names mean "a person" is the asking module's own words. `employee_name`
# is closing's; another module's is `rep_name` or `tech_id`. A caller that has not said which
# parameters name a person must not get an answer, because the answer would silently be some other
# module's list — the shape that read 1,034 handsets as zero.


def person_keyed_routes(rows, *, person_params):
    """Every route in `rows` that takes one of `person_params` as a request parameter.

    `rows` are `classify_routes` rows; each answer carries `person_params` — the ones it actually
    takes — so a lock can report WHICH parameter names the person rather than just that one does.
    """
    if not person_params:
        raise ValueError("route_authority.person_keyed_routes needs the module's OWN person-naming "
                         "parameter names; there is deliberately no default "
                         "(owner directive 2026-10-30)")
    wanted = tuple(person_params)
    out = []
    for r in rows:
        found = tuple(p for p in wanted if p in (r.get("params") or ()))
        if found:
            out.append({**r, "person_params": found})
    return out


def person_reads_not_gated(rows, *, person_params, gate, excused):
    """Every READ route keyed on a person named in the request whose handler does NOT dereference
    `gate`, and is not excused by name.

    `excused` is REQUIRED, and a reason is the lock's business: one module's excuse must never
    silently forgive another module's route (same rule as `ungated_reads`).
    """
    if excused is None:
        raise ValueError("route_authority.person_reads_not_gated needs the module's OWN excused map")
    if not gate:
        raise ValueError("route_authority.person_reads_not_gated needs the gate the module expects "
                         "its person-keyed reads to dereference")
    return [r for r in person_keyed_routes(rows, person_params=person_params)
            if (not r["is_write"]) and gate not in (r.get("body") or "") and r["key"] not in excused]


# ── a deferral that BORROWS another module's reason (§CORE-88) ─────────────────────────────────────
#: The two numbers a ledger row pins. A deferral records the CITED row's pair as it stood when the
#: borrowing excuse was written, so "is that reason still the cited module's reason" is arithmetic
#: rather than a reading of prose.
_PIN_KEYS = ("writes_cannot_ask", "reads_cannot_ask")


def _names_module(why: str, module: str) -> bool:
    """Does this prose NAME that module — as a whole word, never inside a longer one.

    `core` must not be found inside `scorecard`, or every row reads as a citation and the control
    becomes noise nobody looks at. Same discipline as the gate search in §G: a word boundary, not a
    substring (the `control_purpose` defect of 2026-12-07, which matched *go* inside *Category*).
    """
    return re.search(r"(?<![0-9a-z_-])" + re.escape(module) + r"(?![0-9a-z_-])", why or "",
                     re.IGNORECASE) is not None


def stale_deferrals(bootstrap, *, references) -> list[dict]:
    """Which ledger rows BORROW a reason that no longer holds. Total — it reads nothing but its
    arguments, raises for nothing, and answers `[]` when every citation is sound.

    ★ THE CLASS (daily access probe, 2026-12-15, module `payables`) ★
    A `why` in `route_authority_coverage.BOOTSTRAP` is a human sentence saying why a module's blind
    routes are not gated yet. One of them stated no reason of its own — it POINTED AT ANOTHER
    MODULE's: *"payment writes; finance-owned, same reason as account"*. On 2026-12-13 the owner
    ruled on that very audience, `account` paid its debt down and was re-pinned 23/28 -> 13/10, and
    **nothing brought the borrower back in front of a human**: prose cannot go red. The borrowed
    reason outlived the reason it borrowed, inside a SECURITY control.

    So a deferral is STRUCTURAL. A borrowing row carries::

        "defers_to": {"module": "account", "writes_cannot_ask": 23, "reads_cannot_ask": 28}

    — the cited module's debt as it stood when the excuse was written. When that pair moves in
    EITHER direction the citation is reported, because either direction means the cited module's
    reason is no longer the sentence the borrower leaned on. Re-examining the borrower may well
    conclude "still deferred, for the new reason"; what the check forbids is concluding it silently.

    `references` is the reasoned inventory for prose that NAMES a module without deferring to it
    (`account`'s `why` names the *notify secret*, a credential and not a debt). It is REQUIRED and
    has no default — a house default here would be one module's judgement standing in for another's
    (owner directive 2026-10-30) — it is `{module: {cited: reason}}`, every reason must be
    non-empty, and an entry whose prose no longer makes the citation is itself reported, so the
    allowlist cannot outlive the sentence it excuses.

    Returns one dict per fault: `{"module", "cited", "why"}`, ordered by module then cited module.
    """
    if references is None:
        raise ValueError("route_authority.stale_deferrals needs the ledger's OWN reference inventory")
    led = dict(bootstrap or {})
    refs = {m: dict(v or {}) for m, v in dict(references).items()}
    out: list[dict] = []

    def fault(module, cited, why):
        out.append({"module": module, "cited": cited, "why": why})

    for module in sorted(led):
        row = dict(led[module] or {})
        why = str(row.get("why") or "")
        mine = refs.get(module, {})
        spec = row.get("defers_to")

        if spec is not None:
            spec = dict(spec or {})
            cited = str(spec.get("module") or "")
            if not cited:
                fault(module, "", "its `defers_to` names no module, so there is nothing to check it "
                                  "against — name the module whose reason this row borrows")
            elif cited == module:
                fault(module, cited, "its `defers_to` names itself, which borrows nothing")
            elif any(k not in spec for k in _PIN_KEYS):
                fault(module, cited, "its `defers_to` records no full snapshot of %s's debt (needs "
                                     "both %s), so staleness cannot be measured"
                                     % (cited, " and ".join(_PIN_KEYS)))
            elif cited not in led:
                fault(module, cited, "it defers to `%s`, which the ledger does not carry — a module "
                                     "swept by its own declaration owes no pinned debt to borrow a "
                                     "reason from" % cited)
            elif cited in mine:
                fault(module, cited, "it BOTH defers to `%s` and declares it a mere reference; one "
                                     "row cannot do both, because the reference would excuse the "
                                     "staleness the deferral exists to catch" % cited)
            else:
                now = {k: led[cited].get(k) for k in _PIN_KEYS}
                then = {k: spec.get(k) for k in _PIN_KEYS}
                if now != then:
                    fault(module, cited,
                          "it borrows `%s`'s reason, and %s's debt has MOVED since that excuse was "
                          "written: writes %s -> %s, reads %s -> %s. The reason this row leans on is "
                          "no longer the reason %s carries, so this row needs re-examining by a "
                          "person and re-pinning (or a reason of its own)."
                          % (cited, cited, then["writes_cannot_ask"], now["writes_cannot_ask"],
                             then["reads_cannot_ask"], now["reads_cannot_ask"], cited))

        deferred_to = str((dict(spec or {})).get("module") or "") if spec is not None else ""
        for cited in sorted(set(led) - {module}):
            if cited == deferred_to or cited in mine:
                continue
            if _names_module(why, cited):
                fault(module, cited,
                      "its reason names `%s` in PROSE with no `defers_to` and no declared reference. "
                      "A sentence cannot go red: either record the citation structurally, or declare "
                      "it a reference with the reason it is not a deferral." % cited)

        for cited in sorted(mine):
            reason = str(mine[cited] or "")
            if not reason.strip():
                fault(module, cited, "its declared reference to `%s` is reasonless — an inventory "
                                     "entry without a reason is an exemption nobody reviewed" % cited)
            elif not _names_module(why, cited):
                fault(module, cited, "its declared reference to `%s` is STALE: the reason no longer "
                                     "names that module, so the entry is widening the inventory for "
                                     "a sentence that is gone" % cited)

    return sorted(out, key=lambda f: (f["module"], f["cited"]))
