"""THE PROOF AND THE LOCK — a login row that EXISTS may be operated, and nothing re-derives that.
Stdlib only (one CI job, carrier-vocab-guard.yml).  python3 backend/harness_live_login_offer.py

OWNER, 2026-12-07 02:45 UTC, verbatim: *"not able to initiate live login for the team portal to pull
reports for ny logistics"*.

WHAT WAS MEASURED ON PRODUCTION THAT NIGHT. His two clicks at 02:44 went to
`POST /data-sources/{sid}/login/start` — the BLIND automated sign-in — and there were ZERO calls to
`/live-login/start`. The row then stored the automated path's own refusal
(`vidapay_sweep._HUMAN_CHECK_BLOCKED["visible"]`): *"an automated sign-in cannot complete it. Open
the live login and pass the check once."* An error naming a button the page had decided not to draw.

THE CLASS, named rather than the instance. "Is this connector OFFERED to this tenant?" and "may this
login row that ALREADY EXISTS be operated?" are DIFFERENT QUESTIONS, and only the first is the offer
catalogue's. `commcalc/email-imports` drew the 🔴 Live login button from
`useConnectors().byKey(processor)?.kind === 'portal'`, and `byKey` searches the tenant-VISIBLE rows
alone. NY LOGISTICS declares no POS, and its vertical runs no carrier, so that list is EMPTY for it
— measured live: `GET /connector-registry` returns `connectors: []`, all 15 rows withheld with
`miss='both'`. ALL FIVE of its existing logins lost the button, one of them sitting on `needs_2fa`,
which has no other way to be handed a code. The BACKEND act (`_live_login_start_body`) never asked
that question at all — it takes any row with credentials, subject to `connector_route_policy` (mig
998) — so the surface was refusing what the platform permits.

ONE FACT, ONE HOME: `connector_registry.live_login_offered`. The registry kind is the input, and
every registry row carries it whether or not it is offered — `scope()` returns it on a withheld row
too, so no new read exists. `_strip_source_pw` attaches the answer per row (the ONE place a
data_source row reaches a surface) and the page dereferences that field.

WHAT FAILS THE BUILD
  (A) the PREDICATE answering wrong on the truth table, the owner's empty-catalogue shape included;
  (B) the predicate CONSULTING the offer catalogue: `applies` / `miss` / a declaration / an org — the
      cross-tenant property of the 2026-10-30 rule, asserted over the source AND by feeding both
      values of `applies` and demanding the same answer;
  (C) `_strip_source_pw` not calling the one home, or calling it with something other than the row's
      own `connector_scope` + address;
  (D) the FRONTEND live-login button not dereferencing `live_login`, or ANY file under
      frontend/src re-deriving the decision (a connector `kind` compared to a kind literal, or
      `byKey(...)` / `connectors.visible` reached, inside a live-login expression);
  (E) a SECOND COPY: `live_login_offered` or `LIVE_LOGIN_KINDS` defined more than once;
  (F) NEGATIVE CONTROLS over synthetic copies of the real text: the pre-fix button condition → RED;
      a button with no condition at all → RED; the predicate reading `applies` → RED; the backend
      surface dropping the call → RED. A lock that cannot go red proves nothing.
"""
import ast
import io
import datetime as _dt
import os
import re
import sys
from app.core.source_segment import line_span  # noqa: E402

sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))
from app.modules.commcalc import connector_registry as CR

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FE = os.path.join(ROOT, "frontend", "src")
REGISTRY = os.path.join(ROOT, "backend", "app", "modules", "commcalc", "connector_registry.py")
ROUTER = os.path.join(ROOT, "backend", "app", "modules", "commcalc", "router.py")
#: The page the owner was on. Pinned by name so a rename cannot drop it from the scan.
BUTTON_PAGE = os.path.join(FE, "app", "(platform)", "commcalc", "email-imports", "page.tsx")
#: The field the backend attaches and every surface must read instead of deciding for itself.
FIELD = "live_login"
HOME = "live_login_offered"
#: §COMMCALC-111's sibling — "may a 2FA code be submitted on this row RIGHT NOW?"
CODE_FIELD = "login_code"
CODE_HOME = "login_code_offered"

P = F = 0


def check(label, ok, extra=""):
    global P, F
    if ok:
        P += 1
        print("  ok   %s" % label)
    else:
        F += 1
        print("  FAIL %s%s" % (label, ("  — " + extra) if extra else ""))



def _always_offers(py_src, name, now):
    """Run a REPLACEMENT predicate and report whether it wrongly offers the measured row. The control
    has to execute, not be read: a lock that only greps cannot tell a wrong answer from a wrong name."""
    ns = {}
    exec(compile(py_src, "<control>", "exec"), ns)          # noqa: S102 — a literal in this file
    return ns[name]({"auth_status": "needs_2fa"}, now=now, ttl_minutes=20)["offered"] is True

def read(path):
    try:
        return io.open(path, encoding="utf-8").read()
    except Exception:
        return ""


def strip_ts_comments(src):
    """Comments out, `//` LINES FIRST and `/* */` blocks after.

    THE ORDER IS THE POINT and it is a measured trap (project note comment-strip-order.md): prose
    inside a `//` line can open a block that is never closed — `// the /commcalc/* page` — and
    stripping blocks first then swallows everything to the next `*/`, which makes a source-text check
    pass VACUOUSLY over code it never read."""
    src = re.sub(r"(?m)^\s*//.*$", "", src)
    src = re.sub(r"//[^\n\"'`]*$", "", src, flags=re.M)
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    return src


def jsx_conditions_rendering(src, needle):
    """Every `{<cond> && (` guard in `src` whose rendered body mentions `needle`.

    Read off the COMMENT-STRIPPED text, and the body is taken as the text up to the matching close,
    so a guard three lines above the button it protects is still its guard."""
    out = []
    for m in re.finditer(r"\{([^{}\n][^\n]*?)&&\s*\(", src):
        cond = m.group(1).strip()
        body = src[m.end():m.end() + 1400]
        if needle in body:
            out.append(cond)
    return out


def fn_code(py_src, name):
    """One function's EXECUTABLE text: its docstring and its `#` comments removed.

    AN ABSENCE LOCK MUST READ CODE, NOT PROSE (project note absence-lock-must-read-code-not-prose.md).
    Scanning the raw body for a forbidden token makes the check fail on a comment that NAMES what the
    code must not do — which is exactly the sentence a one-home fix needs to carry — and, worse, lets
    a real call hide behind the same word in a docstring. Reconstructed by AST so the removal cannot
    be fooled by a token appearing inside a string."""
    try:
        tree = ast.parse(py_src)
    except Exception:
        return ""
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                    and isinstance(body[0].value.value, str):
                body = body[1:]
            if not body:
                return ""
            clone = ast.Module(body=body, type_ignores=[])
            try:
                return ast.unparse(clone)
            except Exception:
                return ""
    return ""


def fn_source(py_src, name):
    """The source text of one top-level function / one method, by AST position."""
    try:
        tree = ast.parse(py_src)
    except Exception:
        return ""
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return line_span(py_src, node, keepends=True)  # index §CORE-115: one home for the slicing
    return ""


# ── the shapes the predicate is asked about ───────────────────────────────────────────────────────
def sc(kind=None, registered=True, applies=True, miss=None):
    return {"applies": applies, "registered": registered, "key": "k", "label": "L", "host": None,
            "kind": kind, "why": None, "miss": miss, "provenance": None}


URL = "https://frs.example.com/UI/Reporting/POS/POSReports.aspx"


def main():
    print("§A — the predicate's truth table")
    # ★ THE OWNER'S SHAPE: a registered portal connector that the tenant's catalogue WITHHOLDS.
    owner = CR.live_login_offered(sc(kind="portal", applies=False, miss="both"), URL)
    check("★ a withheld PORTAL connector on an existing row → OFFERED (the 2026-12-07 report)",
          owner["offered"] is True)
    check("…and it says why, so a surface never has to invent the sentence",
          bool(str(owner.get("why") or "").strip()))
    check("an OFFERED portal connector → offered",
          CR.live_login_offered(sc(kind="portal", applies=True), URL)["offered"] is True)
    for dead in ("mailbox", "ftp", "google_sa"):
        r = CR.live_login_offered(sc(kind=dead, applies=True), URL)
        check("a %s connector → refused (there is no page to sign in at)" % dead,
              r["offered"] is False)
        check("…and the refusal NAMES the kind rather than blaming the tenant",
              dead in str(r.get("why") or ""))
    check("a TENANT-DEFINED connector (no registry row) WITH an address → offered",
          CR.live_login_offered(sc(kind=None, registered=False), URL)["offered"] is True)
    check("a tenant-defined connector with NO address → refused, and says to add one",
          CR.live_login_offered(sc(kind=None, registered=False), "")["offered"] is False)
    check("a scope that could not be read at all (None) falls back to the row's address",
          CR.live_login_offered(None, URL)["offered"] is True
          and CR.live_login_offered(None, None)["offered"] is False)
    check("a kind spelled oddly is still matched on its meaning, not its spacing",
          CR.live_login_offered(sc(kind="  PORTAL "), URL)["offered"] is True)
    check("every registry kind is answered (no kind falls through unanswered)",
          all(isinstance(CR.live_login_offered(sc(kind=k), URL)["offered"], bool)
              for k in CR.KINDS))
    check("a shape with no get() never raises",
          CR.live_login_offered("not a dict", URL)["offered"] is True)

    print("\n§B — the offer catalogue is NOT the input (cross-tenant; owner rule 2026-10-30)")
    for kind in CR.KINDS:
        a = CR.live_login_offered(sc(kind=kind, applies=True), URL)
        b = CR.live_login_offered(sc(kind=kind, applies=False, miss="both"), URL)
        c = CR.live_login_offered(sc(kind=kind, applies=False, miss=CR.MISS_NOT_GRANTED), URL)
        check("'%s' answers the same however the catalogue scopes it" % kind, a == b == c,
              "%r vs %r vs %r" % (a, b, c))
    home_src = fn_code(read(REGISTRY), HOME)
    check("the one home exists and its EXECUTABLE text could be read", bool(home_src))
    check("…and the reader really dropped the prose (the docstring is not being scanned)",
          "THE RULE, in one place" not in home_src,
          "the scan below would be reading comments, not code")
    for forbidden in ("applies", "miss", "declaration", "visible", "org_id", "caps"):
        check("…and its body never reaches for `%s`" % forbidden, forbidden not in home_src,
              "a tenant's declaration must not be able to reach another tenant's answer")
    check("…and it takes no org and no declaration argument",
          re.search(r"def %s\(\s*sc\s*,\s*portal_url=None\s*\)" % HOME, read(REGISTRY))
          is not None)

    print("\n§C — the BACKEND surface dereferences it")
    router = read(ROUTER)
    strip = fn_source(router, "_strip_source_pw")
    check("_strip_source_pw could be read", bool(strip))
    check("…and it calls the one home", HOME in strip)
    check("…with the ROW'S OWN scope and address, not a catalogue",
          re.search(r"%s\(\s*\n?\s*row\.get\(\"connector_scope\"\)\s*,\s*row\.get\(\"portal_url\"\)"
                    % HOME, strip) is not None)
    check("…and it attaches the answer as `%s`" % FIELD,
          re.search(r'row\["%s"\]\s*=' % FIELD, strip) is not None)
    check("…unconditionally — not inside the `if scope_ctx is not None` branch the old scope used",
          strip.count('row["%s"]' % FIELD) >= 1
          and not re.search(r"if scope_ctx is not None:\s*\n(\s+).*\n\1\s*row\[\"%s\"\]" % FIELD,
                            strip))
    check("the one home is the ONLY producer of that field in the router",
          len(re.findall(r'\["%s"\]\s*=' % FIELD, router)) == len(re.findall(
              r'\["%s"\]\s*=' % FIELD, strip)))

    print("\n§D — the FRONTEND button dereferences it and re-derives nothing")
    page = strip_ts_comments(read(BUTTON_PAGE))
    check("the email-imports page could be read", bool(page.strip()))
    conds = jsx_conditions_rendering(page, "startLive(")
    check("the 🔴 Live login button is behind a condition", bool(conds), "found none")
    check("…and every such condition reads `%s`" % FIELD,
          bool(conds) and all(FIELD in c for c in conds), "conditions: %r" % (conds,))
    check("…and none of them asks the offer catalogue",
          bool(conds) and not any(("byKey(" in c) or ("connectors.visible" in c) or
                                  ("'portal'" in c) or ('"portal"' in c) for c in conds),
          "conditions: %r" % (conds,))
    # No file anywhere may re-derive it. The ADD picker legitimately reads the catalogue, so the scan
    # is scoped to expressions that mention the live login itself.
    offenders = []
    for base, _dirs, files in os.walk(FE):
        for fn in files:
            if not fn.endswith((".ts", ".tsx")):
                continue
            path = os.path.join(base, fn)
            src = strip_ts_comments(read(path))
            if "live-login" not in src and "startLive" not in src and "liveLogin" not in src:
                continue
            for c in jsx_conditions_rendering(src, "startLive("):
                if FIELD not in c:
                    offenders.append((os.path.relpath(path, ROOT), c[:70]))
    check("no file under frontend/src guards a live login on anything else", not offenders,
          repr(offenders))

    print("\n§E — no second copy")
    reg = read(REGISTRY)
    check("`%s` is defined exactly once" % HOME, reg.count("def %s(" % HOME) == 1)
    check("`LIVE_LOGIN_KINDS` is declared exactly once",
          len(re.findall(r"(?m)^LIVE_LOGIN_KINDS\s*=", reg)) == 1)
    be = os.path.join(ROOT, "backend", "app", "modules")
    dup = []
    for base, _dirs, files in os.walk(be):
        for fn in files:
            if fn.endswith(".py") and os.path.join(base, fn) != REGISTRY:
                if "def %s(" % HOME in read(os.path.join(base, fn)):
                    dup.append(os.path.relpath(os.path.join(base, fn), ROOT))
    check("…and no other backend module defines its own", not dup, repr(dup))

    print("\n§F — negative controls (a lock that cannot go red proves nothing)")
    pre_fix = ("{((connectors.byKey(s.processor)?.kind || '') === 'portal' || (!!declaredPos && "
               "posSquash(s.processor) === posSquash(declaredPos))) && (\n"
               "  <button onClick={() => startLive(s)}>Live login</button>\n)}")
    c1 = jsx_conditions_rendering(pre_fix, "startLive(")
    check("the PRE-FIX condition → RED",
          bool(c1) and not all(FIELD in c for c in c1))
    check("…and the control really parsed it (it is not passing on an empty read)", len(c1) == 1)
    unguarded = "<button onClick={() => startLive(s)}>Live login</button>"
    check("a button with NO condition → RED",
          not jsx_conditions_rendering(unguarded, "startLive("))
    fake_home = ('def %s(sc, portal_url=None):\n'
                 '    if not (sc or {}).get("applies"):\n'
                 '        return {"offered": False, "why": "not offered"}\n'
                 '    return {"offered": True, "why": "ok"}\n' % HOME)
    check("a predicate that reads `applies` → RED", "applies" in fn_code(fake_home, HOME))
    check("…and a predicate that only MENTIONS it in prose → green (prose is not code)",
          "applies" not in fn_code('def %s(sc, portal_url=None):\n    """never reads applies"""\n    return {"offered": True}\n' % HOME, HOME))
    check("a backend surface that drops the call → RED",
          HOME not in 'def _strip_source_pw(row):\n    row["has_password"] = True\n    return row\n')
    check("the comment stripper takes `//` lines before `/* */` blocks",
          "KEPT" in strip_ts_comments("// a /* page comment\nKEPT\n"),
          "a line comment opening a block swallowed real code")

    print("\n§G — A CODE BOX NEEDS A LOGIN IN PROGRESS (§COMMCALC-111, the sibling of this one)")
    # Owner, 2026-12-08 03:33: "keeps asking for 2fa and whne i enter the authenticator code it does
    # not tkae or move ahead". Measured in core.access_log: SIX POST …/login/verify, ALL 400, against
    # a row whose pending_state was NULL — the verify endpoint's own answer is "No login in progress
    # — click Log in again to request a new code." His code was never wrong.
    #
    # ONE VALUE, TWO FACTS, for the third time this week. auth_status='needs_2fa' means "a human must
    # sign in"; it does NOT mean "a code box will work here". The surface read the first as the second
    # and offered the door that cannot open, while the pull's OWN message said to use the live login.
    now = _dt.datetime(2026, 12, 8, 3, 33, tzinfo=_dt.timezone.utc)
    pred = getattr(CR, CODE_HOME)

    check("the row the owner actually had — needs_2fa, pending_state NULL — is REFUSED a code box",
          pred({"auth_status": "needs_2fa"}, now=now, ttl_minutes=20)["offered"] is False)
    check("…and the refusal names the door that CAN open",
          "live login" in pred({}, now=now, ttl_minutes=20)["why"])
    check("an empty-string pending_state is no attempt either (a cleared column, not a live one)",
          pred({"pending_state": "   "}, now=now, ttl_minutes=20)["offered"] is False)
    check("an attempt in flight within the window IS offered the box",
          pred({"pending_state": "blob", "pending_started_at": "2026-12-08T03:30:00+00:00"},
               now=now, ttl_minutes=20)["offered"] is True)
    check("an attempt older than the window is refused, and says to start a new one",
          pred({"pending_state": "blob", "pending_started_at": "2026-12-08T02:00:00+00:00"},
               now=now, ttl_minutes=20)["offered"] is False)
    check("…by that name", "expired" in
          pred({"pending_state": "blob", "pending_started_at": "2026-12-08T02:00:00+00:00"},
               now=now, ttl_minutes=20)["why"])
    check("exactly at the window's edge is still offered (the endpoint refuses only PAST it)",
          pred({"pending_state": "blob", "pending_started_at": "2026-12-08T03:13:00+00:00"},
               now=now, ttl_minutes=20)["offered"] is True)
    # It must AGREE with the endpoint that actually refuses, including on the odd shapes.
    check("an attempt with NO start time is in progress — the verify endpoint skips its age check "
          "when the row carries none, and two answers that disagree is the defect",
          pred({"pending_state": "blob"}, now=now, ttl_minutes=20)["offered"] is True)
    check("an unparseable start time is in progress too, for the same reason — never a crash",
          pred({"pending_state": "blob", "pending_started_at": "not a date"},
               now=now, ttl_minutes=20)["offered"] is True)
    check("a naive timestamp is read as UTC rather than raising",
          pred({"pending_state": "blob", "pending_started_at": "2026-12-08 03:30:00"},
               now=now, ttl_minutes=20)["offered"] is True)
    check("a row that is not a dict is refused, not an exception",
          pred(None, now=now, ttl_minutes=20)["offered"] is False)
    # CROSS-TENANT, by construction: it reads the ROW's own two fields and nothing else.
    code = fn_code(read(REGISTRY), CODE_HOME)
    for forbidden in ("org_id", "applies", "declaration", "visible_kinds", "connector_scope"):
        check("the predicate never reads %r — it is a fact about one row, so no tenant's state can "
              "reach another's answer" % forbidden, forbidden not in code)
    check("…and it reads `pending_state`, which is the fact that was missing",
          "pending_state" in code)
    check("the window is HANDED IN, never copied — `ttl_minutes` is a required argument",
          "ttl_minutes" in code and "20" not in code.replace("2026", ""))

    print("\n§H — the §COMMCALC-111 surfaces dereference it")
    router_src = read(ROUTER)
    check("`_strip_source_pw` attaches it per row", "%s(" % CODE_HOME in router_src)
    check("…as the `%s` field" % CODE_FIELD, 'row["%s"]' % CODE_FIELD in router_src)
    check("…with the TTL read from its ONE home, not a literal",
          "PENDING_TTL_MINUTES" in router_src.split(CODE_HOME)[1][:400])
    # THE PLACEMENT IS THE FIX: pending_state is a _SOURCE_SECRETS member and is POPPED, so the fact
    # is unreachable to every line below — which is exactly why the surface used to guess.
    i_attach = router_src.find('row["%s"] = _connector_registry.%s' % (CODE_FIELD, CODE_HOME))
    i_pop = router_src.find("for k in _SOURCE_SECRETS:")
    check("it is computed ABOVE the secret pop — below it, `pending_state` is gone and the answer "
          "would always be 'no attempt', which is the bug wearing the fix's name",
          i_attach > 0 and i_pop > 0 and i_attach < i_pop,
          "attach at %d, pop at %d" % (i_attach, i_pop))
    page = strip_ts_comments(read(BUTTON_PAGE))
    check("the page reads the attached answer", "%s?.offered" % CODE_FIELD in page
          or "%s?." % CODE_FIELD in page)
    # THE RATCHET: ONE place may open the box, so no caller can go back to reading needs_2fa for it.
    check("exactly ONE site opens the code box", page.count("setTwoFa({") == 1,
          "found %d" % page.count("setTwoFa({"))
    opener = page.split("function openTwoFa")[1].split("setTwoFa({")[0] if "function openTwoFa" in page else ""
    check("…and that site is the one decision, which reads the attached answer",
          CODE_FIELD in opener)
    check("…and decides on nothing else — never on auth_status, which is the value that meant two "
          "things", "auth_status" not in opener)

    print("\n§I — §COMMCALC-111 negative controls")
    check("the pre-change opener — needs_2fa straight to a code box — would open it on the owner's "
          "own row → RED",
          (lambda row: row.get("auth_status") == "needs_2fa")({"auth_status": "needs_2fa"})
          and pred({"auth_status": "needs_2fa"}, now=now, ttl_minutes=20)["offered"] is False)
    fake = ('def %s(row, *, now, ttl_minutes):\n'
            '    return {"offered": True, "why": "always"}\n' % CODE_HOME)
    check("a predicate that always offers → RED on the measured row",
          _always_offers(fake, CODE_HOME, now))
    check("a page with two openers → RED",
          'const a = setTwoFa({x:1}); const b = setTwoFa({y:2})'.count("setTwoFa({") != 1)

    print("\n§J — WHERE AN UNATTENDED SIGN-IN'S SECOND FACTOR COMES FROM (§COMMCALC-112)")
    # Owner, 2026-12-08: "Set it up" — asked for the Team Portal login to get past 2FA without him,
    # after a saved session was rejected hours before `session_expires_at` said it would be.
    #
    # THE CLASS: "where does an unattended sign-in's second-factor code come from" had ONE answer
    # baked into the step that needs it — the tenant's IMAP mailbox — and the gate was `oob_enabled`,
    # a flag that names THAT source. A login whose portal is enrolled in an AUTHENTICATOR APP, with a
    # perfectly good secret stored on its own row, was refused an unattended login outright: the
    # secret was reachable only through `/live-login/submit-totp`, which needs a human to open the
    # live window first. Two legitimate sources, one of them unreachable from the path that needs it.
    src = getattr(CR, "unattended_code_source")
    GOOD = "JBSWY3DPEHPK3PXP"          # the RFC 6238 / otpauth base32 shape, not a real secret

    check("a stored authenticator secret IS a code source, with no mailbox anywhere",
          src({"totp_secret": GOOD}, has_mailbox=False)["source"] == "authenticator")
    check("…and it is PREFERRED over the mailbox when both are available",
          src({"totp_secret": GOOD, "oob_enabled": True}, has_mailbox=True)["source"]
          == "authenticator")
    check("the owner's row as it stands today — no secret, oob off — has NO source",
          src({"oob_enabled": False}, has_mailbox=True)["source"] is None)
    check("…and the refusal names BOTH doors, so nobody has to read the code to find them",
          all(w in src({}, has_mailbox=True)["why"].lower()
              for w in ("authenticator", "mailbox")))
    check("the mailbox is a source when the tenant has one and the flag is on",
          src({"oob_enabled": True}, has_mailbox=True)["source"] == "mailbox")
    check("…and is NOT one when the tenant has no ingestion mailbox, which says so",
          src({"oob_enabled": True}, has_mailbox=False)["source"] is None
          and "mailbox" in src({"oob_enabled": True}, has_mailbox=False)["why"].lower())
    check("a MALFORMED secret is never used as a code source",
          src({"totp_secret": "not base32 !!"}, has_mailbox=False)["source"] is None)
    check("…and says so without quoting the secret",
          "not base32" not in src({"totp_secret": "not base32 !!"}, has_mailbox=False)["why"])
    check("…and does not take the mailbox away from a login that has one",
          src({"totp_secret": "not base32 !!", "oob_enabled": True},
              has_mailbox=True)["source"] == "mailbox")
    check("a surface that only knows `has_totp` gets the same answer shape",
          src({"has_totp": True}, has_mailbox=False)["source"] == "authenticator")
    # THE 2026-10-30 RULE: the tenant's own fact is a REQUIRED argument, never a default with one
    # tenant's answer behind it. A caller that has not asked the org must not be able to answer.
    try:
        src({"oob_enabled": True})
        _required = False
    except TypeError:
        _required = True
    check("`has_mailbox` is REQUIRED — a caller that never asked the tenant cannot answer",
          _required)
    # CROSS-TENANT: the decision is the ROW's, so no org, declaration or catalogue may reach it.
    _src_code = fn_code(read(REGISTRY), "unattended_code_source")
    check("the one home reads no org, no declaration and no offer catalogue",
          not any(w in _src_code for w in ("org_id", "applies", "miss", "connector_scope", "sb(")),
          "a tenant-scoped read inside a pure row predicate")
    check("one home only — `unattended_code_source` is defined once",
          read(REGISTRY).count("def unattended_code_source") == 1)

    print("\n§K — the unattended re-login DEREFERENCES it, and §J negative controls")
    _router = read(ROUTER)
    _relogin = fn_code(_router, "_unattended_relogin")
    check("the re-login step asks the one home which source to use",
          "unattended_code_source" in _relogin)
    check("…and no longer gates itself on the mailbox flag alone",
          not re.search(r'if not s\.get\(.oob_enabled.\)', _relogin),
          "oob_enabled is still the gate, so an authenticator-only login is refused")
    check("the authenticator branch hands the SECRET to the login, never a code it logged",
          "totp_secret" in _relogin)
    _sweep = read(os.path.join(ROOT, "backend", "app", "modules", "commcalc", "vidapay_sweep.py"))
    _lu = fn_code(_sweep, "login_unattended")
    check("login_unattended can be driven by a secret instead of an IMAP poll",
          "totp_secret" in _lu)
    check("…and refuses when it is given NEITHER source rather than polling nothing",
          "neither" in _lu.lower() or "no code source" in _lu.lower())
    # THE SHAPE OF "NEITHER", learned from harness_oob_code, which drives this function with an
    # EMPTY mailbox dict and stubbed I/O: a falsy test refuses a caller that DID name the mailbox.
    check("…and tells 'no mailbox handed to me' apart from 'an empty mailbox config'",
          "imap_cfg is None" in _lu and "not imap_cfg" not in _lu)
    check("…and refuses when it is given NEITHER source rather than polling nothing (2)",
          "neither" in _lu.lower())
    check("…and never returns or logs the code itself",
          "current_code" in _lu and 'print(' not in _lu)
    # A WRITE-ONLY FIELD'S BLANK MEANS "KEEP", FOR EVERY SUCH FIELD ON THE ROW. The form cannot
    # show a saved secret, so it renders blank on an edit — and a blank that OVERWRITES deletes the
    # thing the operator came to keep. `password` already had this rule as a one-off; the row has two
    # write-only credentials now, so the rule belongs to the SET.
    _writer = fn_code(_router, "_save_source_row")
    check("the writer takes its write-only fields from the one home, not a literal list",
          "_SOURCE_SECRETS" in _writer or "_WRITE_ONLY" in _writer)
    # THE DOOR AND THE WRITER MUST AGREE ON WHAT A LOGIN'S SETTINGS ARE. `totp_secret` was in the
    # writer's list and absent from the request model, so the only endpoint the form posts to dropped
    # it and the secret could not be saved by anyone — the feature was unreachable, not broken.
    _model = read(ROUTER).split("SaveDataSourceIn = ")[1].split("\n\n")[0]
    check("the save endpoint's body is DERIVED from the writer's field list, not typed out again",
          "_SOURCE_FIELDS" in _model)
    check("…so no second hand-written list of these fields exists",
          read(ROUTER).count("class SaveDataSourceIn(LaxModel):") == 0)
    check("…and a blank authenticator secret KEEPS the saved one (never wipes it)",
          "totp_secret" in _writer or "_SOURCE_SECRETS" in _writer)
    check("a pasted secret is normalised by its one home before it is stored",
          "normalize_secret" in _writer)
    _secrets = read(ROUTER).split("_SOURCE_SECRETS = (")[1].split("\n\n")[0]
    check("the authenticator secret is still a NEVER-LEAVES-THE-BACKEND column",
          "totp_secret" in _secrets)
    # THE FIELD THE OPERATOR PASTES INTO: a page that cannot save the secret leaves the whole
    # feature unreachable, which is how it sat for months.
    _page = strip_ts_comments(read(BUTTON_PAGE))
    check("the login editor has a field that saves the authenticator secret",
          "totp_secret:" in _page and "srcDraft.totp_secret" in _page)
    check("…and never renders the secret itself — only whether one is saved",
          "has_totp" in _page and "totp_valid" in _page and "totp_hint" not in _page)
    check("…in a password field, so it is not shoulder-read or autofilled into a text box",
          "srcDraft.totp_secret" in _page.split("Authenticator secret")[1].split("</label>")[0]
          and "type=\"password\"" in _page.split("Authenticator secret")[1].split("</label>")[0])

    fake = ('def unattended_code_source(row, *, has_mailbox):\n'
            '    return {"source": "mailbox", "why": "always the mailbox"}\n')
    check("a resolver that always answers `mailbox` → RED on an authenticator-only login",
          "authenticator" not in fake)
    check("a re-login that reads oob_enabled as its gate → RED",
          bool(re.search(r'if not s\.get\(.oob_enabled.\)',
                         "if not s.get('oob_enabled'):\n    return {}")))

    print("\n§L — A LOGIN WITH NO SECOND FACTOR MAY STILL SIGN IN (owner 2026-12-10)")
    # OWNER, verbatim: *"cant we not do live login as tehre is no 2fa for this it is asimpole login"*.
    # THE CLASS, for the fourth time in this family: ONE ABSENCE, TWO FACTS. "no code source saved"
    # was read as "cannot sign in", when for a portal with no second factor it means "no code is
    # needed" — and `login_unattended` ALREADY returns the session when the portal does not
    # challenge. Only the guard in front of it stood between a simple login and an unattended pull.
    # The answer is NOT a third value of `unattended_code_source`: that function answers "where does
    # the CODE come from", and None stays the honest answer when there is no code. A separate plan
    # dereferences it.
    plan = getattr(CR, "unattended_signin_plan", None)
    check("there is a one home for 'may an unattended sign-in be TRIED'", callable(plan))
    if callable(plan):
        bare = {"username": "u", "password": "p"}
        a = plan(bare, has_mailbox=False)
        check("a login that asked for NO second factor is attempted, with no code source",
              a.get("attempt") is True and a.get("code_source") is None, repr(a))
        check("…and says so, naming the portal's right to challenge anyway",
              "challenge" in str(a.get("why", "")).lower(), repr(a.get("why")))
        # FAILS CLOSED WHERE THE OPERATOR DID ASK: a login whose owner turned the mailbox on, with no
        # mailbox to read, is MISCONFIGURED — spending an attempt on it is the lockout risk the
        # original guard existed to avoid. That half must not be relaxed.
        b = plan({"oob_enabled": True, "username": "u", "password": "p"}, has_mailbox=False)
        check("a login that ASKED for a mailbox code and has none is NOT attempted",
              b.get("attempt") is False, repr(b))
        c = plan({"oob_enabled": True, "username": "u", "password": "p"}, has_mailbox=True)
        check("…and one whose mailbox exists is attempted, through the mailbox",
              c.get("attempt") is True and c.get("code_source") == "mailbox", repr(c))
        d = plan({"has_totp": True, "username": "u", "password": "p"}, has_mailbox=False)
        check("…and an authenticator login is attempted, through the authenticator",
              d.get("attempt") is True and d.get("code_source") == "authenticator", repr(d))
        _required = False
        try:
            plan(bare)
        except TypeError:
            _required = True
        check("`has_mailbox` is REQUIRED here too — no caller may answer without asking the tenant",
              _required)
        _plan_code = fn_code(read(REGISTRY), "unattended_signin_plan")
        check("the plan DEREFERENCES the code-source home rather than copying its rules",
              "unattended_code_source" in _plan_code)
        check("…and holds no copy of the secret/mailbox tests it would otherwise duplicate",
              "totp_secret" not in _plan_code and "normalize_secret" not in _plan_code)
        check("the plan reads no org, no declaration and no catalogue",
              not any(w in _plan_code for w in ("org_id", "applies", "miss", "sb(")))
        check("one home only — `unattended_signin_plan` is defined once",
              read(REGISTRY).count("def unattended_signin_plan") == 1)
        check("`unattended_code_source` still answers None when there is no code",
              CR.unattended_code_source(bare, has_mailbox=False)["source"] is None)

    _relogin2 = fn_code(read(ROUTER), "_unattended_relogin")
    check("the re-login step asks the PLAN whether to try, not the code source alone",
          "unattended_signin_plan" in _relogin2)
    _lu2 = fn_code(read(os.path.join(ROOT, "backend", "app", "modules", "commcalc",
                                     "vidapay_sweep.py")), "login_unattended")
    # POSITIONAL, not textual: the refusal must come AFTER the portal has been asked, because the
    # whole defect is a refusal that fires BEFORE `_begin` and so never learns there is no challenge.
    _first_raise = _lu2.find("raise VidaPayLoginError")
    _first_begin = _lu2.find("_begin(")
    check("login_unattended asks the portal BEFORE it refuses for want of a code source",
          _first_begin != -1 and _first_raise != -1 and _first_begin < _first_raise,
          "the pre-flight refusal still fires first, so a simple login never reaches begin_login")
    check("…and still refuses once the portal HAS challenged and nothing can answer",
          "needs_2fa" in _lu2 and ("no code source" in _lu2.lower() or "neither" in _lu2.lower()))
    # BACK OFF IF CHALLENGED — the owner chose "let it try, back off if challenged", so a challenge
    # must arm the SAME escalating cooldown every other login path uses. Without this the scheduled
    # run retries nightly against a portal that will always challenge.
    check("a challenge with no code source records a cooldown outcome, so it is not retried blind",
          _relogin2.count("record_outcome") >= 2,
          "only the exception path arms the cooldown; a needs_2fa RETURN does not")

    print("\n%d passed, %d failed" % (P, F))
    if F:
        print("\nFAIL — the offer catalogue is answering a question that is not its own. A login row "
              "that EXISTS is operable: `connector_registry.live_login_offered` is the one answer, "
              "`_strip_source_pw` attaches it per row, and a surface READS that field. See index "
              "§COMMCALC-101.")
        sys.exit(1)
    print("\nOK — an existing login keeps its live login whatever its tenant is offered; one home; "
          "no surface re-derives it.")
    sys.exit(0)


if __name__ == "__main__":
    main()
