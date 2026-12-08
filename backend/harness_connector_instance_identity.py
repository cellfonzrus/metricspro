"""THE PROOF AND THE LOCK — a saved login's connector is identified from the ROW, not from a
placeholder kind. Stdlib only (one CI job, carrier-vocab-guard.yml).

  python3 backend/harness_connector_instance_identity.py

OWNER, 2026-12-08 03:25 UTC, verbatim, with the VidaPay sign-in URL pasted above it: *"should not be
showing in cellfonz rus as it is boost"*.

WHAT WAS MEASURED ON PRODUCTION FIRST. It was not a VidaPay bug and not a gating bug. The registry
ALREADY answers correctly: run against live data, `connector_registry.scope_of(client, <Cellfonz>,
"vidapay")` returns `applies False, miss "carrier"` — Cellfonz R Us declares carrier `boost` and the
house `vidapay` row is scoped `applies_to_carrier=["total"]`. The card appeared because the
`commcalc.connector_instances` row the page renders carries `sweep_kind = "manual"`, and the
Connectors list asked the registry about THAT: `_connector_scope(sctx, c.get("sweep_kind"))`.
`manual` is the placeholder `POST /commcalc/connectors` defaults to — it names NO connector, so
`scope` took the "a tenant-defined connector is never withheld" branch and the card rendered in full,
with its 2FA badge, its Run now button and its report form. Measured the same day: ONE such row on
each of two tenants (`Vida Pay` on Cellfonz R Us, pointing at `id.vidapaycrm.com`; `Viday Pay` on
Luxelink, pointing at `www.vidapaycrm.com`) — the second one legitimately, because Luxelink declares
`total`.

THE CLASS, named rather than the instance. **A ROW'S DISPATCH KIND IS NOT ITS IDENTITY.** `sweep_kind`
answers "which puller runs this when it is due", and for a hand-added login the honest answer to that
is "none" — which is not the same fact as "this is not any connector we know". So every saved login
whose kind is the placeholder escaped the carrier / POS scope it would otherwise be refused, whatever
vendor's portal it pointed at. The registry already carries each connector's own `host` as DATA (the
mig-1014 seed, mirrored in `HOUSE_CONNECTORS`), so the fact needed to identify such a row was already
in the payload the callers held.

ONE FACT, ONE HOME: `connector_registry.instance_connector` / `instance_slug` / `scope_for_instance`.
Identity comes from the row and the registry alone — the dispatch kind when it resolves (the
dispatcher's own fact wins), else the row's OWN ADDRESS against the registry's hosts. No declaration,
no org and no caps are read while identifying, which is what makes it cross-tenant safe by
construction: one tenant's declaration cannot reach another tenant's answer, because identity is
decided before any declaration is consulted. THE THREE SIBLING SURFACES that asked the same question
the same wrong way are wired in the same change (CLAUDE.md "find the siblings before you ship"): the
Connectors page's list, the per-company readiness board's `integrations`, and the Upload wizard's
connector steps — the last of which re-derived it in the BROWSER from `sweep_kind` and now reads the
answer the backend attached to the row.

NOT HIDDEN, AND DELIBERATELY SO (owner 2026-09-21, "it says rq connection but refers to b2b
reports"): a stored row whose connector does not apply is still LISTED, collapsed to one line that
says so, with nothing running, nothing monitored and no status shown. Identifying it correctly is
what makes that sentence reachable; it does not delete anybody's row.

WHAT FAILS THE BUILD
  (A) the PREDICATE answering wrong on the truth table — the dispatch kind winning when it resolves,
      the address answering when it does not, a subdomain of a registered host counting, a registry
      row with no host NEVER matching by address, an unknown address staying tenant-defined;
  (B) ★ THE REGRESSION: the owner's row (kind `manual`, the VidaPay sign-in URL) reading `applies
      False` on a Boost tenant and `applies True` on a Total tenant — both from the SAME row;
  (C) identification CONSULTING the declaration / org / caps / posture (the 2026-10-30 rule),
      asserted over the function source AND by feeding two opposed declarations and demanding the
      same identity;
  (D) a CALLER that stops dereferencing the one home: the Connectors list, `tenant_readiness`, and
      the Upload wizard's filter (which must not reach `sweep_kind` for this decision at all);
  (E) a SECOND COPY: each one home defined exactly once, and no `urlparse` host comparison written
      outside the registry's own module;
  (F) RULE TWO: no vendor host spelled in the identifying code — the hosts are registry DATA;
  (G) NEGATIVE CONTROLS over synthetic copies of the real text: the pre-fix caller → RED, an
      identity that reads the declaration → RED, a copy that hardcodes a host → RED, a wizard filter
      back on `sweep_kind` → RED. A lock that cannot go red proves nothing.
"""
import os
import re
import sys

sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))
from app.modules.commcalc import connector_registry as CR

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BE = os.path.join(ROOT, "backend", "app", "modules")
FE = os.path.join(ROOT, "frontend", "src")

ROUTER = os.path.join(BE, "commcalc", "router.py")
READINESS = os.path.join(BE, "commcalc", "tenant_readiness.py")
REGISTRY = os.path.join(BE, "commcalc", "connector_registry.py")
WIZARD = os.path.join(FE, "app", "(platform)", "commcalc", "upload", "wizard", "page.tsx")

#: The owner's own row, as production holds it (2026-12-08): the placeholder kind, the sign-in URL.
OWNER_ROW = {
    "id": "bdb536f3", "vendor_name": "Vida Pay", "sweep_kind": "manual",
    "portal_url": ("https://id.vidapaycrm.com/Account/Login?ReturnUrl=%2Fconnect%2Fauthorize"
                   "%2Fcallback%3Fclient_id%3Dlegacy-crm"),
}

#: The two tenant shapes, spelled as DECLARATIONS rather than as expected outputs.
BOOST_TENANT = {"pos": ["b2bsoft"], "pos_source": "report_term", "carriers": ["boost"]}
TOTAL_TENANT = {"pos": ["b2bsoft"], "pos_source": "report_term", "carriers": ["total"]}

P = F = 0


def check(label, ok, detail=""):
    global P, F
    if ok:
        P += 1
        print("  ok   %s" % label)
    else:
        F += 1
        print("  FAIL %s%s" % (label, (" — %s" % detail) if detail else ""))


def read(path):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return ""


def fn_code(src, name):
    """The EXECUTABLE text of one def — docstring and comments stripped, so prose naming a forbidden
    token cannot satisfy or trip a check (see memory: a lock that reads prose is not a lock)."""
    m = re.search(r"^def %s\(" % re.escape(name), src, re.M)
    if not m:
        return ""
    lines = src[m.start():].split("\n")
    out, depth = [], 0
    for i, ln in enumerate(lines):
        if i and ln and not ln[0].isspace():
            break
        out.append(ln)
    body = "\n".join(out)
    body = re.sub(r'"""(?:.|\n)*?"""', "", body)
    body = re.sub(r"#[^\n]*", "", body)
    return body


def strip_ts_comments(src):
    """// lines BEFORE /* */ blocks — the order matters (memory: comment-strip-order-trap)."""
    src = re.sub(r"(?m)^\s*//[^\n]*$", "", src)
    src = re.sub(r"//[^\n]*", "", src)
    src = re.sub(r"/\*(?:.|\n)*?\*/", "", src)
    return src


def main():
    reg_src, router_src = read(REGISTRY), read(ROUTER)
    readiness_src, wizard_src = read(READINESS), read(WIZARD)
    rows = CR.house_mirror()

    # ── §A the predicate's truth table ────────────────────────────────────────────────────────────
    print("\n§A  identity comes from the row: the dispatch kind, else its own address")
    check("a dispatch kind the registry knows wins",
          (CR.instance_connector(rows, {"sweep_kind": "b2bsoft", "portal_url": ""}) or {}).get("key")
          == "b2bsoft")
    check("…and so does one of its ALIASES",
          (CR.instance_connector(rows, {"sweep_kind": "b2b", "portal_url": ""}) or {}).get("key")
          == "b2bsoft")
    check("the dispatch kind wins over a disagreeing address (the dispatcher's own fact)",
          (CR.instance_connector(rows, {"sweep_kind": "epay",
                                        "portal_url": "https://www.vidapaycrm.com"}) or {}).get("key")
          == "epay")
    check("★ the placeholder kind is answered by the row's ADDRESS",
          (CR.instance_connector(rows, OWNER_ROW) or {}).get("key") == "vidapay")
    check("a SUBDOMAIN of a registered host counts (the owner's row is on id.*)",
          (CR.instance_connector(rows, {"sweep_kind": "manual",
                                        "portal_url": "https://id.vidapaycrm.com/x"}) or {}).get("key")
          == "vidapay")
    check("`www.` on either side is not a difference",
          (CR.instance_connector(rows, {"sweep_kind": "", "portal_url": "https://vidapaycrm.com/Reports.aspx"}) or {}).get("key")
          == "vidapay")
    check("an address on NO registered host stays tenant-defined",
          CR.instance_connector(rows, {"sweep_kind": "manual",
                                       "portal_url": "https://app.yoobic.com/x"}) is None)
    check("a look-alike host that merely ENDS with the registered one is not a match",
          CR.instance_connector(rows, {"sweep_kind": "manual",
                                       "portal_url": "https://vidapaycrm.com.example.net/"}) is None)
    check("a row with no address and no known kind stays tenant-defined",
          CR.instance_connector(rows, {"sweep_kind": "manual", "portal_url": ""}) is None)
    no_host = [r["key"] for r in rows if not r.get("host")]
    check("every registry row with NO host is a kind, not a vendor, and matches no address",
          bool(no_host) and all(
              CR.instance_connector(rows, {"sweep_kind": "manual",
                                           "portal_url": "https://%s.example.com/" % k}) is None
              for k in no_host),
          "a hostless row claimed an address")
    check("instance_slug falls back to the row's own kind when nothing is registered",
          CR.instance_slug(rows, {"sweep_kind": "Manual", "portal_url": ""}) == "manual")
    check("instance_slug returns the REGISTERED key for the owner's row",
          CR.instance_slug(rows, OWNER_ROW) == "vidapay")
    check("a row that is not a dict is inert, never an exception",
          CR.instance_connector(rows, None) is None and CR.instance_slug(rows, None) == "")

    # ── §B ★ the regression, both tenants, one row ────────────────────────────────────────────────
    print("\n§B  ★ the owner's row: refused on a Boost tenant, offered on a Total tenant")
    ctx_boost = {"rows": rows, "declaration": BOOST_TENANT, "caps": {}, "org_id": "boost-org"}
    ctx_total = {"rows": rows, "declaration": TOTAL_TENANT, "caps": {}, "org_id": "total-org"}
    sc_boost = CR.scope_for_instance(ctx_boost, OWNER_ROW)
    sc_total = CR.scope_for_instance(ctx_total, OWNER_ROW)
    check("★ the reported defect: the row does NOT apply to the Boost tenant",
          sc_boost.get("applies") is False, sc_boost.get("why"))
    check("…and says which axis it misses, so the surface can explain itself",
          sc_boost.get("miss") == "carrier", sc_boost.get("miss"))
    check("…and is registered, so the card can name the connector",
          sc_boost.get("registered") is True and sc_boost.get("key") == "vidapay")
    check("★ the SAME row still applies to the tenant that declares that carrier",
          sc_total.get("applies") is True, sc_total.get("why"))
    check("the answer says HOW the row was identified, so nothing is decided in silence",
          sc_boost.get("identified_by") == "address"
          and CR.scope_for_instance(ctx_boost, {"sweep_kind": "epay"}).get("identified_by") == "kind"
          and CR.scope_for_instance(ctx_boost, {"sweep_kind": "manual"}).get("identified_by") is None)
    check("a tenant-defined row is still never withheld",
          CR.scope_for_instance(ctx_boost, {"sweep_kind": "manual",
                                            "portal_url": "https://app.yoobic.com/x"}).get("applies") is True)
    check("a broken / empty context is INERT (a failed read never hides a row)",
          CR.scope_for_instance({}, OWNER_ROW).get("applies") is True
          and CR.scope_for_instance(None, OWNER_ROW).get("applies") is True)

    # ── §C identification reads no declaration (the 2026-10-30 rule) ──────────────────────────────
    print("\n§C  identifying a row reads no declaration, org, caps or posture")
    for name in ("instance_connector", "instance_slug", "host_is", "registered_host"):
        body = fn_code(reg_src, name)
        check("%s() names no declaration / org / caps / posture" % name,
              bool(body) and not re.search(r"declaration|org_id|caps|posture", body),
              "its executable text reads one of them")
    ident = [CR.instance_slug(rows, OWNER_ROW)]
    for decl in (BOOST_TENANT, TOTAL_TENANT, {}, {"pos": [], "carriers": []}):
        ctx = {"rows": rows, "declaration": decl, "caps": {}, "org_id": "x"}
        ident.append(CR.scope_for_instance(ctx, OWNER_ROW).get("key"))
    check("the identity is the same under every declaration (one tenant cannot move another's)",
          len(set(ident)) == 1 and ident[0] == "vidapay", ident)

    # ── §D every caller dereferences the one home ─────────────────────────────────────────────────
    print("\n§D  every surface that identifies a saved row asks the one home")
    check("the Connectors list passes the ROW, not its sweep_kind",
          "'connector_scope': _connector_scope_instance(sctx, c)" in router_src)
    check("…and the router's wrapper dereferences the registry, never re-deriving",
          "_connector_registry.scope_for_instance(ctx, instance)" in fn_code(router_src, "_connector_scope_instance"))
    check("no caller asks the registry about a raw sweep_kind any more",
          "_connector_scope(sctx, c.get('sweep_kind'))" not in router_src,
          "the pre-fix call site is still there")
    check("the readiness board identifies an instance through the one home",
          "CR.instance_connector(reg, inst)" in readiness_src
          and 'CR.resolve(reg, inst.get("sweep_kind"))' not in readiness_src)
    wiz = strip_ts_comments(wizard_src)
    check("the Upload wizard reads the answer the backend attached to the row",
          "instanceAllowed" in wiz, "it still decides for itself")
    check("…and no longer reaches sweep_kind for that decision anywhere in its code",
          "sweep_kind" not in wiz, "the browser copy of the question is back")

    # ── §E one copy of each one home ──────────────────────────────────────────────────────────────
    print("\n§E  one copy, and the host comparison lives in the registry alone")
    for name in ("instance_connector", "instance_slug", "scope_for_instance", "host_is", "registered_host"):
        n = len(re.findall(r"^def %s\(" % name, reg_src, re.M))
        check("def %s( appears exactly once" % name, n == 1, "found %d" % n)
    others = []
    for rel in ("commcalc/router.py", "commcalc/tenant_readiness.py", "commcalc/implementation_spine.py"):
        src = read(os.path.join(BE, rel))
        if re.search(r"urlparse\([^)]*portal_url", src) or re.search(r"netloc.*vidapay", src):
            others.append(rel)
    check("no caller compares a portal address to a host itself", not others, others)

    # ── §F RULE TWO ───────────────────────────────────────────────────────────────────────────────
    print("\n§F  RULE TWO — the hosts are registry data, never spelled in the identifying code")
    ident_src = "\n".join(fn_code(reg_src, n) for n in
                          ("instance_connector", "instance_slug", "host_is", "registered_host",
                           "scope_for_instance"))
    vendors = [v for v in ("vidapay", "vidapaycrm", "b2bsoft", "wsreports", "epayworldwide",
                           "boostelevatego", "vipwireless", "iqmetrix", "yoobic")
               if v in ident_src.lower()]
    check("no vendor name or host in the identifying code", not vendors, vendors)
    check("the hosts it matches on come from the registry rows",
          'r.get("host")' in fn_code(reg_src, "instance_connector"))

    # ── §G negative controls ──────────────────────────────────────────────────────────────────────
    print("\n§G  negative controls — the lock can go red")
    pre_fix = "'connector_scope': _connector_scope(sctx, c.get('sweep_kind'))"
    check("the pre-fix Connectors call site → RED", pre_fix in pre_fix and pre_fix not in router_src)
    leaky = ('def instance_connector(rows, instance, declaration=None):\n'
             '    if declaration and declaration.get("carriers"):\n'
             '        return None\n'
             '    return None\n')
    check("an identity that reads the declaration → RED",
          re.search(r"declaration", fn_code(leaky, "instance_connector")) is not None)
    hardcoded = ('def instance_connector(rows, instance):\n'
                 '    if "vidapaycrm" in str(instance.get("portal_url")):\n'
                 '        return rows[0]\n'
                 '    return None\n')
    check("a copy that hardcodes a vendor host → RED",
          "vidapaycrm" in fn_code(hardcoded, "instance_connector").lower())
    check("a wizard filter back on sweep_kind → RED",
          "connectors.allows(c.sweep_kind)" in strip_ts_comments(
              "const s = conns.filter(c => connectors.allows(c.sweep_kind))\n"))
    check("a hostless registry row claiming an address → RED",
          CR.host_is(None, "https://anything.example.com/") is False
          and CR.host_is("", "https://anything.example.com/") is False)
    check("the comment stripper takes `//` lines before `/* */` blocks",
          "KEPT" in strip_ts_comments("// a /* page comment\nKEPT\n"),
          "a line comment opening a block swallowed real code")

    print("\n%d passed, %d failed" % (P, F))
    if F:
        print("\nFAIL — a saved login's connector must be identified from the ROW (its dispatch kind, "
              "else its own address against the registry's hosts), through "
              "`connector_registry.instance_connector` / `instance_slug` / `scope_for_instance`, by "
              "every surface. A placeholder dispatch kind is not an identity. See index "
              "§COMMCALC-109.")
        sys.exit(1)
    print("\nOK — a saved login is identified from its own row, the same way on every surface, for "
          "every tenant, with no declaration read while identifying it.")
    sys.exit(0)


if __name__ == "__main__":
    main()
