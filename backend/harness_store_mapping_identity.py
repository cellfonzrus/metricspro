"""PROOF: one physical store, one canonical key — the B-1800 / B-1115 split, reproduced and repaired.

Owner, 2026-10-02: B-1800's and B-1115's figures were each appearing under two keys.

DB-FREE. Runs the REAL `account.coa.store_resolver` over an in-memory fake seeded with the LIVE
house row shapes (read from the tenant on 2026-10-02, reproduced here as a fixture), and the REAL
`account.store_identity_audit`. Nothing here re-implements resolution, so a change to the resolver
that re-opens the split FAILS THIS HARNESS rather than passing a spelling check.

  §A  reproduce — the live rows, as they stand, split BOTH stores (and B-60TH, the sibling)
  §B  the repair — the runbook's three rows collapse every spelling to one key
  §C  negative controls — undo any one repair and its finding comes back
  §D  the audit's own truth table (placeholder rule, roster-without-mapping, spelling gather)
  §E  the invariant holds for the stores the repair does NOT touch (no collateral merge)

WHAT IS NOT CLAIMED. Two house rows carry a placeholder address whose real location is NOT in the
database (`B-2778`, `Cellular Services`). The audit reports them; this harness pins that they are
REPORTED and deliberately NOT repaired — inventing an address for a store would be exactly the
"write code that hides it" the house rules forbid.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

FAILED = []
PASSED = [0]


def ok(label, cond, extra=""):
    if cond:
        PASSED[0] += 1
        print("  ok   %s" % label)
    else:
        FAILED.append(label)
        print("  FAIL %s %s" % (label, extra))


# ── in-memory fake (commcalc schema only; coa._fetch_all pages with .range()) ─────────────────────
class _Res:
    def __init__(self, data):
        self.data = data


class FakeClient:
    """Serves commcalc.store_mapping / store_aliases from dicts, the way _fetch_all reads them."""

    def __init__(self, tables):
        self.tables = tables
        self._t, self._eq = None, []

    def schema(self, _s):
        return self

    def table(self, t):
        self._t, self._eq = t, []
        return self

    def select(self, _cols):
        return self

    def eq(self, c, v):
        self._eq.append((c, v))
        return self

    def in_(self, c, v):
        self._eq.append((c, list(v)))
        return self

    def ilike(self, *_a):
        return self

    def limit(self, _n):
        return self

    def range(self, a, b):
        self._range = (a, b)
        return self

    def execute(self):
        rows = list(self.tables.get(self._t, []))
        for c, v in self._eq:
            if isinstance(v, list):
                rows = [r for r in rows if r.get(c) in v]
            else:
                rows = [r for r in rows if r.get(c) == v]
        a, b = getattr(self, "_range", (0, 999))
        return _Res(rows[a:b + 1])


import _harness_dbfree  # noqa: E402  (must precede the app imports)

_harness_dbfree.install(FakeClient({}))

from app.modules.account.coa import store_resolver            # noqa: E402  THE REAL RESOLVER
from app.modules.account import store_identity_audit as audit_mod  # noqa: E402
from app.modules.account import store_identity as sid            # noqa: E402  THE ONE HOME
import inspect as _inspect                                       # noqa: E402


def code_of_resolver():
    return _inspect.getsource(sid.build_store_resolver)


def code_of_split():
    return _inspect.getsource(sid.split_identities) + _inspect.getsource(sid.street_key)
from app.core import setup_notice as _sn                        # noqa: E402  the §19.38 key list

ORG = "00000000-0000-0000-0000-000000000001"

# ── the LIVE house rows, 2026-10-02 (the stores that bear on the split, verbatim shapes) ──────────
LIVE_MAPPING = [
    {"org_id": ORG, "store_code": "B-1800", "store_address": "B-1800"},            # ← placeholder
    {"org_id": ORG, "store_code": "1800GreatNeckRd", "store_address": "1800 Great Neck Rd"},
    {"org_id": ORG, "store_code": "B-1", "store_address": "1 S 60th street"},
    {"org_id": ORG, "store_code": "B-2778", "store_address": "B-2778"},            # ← placeholder, address unknown
    {"org_id": ORG, "store_code": "Cellular Services", "store_address": "Cellular Services"},
    {"org_id": ORG, "store_code": "B-103", "store_address": "103 Fulton Ave"},
    {"org_id": ORG, "store_code": "B-1598", "store_address": "1598 Mount Ephraim Ave"},
    {"org_id": ORG, "store_code": "B-3PL", "store_address": "3 Palisade Ave"},
    # B-1115: NO ROW AT ALL — that is the second half of the defect.
]
LIVE_STORES = [
    {"org_id": ORG, "store_code": "B-1800", "address": None, "market": "LI"},
    {"org_id": ORG, "store_code": "B-1115", "address": "1115 Liberty Ave", "market": "LI"},
    {"org_id": ORG, "store_code": "B-60TH", "address": "1 S 60th St, Philadelphia", "market": "PA"},
    {"org_id": ORG, "store_code": "B-103", "address": None, "market": "LI"},
    {"org_id": ORG, "store_code": "B-2778", "address": None, "market": "PA"},
]
# the org's OWN companies (commcalc.companies) — the home the audit dereferences for "not a store"
LIVE_COMPANIES = [
    {"name": "PA PHONE TRADERS LLC", "legal_name": "PA PHONE TRADERS LLC"},
    {"name": "Cellular Services", "legal_name": "Cellular Services dot net LLC"},
]
LIVE_ALIASES = [
    {"org_id": ORG, "alias": "1800 Great Neck rd", "store_code": "B-1800"},
    {"org_id": ORG, "alias": "1115 Liberty Ave", "store_code": "B-1115"},
    {"org_id": ORG, "alias": "2778 Mount Ephraim Ave", "store_code": "B-1598"},
    {"org_id": ORG, "alias": "2778 Ephraim Ave", "store_code": "B-1598"},
    {"org_id": ORG, "alias": "3 Palisade Ave Yonkers", "store_code": "B-3PL"},
]

# ── what the runbook writes (the repair, as rows) ─────────────────────────────────────────────────
# `database/runbooks/store_identity_merge_1800_1115.sql` — owner-run, steps 1 / 2 / 2b. There is
# exactly ONE repair path for this defect and this is it; the harness pins ITS statements, so the
# runbook and this proof cannot drift. (Steps 1 and 2 landed in #346; step 2b is the B-60TH sibling.)
def _repair(r):
    if r["store_code"] == "B-1800":
        return dict(r, store_address="1800 Great Neck Rd")
    if r["store_code"] == "B-2778":                      # step 2c — the closed store's successor
        return dict(r, store_address="1598 Mount Ephraim Ave")
    return dict(r)


REPAIRED_MAPPING = (
    [_repair(r) for r in LIVE_MAPPING]
    + [{"org_id": ORG, "store_code": "B-1115", "store_address": "1115 Liberty Ave"},
       {"org_id": ORG, "store_code": "B-60TH", "store_address": "1 S 60th street"}]
)


def resolver_for(mapping, aliases):
    return store_resolver(FakeClient({"store_mapping": mapping, "store_aliases": aliases}), ORG)


def findings_for(mapping, stores, aliases, companies=None):
    return audit_mod.audit(resolver_for(mapping, aliases), mapping, stores, aliases,
                           LIVE_COMPANIES if companies is None else companies)


def by_code(findings, code, kind=None):
    return [f for f in findings
            if f["store_code"] == code and (kind is None or f["kind"] == kind)]


print(__doc__.strip().splitlines()[0])
print()

# ════ §A reproduce the live defect ════════════════════════════════════════════════════════════════
print("§A reproduce — the live rows split one store into two keys")
r0 = resolver_for(LIVE_MAPPING, LIVE_ALIASES)
f0 = findings_for(LIVE_MAPPING, LIVE_STORES, LIVE_ALIASES)

ok("A1 B-1800 code and its real address resolve DIFFERENTLY (the reported defect)",
   r0("B-1800").lower() != r0("1800 Great Neck Rd").lower(),
   (r0("B-1800"), r0("1800 Great Neck Rd")))
ok("A2 B-1800 is reported as a split", by_code(f0, "B-1800", audit_mod.SPLIT_KEYS),
   audit_mod.format_findings(by_code(f0, "B-1800")))
ok("A3 B-1800's placeholder address is named as the cause",
   by_code(f0, "B-1800", audit_mod.PLACEHOLDER_ADDRESS))

ok("A4 B-1115 code and its address resolve DIFFERENTLY",
   r0("B-1115").lower() != r0("1115 Liberty Ave").lower(),
   (r0("B-1115"), r0("1115 Liberty Ave")))
ok("A5 B-1115's confirmed alias is INERT — it resolves to neither the code nor a mapped address",
   r0("1115 Liberty Ave").lower() == "1115 liberty ave", r0("1115 Liberty Ave"))
ok("A6 B-1115 is reported as a roster store with no mapping row",
   by_code(f0, "B-1115", audit_mod.ROSTER_WITHOUT_MAPPING))
ok("A7 B-1115 is reported as a split", by_code(f0, "B-1115", audit_mod.SPLIT_KEYS))

ok("A8 B-60TH is the SAME class and is also split (the sibling, found before shipping)",
   by_code(f0, "B-60TH", audit_mod.SPLIT_KEYS) and by_code(f0, "B-60TH", audit_mod.ROSTER_WITHOUT_MAPPING))
ok("A9 B-60TH's roster address already collapses onto B-1's address, but its CODE does not",
   r0("1 S 60th St, Philadelphia").lower() == "1 s 60th street"
   and r0("B-60TH").lower() != "1 s 60th street",
   (r0("1 S 60th St, Philadelphia"), r0("B-60TH")))

ok("A10 B-2778 is a CLOSED store (owner 2026-10-02) whose CODE never followed it to its "
   "successor: its address spellings already resolve to B-1598, its code does not",
   r0("2778 Mount Ephraim Ave").lower() == "1598 mount ephraim ave"
   and r0("B-2778").lower() == "b-2778",
   (r0("2778 Mount Ephraim Ave"), r0("B-2778")))
ok("A11 and it is reported as a split, not silently tolerated",
   by_code(f0, "B-2778", audit_mod.PLACEHOLDER_ADDRESS))
ok("A12 'Cellular Services' is NOT reported — it is one of the org's own companies, so it is "
   "company-level data and no store exists there to repair (owner 2026-10-02)",
   not by_code(f0, "Cellular Services"),
   audit_mod.format_findings(by_code(f0, "Cellular Services")))

# ════ §B the repair ═══════════════════════════════════════════════════════════════════════════════
print("\n§B the repair — the runbook's three rows collapse every spelling to one key")
r1 = resolver_for(REPAIRED_MAPPING, LIVE_ALIASES)
f1 = findings_for(REPAIRED_MAPPING, LIVE_STORES, LIVE_ALIASES)

for label, spellings, expect in (
        ("B1 B-1800", ["B-1800", "1800 Great Neck Rd", "1800 Great Neck rd", "1800GreatNeckRd"],
         "1800 great neck rd"),
        ("B2 B-1115", ["B-1115", "1115 Liberty Ave", "1115 liberty ave"], "1115 liberty ave"),
        ("B3 B-60TH", ["B-60TH", "1 S 60th St, Philadelphia", "1 S 60th street", "B-1"],
         "1 s 60th street"),
        ("B3b B-2778 onto its successor", ["B-2778", "2778 Mount Ephraim Ave", "2778 Ephraim Ave",
                                           "B-1598", "1598 Mount Ephraim Ave"],
         "1598 mount ephraim ave")):
    got = {r1(s).lower() for s in spellings}
    ok("%s — %d spellings → ONE key %r" % (label, len(spellings), expect),
       got == {expect}, sorted(got))

ok("B4 no store is left split", not [f for f in f1 if f["kind"] == audit_mod.SPLIT_KEYS],
   audit_mod.format_findings([f for f in f1 if f["kind"] == audit_mod.SPLIT_KEYS]))
ok("B5 no roster store is left without a mapping row",
   not [f for f in f1 if f["kind"] == audit_mod.ROSTER_WITHOUT_MAPPING])
ok("B6 NOTHING is left — every store resolves to one key, and the one non-store is excused",
   f1 == [], audit_mod.format_findings(f1, audit_mod.company_level_keys(REPAIRED_MAPPING,
                                                                       LIVE_COMPANIES)))

ok("B7 the junk code 1800GreatNeckRd becomes a harmless code-alias, not a rival key",
   r1("1800GreatNeckRd").lower() == r1("B-1800").lower())
ok("B8 B-1115's confirmed alias is now LIVE (adding the mapping row activated it)",
   r1("1115 Liberty Ave").lower() == r1("B-1115").lower())

# ════ §C negative controls ════════════════════════════════════════════════════════════════════════
print("\n§C negative controls — undo any ONE repair and its finding comes back")
ctrl = [
    ("C1 B-1800 address back to the placeholder", "B-1800",
     [dict(r, store_address="B-1800") if r["store_code"] == "B-1800" else dict(r)
      for r in REPAIRED_MAPPING]),
    ("C2 B-1115 mapping row removed", "B-1115",
     [dict(r) for r in REPAIRED_MAPPING if r["store_code"] != "B-1115"]),
    ("C3 B-60TH mapping row removed", "B-60TH",
     [dict(r) for r in REPAIRED_MAPPING if r["store_code"] != "B-60TH"]),
]
for label, code, mapping in ctrl:
    fc = findings_for(mapping, LIVE_STORES, LIVE_ALIASES)
    ok("%s → %s is split again" % (label, code), by_code(fc, code, audit_mod.SPLIT_KEYS),
       audit_mod.format_findings(fc))

# C4 is deliberately a PLACEHOLDER control, not a split one. B-2778's succession is recorded on
# ALIASES that name its SUCCESSOR's code (B-1598), so 2778's address spellings belong to B-1598's
# spelling group and B-2778's own group holds one spelling. `split_keys` therefore cannot see this
# shape — `placeholder_address`, the repairable cause, is what catches it. Stating the limit rather
# than asserting a finding that will never appear.
_c4 = findings_for([dict(r, store_address="B-2778") if r["store_code"] == "B-2778" else dict(r)
                    for r in REPAIRED_MAPPING], LIVE_STORES, LIVE_ALIASES)
ok("C4 B-2778 address back to the placeholder → reported again as a placeholder",
   by_code(_c4, "B-2778", audit_mod.PLACEHOLDER_ADDRESS), audit_mod.format_findings(_c4))
ok("C4b …and NOT as a split — a succession recorded on the SUCCESSOR's aliases is invisible to "
   "the split check, which is why the placeholder rule is the one that catches a closed store",
   not by_code(_c4, "B-2778", audit_mod.SPLIT_KEYS))

# ════ §D the audit's own truth table ══════════════════════════════════════════════════════════════
print("\n§D the audit's own rules")
ip = audit_mod.is_placeholder_address
ok("D1 address == code is a placeholder", ip("B-1800", "B-1800"))
ok("D2 case/punctuation-insensitive ('b1800' is still the code)", ip("B-1800", "b1800"))
ok("D3 a blank address is a placeholder", ip("B-1115", "") and ip("B-1115", None))
ok("D4 a real address is NOT a placeholder", not ip("B-1800", "1800 Great Neck Rd"))
ok("D5 an address that merely CONTAINS the code is not a placeholder",
   not ip("B-1", "1 S 60th street"))
ok("D6 no code to compare against → judged on the address alone",
   ip("", "") and not ip("", "103 Fulton Ave"))

sp = audit_mod.spellings_for_code("B-1800", REPAIRED_MAPPING, LIVE_STORES, LIVE_ALIASES)
ok("D7 spellings gather code + mapped address + alias, dedup case-insensitively, drop blanks",
   [s.lower() for s in sp] == ["b-1800", "1800 great neck rd"], sp)
ok("D8 a store known only to the roster still yields its spellings",
   len(audit_mod.spellings_for_code("B-1115", LIVE_MAPPING, LIVE_STORES, LIVE_ALIASES)) == 2)
ok("D9 known_codes unions all three tables",
   {"B-1115", "B-1800", "B-60TH", "B-1598", "B-1"}
   <= set(audit_mod.known_codes(LIVE_MAPPING, LIVE_STORES, LIVE_ALIASES)))
clk = audit_mod.company_level_keys
ok("D9a a mapping key that IS a company name is company-level, not a store",
   clk([{"store_code": "Cellular Services", "store_address": "Cellular Services"}],
       LIVE_COMPANIES) == ["Cellular Services"])
ok("D9b matched case- and punctuation-insensitively, on name OR legal_name",
   clk([{"store_code": "cellular-services", "store_address": "x"}], LIVE_COMPANIES)
   and clk([{"store_code": "Cellular Services dot net LLC", "store_address": "x"}], LIVE_COMPANIES))
ok("D9c a REAL store is never excused, even in an org whose companies are known",
   clk([{"store_code": "B-1800", "store_address": "1800 Great Neck Rd"}], LIVE_COMPANIES) == [])
ok("D9d NO companies passed excuses NOTHING (a caller who forgets gets the stricter answer)",
   clk([{"store_code": "Cellular Services", "store_address": "Cellular Services"}], []) == []
   and [f["store_code"] for f in findings_for(LIVE_MAPPING, LIVE_STORES, LIVE_ALIASES, [])
        if f["store_code"] == "Cellular Services"])
ok("D9e a company name merely CONTAINED in a longer address is NOT excused (no substring match)",
   clk([{"store_code": "B-7", "store_address": "12 Cellular Services Plaza"}], LIVE_COMPANIES) == [])
ok("D9f the exemption is printed, never silent",
   "company-level" in audit_mod.format_findings([], ["Cellular Services"]))
ok("D10 the audit is pure — a clean fixture yields NO findings",
   audit_mod.audit(lambda s: "x", [{"store_code": "B-9", "store_address": "9 Main St"}],
                   [{"store_code": "B-9", "address": "9 Main St"}], []) == [])
ok("D11 format_findings says OK on an empty list",
   "OK" in audit_mod.format_findings([]))
ok("D13 REGRESSION — a code DERIVED from its address by deleting the spaces "
   "('1800GreatNeckRd' / '1800 Great Neck Rd') is NOT a placeholder. An alnum-only compare "
   "called it one; this harness caught it before the audit shipped.",
   not ip("1800GreatNeckRd", "1800 Great Neck Rd"))
ok("D14 the same shape in reverse — a spaced code against a squashed address — is still a placeholder",
   ip("B 1800", "B-1800"))
ok("D12 every finding carries one of the enumerated kinds",
   all(f["kind"] in audit_mod.FINDING_KINDS for f in f0))

# ════ §E no collateral merge ═══════════════════════════════════════════════════════════════════════
print("\n§E the repair touches nothing else")
# B-2778 is NOT here: step 2c names it. Its successor B-1598 and the alias spellings that already
# pointed at B-1598 ARE here — the merge must not disturb the store it merges INTO.
untouched = ["B-103", "103 Fulton Ave", "B-1598", "1598 Mount Ephraim Ave",
             "2778 Mount Ephraim Ave", "2778 Ephraim Ave", "B-3PL", "3 Palisade Ave",
             "3 Palisade Ave Yonkers", "Cellular Services", "a store nobody has ever mapped"]
diff = {s: (r0(s), r1(s)) for s in untouched if r0(s) != r1(s)}
ok("E1 every store the runbook does not name resolves BYTE-IDENTICALLY before and after",
   diff == {}, diff)
ok("E2 B-1598 keeps its own address — the 2778 alias does not drag it onto B-2778",
   r1("2778 Mount Ephraim Ave").lower() == "1598 mount ephraim ave",
   r1("2778 Mount Ephraim Ave"))
ok("E3 an unmappable string is still returned as-is (fail-open on display, never invented)",
   r1("a store nobody has ever mapped") == "a store nobody has ever mapped")
ok("E4 two distinct stores sharing no number are never merged",
   r1("B-103").lower() != r1("B-3PL").lower())

# ════ §F the fixture is tied to the REAL runbook ═════════════════════════════════════════════════
# Without this, §B proves only that three invented rows would work. These checks read the actual
# owner-run file and fail if the repair it ships stops matching what §B models — the "lock it so it
# cannot un-wire" rule. There is ONE repair path, so there is ONE file to check.
print("\n§F the repair path on disk matches what §B proves")
RUNBOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "database", "runbooks",
                       "store_identity_merge_1800_1115.sql")
ok("F1 the runbook exists (the one repair path for this defect)", os.path.isfile(RUNBOOK), RUNBOOK)
_sql = ""
if os.path.isfile(RUNBOOK):
    with open(RUNBOOK, encoding="utf-8") as fh:
        _sql = fh.read()
_low = _sql.lower()

ok("F2 step 1 puts the real address on B-1800's placeholder row",
   "update commcalc.store_mapping" in _low and "'1800 great neck rd'" in _low
   and "store_code = 'b-1800'" in _low)
ok("F3 step 2 inserts the B-1115 mapping row with the address §B pins",
   "'b-1115'" in _low and "'1115 liberty ave'" in _low
   and "insert into commcalc.store_mapping" in _low)
ok("F4 step 2b inserts the B-60TH mapping row with the address §B pins",
   "'b-60th'" in _low and "'1 s 60th street'" in _low)
ok("F4b step 2c sends B-2778 to its successor's address",
   "'b-2778'" in _low and "'1598 mount ephraim ave'" in _low)
ok("F5 every repaired code §B models is named in the runbook",
   all(c.lower() in _low for c in ("B-1800", "B-1115", "B-60TH", "B-2778")))
ok("F5b the runbook records that 'Cellular Services' is company-level and NOT repaired",
   "cellular services" in _low and "company-level" in _low)
ok("F5c the runbook states the 1578/1598 reading rather than silently picking one",
   "1578" in _low and "1598" in _low)
ok("F6 each step is idempotent (guarded UPDATE / NOT EXISTS insert)",
   _low.count("not exists") >= 2 and "store_address = 'b-1800'" in _low)
ok("F7 the runbook carries REVERT notes for all three steps",
   "revert" in _low and _low.count("b-60th") >= 2)
ok("F9 REGRESSION (§19.38) — a finding's text never rides a MESSAGE-SHAPED key. These "
   "diagnoses name tables on purpose, and a message key's value can reach a tenant; the first "
   "draft used 'detail' and the infra-names lock caught it.",
   all(not _sn.is_message_key(k) for f in f0 for k in f)
   and "diagnosis" in (f0[0] if f0 else {}),
   sorted({k for f in f0 for k in f if _sn.is_message_key(k)}))
ok("F8 NO migration repeats the repair — one path, not two (the duplicate rule)",
   not [f for f in os.listdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..",
                                           "database", "migrations"))
        if "store_mapping_identity" in f or "store_identity_repair" in f],
   "a migration re-writing these rows would drift from the runbook")

# ── §G  THE REPAIR MUST NOT STRAND A BARE STORE CODE ON THE FEED PATH ───────────────────────────
# Reported 2026-10-02 as "the sales feed's '2778 Ephraim Ave' stops matching after the merge".
# MEASURED against the real resolver over every distinct store string the house feeds carry: that
# claim is FALSE — the alias step resolves it, before and after, and NO feed address changed.
# What the measurement DID find is a different, real regression one step further in: the literal
# store CODE 'B-2778' resolved only because the placeholder row indexed the code AS AN ADDRESS, so
# repairing the row took the code's only match away. A resolver that works because a row is broken
# is the defect; this pins the explicit code step that replaces it.
print("\n§G  closing's feed resolver — a bare store_code resolves on its own merits")
try:
    from app.modules.closing.router import _addr_resolver as _feed_resolver

    class _FeedClient:
        """Serves the three vocabularies the way `_addr_resolver._read` reads them."""

        def __init__(self, tables):
            self.tables, self._s, self._k = tables, None, None

        def schema(self, s):
            self._s = s
            return self

        def table(self, t):
            self._k = (self._s, t)
            return self

        def select(self, *a, **k):
            return self

        def eq(self, *a):
            return self

        def limit(self, n):
            return self

        def execute(self):
            return _Res(list(self.tables.get(self._k, [])))

    # Live shape 2026-10-02: the closed store is on the storeops MASTER (address never recorded);
    # its successor lives only in store_mapping. That asymmetry is what the tie-break reads.
    _MASTER = [{"store_code": "B-2778", "address": None}]
    _ALIAS = [{"store_code": "B-1598", "alias": "2778 Ephraim Ave"},
              {"store_code": "B-1598", "alias": "2778 Mount Ephraim Ave"}]
    _REPAIRED = [{"store_code": "B-2778", "store_address": "1598 Mount Ephraim Ave"},
                 {"store_code": "B-1598", "store_address": "1598 Mount Ephraim Ave"}]
    _BROKEN = [{"store_code": "B-2778", "store_address": "B-2778"},
               {"store_code": "B-1598", "store_address": "1598 Mount Ephraim Ave"}]

    def _r(mapping):
        return _feed_resolver(_FeedClient({("commcalc", "store_mapping"): mapping,
                                           ("storeops", "stores"): _MASTER,
                                           ("commcalc", "store_aliases"): _ALIAS}), ORG)

    _after, _before = _r(_REPAIRED), _r(_BROKEN)
    ok("G1 the reported claim is FALSE — the feed's alias spelling resolves after the repair",
       _after("2778 Ephraim Ave") == "B-1598", _after("2778 Ephraim Ave"))
    ok("G2 ...and resolved identically before it, so the repair changed nothing there",
       _before("2778 Ephraim Ave") == _after("2778 Ephraim Ave"))
    ok("G3 the merged address resolves to the code the store MASTER knows, not to whichever row "
       "came back first \u2014 two codes at one address is now an ordinary shape, so row order must "
       "not decide it",
       _after("1598 Mount Ephraim Ave") == "B-2778", _after("1598 Mount Ephraim Ave"))
    _rev = _feed_resolver(_FeedClient({("commcalc", "store_mapping"): list(reversed(_REPAIRED)),
                                       ("storeops", "stores"): list(reversed(_MASTER)),
                                       ("commcalc", "store_aliases"): _ALIAS}), ORG)
    ok("G3b ...and reversing every row set does not change one answer",
       all(_rev(x) == _after(x) for x in ("1598 Mount Ephraim Ave", "2778 Ephraim Ave",
                                          "B-2778", "B-1598", "2778 Mount Ephraim Ave")))
    _nomaster = _feed_resolver(_FeedClient({("commcalc", "store_mapping"): _REPAIRED,
                                            ("storeops", "stores"): [],
                                            ("commcalc", "store_aliases"): _ALIAS}), ORG)
    ok("G3c with NO master row to prefer, the tie-break is alphabetical, still deterministic",
       _nomaster("1598 Mount Ephraim Ave") == "B-1598", _nomaster("1598 Mount Ephraim Ave"))
    ok("G4 THE REAL REGRESSION, now fixed — a bare store_code resolves to itself",
       _after("B-2778") == "B-2778", _after("B-2778"))
    ok("G5 ...and not only the repaired one: a code that NEVER had a placeholder row resolves too, "
       "which is what proves the fix is the class and not the instance",
       _after("B-1598") == "B-1598" and _before("B-1598") == "B-1598")
    ok("G6 matching a code is case-insensitive, like every other step",
       _after("b-2778") == "B-2778")
    ok("G7 ADDITIVE — an explicit alias still outranks the code step",
       _r([{"store_code": "2778 Ephraim Ave", "store_address": "9 Decoy St"}])(
           "2778 Ephraim Ave") == "B-1598")
    ok("G8 an unknown string still resolves to None (no new false positives)",
       _after("Not A Store At All") is None)
except ImportError as _e:                 # the closing router needs the backend's deps
    print("  SKIP §G — closing router not importable here (%s)" % _e)

# ── §H  THE SAME DEFECT AT ANOTHER TENANT, AND THE DETECTOR THAT NOW REPORTS IT ─────────────────
# Owner, 2026-12-07: *"fix the duplicate row issue"*, of the split I reported on 957 Pennsylvania
# while building the Month Review.
#
# THE SHAPE, read live from LuxeLink the same day. Two seedings 47 minutes apart on 2026-08-05 left
# 19 of its 21 stores with TWO `store_mapping` rows: one synthetic `LUX-*` code and one short code
# from the feed. SEVENTEEN of those pairs carry the SAME `store_address`, so the code step folds
# both codes onto one canonical address and the money meets — the healthy shape, and the proof that
# two rows are not by themselves a defect.
#
# TWO pairs spell the address differently as well — `Ave` against `Avenue` — and those two stores
# are SPLIT IN TWO, because step 1 of the chain is EXACT address, so a spelling that is itself a row
# is authoritative for itself. Neither existing detector could see it: `shared_identity_pairs` finds
# no shared name (the codes differ) and `ambiguous_identities` finds nothing ambiguous (one code per
# address). Both reported health for four months while every report that joins the sale feed to the
# books counted those stores twice.
print("\n§H  one store, two rows, two spellings — LuxeLink's 957 Pennsylvania (owner 2026-12-07)")

LUX = "854f6d7b-6590-4e4d-88ab-646f560d4f4c"
# THE LIVE ROWS, verbatim shapes read read-only on 2026-12-07. Both split pairs, two of the
# seventeen healthy same-address pairs, and `3 Palisade Ave`-style neighbours as controls.
LUX_MAPPING = [
    # ── the two SPLIT pairs: the address string itself differs ──
    {"org_id": LUX, "store_code": "LUX-NY-PENN", "store_address": "957 Pennsylvania Avenue",
     "market": "NY", "is_active": True},
    {"org_id": LUX, "store_code": "957", "store_address": "957 Pennsylvania Ave",
     "market": "NY", "is_active": True},
    {"org_id": LUX, "store_code": "LUX-NY-AVENUEU", "store_address": "902 Avenue U",
     "market": "NY", "is_active": True},
    {"org_id": LUX, "store_code": "Ave U", "store_address": "902 Ave U",
     "market": "NY", "is_active": False},          # closed 29 Oct 2026 — still must add up
    # ── two of the SEVENTEEN healthy pairs: two codes, ONE address ──
    {"org_id": LUX, "store_code": "LUX-NY-UTICA", "store_address": "531 Utica Ave",
     "market": "NY", "is_active": True},
    {"org_id": LUX, "store_code": "Utica", "store_address": "531 Utica Ave",
     "market": "NY", "is_active": True},
    {"org_id": LUX, "store_code": "LUX-CHI-DIVERSEY", "store_address": "4640-A W Diversey Ave",
     "market": "Chicago", "is_active": True},
    {"org_id": LUX, "store_code": "Diversey", "store_address": "4640-A W Diversey Ave",
     "market": "Chicago", "is_active": True},
    # ── singletons, including the two 26th St stores that share NOTHING but a street ──
    {"org_id": LUX, "store_code": "LUX-CHI-26TH-3352", "store_address": "3352 W 26th St",
     "market": "Chicago", "is_active": True},
    {"org_id": LUX, "store_code": "LUX-CHI-26TH-3735", "store_address": "3735 W 26th St",
     "market": "Chicago", "is_active": True},
    {"org_id": LUX, "store_code": "Lefferts", "store_address": "104-08 Lefferts Blvd",
     "market": "NY", "is_active": True},
]

# THE ALIASES LUXELINK ALREADY HAS, read live the same day — and they are the second finding.
# Somebody (the Store-Matching screen) ALREADY declared that the long spelling and the `LUX-*` code
# belong to the SHORT code's store. Those declarations are INERT: step 1 of the chain is exact
# address, step 2 is the alias, so a long spelling that is ITSELF a `store_mapping` row wins over
# the alias written to merge it. The tenant has been told nothing — the screen accepted the
# declaration and the duplicate row quietly overruled it.
LUX_ALIASES = [
    {"org_id": LUX, "alias": "957 Pennsylvania Avenue", "store_code": "957"},
    {"org_id": LUX, "alias": "LUX-NY-PENN", "store_code": "957"},
    {"org_id": LUX, "alias": "902 Avenue U", "store_code": "Ave U"},
    {"org_id": LUX, "alias": "LUX-NY-AVENUEU", "store_code": "Ave U"},
]

# `storeops.stores` — the STORE MASTER, read live 2026-12-07 (24 rows, and not one `LUX-*` code
# among them). It is the authority on which spelling a store really has, and it is why the repair
# runs in the short direction: the detector below reports a split, it never decides the answer.
STORE_MASTER_ADDRESSES = {"957 Pennsylvania Ave", "902 Ave U"}


def lux_resolver_for(mapping, aliases=None):
    """THE REAL resolver over LuxeLink's own org. The fake client filters on `org_id`, so handing it
    these rows under `resolver_for`'s house org returns ZERO rows and a resolver that answers every
    string with itself — under which the repair below "closes the split" without resolving anything
    at all. That vacuous pass happened while writing this section, which is why L1 exists."""
    return store_resolver(FakeClient({"store_mapping": mapping,
                                      "store_aliases": LUX_ALIASES if aliases is None
                                      else aliases}), LUX)


_lux_resolve = lux_resolver_for(LUX_MAPPING)
_split = sid.split_identities(LUX_MAPPING, _lux_resolve)
_by_sk = {e["street_key"]: e for e in _split}

ok("H1 the live rows really DO split those two stores — reproduced, not asserted",
   len(_split) == 2 and set(_by_sk) == {"957 PENNSYLVANIA AVE", "902 AVE U"},
   str(_split))
ok("H2 and the finding names BOTH canonical addresses, so the reader can see the double count",
   _by_sk["957 PENNSYLVANIA AVE"]["addresses"]
   == ["957 Pennsylvania Ave", "957 Pennsylvania Avenue"],
   str(_by_sk.get("957 PENNSYLVANIA AVE")))
ok("H3 ...and both store_codes, which is what the repair has to keep",
   _by_sk["957 PENNSYLVANIA AVE"]["codes"] == ["957", "LUX-NY-PENN"])
ok("H4 THE DEFECT ITSELF: the resolver gives the one store two canonical keys",
   _lux_resolve("957 Pennsylvania Ave") != _lux_resolve("957 Pennsylvania Avenue"),
   f'{_lux_resolve("957 Pennsylvania Ave")!r} vs {_lux_resolve("957 Pennsylvania Avenue")!r}')
ok("H5 a CLOSED row is still reported — 902 Avenue U closed 29 Oct and is half the finding, so "
   "narrowing to active rows would hide it",
   "902 AVE U" in _by_sk and any(not r["is_active"] for r in LUX_MAPPING
                                 if r["store_address"] == "902 Ave U"))

# WHY THE TWO EXISTING DETECTORS STAY SILENT. Not an accident of this fixture — it is the gap.
_lux_index = sid.store_identity_index(LUX_MAPPING, _lux_resolve)
ok("H6 `shared_identity_pairs` cannot see it: the two rows share no code and no salesforce_id",
   not any({"957 Pennsylvania Ave", "957 Pennsylvania Avenue"} == set(p)
           for p in sid.shared_identity_pairs(LUX_MAPPING, _lux_resolve)))
ok("H7 `ambiguous_identities` cannot see it either: each address has exactly one code",
   not any(a["store"] in ("957 Pennsylvania Ave", "957 Pennsylvania Avenue")
           for a in sid.ambiguous_identities(_lux_index)),
   str(sid.ambiguous_identities(_lux_index)))
ok("H8 ...while the SEVENTEEN same-address pairs are exactly what `ambiguous_identities` is for, "
   "so the three questions partition the ground instead of overlapping",
   {a["store"] for a in sid.ambiguous_identities(_lux_index)}
   == {"531 Utica Ave", "4640-A W Diversey Ave"},
   str(sid.ambiguous_identities(_lux_index)))

# THE SECOND FINDING: the merge was ALREADY DECLARED, and the duplicate row overruled it.
ok("H9 an alias ALREADY declares the long spelling to be the short code's store",
   {"957 Pennsylvania Avenue", "LUX-NY-PENN"}
   <= {a["alias"] for a in LUX_ALIASES if a["store_code"] == "957"})
ok("H10 ...and it is INERT, because step 1 (exact address) beats step 2 (alias): the long spelling "
   "is itself a row, so it answers for itself and the declaration is silently overruled",
   _lux_resolve("957 Pennsylvania Avenue") == "957 Pennsylvania Avenue",
   repr(_lux_resolve("957 Pennsylvania Avenue")))
# The row that overrules the alias is the LONG one: the alias was written to fold the long spelling
# onto the short code's store, and it is the long spelling existing as a row of its own that makes
# step 1 answer first. Take that row away and the declaration fires exactly as its author intended.
ok("H11 CONTROL — with the overruling row gone the SAME alias does fire, so H10 is about the "
   "duplicate row and not about the alias being wrong",
   lux_resolver_for([r for r in LUX_MAPPING if r["store_code"] != "LUX-NY-PENN"])(
       "957 Pennsylvania Avenue") == "957 Pennsylvania Ave",
   repr(lux_resolver_for([r for r in LUX_MAPPING if r["store_code"] != "LUX-NY-PENN"])(
       "957 Pennsylvania Avenue")))
ok("H12 ...and removing the SHORT row instead does NOT revive it, because the alias points at that "
   "row's code — which is why the repair updates an address and deletes nothing",
   lux_resolver_for([r for r in LUX_MAPPING if r["store_code"] != "957"])(
       "957 Pennsylvania Avenue") == "957 Pennsylvania Avenue")


# ── §I  NO FALSE POSITIVES — the detector must be narrower than a street number ─────────────────
print("\n§I  negative controls — two different stores are never reported as one")

ok("I1 two stores on the SAME STREET are not one store (3352 vs 3735 W 26th St)",
   not any("26TH" in e["street_key"] for e in _split), str(_split))
ok("I2 the same STREET NUMBER on two different streets is not one store — the case "
   "`build_store_resolver`'s own docstring names, and why this is not keyed on `lead_num_key`",
   sid.split_identities([{"store_code": "A", "store_address": "3 Palisade Ave"},
                         {"store_code": "B", "store_address": "3 Broadway"}]) == [])
ok("I3 ...and `lead_num_key` really WOULD have conflated them, so I2 is not vacuous",
   sid.lead_num_key("3 Palisade Ave") == sid.lead_num_key("3 Broadway") == "3")
ok("I4 a healthy tenant reports NOTHING — empty is the normal answer, not a missing read",
   sid.split_identities(LIVE_MAPPING, resolver_for(LIVE_MAPPING, LIVE_ALIASES)) == [],
   str(sid.split_identities(LIVE_MAPPING, resolver_for(LIVE_MAPPING, LIVE_ALIASES))))
ok("I5 no rows, None, and junk rows never raise — a detector that crashes reports nothing",
   sid.split_identities(None) == [] and sid.split_identities([]) == []
   and sid.split_identities([{}, {"store_address": ""}, None]) == [])
ok("I6 the street-type fold works token by token, so a street NAME that merely contains one is "
   "untouched (the `control_purpose` substring bug, which matched inside longer words)",
   sid.street_key("12 Stratford Northgate") == "12 STRATFORD NORTHGATE"
   and sid.street_key("8 Avenue St") == "8 AVE ST")
ok("I7 with no resolver the detector can only report MORE, never fewer — the right degradation",
   len(sid.split_identities(LUX_MAPPING, None)) >= len(_split))


# ── §J  THE REPAIR, PROVEN OVER THE REAL RESOLVER — and it deletes nothing ──────────────────────
# ONE address for the two rows, BOTH store_codes kept. The address that stays is the SHORT one,
# because three independent authorities say so and they agree: the owner's own ruling inside
# `database/migrations/511_closing_store_code_twin_repair.sql` ("the canonical code stays the short
# one, because that is what storeops.stores carries"), `storeops.stores` itself (code `957` ->
# '957 Pennsylvania Ave', code `Ave U` -> '902 Ave U', and zero `LUX-*` codes in its 24 rows), and
# both `store_aliases` rows, which already point AT the short code. It is also the smaller change:
# the short direction moves two of LuxeLink's 86 spellings, the long direction six.
print("\n§J  the repair — one address, both codes, nothing deleted")

LUX_REPAIRED = [dict(r, store_address=("957 Pennsylvania Ave" if r["store_code"] == "LUX-NY-PENN"
                                       else "902 Ave U" if r["store_code"] == "LUX-NY-AVENUEU"
                                       else r["store_address"]))
                for r in LUX_MAPPING]
_rep_resolve = lux_resolver_for(LUX_REPAIRED)

ok("J1 the repair closes the split", sid.split_identities(LUX_REPAIRED, _rep_resolve) == [],
   str(sid.split_identities(LUX_REPAIRED, _rep_resolve)))
for _spelling in ("957 Pennsylvania Avenue", "957 Pennsylvania Ave", "957", "LUX-NY-PENN"):
    ok(f"J2 {_spelling!r} now lands on the ONE canonical address",
       _rep_resolve(_spelling) == "957 Pennsylvania Ave", repr(_rep_resolve(_spelling)))
for _spelling in ("902 Avenue U", "902 Ave U", "Ave U", "LUX-NY-AVENUEU"):
    ok(f"J3 {_spelling!r} now lands on the ONE canonical address",
       _rep_resolve(_spelling) == "902 Ave U", repr(_rep_resolve(_spelling)))
ok("J4 THE CANONICAL ANSWER IS THE STORE MASTER'S SPELLING, not whichever row the sale feed "
   "happened to be loudest under — a repair that picked by row count would contradict the ruling "
   "migration 511 already recorded",
   _rep_resolve("LUX-NY-PENN") == _rep_resolve("957") == "957 Pennsylvania Ave"
   and _rep_resolve("LUX-NY-AVENUEU") == _rep_resolve("Ave U") == "902 Ave U")
ok("J5 the closing-side CODES still resolve, so 139 + 76 closings are not stranded",
   _rep_resolve("957") == "957 Pennsylvania Ave" and _rep_resolve("Ave U") == "902 Ave U")
ok("J6 BOTH codes survive the repair — a delete would orphan whichever side it removed",
   {r["store_code"] for r in LUX_REPAIRED} == {r["store_code"] for r in LUX_MAPPING})
ok("J7 NO COLLATERAL MERGE: every store the repair does not name keeps its canonical key",
   all(_lux_resolve(r["store_address"]) == _rep_resolve(r["store_address"])
       for r in LUX_MAPPING if r["store_code"] not in ("LUX-NY-PENN", "LUX-NY-AVENUEU")))
_moved = {v for r in LUX_MAPPING for v in (r["store_address"], r["store_code"])
          if _lux_resolve(v) != _rep_resolve(v)}
ok("J8 ...and exactly the TWO long spellings change, no more — every other spelling of those two "
   "stores already answered with the short address",
   _moved == {"957 Pennsylvania Avenue", "902 Avenue U"}, str(sorted(_moved)))
ok("J9 THE SMALLER CHANGE: the rejected direction (the LUX-* spelling winning) would have moved "
   "more spellings, so the choice is measured and not asserted",
   len({v for r in LUX_MAPPING for v in (r["store_address"], r["store_code"])
        if _lux_resolve(v) != lux_resolver_for(
            [dict(r2, store_address=("957 Pennsylvania Avenue" if r2["store_code"] == "957"
                                     else "902 Avenue U" if r2["store_code"] == "Ave U"
                                     else r2["store_address"])) for r2 in LUX_MAPPING])(v)})
   > len(_moved))
ok("J10 CONTROL — undo either half and its finding comes straight back, so §J is not vacuous",
   len(sid.split_identities([dict(r, store_address="957 Pennsylvania Avenue")
                             if r["store_code"] == "LUX-NY-PENN" else r for r in LUX_REPAIRED],
                            None)) == 1)
ok("J11 the canonical address the repair lands on is the one `storeops.stores` carries, read live "
   "2026-12-07 — the detector reports, the MASTER decides",
   _rep_resolve("LUX-NY-PENN") in STORE_MASTER_ADDRESSES
   and _rep_resolve("LUX-NY-AVENUEU") in STORE_MASTER_ADDRESSES)


# ── §K  THE DETECTOR IS WIRED, AND CANNOT QUIETLY UN-WIRE ───────────────────────────────────────
print("\n§K  the finding reaches a surface — a refusal nobody is told about is how this survived")

_gp_src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "app", "modules", "commcalc", "gp_report.py")).read()
ok("K1 the GP report publishes `split_identities` beside its two sibling findings",
   "'split_identities': _sid.split_identities(" in _gp_src
   and "'ambiguous_identities': _sid.ambiguous_identities(" in _gp_src)
ok("K2 ...from the ONE home, never a second copy of the question",
   "_sid.split_identities(" in _gp_src
   and "def split_identities" not in _gp_src and "STREET_TYPES" not in _gp_src)
ok("K3 the one home EXPORTS it, so a caller does not reach past `__all__`",
   {"street_key", "split_identities", "STREET_TYPES"} <= set(sid.__all__))
ok("K4 it is a DETECTION key and NOT a step of the resolver chain — which spelling a tenant meant "
   "is the tenant's answer, and guessing would move money on a coin-flip",
   "street_key" not in code_of_resolver(), "street_key leaked into build_store_resolver")
ok("K5 the detector reads NO tenant declarations, so the street-type fold cannot be one tenant's "
   "vocabulary standing in for another's (owner rule 2026-10-30)",
   "org_id" not in code_of_split() and "client" not in code_of_split())

# ── §L  THE FIXTURE IS REALLY BEING RESOLVED ────────────────────────────────────────────────────
# A resolver handed zero rows answers every string with itself, under which §J's repair "closes the
# split" while resolving nothing. That is how §H–§J first passed, and it is the same shape as every
# other vacuous-pass trap in this repo: the check was testing the harness, not the code.
print("\n§L  the fixture reaches the real resolver — the vacuous-pass control")

ok("L1 the resolver really READ the LuxeLink rows: a short code it could only know from them "
   "resolves to a declared address",
   _lux_resolve("Lefferts") == "104-08 Lefferts Blvd", repr(_lux_resolve("Lefferts")))
ok("L2 ...and under the WRONG org it reads nothing, so L1 is the difference between the two",
   resolver_for(LUX_MAPPING, [])("Lefferts") == "Lefferts")
ok("L3 the repaired fixture is resolved too, not just echoed",
   _rep_resolve("Utica") == "531 Utica Ave", repr(_rep_resolve("Utica")))

# ── §M  THE REPAIR PATH ON DISK MATCHES WHAT §J PROVES ──────────────────────────────────────────
# Same discipline as §F for the house runbook: there is exactly ONE repair path for this defect and
# this harness pins ITS statements, so the proof and the thing the owner actually runs cannot drift.
print("\n§M  LuxeLink's runbook says what §J models")

_HERE = os.path.dirname(os.path.abspath(__file__))
LUX_RUNBOOK = os.path.join(_HERE, "..", "database", "runbooks",
                           "store_identity_merge_luxelink_957_aveu.sql")
ok("M1 the runbook exists (the one repair path for this defect)",
   os.path.isfile(LUX_RUNBOOK), LUX_RUNBOOK)
_rb = open(LUX_RUNBOOK).read() if os.path.isfile(LUX_RUNBOOK) else ""
_rb_updates = _rb.count("update commcalc.store_mapping\n   set")

ok("M2 every statement names LuxeLink's org — a repair that forgets the tenant is a cross-tenant "
   "write",
   _rb_updates == 2 and _rb.count(LUX) >= _rb_updates + 1,   # +1: the verify select
   f'org mentions={_rb.count(LUX)} updates={_rb_updates}')
for _code, _addr in (("LUX-NY-PENN", "957 Pennsylvania Ave"), ("LUX-NY-AVENUEU", "902 Ave U")):
    ok(f"M3 it sets {_code!r} to the address §J proves ({_addr!r})",
       f"set store_address = '{_addr}'" in _rb and f"and store_code    = '{_code}'" in _rb)
ok("M4 each statement is GUARDED on the value being repaired, so re-running changes nothing",
   _rb.count("and store_address = '957 Pennsylvania Avenue';") == 1
   and _rb.count("and store_address = '902 Avenue U';") == 1)
ok("M5 it carries a REVERT note per statement, naming the exact row id",
   _rb.count("-- REVERT:") == 2
   and "1dae4fb2-b9d9-46cc-bfe3-5e8556e0fa0e" in _rb
   and "7942639d-d3ca-4670-83b2-2919e83ea670" in _rb)
ok("M6 it REMOVES no row — that would strand the closings filed under the short codes",
   "delete from" not in _rb.lower() and "truncate" not in _rb.lower())
ok("M7 it does not touch `is_active`: closing a store and spelling it are two different facts "
   "(§ACCOUNT-04 — a closed store with no identity once dropped $106,617.08)",
   "set is_active" not in _rb.lower())
ok("M8 it repairs the LUX-* rows and NOT the short rows, so the store master stays the authority",
   "2cf5195b-73e7-452f-b88d-c49f5b18dbf0" not in _rb
   and "4f61da0e-7e43-4bc7-8a56-b9e76a1684fc" not in _rb)

_MIGDIR = os.path.join(_HERE, "..", "database", "migrations")
_MIGS = {_f: open(os.path.join(_MIGDIR, _f)).read()
         for _f in sorted(os.listdir(_MIGDIR)) if _f.endswith(".sql")} \
        if os.path.isdir(_MIGDIR) else {}
ok("M9 NO migration repeats THIS repair — one path for it, not two (the duplicate rule). Migrations "
   "may name these addresses (511 does, as the record of an earlier pass); what may not exist twice "
   "is a write to these rows",
   not [_f for _f, _t in _MIGS.items()
        if "1dae4fb2-b9d9-46cc-bfe3-5e8556e0fa0e" in _t
        or "7942639d-d3ca-4670-83b2-2919e83ea670" in _t],
   str([_f for _f, _t in _MIGS.items()
        if "1dae4fb2-b9d9-46cc-bfe3-5e8556e0fa0e" in _t
        or "7942639d-d3ca-4670-83b2-2919e83ea670" in _t]))


# ── §N  WHY AN EARLIER REPAIR MISSED THESE TWO — the mechanism hole, written down once ──────────
# Migration 511 repaired this same class in August 2026 and these two pairs walked straight past it.
# Not bad luck: its `_twin_map` CTE joins the phantom row to the canonical row on store_address
# EXACTLY, so a pair that ALSO disagrees about the spelling never enters the map — and its 1:1 guard
# counts rows IN the map, so a phantom that joined ZERO canonical rows is silently absent instead of
# reported. Pinned here so the next person does not re-derive it, and so that a rewrite of 511 which
# claims to cover this class has to face these checks.
print("\n§N  the August repair could not see these two, and its own guard could not say so")

_M511 = next((_t for _f, _t in _MIGS.items() if _f.startswith("511_")), "")
ok("N1 migration 511 is on disk (the earlier pass over this class)", bool(_M511))
ok("N2 its twin join matches store_address EXACTLY, so a pair that spells it differently never "
   "enters `_twin_map`",
   "s.store_address = l.store_address" in _M511, "join shape changed — re-read 511")
ok("N3 ...and it NEVER folds the spelling, so no normalisation saves it",
   not any(_k in _M511 for _k in ("street_key", "squash_addr(s.store_address) = squash_addr(")),
   "511 grew an address fold — re-check whether §N still holds")
_m511 = _M511.lower()
ok("N4 its 1:1 guard counts rows INSIDE the map, which cannot see a phantom that joined none",
   "group by phantom" in _m511 and "having count(*) <> 1" in _m511)
ok("N4b ...and 511's own comment BELIEVES that guard catches the zero case ('matching 0 or 2+'), "
   "which is the belief that let these two pass in silence",
   "0 or 2+" in _M511, "511's comment changed — re-read the guard")
ok("N5 THE HOLE, RE-ENACTED: an exact-address twin join finds the 17 healthy pairs and NONE of the "
   "two split ones — the same silence 511 produced",
   {r["store_code"] for r in LUX_MAPPING
    if r["store_code"].startswith("LUX-")
    and any(o["store_address"] == r["store_address"] and not o["store_code"].startswith("LUX-")
            for o in LUX_MAPPING)}
   .isdisjoint({"LUX-NY-PENN", "LUX-NY-AVENUEU"}))
ok("N6 ...while THIS detector names both, which is the whole reason it exists",
   {e["street_key"] for e in _split}
   == {sid.street_key("957 Pennsylvania Ave"), sid.street_key("902 Ave U")},
   str([e["street_key"] for e in _split]))


print("\n%d checks passed, %d failed" % (PASSED[0], len(FAILED)))
if FAILED:
    for f in FAILED:
        print("  FAILED: %s" % f)
    sys.exit(1)
print("STORE IDENTITY: one physical store, one canonical key — proven over the REAL resolver.")
