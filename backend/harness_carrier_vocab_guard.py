"""GUARD — carrier vocabulary must never cross sides in frontend page copy (owner 2026-09-04).

The owner's rule, verbatim intent: "the word total wireless cannot be on the boost side and the
word Boost cannot be on the total tenant." The durable mechanism is the mig-945/953 carrier label
preset system (report_col / report_banner / report_term scopes on commcalc.ui_label_override,
resolved by report_labels.py + frontend lib/report-labels.ts); nav-level features are gated by
NAV_CARRIERS in frontend/src/lib/rbac.ts (admin-overridable via caps['carrier:<href>']).

This static scan keeps NEW hardcoded carrier vocabulary out of rendered frontend copy:

  · It extracts DISPLAY segments per line (string literals + JSX text; comments stripped; pure
    identifier/path tokens skipped) from frontend/src/**/*.ts[x].
  · A Total-side term (VidaPay / T-CETRA / Total Wireless / MA Handset / MA Commission / MA Daily
    Tx / MA Tx / Total Access) or Boost-side term (Boost / VIP / ACIMA / PayGo / Dish / ePay /
    owed-to-VIP / Asset Ledger / Boost's ATU-MI wording) found in a display segment FAILS unless:
      (a) the file is a page whose href is carrier-gated in NAV_CARRIERS to that term's own side
          (a Boost-gated page may say Boost/VIP/ePay; a Total-gated page may say VidaPay/MA), or
      (b) the (file, side) pair is in the REVIEWED_EXCEPTIONS allowlist below — each entry is a
          deliberate decision with its reason (term-is-data config vocabularies, active-carrier
          lens-gated copy, data-conditional strings that only render on data of that carrier, the
          carrier-selection onboarding screen itself, other agents' surfaces).
  · POS VENDOR NAMES (owner 2026-09-20: "it should customize the message based on what POS is being
    used") are scanned by the SAME posture, one axis over. The vocabulary is DERIVED — never listed
    here — from the homes that declare a POS: the `report_term:*` / `pos_system` seeds in
    database/migrations (mig 953 'b2bsoft', mig 1004 'RQ'), the `commcalc.pos_profile` seed's
    pos_key + label (mig 200), and `report_kinds.HOUSE_KINDS[].applies_to_pos`. Each name yields its
    spellings (the code, the label's words, the brand stem: 'b2bsoft' / 'B2B Soft' / 'B2B'; 'RQ').
    A spelling in a DISPLAY segment of frontend/src/**, or as a BARE string literal in a page or
    component (the `term('pos_system', 'b2bsoft')` fallback that would print a vendor when the term
    is unresolved), FAILS unless the file is in POS_REVIEWED_EXCEPTIONS with its reason — and an entry
    whose file no longer carries a spelling FAILS as stale. Pages name the POS through
    lib/report-labels.ts usePosTerm() (the declared term, else the registry's neutral noun) and NEVER
    spell one. The backend payload modules that feed those pages (POS_BACKEND_COPY) are held to the
    same rule for whitespace-bearing string literals (report_labels.pos_term is their home), and the
    registry / intake / spine logic (POS_BACKEND_LOGIC) may not name a vendor at all — the check that
    #257's harness_report_kind_lock.py carried as its `pos_vendor` class, folded here so ONE lock
    owns this fact. Negative controls prove every rule can go red.

Adding a new carrier-branded string to shared copy → add a preset term (report_labels.LABELABLE_TERMS
+ a mig ≥953 seed) and render it via useReportLabels().term(), or gate the page in NAV_CARRIERS —
never extend REVIEWED_EXCEPTIONS as a shortcut. A sentence that names the POS → usePosTerm().pos.

  python3 backend/harness_carrier_vocab_guard.py
  python3 backend/harness_carrier_vocab_guard.py --print-pos-vocab   # the derived spellings, as JSON
"""
import html
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FE = os.path.join(ROOT, "frontend", "src")
RBAC = os.path.join(FE, "lib", "rbac.ts")
MIGRATIONS = os.path.join(ROOT, "database", "migrations")
BE = os.path.join(ROOT, "backend", "app", "modules")
sys.path.insert(0, os.path.join(ROOT, "backend"))

import harnesslib as _hl   # noqa: E402 — THE one home for "the strings of a Python source" (§CORE-32)

TOTAL_TERMS = re.compile(
    r"vidapay|t-?cetra|tettra|total\s+wireless|ma\s+handset|ma\s+commission|ma\s+daily\s+tx"
    r"|ma\s+tx\b|ma\s+fulfillment|total\s+access\b", re.I)
BOOST_TERMS = re.compile(
    r"\bboost\b|vip\s+wireless|\bvip\b|\bacima\b|\bpay-?go\b|\bdish\b|owed[ -]to[ -]vip"
    r"|asset\s+ledger|\bepay\b", re.I)

# ── REVIEWED EXCEPTIONS — (relative file path) -> {side or 'both': reason}. Every entry is a
#    decision from the 2026-09-04 sweep; do not add entries without the same review.
REVIEWED_EXCEPTIONS = {
    # The carrier-selection onboarding screen itself — the term IS the choice being offered.
    "components/CarrierPicker.tsx": {"both": "carrier-selection screen; carrier names are the data"},
    # Mechanism code: the lens/gate helpers must name carriers to normalize/scrub them.
    "lib/rbac.ts": {"both": "carrier lens/gate mechanism + nav registry (labels below are NAV_CARRIERS-gated at render)"},
    "lib/carrier-scope.ts": {"both": "the vocabulary-scrub mechanism itself"},
    "lib/auth-context.tsx": {"both": "active-carrier lens state (code values, not copy)"},
    "lib/report-labels.ts": {"both": "the preset-resolution mechanism"},
    # Config vocabularies where the term is data (processor ids, POS pick-lists, tender keys).
    "app/(platform)/commcalc/email-imports/page.tsx": {
        "both": "processor-id registry page: ids/how-tos render only for processors the tenant configured"},
    "app/(platform)/commcalc/connectors/page.tsx": {"both": "connector source-kind ids (data)"},
    "app/(platform)/pos/activations/page.tsx": {"both": "generic POS carrier pick-list (data)"},
    "app/(platform)/pos/customers/page.tsx": {"both": "generic POS carrier pick-list (data)"},
    "app/(platform)/pos/import/page.tsx": {"both": "generic POS business-type vocabulary (data)"},
    "app/(platform)/pos/vendors/page.tsx": {"both": "generic POS business-type vocabulary (data)"},
    "app/(platform)/pos/onboarding/page.tsx": {"boost": "POS onboarding names the consignment ledger option (data)"},
    # Active-carrier-lens-gated copy (renders only under the matching lens/mode) — verified in-file.
    "app/(platform)/commcalc/sales-report/page.tsx": {"boost": "showBoost = single-carrier boost lens gate"},
    "app/(platform)/commcalc/payout-plans/page.tsx": {"boost": "carrier-mode/lens-gated engine copy"},
    "app/(platform)/commcalc/reports/page.tsx": {"boost": "boost-engine table rendered only in carrierMode boost"},
    "app/(platform)/commcalc/daily-commission/page.tsx": {"boost": "mode==='boost' branch only"},
    "app/(platform)/commcalc/whatif/page.tsx": {
        "both": "engine/source-conditional labels (boost engine vs MA-source months of the selected carrier)"},
    "app/(platform)/commcalc/atu-opportunity/page.tsx": {"both": "per-carrier param labels lens-filtered in-file"},
    "app/(platform)/commcalc/commission-legs/page.tsx": {"both": "lens-gated empty-state + source names of loaded feeds"},
    "app/(platform)/commcalc/management-incentive/page.tsx": {"total": "carrier-named presets lens-hidden in-file"},
    "app/(platform)/commcalc/upload/page.tsx": {"both": "tiles registry-gated (report-kind registry, §30.9) + tileVisible-filtered in-file"},
    "app/(platform)/commcalc/_lib/uploadRoutes.ts": {
        "both": "upload ROUTE metadata keyed by route key; a route renders only when the tenant's report-kind registry names it (carrier scope is registry data, §30.9)"},
    "app/(platform)/commcalc/upload/wizard/page.tsx": {
        "boost": "FALLBACK_STEPS legacy boost defaults; connector-driven path is data-scoped"},
    # Data-conditional copy: the string renders only alongside that carrier's own data rows.
    "app/(platform)/commcalc/discrepancy/page.tsx": {"boost": "bounty-code glossary keyed to boost rows"},
    "app/(platform)/commcalc/commission-discrepancy/page.tsx": {"boost": "source values of loaded engines (data)"},
    "app/(platform)/commcalc/commission-ledger/page.tsx": {"boost": "source picker values (data)"},
    "app/(platform)/commcalc/device-history/DeviceHistoryLookup.tsx": {"boost": "PayGo row shown only when field present"},
    "app/(platform)/commcalc/device-history/deviceHistoryExport.ts": {
        "both": "MA sheet / PayGo rows exported only when that data exists"},
    "app/(platform)/commcalc/device-cost-recon/page.tsx": {"boost": "VIP caveat renders only with vip evidence rows"},
    "app/(platform)/commcalc/imei-rebates/page.tsx": {"boost": "feed options derived from loaded sources (data)"},
    "app/(platform)/components/EmployeeWidgets.impl.tsx": {"boost": "optional comp component, hidden when 0"},
    "components/EmployeeWidgets.impl.tsx": {"boost": "optional comp component, hidden when 0"},
    "app/(platform)/commcalc/gp/page.tsx": {"total": "MA-source caption only when source is MA"},
    "app/(platform)/commcalc/_lib/commissionExport.ts": {"boost": "boost-engine export builder (mode-gated rows)"},
    "app/(platform)/commcalc/commission-plans/page.tsx": {
        "boost": "tender examples are data values; engine wording is showBoost lens-gated"},
    "app/(platform)/commcalc/mapping/page.tsx": {"total": "cards filtered by carrierOKActive in-file"},
    "app/(platform)/commcalc/asset/_shared/NoLedgerData.tsx": {
        "boost": "shared empty-state rendered only by NAV-gated boost asset pages"},
    "app/(platform)/commcalc/commission-category-map/page.tsx": {"total": "page NAV-gated to total (mapping hub filtered)"},
    # Closing/ops surfaces now rendering via report_term presets (ep/fin) — remaining matches are
    # identifiers-in-strings and DM wording pending the owner's closing-vocabulary preview.
    "components/ClosingSubmitForm.tsx": {"boost": "labels wired to term(); custom-tender keys are data"},
    "components/DailyClosingVerify.tsx": {"boost": "labels wired to term(); remaining matches are field ids"},
    "app/(platform)/closing/_lib/SubmissionsTable.tsx": {"boost": "labels wired to term()"},
    "app/(platform)/closing/page.tsx": {"boost": "labels wired to term()"},
    # Other agents' surfaces (listed for their owners; not this agent's turf to reword).
    "app/(platform)/storeops/employees/page.tsx": {"boost": "payroll-workforce agent's surface (epay_login fields)"},
    "app/(platform)/storeops/schedule/page.tsx": {"boost": "payroll-workforce agent's surface"},
    "app/(platform)/admin/roles/page.tsx": {"boost": "module key labels (data)"},
    "app/(platform)/admin/labels/page.tsx": {"both": "the label-editor itself documents example labels"},
}

# ══ POS VENDOR VOCABULARY — derived from the seeds, never listed ═══════════════════════════════════
_TERM_SEED = re.compile(r"'report_term:[a-z0-9_-]+'\s*,\s*'pos_system'\s*,\s*'([^']+)'", re.I)
_PROFILE_SEED = re.compile(r"commcalc\.pos_profile\s*\([^)]*\)\s*VALUES\s*\(\s*\w+\s*,\s*'([^']+)'\s*,\s*'([^']+)'", re.I)
_GENERIC_WORDS = {"standard", "default", "pos", "system", "the", "and"}


def pos_vocabulary():
    """{spelling: origin} for every POS vendor name the seeds declare, in every spelling it is written.
    Origins: report_term seed (mig 953/1004), pos_profile seed (mig 200), report_kinds.HOUSE_KINDS."""
    names = {}
    for f in sorted(os.listdir(MIGRATIONS)):
        if not f.endswith(".sql"):
            continue
        src = open(os.path.join(MIGRATIONS, f), encoding="utf-8").read()
        for v in _TERM_SEED.findall(src):
            names.setdefault(v.strip(), f + " report_term pos_system")
        for key, label in _PROFILE_SEED.findall(src):
            names.setdefault(key.strip(), f + " pos_profile.pos_key")
            names.setdefault(label.strip(), f + " pos_profile.label")
    try:
        from app.modules.commcalc import report_kinds as _rk
        for r in _rk.HOUSE_KINDS:
            for c in r.get("applies_to_pos") or []:
                names.setdefault(str(c).strip(), "report_kinds.HOUSE_KINDS applies_to_pos")
    except Exception as e:      # pragma: no cover
        print("WARN could not read report_kinds.HOUSE_KINDS:", e)
    try:                        # the connector registry's POS scopes (mig 1014) — the same codes, one axis over
        from app.modules.commcalc import connector_registry as _cr
        for r in _cr.HOUSE_CONNECTORS:
            for c in r.get("applies_to_pos") or []:
                names.setdefault(str(c).strip(), "connector_registry.HOUSE_CONNECTORS applies_to_pos")
    except Exception as e:      # pragma: no cover
        print("WARN could not read connector_registry.HOUSE_CONNECTORS:", e)
    spellings = {}
    for name, origin in names.items():
        base = re.sub(r"\(.*?\)", "", name).strip()             # 'B2B Soft (standard)' → 'B2B Soft'
        words = [w for w in re.split(r"[^A-Za-z0-9]+", base) if w]
        squashed = "".join(words).lower()                       # 'b2bsoft' / 'rq'
        if squashed and squashed not in _GENERIC_WORDS:
            spellings.setdefault(squashed, origin)
        if len(words) > 1:
            spellings.setdefault(" ".join(w.lower() for w in words), origin)   # 'b2b soft'
            stem = words[0].lower()                                             # the brand stem 'b2b'
            if len(stem) >= 2 and stem not in _GENERIC_WORDS:
                spellings.setdefault(stem, origin)
    return spellings


def pos_regex(spellings):
    """One case-insensitive pattern over every spelling, whole-word; a space in a spelling tolerates
    '-' / '_' / nothing ('b2b soft' ~ 'B2B-Soft' ~ 'b2bsoft')."""
    alts = sorted({re.escape(sp).replace(r"\ ", r"[\s_-]*") for sp in spellings}, key=len, reverse=True)
    # identifier context (`g.b2b?.cash`, `recon.b2b_acc_gp`, `b2b_loaded`) is a FIELD NAME, not copy
    return re.compile(r"(?<![a-z0-9_.])(?:" + "|".join(alts) + r")(?![a-z0-9_.?])", re.I)


# ── POS REVIEWED EXCEPTIONS — (relative frontend file) -> reason. Only DATA homes: a connector id, a
#    stored category name. A stale entry (file no longer carries a spelling) FAILS, so this can only shrink.
POS_REVIEWED_EXCEPTIONS = {
    "app/(platform)/commcalc/upload/page.tsx": "AUTO_SOURCES connector id 'b2b' + its sweep route paths (data keys, rendered as 'POS portal')",
    "app/(platform)/commcalc/expenses/page.tsx": "'B2B Platform Fee' is a STORED expense-category name (tenant rows already carry it; renaming the default would split their history) + its matrix-upload alias key",
}

# ── BACKEND. LOGIC files may not name a vendor at all (folded from harness_report_kind_lock.py's
#    pos_vendor class); COPY files may not carry one in a whitespace-bearing string literal (a payload
#    `note` / `reason` / `message` / `detail`) — they call report_labels.pos_term. Allow = (file, a
#    signature substring of the literal) -> reason; stale FAILS.
POS_BACKEND_LOGIC = ["commcalc/report_kinds.py", "commcalc/onboarding_intake.py", "commcalc/implementation_spine.py",
                     "commcalc/invoice_tenders.py",     # 2026-09-21 — the invoice tender split (pure; no vendor, no brand)
                     "commcalc/connector_registry.py",  # 2026-09-21 — the connector registry: no vendor before its mirror marker
                     "pos/sales_from_reports.py",       # 2026-09-21 — sales rebuilt from the reports (the format is the DECLARED POS's, never a literal)
                     "pos/vendor_paid_lines.py",        # 2026-09-24 — the lines the vendor pays: learned category segments, no vendor, no carrier word
                     "pos/customer_identity.py",        # 2026-09-24 — who the customer is (§30.16): generic placeholder words, no vendor, no carrier
                     "pos/customer_master.py",          # 2026-09-24 — the customer's lines / merge / page payloads (§30.16): no vendor, no carrier
                     "pos/inventory_integrity.py",      # 2026-09-24 — inventory integrity flags / adjust reasons (§11b): generic stock words only
                     "pos/inventory_integrity_router.py",  # 2026-09-24 — its endpoints + the landing guard (§11b): no vendor, no carrier
                     "commcalc/inventory_sold_recon.py",   # 2026-09-24 — THE engine (+ the commission source, §11b): no vendor, no carrier
                     "core/plan_sources.py"]            # 2026-09-22 — the plan-name source registry + hint words (generic vocabulary; no vendor, no carrier)
POS_BACKEND_COPY = [
    "commcalc/router.py", "commcalc/sales_recon.py", "commcalc/imei_rebate_report.py", "commcalc/report_labels.py",
    "closing/router.py", "closing/attention_providers.py", "asset/router.py", "account/finance_attention.py",
    "core/onboarding.py",
    # 2026-09-21 — the #262 seam closed: the connector modules' error / status strings reach a page as a
    # connector's `last_detail` / `auth_message` / pull status, so they are PAYLOAD copy. They name the
    # connector by the registry row's label (connector_registry, mig 1014) passed in by the router.
    "commcalc/b2b_sweep.py", "commcalc/vidapay_sweep.py", "commcalc/import_audit.py",
    # the receipt formats: only their vocabulary DECLARATIONS may spell the POS (allowed below, pinned)
    "pos/receipt_formats/b2b.py", "pos/receipt_formats/rq.py", "pos/receipt_formats/base.py",
    "pos/receipt_formats/engine.py", "pos/receipt_formats/render.py", "pos/receipt_formats/registry.py",
]
POS_BACKEND_ALLOW = {
    # the receipt-format registry's vocabulary declarations — each format's LABEL is the name of the POS it
    # parses, keyed by POS_SOURCE (a picker data value, like a pos_profile label); not tenant-scoped copy
    ("pos/receipt_formats/b2b.py", "B2B (TCC / Verizon)"): "the format's own label — the POS this parser reads (picker data, keyed by POS_SOURCE)",
    ("pos/receipt_formats/rq.py", "RQ (Wireless Zone)"): "the format's own label — the POS this parser reads (picker data, keyed by POS_SOURCE)",
    ("commcalc/router.py", "B2B Soft (standard)"): "the mig-200 pos_profile seed mirrored in code (the house standard's own label — data for its OWN pos_key)",
    ("commcalc/router.py", "daily B2B sales export"): "mig-200 filename-rule note in the same mirror (data)",
    ("commcalc/router.py", "b2bsoft inventory aging"): "mig-200 filename-rule note in the same mirror (data)",
    ("commcalc/router.py", "B2B Soft wsreports"): "connector_vendor row written for the portal sweep (vendor_name is the row's key, data)",
    ("commcalc/router.py", "Upload the b2b Activation Details report"): "onboarding task rendered only when applies_when.pos matches that POS (data-conditional)",
    ("commcalc/router.py", "Upload the b2b Bill Payment Transactions report"): "onboarding task rendered only when applies_when.pos matches that POS (data-conditional)",
    ("commcalc/router.py", "Upload the b2b Store Performance scorecard"): "onboarding task rendered only when applies_when.pos matches that POS (data-conditional)",
    ("commcalc/router.py", "b2b soft"): "applies_when.pos tokens of those onboarding tasks (the gate's data value)",
    ("commcalc/router.py", "B2B Soft"): "the onboarding POS pick-list option + the connector_vendor row key written for the portal sweep (data values)",
}


_bare_lit_res = [re.compile(r"'((?:[^'\\]|\\.)*)'"), re.compile(r'"((?:[^"\\]|\\.)*)"'), re.compile(r"`([^`$]*)`")]


_prose_bad = re.compile(r"[<>=;'\"`]")


# EMPHASIS IS NOT CODE (defect found 2026-10-01, repaired as a class).
# `_prose_bad` rejects a line holding any of `< > = ; ' " \``, which is right for CODE and wrong for the
# commonest shape of real paragraph copy: a sentence that bolds or italicises one word. This line was on
# `main`, rendered to every reader, and the guard scored it GREEN:
#     bill-payment (ePay) cash taken that day. Bill-payment cash is a breakdown <i>inside</i> that figure,
# `<i>` tripped the reject, `display_segments`' `>text<` pattern only saw the word INSIDE the tag, and a
# cross-side carrier brand shipped. So inline emphasis and HTML entities are STRIPPED and the prose test
# applied to what remains — the line is read, not discarded. 1262 lines across the frontend became visible
# this way; they carry 0 new carrier and 0 new POS hits, and 11 pre-existing setup-internals hits that are
# registered as debt in SETUP_PROSE_DEBT rather than excused.
_INLINE_EMPHASIS = re.compile(r"</?(?:b|i|u|em|strong|small|br|code|span)\s*/?>")
_HTML_ENTITY = re.compile(r"&(?:apos|quot|amp|nbsp|mdash|ndash|rsquo|lsquo|hellip|#\d+);")


def jsx_prose_line(rel, ln):
    """A .tsx line that is JSX TEXT continuing a paragraph — no operator, no quote, only emphasis tags —
    is display copy the string/tag extractor cannot see ('No daily B2B feed loaded for {period} yet.').

    AN ENTITY IS THE CHARACTER IT RENDERS AS (defect found 2026-10-11, repaired as a class). Entities
    used to be DELETED here, not decoded, so `isn&apos;t applied yet` was read as `isnt applied yet`.
    That is not what the screen says, and it had two consequences: a sentence pinned in
    SETUP_PROSE_DEBT by its text stopped matching its own pin the moment someone escaped an
    apostrophe in it (which `react/no-unescaped-entities` requires — see index CORE-02.8), and any
    vocabulary spanning the entity became unfindable.

    The deletion was not arbitrary: `_prose_bad` rejects a line holding `'` or `"`, so DECODING
    before that test would classify escaped prose as code and make the line invisible — strictly
    worse. So the two uses are separated, which is the whole fix: the prose/code test keeps reading
    the entity-STRIPPED line exactly as before (no line changes visibility), while what the scans
    MATCH ON is the DECODED line — what a reader actually sees.
    """
    s = ln.strip()
    if not rel.endswith(".tsx") or s.startswith(("//", "*", "/*", "{/*")):
        return []
    s = _INLINE_EMPHASIS.sub(" ", s)
    gate = _HTML_ENTITY.sub("", s)       # decides prose-vs-code — unchanged, so coverage is unchanged
    if " " not in gate or _prose_bad.search(gate):
        return []
    return [_decode_entities(s)]         # what the SCREEN shows — `isn&apos;t` is `isn't`


def _decode_entities(text):
    """`isn&apos;t` → `isn't`. Only the entities `_HTML_ENTITY` already recognises are decoded, so a
    bare `&` or an unknown entity is left exactly as it was rather than being guessed at."""
    return _HTML_ENTITY.sub(lambda m: html.unescape(m.group(0)), text)


def display_copy(rel, line):
    """THE one answer to "is this display copy?" — every scan in this file dereferences it.

    Three scans used to ask it three different ways: the POS and setup scans read string literals, tags
    AND prose; the cross-side CARRIER scan read only literals and tags, so a brand in a paragraph was
    invisible to the scan whose whole job is brands. One home, three callers (owner directive 2026-09-20:
    one fact, one home, dereferenced — never copied).
    """
    return display_segments(line) + jsx_prose_line(rel, line)


def pos_scan_frontend(files, rx, allow):
    """files: {rel: [lines]}. A spelling in a display segment anywhere, or a BARE literal equal to a
    spelling in app/ or components/ (the vendor-as-fallback case), fails outside `allow`. Returns
    (fails, stale)."""
    fails, seen = [], set()
    whole = re.compile(r"^\s*" + rx.pattern + r"\s*$", re.I)
    for rel, lines in sorted(files.items()):
        for i, (ln, is_cmt) in enumerate(comment_lines(lines), 1):
            if is_cmt:
                continue
            hit = None
            for seg in display_copy(rel, ln):
                m = rx.search(seg)
                if m:
                    hit = (m.group(0), seg[:110])
                    break
            if not hit and (rel.startswith("app/") or rel.startswith("components/")):
                for lrx in _bare_lit_res:
                    for lit in lrx.findall(ln):
                        if whole.match(lit):
                            hit = (lit, "bare literal " + repr(lit))
                            break
                    if hit:
                        break
            if not hit:
                continue
            seen.add(rel)
            if rel in allow:
                continue
            fails.append((rel, i, hit[0], hit[1]))
    stale = [k for k in allow if k not in seen]
    return fails, stale


_DOCSTRING = re.compile(r'"""[\s\S]*?"""|\'\'\'[\s\S]*?\'\'\'')
# (the log-call rule moved WITH the readers, to harnesslib — a second copy here would be the
#  same divergence this change exists to remove.)


def _py_code(src):
    """Python source with docstrings and # comments removed (they are prose, not copy)."""
    src = _DOCSTRING.sub('""', src)
    return "\n".join(l for l in src.split("\n") if not l.strip().startswith("#"))


# "an interpolation is code, not copy" has ONE home (§CORE-32). Kept as a name here because the TSX
# reader below shares the rule; it holds no second implementation of it.
_strip_braces = _hl.strip_interpolations


def _py_string_literals(src):
    """The string literals of a Python source — DEREFERENCED from `harnesslib.py_string_parts`
    (§CORE-32), which is also what the joined reader below is built on. This file held two private
    copies of "the strings of a Python source" 500 lines apart; PEP 701 was taught to one of them and
    not the other, so on Python 3.12+ the other saw no f-string at all."""
    return _hl.py_string_parts(src)


def pos_scan_backend(sources, rx, allow, logic=POS_BACKEND_LOGIC, copy=POS_BACKEND_COPY):
    """sources: {rel: src}. LOGIC files: no spelling in code at all (the registry mirror's data rows
    after HOUSE_KEYS excepted; onboarding_intake's string keys blanked). COPY files: no spelling inside
    a whitespace-bearing string literal outside `allow`. Returns (fails, stale)."""
    fails, seen = [], set()
    for rel in logic:
        body = _py_code(sources.get(rel, ""))
        if rel.endswith("report_kinds.py") and "HOUSE_KEYS = " in body:
            body = body.split("HOUSE_KEYS = ", 1)[1]
        if rel.endswith("connector_registry.py") and "HOUSE_CONNECTORS = [" in body:
            # the seed's mirror is DATA (vendor labels, hosts, POS codes); the logic after its marker is not
            body = body.split("HOUSE_CONNECTORS = [", 1)[0] + body.split("HOUSE_CONNECTOR_KEYS = ", 1)[1]
        if rel.endswith("onboarding_intake.py"):
            body = re.sub(r'"[^"\n]*"', '""', body)
        m = rx.search(body)
        if m:
            fails.append((rel, "logic", m.group(0), body[max(0, m.start() - 40):m.end() + 40].replace("\n", " ")))
    for rel in copy:
        for ln, lit in _py_string_literals(sources.get(rel, "")):
            if " " not in lit or not rx.search(lit):
                continue
            key = next((k for k in allow if k[0] == rel and k[1] in lit), None)
            if key:
                seen.add(key)
                continue
            fails.append((rel + ":" + str(ln), "copy", rx.search(lit).group(0), lit[:110]))
    stale = [k for k in allow if k not in seen]
    return fails, stale


# EITHER route group: a page's href is the same in both, which is the whole point of §CORE-95.
_page_re = re.compile(r"app/\((?:platform|operator)\)(/.*)/page\.tsx$")


def nav_carriers():
    src = open(RBAC, encoding="utf-8").read()
    m = re.search(r"NAV_CARRIERS: Record<string, string\[\]> = \{(.*?)\n\}", src, re.S)
    out = {}
    for href, arr in re.findall(r"'(/[^']+)':\s*\[([^\]]*)\]", m.group(1)):
        out[href] = re.findall(r"'([^']+)'", arr)
    return out


def file_gate(rel, nav):
    m = _page_re.search(rel)
    if not m:
        return None
    return nav.get(m.group(1))


def comment_lines(lines):
    """Yield (line, is_comment) with a crude //, /* */, {/* */} tracker."""
    inblock = False
    for ln in lines:
        s = ln.strip()
        if inblock:
            yield ln, True
            if "*/" in s:
                inblock = False
            continue
        if s.startswith("//") or s.startswith("*"):
            yield ln, True
        elif s.startswith("/*") or s.startswith("{/*"):
            yield ln, True
            if "*/" not in s:
                inblock = True
        else:
            yield ln, False


_seg_res = [re.compile(r"'((?:[^'\\]|\\.)*)'"), re.compile(r'"((?:[^"\\]|\\.)*)"'),
            re.compile(r"`((?:[^`\\]|\\.)*)`"), re.compile(r">([^<>]+)<"),
            re.compile(r">([^<>{}\"']+)$")]


def display_segments(line):
    """String-literal + JSX-text segments that look like display copy (has whitespace, no path)."""
    out = []
    for rx in _seg_res:
        for seg in rx.findall(line):
            seg = seg.strip()
            if not seg or " " not in seg:      # pure tokens/ids/urls are not display copy
                continue
            if "/" in seg and seg.split()[0].count("/") > 1:  # path-ish
                continue
            out.append(seg)
    return out


def extractor_controls():
    """ARMED CONTROLS for display_copy — the one answer to "is this display copy?" (added 2026-10-01).

    Every rule here failed before the extractor was unified and widened, which is the only reason to
    believe the widening is real. E1 is the line that actually shipped a cross-side brand to production.
    """
    print("\n— the display-copy extractor (one home: display_copy; §19.36 siblings) —")
    ok = True
    page = "app/(platform)/closing/envelope-report/page.tsx"
    # The line as it stood on main, rendered to every reader, scored GREEN by the old extractor:
    shipped = "            bill-payment (ePay) cash taken that day. Bill-payment cash is a breakdown <i>inside</i> that figure,"
    fixed = "            bill-payment cash taken that day. Bill-payment cash is a breakdown <i>inside</i> that figure,"
    hit = lambda ln: any(BOOST_TERMS.search(seg) or TOTAL_TERMS.search(seg) for seg in display_copy(page, ln))
    ok &= _ctl("E1 the brand in an <i>-bearing paragraph is SEEN → RED (the shipped defect reproduced)", hit(shipped))
    ok &= _ctl("E2 …the same sentence with the brand removed → GREEN", not hit(fixed))
    ok &= _ctl("E3 a brand behind <b>…</b> and an &apos; entity is SEEN → RED",
               hit("            the rep&apos;s <b>VidaPay</b> drawer total for that day,"))
    # Widening must not start reading CODE as copy — these are the reasons _prose_bad exists.
    ok &= _ctl("E4 a code line is still not prose (an operator / a quote / a tag with attributes)",
               not display_copy(page, "  const label = cfg.wide ? 'a' : 'b'")
               and not display_copy(page, '  <div className="row" onClick={go}>'))
    ok &= _ctl("E5 a comment is still prose, not copy → GREEN",
               not jsx_prose_line(page, "            // the ePay drawer is the whole drawer"))
    ok &= _ctl("E6 a .ts (non-JSX) file contributes no prose lines",
               not jsx_prose_line("lib/report-labels.ts", "            the ePay drawer is the whole drawer"))
    # The wiring itself: a scan that stops dereferencing display_copy un-does all of the above.
    # THIS function's own text is cut out first — it quotes the very strings it is looking for, and a
    # rule that matches its own source is a rule that cannot fail (the self-reference trap that already
    # bit harness_envelope_receipt_basis and harness_screen_link_guard).
    raw = open(os.path.abspath(__file__), encoding="utf-8").read()
    # Anchored to the START of a line: the quoted copies of these very def lines inside this function are
    # INDENTED, so an unanchored .index() finds one of them and cuts in the wrong place (it did, first try).
    _at = lambda name: re.search(r"^def %s\(\):" % name, raw, re.M).start()
    src = raw[:_at("extractor_controls")] + raw[_at("main"):]
    body = src[re.search(r"^def main\(\):", src, re.M).start():]
    ok &= _ctl("E7 the cross-side carrier scan dereferences display_copy (not display_segments alone)",
               "for seg in display_copy(rel, ln):" in body and "for seg in display_segments(ln):" not in src)
    ok &= _ctl("E8 all three scans dereference it — one home, three callers",
               src.count("for seg in display_copy(") == 3)
    ok &= _ctl("E8b …and the cut-out is honest (this function's own text really was excluded)",
               "def extractor_controls():" not in src and len(src) < len(raw))
    # The debt ledger is a RATCHET: over the pin is a new defect, under the pin must be paid down.
    mk = lambda rel, n: [(rel, i, "Migration", "Migration 1 hasnt run") for i in range(n)]
    one = {"a.tsx": 1}
    ok &= _ctl("E9 a file over its pin → RED (a NEW tenant-facing migration sentence)",
               len(split_setup_debt(mk("a.tsx", 2), one)[0]) == 1)
    ok &= _ctl("E10 a file at its pin → carried as debt, not as a pass",
               split_setup_debt(mk("a.tsx", 1), one)[0] == [] and len(split_setup_debt(mk("a.tsx", 1), one)[1]) == 1)
    ok &= _ctl("E11 a file UNDER its pin → RED (lower the pin; this is what forces the list to shrink)",
               split_setup_debt(mk("a.tsx", 0), one)[2] == [("a.tsx", 1, 0)])
    ok &= _ctl("E12 an unpinned file's hit is a real fail, never silent debt",
               len(split_setup_debt(mk("b.tsx", 1), one)[0]) == 1)
    # AN ENTITY IS THE CHARACTER IT RENDERS AS (defect found 2026-10-11 — see jsx_prose_line).
    # Entities were DELETED, not decoded, so `isn&apos;t` read as `isnt`: a sentence pinned by its text
    # stopped matching its pin the moment an apostrophe in it was escaped, which
    # `react/no-unescaped-entities` requires (index CORE-02.8). E13-E16 are that defect, armed.
    ok &= _ctl("E13 an &apos; in prose DECODES to the apostrophe the screen shows (not deleted)",
               jsx_prose_line(page, "            Migration 245 isn&apos;t applied yet, so it cannot be saved.")
               == ["Migration 245 isn't applied yet, so it cannot be saved."])
    ok &= _ctl("E14 …and &quot;, &amp; and a numeric entity decode the same way",
               jsx_prose_line(page, "            Distributor &quot;Weekly&quot; memos &amp; credits &#39;net&#39; of fees")
               == ["Distributor \"Weekly\" memos & credits 'net' of fees"])
    # The decode must NOT be applied before the prose/code test: `_prose_bad` rejects a line holding
    # `'` or `"`, so decoding first would classify escaped prose as CODE and make the line invisible —
    # strictly LESS coverage than before. E15 pins that the gate still reads the STRIPPED line.
    ok &= _ctl("E15 a prose line whose only quote comes FROM an entity stays visible (gate reads stripped)",
               len(jsx_prose_line(page, "            the drawer total is the rep&apos;s own &quot;count&quot; for that day")) == 1)
    ok &= _ctl("E16 an entity the pattern does not know is left exactly as it was, never guessed at",
               _decode_entities("fees &unknown; and &apos;this&apos;") == "fees &unknown; and 'this'")
    print("  OK — the display-copy extractor holds." if ok else "  FAIL — the display-copy extractor is not sound.")
    return ok


def main():
    nav = nav_carriers()
    fails = []
    scanned = 0
    for dirpath, _dirs, files in os.walk(FE):
        for f in files:
            if not f.endswith((".ts", ".tsx")):
                continue
            path = os.path.join(dirpath, f)
            rel = os.path.relpath(path, FE)
            scanned += 1
            gate = file_gate(rel.replace(os.sep, "/"), nav) or []
            exc = REVIEWED_EXCEPTIONS.get(rel.replace(os.sep, "/"), {})
            lines = open(path, encoding="utf-8").read().splitlines()
            for i, (ln, is_cmt) in enumerate(comment_lines(lines), 1):
                if is_cmt:
                    continue
                # display_copy, not display_segments: a brand in a <b>-bearing paragraph was invisible
                # to this scan until 2026-10-01 (see jsx_prose_line).
                for seg in display_copy(rel, ln):
                    for side, rx in (("total", TOTAL_TERMS), ("boost", BOOST_TERMS)):
                        mm = rx.search(seg)
                        if not mm:
                            continue
                        if side in gate:               # page gated to this term's own side — allowed
                            continue
                        if "both" in exc or side in exc:
                            continue
                        fails.append((rel, i, side, mm.group(0), seg[:110]))
    print(f"scanned {scanned} frontend files; NAV gates: "
          f"{sum(1 for v in nav.values() if v)} hrefs; exceptions pinned: {len(REVIEWED_EXCEPTIONS)}")
    bad = False
    if fails:
        bad = True
        print(f"\nFAIL — {len(fails)} hardcoded cross-side carrier term(s) in display copy:")
        for rel, i, side, term, seg in fails:
            print(f"  {rel}:{i}  [{side}:{term}]  {seg}")
        print("\nFix: resolve the name via useReportLabels().term() (preset data, mig 953), reword "
              "neutrally, or carrier-gate the page in NAV_CARRIERS — see this file's docstring.")
    else:
        print("OK — no hardcoded cross-side carrier vocabulary in rendered frontend copy.")
    if not extractor_controls():
        bad = True
    if not pos_guard():
        bad = True
    if not setup_guard():
        bad = True
    if not infra_guard():
        bad = True
    sys.exit(1 if bad else 0)


def _fe_files():
    out = {}
    for dirpath, _dirs, files in os.walk(FE):
        for f in files:
            if f.endswith((".ts", ".tsx")):
                path = os.path.join(dirpath, f)
                out[os.path.relpath(path, FE).replace(os.sep, "/")] = open(path, encoding="utf-8").read().splitlines()
    return out


def _be_sources():
    out = {}
    for rel in POS_BACKEND_LOGIC + POS_BACKEND_COPY:
        p = os.path.join(BE, rel)
        out[rel] = open(p, encoding="utf-8").read() if os.path.exists(p) else ""
    return out


def _ctl(label, cond):
    print(f"  {'PASS' if cond else 'FAIL'}  {label}")
    return bool(cond)


def pos_guard():
    """THE POS LOCK. Returns True when green; prints its own report."""
    print("\n— POS vendor vocabulary (derived from the seeds; owner 2026-09-20) —")
    vocab = pos_vocabulary()
    rx = pos_regex(vocab)
    ok = True
    print("  spellings: " + ", ".join(f"{k} ← {v}" for k, v in sorted(vocab.items())))
    if not vocab or not rx.search("b2bsoft") or not rx.search("RQ"):
        print("  FAIL  the derived vocabulary must cover the seeds' own values (b2bsoft, RQ) — is a seed regex stale?")
        ok = False
    fe = _fe_files()
    fails, stale = pos_scan_frontend(fe, rx, POS_REVIEWED_EXCEPTIONS)
    if fails:
        ok = False
        print(f"  FAIL  {len(fails)} POS vendor name(s) in frontend copy / bare literals:")
        for rel, i, term, seg in fails:
            print(f"        {rel}:{i}  [{term}]  {seg}")
        print("        Fix: usePosTerm().pos (lib/report-labels.ts) — the declared POS, else the registry's neutral noun.")
    else:
        print(f"  OK    no POS vendor name in frontend copy; exceptions pinned: {len(POS_REVIEWED_EXCEPTIONS)}")
    if stale:
        ok = False
        print(f"  FAIL  stale POS exception(s) (file no longer carries a spelling — remove them): {stale}")
    be = _be_sources()
    bfails, bstale = pos_scan_backend(be, rx, POS_BACKEND_ALLOW)
    if bfails:
        ok = False
        print(f"  FAIL  {len(bfails)} POS vendor name(s) in backend logic / payload copy:")
        for rel, cls, term, seg in bfails:
            print(f"        {rel}  [{cls}:{term}]  {seg}")
        print("        Fix: report_labels.pos_term(client, org_id) in copy; registry data for logic.")
    else:
        print(f"  OK    backend: no vendor in registry/intake/spine logic, none in payload copy outside {len(POS_BACKEND_ALLOW)} allowed data literals")
    if bstale:
        ok = False
        print(f"  FAIL  stale backend allow entr(ies): {bstale}")

    # negative controls — a lock that cannot go red proves nothing
    print("  — negative controls —")
    page = "app/(platform)/commcalc/sales-recon/page.tsx"
    base = fe.get(page, [])
    f1, _ = pos_scan_frontend({page: base + ["          No daily B2B feed loaded for {period} yet."]}, rx, POS_REVIEWED_EXCEPTIONS)
    ok &= _ctl("reintroduce a vendor name in a page's copy → RED", bool(f1))
    f2, _ = pos_scan_frontend({page: base + ["  const label = term('pos_system', 'b2bsoft')"]}, rx, POS_REVIEWED_EXCEPTIONS)
    ok &= _ctl("a page reading the term but spelling the vendor as its fallback → RED", bool(f2))
    f0, _ = pos_scan_frontend({page: base}, rx, POS_REVIEWED_EXCEPTIONS)
    f3, _ = pos_scan_frontend({page: base + ["  const label = term('pos_system', 'POS')", "  const t = `the daily ${pos} feed`"]}, rx, POS_REVIEWED_EXCEPTIONS)
    ok &= _ctl("the neutral fallback / the term in a template → GREEN", len(f3) == len(f0))
    f4, _ = pos_scan_frontend({page: base + ["  // the daily b2bsoft feed (a comment is prose, not copy)"]}, rx, POS_REVIEWED_EXCEPTIONS)
    ok &= _ctl("a vendor name in a comment → GREEN", len(f4) == len(f0))
    _, s5 = pos_scan_frontend({page: base}, rx, {**POS_REVIEWED_EXCEPTIONS, page: "stale on purpose"})
    ok &= _ctl("a stale POS exception → RED", page in s5)
    bctl = dict(be)
    bctl["commcalc/sales_recon.py"] = be.get("commcalc/sales_recon.py", "") + '\nX = "is in the daily B2B feed"\n'
    f6, _ = pos_scan_backend(bctl, rx, POS_BACKEND_ALLOW)
    ok &= _ctl("a vendor name in a backend payload string → RED", any(c == "copy" for _, c, _, _ in f6))
    bctl = dict(be)
    bctl["commcalc/implementation_spine.py"] = be.get("commcalc/implementation_spine.py", "") + "\nPOS = 'b2bsoft'\n"
    f7, _ = pos_scan_backend(bctl, rx, POS_BACKEND_ALLOW)
    ok &= _ctl("a vendor name in registry/intake/spine logic → RED (the folded #257 class)", any(c == "logic" for _, c, _, _ in f7))
    bctl = dict(be)
    bctl["commcalc/sales_recon.py"] = be.get("commcalc/sales_recon.py", "") + '\nX = f"is in the daily {pos} feed"\n'
    f8, _ = pos_scan_backend(bctl, rx, POS_BACKEND_ALLOW)
    ok &= _ctl("the term in a backend f-string → GREEN", len(f8) == len(bfails))
    _, s9 = pos_scan_backend(be, rx, {**POS_BACKEND_ALLOW, ("commcalc/sales_recon.py", "nowhere"): "stale on purpose"})
    ok &= _ctl("a stale backend allow entry → RED", ("commcalc/sales_recon.py", "nowhere") in s9)
    print("  " + ("OK — the POS vocabulary lock holds." if ok else "FAIL — the POS vocabulary lock is open."))
    return ok


# ══ SETUP INTERNALS — no migration / SQL-editor wording in customer-facing copy (owner 2026-09-29, §19.36) ══
# Owner: Display Labels said "Needs migration 068_ui_label_override.sql" — "this migration should not be
# mentioned in customer facing". THE CLASS: an internal build/setup fact (a migration file or number, "apply
# mig", "run it in the Supabase SQL editor", a table in a "not applied" hint, PostgREST's own not-applied
# errors) reaching rendered copy or an API response. ONE HOME per side, dereferenced:
#   · backend  app/core/setup_notice.py — SETUP_NOTICE, the detector SETUP_INTERNAL, `neutralize`, and the
#     SetupNoticeMiddleware boundary every JSON response crosses (+ report_registry.build_payload for mail);
#   · frontend lib/setupNotice.tsx — SETUP_NOTICE (locked equal), <SetupNotice detail=…/> (the detail shown to
#     the platform super admin only), setupFailed().
# This lock fails the build when: rendered frontend copy carries the wording outside the home and the named
# super-admin pages below; a backend string literal names a migration in a shape the boundary's detector
# would NOT catch (so nothing can slip past it); the middleware is unregistered or not innermost; the report
# builder stops dereferencing `neutralize`; the gate is re-derived; the two sentences drift. The boundary's
# behaviour is proved here too, DB-free on a hand-driven ASGI app. Negative controls prove each rule goes red.
SETUP_FE_HOME = "lib/setupNotice.tsx"
SETUP_BE_HOME = os.path.join(ROOT, "backend", "app", "core", "setup_notice.py")
SETUP_MAIN = os.path.join(ROOT, "backend", "app", "main.py")
SETUP_REPORTS = os.path.join(ROOT, "backend", "app", "modules", "notify", "report_registry.py")
BE_APP = os.path.join(ROOT, "backend", "app")
SETUP_FE_WORDS = re.compile(r"\bmigrations?\b|(?<![\w-])mig\s*#?\d|\bSQL\s+editor\b|(?-i:\bSupabase\b)", re.I)
SETUP_SQL_NAME = re.compile(r"\b\d{3,4}[a-z]?_[a-z0-9_]+\.sql\b", re.I)
# ★ WHERE A PAGE LIVES IS NOT PART OF ITS ADDRESS (index §CORE-95) ★
# A Next.js route group is not part of a page's URL, so `(platform)/admin/tenants/page.tsx` and
# `(operator)/admin/tenants/page.tsx` are the SAME screen at `/admin/tenants` — only the chrome around it
# differs. The registers below name a page by its FILE path, so when the platform's own eleven screens
# moved out of the company application and into the console, each register went stale AT ONCE and this
# whole lock read them as "the page names nothing any more". That is a false finding of the worst kind:
# it points at the register instead of at the move. So an entry is resolved to wherever the screen
# actually lives, and the excusal follows the screen rather than the folder. The REASON each entry gives
# is unchanged and is still verified against NAV below — a move cannot excuse a page that is not
# platform-only.
def _where_it_lives(rel):
    """The register's path if that file exists, else the same page under another route group."""
    if os.path.isfile(os.path.join(FE, rel)):
        return rel
    m = re.match(r"app/\((?:platform|operator)\)(/.*)$", rel)
    if m:
        for g in _hl.ROUTE_GROUPS:
            cand = "app/%s%s" % (g, m.group(1))
            if os.path.isfile(os.path.join(FE, cand)):
                return cand
    return rel


def _follow_the_screens(reg):
    """Resolve every key of a page register. Order and reasons are untouched."""
    return {_where_it_lives(k): v for k, v in reg.items()}


# A page the platform super admin ALONE can open may keep technical detail. Each entry is VERIFIED below: its
# href must be platform-only at every NAV occurrence (rbac.PLATFORM_ONLY_HREFS — the route guard bounces anyone
# else — and its endpoints sit behind core.router._require_super_admin). A stale entry FAILS.
SETUP_SUPER_ADMIN_PAGES = _follow_the_screens({
    "app/(platform)/admin/billing/page.tsx": "/admin/billing — tenant billing plans + platform costs (vendor names are the data)",
    "app/(platform)/admin/pricing/page.tsx": "/admin/pricing — platform price list + free trial",
    "app/(platform)/admin/access-log/page.tsx": "/admin/access-log — the platform's system access log",
    "app/(platform)/admin/control-box/page.tsx": "/admin/control-box — the platform red/green board (§20); cron migrations are its subject",
    "app/(platform)/admin/fix-requests/page.tsx": "/admin/fix-requests — the auto-fix pipeline; SQL / migrations are its work product",
    "app/(platform)/admin/business-types/page.tsx": "/admin/business-types — the platform's vertical registry editor (§35)",
})# The operator console route group: its layout asks the SERVER (`loadOperatorMe` → GET /core/operator/me) and
# renders nothing but an explanation for a non-operator. Verified below.
SETUP_OPERATOR_TREE = "app/(operator)/"
# The console SHELL is whichever layout wraps the whole `(operator)` group — it moved up a level when
# the eleven screens arrived under `(operator)/admin/...` (§CORE-95), so it is dereferenced, not spelled.
SETUP_OPERATOR_LAYOUT = os.path.relpath(
    _hl.group_shell_file(ROOT, "(operator)") or os.path.join(FE, "app", "(operator)", "layout.tsx"),
    FE).replace(os.sep, "/")
# Backend strings that name a migration in a shape the detector does not catch — each reviewed: not a setup
# hint a TENANT reads. (file relative to backend/app, a signature substring) -> reason. Stale FAILS.
SETUP_BACKEND_ALLOW = {
    ("modules/billing/platform_costs.py", "Supabase (database)"):
        "a vendor NAME in the platform's own cost list (served to /admin/billing, super-admin only), not a setup hint",
    ("modules/commcalc/connector_registry.py", "its pull route is closed by mig 998"):
        "the mig-1014 connector seed mirrored in code (harness_connector_scope_lock pins mirror == seed); the live "
        "text is DB data — rewording it is a data migration, surfaced for the owner (§19.36)",
    ("modules/commcalc/connector_registry.py", "report kinds carry in mig 1010"):
        "the mig-1014 connector seed mirror (two rows) — same reason as above",
    ("modules/core/control_box_api.py", " / mig 9"):
        "the System Control Box's index references (§20) — served by a _require_super_admin endpoint only",
    ("modules/core/control_box_api.py", "the failure mig 950 found by accident"):
        "a Control Box check's note — super-admin only (§20)",
    ("modules/core/operator.py", "keep the migration 984 rollback SQL to hand"):
        "the operator console's policy warning — the operator console only (§22)",
}
# WHERE a setup-hint string may be emitted. The boundary reads ONLY setup_notice.MESSAGE_KEYS (never data);
# a hint emitted under any other constant key reaches the customer verbatim, so it FAILS unless reviewed here:
# (file relative to backend/app, key) -> reason. Stale FAILS.
SETUP_KEY_LEDGER = {
    ("modules/commcalc/landing_identity.py", "raw_sales_product"):
        "TABLE_MIGRATION — a lookup (landing table -> the migration that creates it); its value reaches a client "
        "only inside a refusal `detail`, which the boundary reads",
    ("modules/commcalc/landing_identity.py", "raw_sales_invoice"): "TABLE_MIGRATION lookup — as above",
    ("modules/commcalc/landing_identity.py", "raw_sales_invoice_tender"): "TABLE_MIGRATION lookup — as above",
}

_SANCTIONED = re.compile(r"""\bdetail\s*=\s*\{[^{}]*\}|\bdetail\s*[=:]\s*(?:'[^']*'|"[^"]*"|`[^`$]*`)""")
_INLINE_CMT = re.compile(r"\{/\*.*?\*/\}|/\*.*?\*/")
_TRAIL_CMT = re.compile(r"(^|\s)//.*$")


def _setup_code(ln):
    """A code line with its inline / trailing comments removed and the sanctioned `detail=` carrier blanked."""
    ln = _TRAIL_CMT.sub(r"\1", _INLINE_CMT.sub("", ln))
    return _SANCTIONED.sub('detail=""', ln)


def platform_only_hrefs():
    """The hrefs every NAV occurrence of which is platform-only — rbac.PLATFORM_ONLY_HREFS, read statically."""
    src = open(RBAC, encoding="utf-8").read()
    body = src[src.index("export const NAV: NavGroup[] = ["):]
    body = body[:body.index("\n]\n")]
    heads = list(re.finditer(r"^  \{ group: '([^']+)'([^\n]*)$", body, re.M))
    occ = {}
    for n, m in enumerate(heads):
        chunk = body[m.end():heads[n + 1].start() if n + 1 < len(heads) else len(body)]
        for it in re.findall(r"^\s*(\{ href: '[^\n]*\}),?\s*$", chunk, re.M):
            h = re.search(r"href: '([^']*)'", it).group(1)
            occ.setdefault(h, []).append("platformOnly: true" in m.group(2) or "platformOnly: true" in it)
    return {h for h, v in occ.items() if v and all(v)}


# ── REAL, PRE-EXISTING SETUP-INTERNALS COPY — DEBT, NOT AN EXCUSAL (measured 2026-10-01) ──────────
# When display_copy started reading <b>-bearing paragraphs (see jsx_prose_line), 11 sentences that had
# always been rendered to TENANTS became visible — each one telling a customer to run a migration:
#   "ℹ️ Migration 421 hasnt run on this tenant yet — Save will fail until it does."
# These are the §19.36 defect the owner reported ("Display Labels"), in pages nobody had converted to
# <SetupNotice>. They are NOT excused: SETUP_SUPER_ADMIN_PAGES means "a platform admin is the only
# reader, so the detail is allowed", and these are tenant pages. They are PINNED instead, by exact
# count per file, so that:
#   · a NEW one anywhere fails the build (the count goes up → FAIL);
#   · fixing one fails the build until the pin is lowered (the count goes down → FAIL, "lower the pin"),
#     which is what makes this a ratchet and not a permanent excusal;
#   · the list can only ever shrink to {}.
# Remedy for each, when it is taken on: render the tenant sentence through lib/setupNotice.tsx and let
# the super-admin detail ride `<SetupNotice detail=…/>`, exactly as N3 proves GREEN.
SETUP_PROSE_DEBT = _follow_the_screens({
    # GONE 2026-12-16, and NOT by a conversion: /admin/carrier-documents moved out of the company
    # application into the operator console (§CORE-95), so the sentence that used to reach a tenant now
    # reaches a platform operator only — the same reason the six entries above are excused rather than
    # pinned. The ratchet is shrink-only, so this line is removed rather than re-pinned at 0.
    "app/(platform)/admin/training/page.tsx": 1,
    "app/(platform)/admin/whats-new/page.tsx": 1,
    "app/(platform)/commcalc/accessory-definition/page.tsx": 1,
    "app/(platform)/commcalc/commission-category-map/page.tsx": 1,
    "app/(platform)/commcalc/commission-ledger/page.tsx": 1,
    "app/(platform)/commcalc/commission-plans/page.tsx": 1,
    "app/(platform)/commcalc/ma-class-wiring/page.tsx": 1,
    "app/(platform)/storeops/attendance/page.tsx": 1,
    "app/(platform)/storeops/timeclock/page.tsx": 2,
})

def split_setup_debt(fails, debt=None):
    """(fails, debt) → (real_fails, debt_hits, ledger_problems) against the pinned per-file counts.

    A file over its pin contributes the EXCESS to real_fails (a new defect). A file under its pin, or a
    pinned file with no hits at all, is a ledger problem — the pin must be lowered, which is how the
    list is forced to shrink as the pages are converted.
    """
    debt = SETUP_PROSE_DEBT if debt is None else debt
    per = {}
    for f in fails:
        per.setdefault(f[0], []).append(f)
    real, taken, problems = [], [], []
    for rel, hits in sorted(per.items()):
        pin = debt.get(rel, 0)
        taken.extend(hits[:pin])
        real.extend(hits[pin:])
    for rel, pin in sorted(debt.items()):
        got = len(per.get(rel, []))
        if got < pin:
            problems.append((rel, pin, got))
    return real, taken, problems


def setup_scan_frontend(files, detector, excused=SETUP_SUPER_ADMIN_PAGES):
    """files: {rel: [lines]}. Returns (fails, seen_excused). A `NNN_name.sql` anywhere in non-comment code, or
    migration / SQL-editor wording (or anything the backend detector recognises) in a DISPLAY segment, FAILS
    outside the home, the operator tree and the excused super-admin pages."""
    fails, seen = [], set()
    for rel, lines in sorted(files.items()):
        if rel == SETUP_FE_HOME:
            continue
        for i, (ln, is_cmt) in enumerate(comment_lines(lines), 1):
            if is_cmt:
                continue
            code = _setup_code(ln)
            hit = None
            m = SETUP_SQL_NAME.search(code)
            if m:
                hit = (m.group(0), code.strip()[:110])
            else:
                for seg in display_copy(rel, code):
                    m = detector.search(seg) or SETUP_FE_WORDS.search(seg)
                    if m:
                        hit = (m.group(0), seg[:110])
                        break
            if not hit:
                continue
            if rel in excused or rel.startswith(SETUP_OPERATOR_TREE):
                seen.add(rel)
                continue
            fails.append((rel, i, hit[0], hit[1]))
    return fails, seen




def _py_joined_literals(src):
    """Every string EXPRESSION of a Python source, implicit concatenation joined and every
    interpolation read as `000` — DEREFERENCED from `harnesslib.py_string_expressions` (§CORE-32).
    THIS is the reader PEP 701 blinded: from Python 3.12 an f-string is no longer one `STRING` token,
    so `"… is migration " f"{MIG} applied?"` read as `"… is migration "` alone, which no detector
    objects to. CI pins 3.11, so it stayed green. The home is proved on whichever interpreter runs it
    by `tests/unit/test_py_string_expressions.py`."""
    return _hl.py_string_expressions(src)


def setup_scan_backend(sources, detector, allow=SETUP_BACKEND_ALLOW):
    """sources: {rel: src}. Every string expression that names a migration (the frontend words, or a .sql file)
    must be one the boundary's detector recognises — otherwise it would reach a customer verbatim. A bare
    one-word literal ('migration' as a dict KEY) is not copy. Returns (fails, stale)."""
    fails, seen = [], set()
    for rel, src in sorted(sources.items()):
        for ln, text in _py_joined_literals(src):
            if " " not in text.strip() and not SETUP_SQL_NAME.search(text):
                continue
            if not (SETUP_FE_WORDS.search(text) or SETUP_SQL_NAME.search(text)):
                continue
            if detector.search(text):
                continue
            key = next((k for k in allow if k[0] == rel and k[1] in text), None)
            if key:
                seen.add(key)
                continue
            fails.append((rel + ":" + str(ln), text[:120]))
    return fails, [k for k in allow if k not in seen]


_EMIT_PH = re.compile(r"\{[^{}]*\}|%[sdr]")


def _str_text(node):
    import ast
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) else "000" for v in node.values)
    return None


def setup_emissions(src, detector):
    """[(line, text, key)] — every setup-hint string (the detector's verdict) emitted DIRECTLY under a constant
    KEY: a dict entry `{"k": …}`, a subscript assignment `x["k"] = …`, a keyword argument `k=…`, or — one hop —
    a `NAME = …` / `NAME.append(…)` whose NAME is then used so (a module constant anywhere in the module, a local
    within its function). An HTTPException argument or a raised error's message is `detail`. A helper's
    positional argument or a return value is not a key and is not judged — the runtime reads message keys only."""
    import ast
    import collections
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return []
    par = {}
    for n in ast.walk(tree):
        for c in ast.iter_child_nodes(n):
            par[c] = n

    def scope_of(node):
        a = par.get(node)
        while a is not None and not isinstance(a, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Module)):
            a = par.get(a)
        return a if a is not None else tree

    loads = collections.defaultdict(list)
    for n in ast.walk(tree):
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load):
            loads[(id(scope_of(n)), n.id)].append(n)
            loads[("module", n.id)].append(n)

    def uses(tg):
        sc = scope_of(tg)
        return loads.get(("module", tg.id), []) if isinstance(sc, ast.Module) else loads.get((id(sc), tg.id), [])

    build = (ast.BinOp, ast.BoolOp, ast.IfExp, ast.FormattedValue, ast.JoinedStr)

    def up(node):
        cur, p = node, par.get(node)
        while isinstance(p, build) or (isinstance(p, ast.Attribute) and p.attr == "format") \
                or (isinstance(p, ast.Call) and isinstance(p.func, ast.Attribute) and p.func.attr == "format"
                    and cur is p.func):
            cur, p = p, par.get(p)
        return cur, p

    def exc_call(call):
        fn = getattr(call, "func", None)
        nm = getattr(fn, "id", None) or getattr(fn, "attr", None) or ""
        return nm == "HTTPException" or nm.endswith(("Error", "Exception"))

    def keys_at(node, hop):
        cur, p = up(node)
        if isinstance(p, ast.Dict):
            i = next((i for i, v in enumerate(p.values) if v is cur), None)
            if i is not None and isinstance(p.keys[i], ast.Constant):
                return [str(p.keys[i].value)]
            return []
        if isinstance(p, ast.keyword) and p.arg:
            return ["detail"] if exc_call(par.get(p)) else [p.arg]
        if isinstance(p, ast.Call) and exc_call(p) and cur in p.args:
            return ["detail"]
        if isinstance(p, (ast.Assign, ast.AnnAssign)):
            out = []
            for tg in (p.targets if isinstance(p, ast.Assign) else [p.target]):
                if isinstance(tg, ast.Subscript) and isinstance(tg.slice, ast.Constant):
                    out.append(str(tg.slice.value))
                elif isinstance(tg, ast.Name) and hop < 1:
                    for u in uses(tg):
                        out += keys_at(u, hop + 1)
            return out
        if isinstance(p, ast.Call) and isinstance(p.func, ast.Attribute) and p.func.attr == "append" and hop < 1:
            t = p.func.value
            if isinstance(t, ast.Name):
                out = []
                for u in uses(t):
                    out += keys_at(u, hop + 1)
                return out
            if isinstance(t, ast.Subscript) and isinstance(t.slice, ast.Constant):
                return [str(t.slice.value)]
        return []

    out = []
    for n in ast.walk(tree):
        t = _str_text(n)
        if t is None or isinstance(par.get(n), ast.JoinedStr):
            continue
        if not detector.search(_EMIT_PH.sub("000", t)):
            continue
        for k in sorted(set(keys_at(n, 0))):
            out.append((n.lineno, t, k))
    return out


def setup_scan_keys(sources, detector, is_message_key, ledger=SETUP_KEY_LEDGER):
    """Every setup hint the backend emits under a constant key must be under a MESSAGE key (the only values
    the boundary reads) or be reviewed in `ledger`. Returns (fails, stale, measured_keys)."""
    fails, seen, measured = [], set(), {}
    for rel, src in sorted(sources.items()):
        for ln, text, key in setup_emissions(src, detector):
            measured[key] = measured.get(key, 0) + 1
            if is_message_key(key):
                continue
            if (rel, key) in ledger:
                seen.add((rel, key))
                continue
            fails.append((f"{rel}:{ln}", key, text[:100]))
    return fails, [k for k in ledger if k not in seen], measured


def _be_app_sources():
    out = {}
    for dp, _d, fs in os.walk(BE_APP):
        for f in fs:
            if f.endswith(".py"):
                p = os.path.join(dp, f)
                if os.path.abspath(p) == os.path.abspath(SETUP_BE_HOME):
                    continue                          # the home's own detector patterns
                out[os.path.relpath(p, BE_APP).replace(os.sep, "/")] = open(p, encoding="utf-8").read()
    return out


def setup_wiring(main_src, reports_src, home_src, fe_home_src):
    """The wires that keep the design from un-wiring. Returns [(label, ok)]."""
    out = []
    i_mw = main_src.find("app.add_middleware(SetupNoticeMiddleware)")
    i_gz = main_src.find("app.add_middleware(GZipMiddleware")
    out.append(("W1 the boundary is registered in main.py, INNERMOST (before GZip — it reads the plain JSON body)",
                i_mw != -1 and i_gz != -1 and i_mw < i_gz))
    m = re.search(r"async def build_payload\(.*?(?=\n(?:async )?def |\Z)", reports_src, re.S)
    out.append(("W2 the outbound report builder (report_registry.build_payload) dereferences setup_notice.neutralize",
                bool(m and re.search(r"\bneutralize\(", _py_code(m.group(0))))))
    code = _py_code(home_src)
    out.append(("W3 the super-admin answer is THE one gate (core.router._require_super_admin), not a re-derived rung",
                "import _require_super_admin" in code and "_platform_admin_rungs" not in code
                and not re.search(r"""\[\s*["']super_admin["']\s*\]|\.get\(\s*["']super_admin""", code)))
    be = re.search(r'^SETUP_NOTICE\s*=\s*"([^"]+)"', home_src, re.M)
    fe = re.search(r'export const SETUP_NOTICE\s*=\s*"([^"]+)"', fe_home_src)
    out.append(("W4 the customer sentence has one wording (frontend SETUP_NOTICE == backend SETUP_NOTICE)",
                bool(be and fe and be.group(1) == fe.group(1))))
    out.append(("W5 the frontend detail is gated by rbac.isPlatformAdmin (the one super-admin predicate)",
                "isPlatformAdmin(" in fe_home_src and "from './rbac'" in fe_home_src))
    return out


def _asgi_run(mw_cls, body_msgs, ctype=b"application/json", path="/api/v1/x", headers=()):
    """Drive a pure-ASGI middleware around a stub app that sends `body_msgs`; return (start, body)."""
    import asyncio
    sent = []

    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 400,
                    "headers": [(b"content-type", ctype), (b"content-length", str(sum(len(b) for b in body_msgs)).encode())]})
        for n, b in enumerate(body_msgs):
            await send({"type": "http.response.body", "body": b, "more_body": n < len(body_msgs) - 1})

    async def receive():
        return {"type": "http.request", "body": b""}

    async def send(msg):
        sent.append(msg)

    scope = {"type": "http", "path": path, "method": "POST", "headers": list(headers)}
    asyncio.run(mw_cls(app)(scope, receive, send))
    start = next(m for m in sent if m["type"] == "http.response.start")
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return start, body


def setup_guard():
    """THE SETUP-INTERNALS LOCK. Returns True when green; prints its own report."""
    import io
    import contextlib
    print("\n— setup internals in customer-facing copy (one home: core/setup_notice.py + lib/setupNotice.tsx; §19.36) —")
    from app.core import setup_notice as sn
    det = sn.SETUP_INTERNAL
    ok = True
    fe = _fe_files()
    all_fails, seen = setup_scan_frontend(fe, det)
    fails, debt_hits, debt_problems = split_setup_debt(all_fails)
    if fails:
        ok = False
        print(f"  FAIL  {len(fails)} migration / SQL-editor mention(s) in rendered frontend copy:")
        for rel, i, term, seg in fails:
            print(f"        {rel}:{i}  [{term}]  {seg}")
        print("        Fix: <SetupNotice detail=\"…\" /> or setupFailed(…) from lib/setupNotice.tsx — the detail reaches the platform super admin only.")
    else:
        print(f"  OK    no NEW setup internals in rendered frontend copy ({len(fe)} files; super-admin pages excused: {len(SETUP_SUPER_ADMIN_PAGES)} + the operator console)")
    if debt_hits:
        # Printed every run, as a defect being carried — not as a pass. See SETUP_PROSE_DEBT.
        print(f"  DEBT  {len(debt_hits)} tenant-facing sentence(s) still name a migration, pinned in SETUP_PROSE_DEBT:")
        for rel, i, term, seg in debt_hits:
            print(f"        {rel}:{i}  [{term}]  {seg}")
        print("        These are REAL §19.36 defects awaiting conversion to <SetupNotice>; the pin may only shrink.")
    for rel, pin, got in debt_problems:
        ok = False
        print(f"  FAIL  SETUP_PROSE_DEBT pins {pin} for {rel} but {got} remain — lower the pin to {got} (the ratchet).")
    po = platform_only_hrefs()
    for rel, why in SETUP_SUPER_ADMIN_PAGES.items():
        m = _page_re.search(rel)
        href = m.group(1) if m else None
        if href not in po:
            ok = False
            print(f"  FAIL  excused page {rel} is NOT platform-only in NAV ({href}) — a tenant can open it; fix its copy instead")
        if rel not in seen:
            ok = False
            print(f"  FAIL  stale super-admin excusal (no technical wording left — remove it): {rel}")
    lay = "\n".join(fe.get(SETUP_OPERATOR_LAYOUT, []))
    if not ("loadOperatorMe(" in lay and "if (!me)" in lay):
        ok = False
        print("  FAIL  the operator console layout no longer fails closed on the server's operator answer — its pages are not excusable")
    bsrc = _be_app_sources()
    bfails, bstale = setup_scan_backend(bsrc, det)
    if bfails:
        ok = False
        print(f"  FAIL  {len(bfails)} backend string(s) name a migration in a shape the boundary would NOT catch:")
        for where, text in bfails:
            print(f"        {where}  {text!r}")
        print("        Fix: say it in a shape SETUP_INTERNAL recognises (\"run migration 071\", \"migration 071 is not applied\"), or drop the internals.")
    else:
        print(f"  OK    every backend string that names a migration is caught by the boundary ({len(bsrc)} modules)")
    if bstale:
        ok = False
        print(f"  FAIL  stale backend allow entr(ies): {bstale}")
    kfails, kstale, measured = setup_scan_keys(bsrc, det, sn.is_message_key)
    if kfails:
        ok = False
        print(f"  FAIL  {len(kfails)} setup hint(s) emitted under a key the boundary does NOT read (it reads only MESSAGE_KEYS, never data):")
        for where, key, text in kfails:
            print(f"        {where}  [{key}]  {text!r}")
        print("        Fix: drop the internals from the text, or emit it under a message key (detail / note / hint / …).")
    else:
        mk = sorted(k for k in measured if sn.is_message_key(k))
        print(f"  OK    every setup hint the backend emits under a key is under a message key — measured: "
              + ", ".join(f"{k}×{measured[k]}" for k in sorted(mk, key=lambda k: -measured[k])))
    if kstale:
        ok = False
        print(f"  FAIL  stale key-ledger entr(ies): {kstale}")
    unused = sorted(k for k in sn.MESSAGE_KEYS if k not in measured and k not in ("detail", "warnings"))
    ok &= _ctl("K1 MESSAGE_KEYS holds no key the backend never emits a hint under (a wider list reads more customer data)"
               + (f" — unused: {unused}" if unused else ""), not unused)
    rd = lambda p: open(p, encoding="utf-8").read() if os.path.exists(p) else ""
    main_src, rep_src, home_src = rd(SETUP_MAIN), rd(SETUP_REPORTS), rd(SETUP_BE_HOME)
    fe_home = "\n".join(fe.get(SETUP_FE_HOME, []))
    for label, good in setup_wiring(main_src, rep_src, home_src, fe_home):
        ok &= _ctl(label, good)

    # ── the boundary's behaviour, DB-free (a hand-driven ASGI app; the gate stubbed) ──────────────────────────
    print("  — the boundary (SetupNoticeMiddleware) —")

    class NotSuper(sn.SetupNoticeMiddleware):
        @staticmethod
        def _is_super_admin(headers):
            return False

    class Super(sn.SetupNoticeMiddleware):
        @staticmethod
        def _is_super_admin(headers):
            return True

    class GateFault(sn.SetupNoticeMiddleware):
        @staticmethod
        def _is_super_admin(headers):
            raise RuntimeError("gate down")

    leak = json.dumps({"detail": "Save failed — is migration 068_ui_label_override.sql applied?"}).encode()
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        st, b = _asgi_run(NotSuper, [leak])
    got = json.loads(b)
    ok &= _ctl("B1 a tenant gets the ONE sentence for a migration-naming detail (the Display Labels defect)",
               got == {"detail": sn.SETUP_NOTICE})
    ok &= _ctl("B2 …the content-length is recomputed", dict(st["headers"]).get(b"content-length") == str(len(b)).encode())
    ok &= _ctl("B3 …and the technical detail is written to the server log", "068_ui_label_override.sql" in err.getvalue())
    _, b = _asgi_run(Super, [leak])
    ok &= _ctl("B4 the platform super admin sees the detail unchanged", b == leak)
    with contextlib.redirect_stderr(io.StringIO()):
        _, b = _asgi_run(GateFault, [leak])
    ok &= _ctl("B5 a gate fault hides the detail (fail closed)", json.loads(b) == {"detail": sn.SETUP_NOTICE})
    plain = json.dumps({"rows": [{"plan": "Port-in Migration", "n": 3}], "note": "All caught up."}).encode()
    _, b = _asgi_run(NotSuper, [plain])
    ok &= _ctl("B6 a response with no hint is returned as the SAME bytes object", b is plain)
    _, b = _asgi_run(NotSuper, [b"run migration 071"], ctype=b"text/csv")
    ok &= _ctl("B7 a non-JSON body (a CSV / file download) streams through untouched", b == b"run migration 071")
    with contextlib.redirect_stderr(io.StringIO()):
        _, b = _asgi_run(NotSuper, [leak[:20], leak[20:]])
    ok &= _ctl("B8 a JSON body sent in chunks is still read whole", json.loads(b) == {"detail": sn.SETUP_NOTICE})
    _, b = _asgi_run(NotSuper, [leak], path="/openapi.json")
    ok &= _ctl("B9 the developer surfaces (/openapi.json, /docs) are left verbatim", b == leak)
    mixed = {"note": "Totals are in. The ledger needs migration 251 to refresh. Other text stays.",
             "hint": "{'code': 'PGRST205', 'message': \"Could not find the table 'hr.x' in the schema cache\"}"}
    new, orig = sn.neutralize(mixed)
    ok &= _ctl("B10 a longer note keeps its other sentences; a raw PostgREST not-applied error is neutralized",
               new["note"] == "Totals are in. " + sn.SETUP_NOTICE + " Other text stays."
               and new["hint"] == sn.SETUP_NOTICE and len(orig) == 2)
    corpus = [t for src in bsrc.values() for _, t in _py_joined_literals(src) if det.search(t)]
    ok &= _ctl(f"B11 the byte prefilter admits every detected backend string ({len(corpus)}) under every message key",
               bool(corpus) and all(sn.may_carry_hint(json.dumps({k: t}).encode()) for t in corpus for k in ("detail", "note")))
    nested = {"ready": False, "config": {"note": "Run migration 245 first."}, "warnings": ["Migration 274 not applied yet."]}
    new, orig = sn.neutralize(nested)
    ok &= _ctl("B12 a nested config dict's note and a warnings list of strings are read",
               new["config"]["note"] == sn.SETUP_NOTICE and new["warnings"] == [sn.SETUP_NOTICE] and len(orig) == 2)

    # ── DATA IS NEVER TOUCHED (coordinator review 2026-09-29) ─────────────────────────────────────────────────
    print("  — data is never touched —")
    data_cells = ["Pending Migration", "Port-in Migration", "Migration 100", "migration 1017 customers",
                  "Run migration 071 first", "fixed in the Supabase SQL editor", "relation \"x\" does not exist"]
    rows = [{"plan": c, "status": c, "note": c, "notes": c, "detail": c, "message": c, "rep": "Miguel"} for c in data_cells]
    for label, payload in [
        ("D1 report rows whose cells (incl. note / detail / message columns) say 'Pending Migration', 'Port-in Migration', "
         "'Migration 100', 'migration 1017 customers', 'run migration 071', 'Supabase SQL editor'", {"rows": rows, "count": 7}),
        ("D2 the same rows nested in a data dict ({by_store: {S1: {rows: […]}}})", {"by_store": {"S1": {"rows": rows}}}),
        ("D3 a bare JSON list body", rows),
        ("D4 a customer's own record keys (notes / status / label / description) at the top level",
         {"id": 7, "notes": "moved to the Supabase SQL editor", "status": "Pending Migration", "label": "Migration 100",
          "description": "run migration 071 at the store"}),
        ("D5 a customer note under `note` that merely mentions a carrier migration", {"note": "Customer asked about Port-in Migration pricing."}),
    ]:
        body = json.dumps(payload).encode()
        with contextlib.redirect_stderr(io.StringIO()):
            _, b = _asgi_run(NotSuper, [body])
        new, orig = sn.neutralize(payload)
        ok &= _ctl(label + " → byte-identical, SAME object", b is body and new is payload and orig == [])
    rep_payload = {"title": "Hours Approval", "subtitle": "Pay period 1–15", "sheets": [{"rows": rows}]}
    new, orig = sn.neutralize(rep_payload)
    ok &= _ctl("D6 a mailed report's sheets / rows are never read (only its subtitle is)", new is rep_payload and orig == [])

    # ── PERFORMANCE: a multi-MB data body is never parsed ────────────────────────────────────────────────────
    print("  — performance —")
    import time
    big_rows = [{"rep": "Miguel Migration", "plan": "Port-in Migration", "status": "Pending Migration", "i": i,
                 "mrc": 45.0, "store": "Migration Ave"} for i in range(40000)]
    big = json.dumps({"rows": big_rows, "total": 40000}).encode()
    calls = {"n": 0}
    real_loads = sn._loads

    def counting(b):
        calls["n"] += 1
        return real_loads(b)

    sn._loads = counting
    try:
        t0 = time.perf_counter()
        _, b = _asgi_run(NotSuper, [big])
        dt = time.perf_counter() - t0
        ok &= _ctl(f"P1 a {len(big) / 1e6:.1f} MB report body full of 'Migration' / 'Miguel' cells: never json.loads'd "
                   f"(parses: {calls['n']}), returned as the SAME bytes object — {dt * 1000:.0f} ms through the middleware",
                   b is big and calls["n"] == 0)
        noted = json.dumps({"rows": [dict(r, note="Pending Migration") for r in big_rows[:20000]]}).encode()
        calls["n"] = 0
        t0 = time.perf_counter()
        _, b = _asgi_run(NotSuper, [noted])
        dt2 = time.perf_counter() - t0
        ok &= _ctl(f"P2 worst case — rows carry a `note` column saying 'Pending Migration' ({len(noted) / 1e6:.1f} MB): "
                   f"parsed once ({calls['n']}), walked without entering the rows, SAME bytes object — {dt2 * 1000:.0f} ms",
                   b is noted and calls["n"] == 1)
        t0 = time.perf_counter()
        hit = sn.may_carry_hint(big)
        dt3 = time.perf_counter() - t0
        ok &= _ctl(f"P3 the key-aware prefilter on the {len(big) / 1e6:.1f} MB body: {dt3 * 1000:.1f} ms, verdict no-parse", not hit)
    finally:
        sn._loads = real_loads

    # ── negative controls — a lock that cannot go red proves nothing ────────────────────────────────────────────
    print("  — negative controls —")
    page = "app/(platform)/admin/labels/page.tsx"
    base = fe.get(page, [])
    f0, _ = setup_scan_frontend({page: base}, det)
    f1, _ = setup_scan_frontend({page: base + ["        Needs migration <code>068_ui_label_override.sql</code>. Edits show on the next sidebar load."]}, det)
    ok &= _ctl("N1 the owner's Display Labels line put back → RED (the defect reproduced)", len(f1) > len(f0))
    f2, _ = setup_scan_frontend({page: base + ["      setMsg((e instanceof Error && e.message) || 'Save failed — is migration 071 applied?')"]}, det)
    ok &= _ctl("N2 a toast fallback naming a migration → RED", len(f2) > len(f0))
    f3, _ = setup_scan_frontend({page: base + ["        <SetupNotice detail=\"068_ui_label_override.sql\" />",
                                              "        <SetupNotice detail={'mig 071'} lead=\"Showing the defaults.\" />"]}, det)
    ok &= _ctl("N3 the migration name as <SetupNotice detail=…/> (super-admin only) → GREEN", len(f3) == len(f0))
    f4, _ = setup_scan_frontend({page: base + ["  // run migration 068_ui_label_override.sql first (a comment is prose)",
                                              "  const x = useState<string[]>([])   // mig 247 — trailing comment"]}, det)
    ok &= _ctl("N4 a migration in a comment / trailing comment → GREEN", len(f4) == len(f0))
    f5, _ = setup_scan_frontend({page: base + ["        <b>1007_onboarding_intake_state.sql</b>"]}, det)
    ok &= _ctl("N5 a bare .sql file name in JSX (no spaces) → RED", len(f5) > len(f0))
    f6, _ = setup_scan_frontend({page: base + ["        Run it in the Supabase SQL editor, then reload."]}, det)
    ok &= _ctl("N6 'Supabase SQL editor' prose → RED", len(f6) > len(f0))
    exc = {**SETUP_SUPER_ADMIN_PAGES, page: "not platform-only on purpose"}
    ok &= _ctl("N7 an excusal of a tenant page is refused (admin/labels is not platform-only in NAV)", "/admin/labels" not in po)
    _, s8 = setup_scan_frontend({page: ["  const a = 1", "  return <div>Display labels</div>"]}, det, exc)
    ok &= _ctl("N8 an excusal whose page carries no technical wording is stale → RED", page not in s8)
    bb = {"commcalc/x.py": 'raise HTTPException(500, "The ledger migration is still outstanding: " + str(e))\n'}
    b9, _ = setup_scan_backend(bb, det)
    ok &= _ctl("N9 a backend message naming a migration in a shape the boundary misses → RED", bool(b9))
    bb = {"commcalc/x.py": 'raise HTTPException(500, "could not save (is migration "\n    f"{MIG} applied?): {e}")\n'
                           'print("run migration 071 — operator log")\nX = {"migration": MIG}\n'}
    b10, _ = setup_scan_backend(bb, det)
    ok &= _ctl("N10 a split / f-string hint the boundary catches, a log line, a dict key → GREEN", not b10)
    # N10a/b/c — THE READER IS NOT ALLOWED TO GO BLIND (§CORE-32, found 2026-11-04). N10 above went
    # red on Python 3.13 and green on 3.11, which is the trap: PEP 701 stopped making an f-string one
    # STRING token, so from 3.12 the reader saw no f-string at all and the split hint above lost its
    # second half. These three assert the capability itself, on WHATEVER interpreter is running, so a
    # future tokenisation change fails here instead of quietly muting the whole lock.
    bb = {"commcalc/x.py": 'raise HTTPException(500, f"the ledger is waiting on migration {MIG}")\n'}
    b10a, _ = setup_scan_backend(bb, det)
    ok &= _ctl("N10a a hint written ONLY as an f-string, which the detector does NOT recognise → RED "
               f"(python {sys.version_info.major}.{sys.version_info.minor})", bool(b10a))
    seen = [t for _ln, t in _hl.py_string_expressions('x = f"migration {MIG} applied"')]
    ok &= _ctl("N10b the reader sees an f-string on this interpreter, interpolation as a value",
               seen == ["migration 000 applied"])
    joined = [t for _ln, t in _hl.py_string_expressions(
        'raise E(500, "is migration "\n    f"{MIG} applied?")\n')]
    ok &= _ctl("N10c …and joins a literal to the f-string beside it (the shape N10 plants)",
               joined == ["is migration 000 applied?"])
    _, s11 = setup_scan_backend({}, det, {("commcalc/x.py", "nowhere"): "stale on purpose"})
    ok &= _ctl("N11 a stale backend allow entry → RED", bool(s11))
    w1 = lambda w: w[next(k for k in w if k.startswith("W1"))]
    w = dict(setup_wiring(main_src.replace("app.add_middleware(SetupNoticeMiddleware)", ""), rep_src, home_src, fe_home))
    ok &= _ctl("N12 the boundary unregistered → RED", not w1(w))
    moved = main_src.replace("app.add_middleware(SetupNoticeMiddleware)", "") + "\napp.add_middleware(SetupNoticeMiddleware)\n"
    ok &= _ctl("N13 the boundary registered OUTER of GZip (it would read compressed bytes) → RED",
               not w1(dict(setup_wiring(moved, rep_src, home_src, fe_home))))
    w = dict(setup_wiring(main_src, rep_src.replace("_sn.neutralize(payload)", "(payload, [])"), home_src, fe_home))
    ok &= _ctl("N14 the report builder stops dereferencing neutralize → RED", not w[next(k for k in w if k.startswith("W2"))])
    w = dict(setup_wiring(main_src, rep_src, home_src + '\ndef _x(r):\n    return r.get("super_admin")\n', fe_home))
    ok &= _ctl("N15 a re-derived super-admin rung in the home → RED", not w[next(k for k in w if k.startswith("W3"))])
    w = dict(setup_wiring(main_src, rep_src, home_src, fe_home.replace("Contact support", "Call us")))
    ok &= _ctl("N16 the frontend sentence drifts from the backend's → RED", not w[next(k for k in w if k.startswith("W4"))])
    k17, _, _ = setup_scan_keys({"commcalc/x.py": 'def f():\n    return {"banner": "Run migration 071 first."}\n'}, det, sn.is_message_key)
    ok &= _ctl("N17 a setup hint returned under a non-message key (`banner`) → RED", bool(k17))
    k18, _, _ = setup_scan_keys({"commcalc/x.py":
        'MSG = "run migration 071 first"\n'
        'def f(e):\n    if e:\n        raise HTTPException(500, f"could not save — is migration {MIG} applied? {e}")\n'
        '    warn = []\n    warn.append("Migration 274 not applied yet.")\n'
        '    return {"note": "Needs migration 621.", "hint": MSG, "warnings": warn, "rows": []}\n'}, det, sn.is_message_key)
    ok &= _ctl("N18 hints under detail / note / hint / a warnings list (direct, one-hop constant, appended local) → GREEN", not k18)
    k19, _, _ = setup_scan_keys({"commcalc/x.py": 'MSG = "run migration 071 first"\ndef f():\n    return {"label": MSG}\n'},
                                det, sn.is_message_key)
    ok &= _ctl("N19 a hint constant used one hop away under a non-message key (`label`) → RED", bool(k19))
    _, s20, _ = setup_scan_keys({}, det, sn.is_message_key, {("commcalc/x.py", "banner"): "stale on purpose"})
    ok &= _ctl("N20 a stale key-ledger entry → RED", bool(s20))
    new, _ = sn.neutralize({"rows": [{"note": "Run migration 071 first."}]})
    ok &= _ctl("N21 a hint INSIDE a list outside a message key is left alone (data is never entered) — by design",
               new["rows"][0]["note"] == "Run migration 071 first.")
    print("  " + ("OK — the setup-internals lock holds." if ok else "FAIL — the setup-internals lock is open."))
    return ok


# ══ INFRA NAMES — no database / hosting identifiers in customer-facing copy (owner 2026-10-02, §19.38) ══════════
# Owner: "hide database names from the users". §19.36 took the MIGRATION class out of customer copy and named what it
# left: the ePay sweep tooltips said "→ raw_comp_report", the Notify page said "set RESEND_API_KEY + NOTIFY_FROM_EMAIL
# on Railway", the payroll drill-down said "storeops.manual_hours entries". THE CLASS: an internal STORAGE or
# INFRASTRUCTURE identifier — a schema-qualified table (`commcalc.store_mapping`), a bare table / view identifier
# (`raw_sales`, `rep_commissions`), an environment-variable name, a hosting vendor (Supabase / Railway / Vercel /
# Postgres / PostgREST) — in rendered copy or an API message. The SAME homes as §SETUP, extended, not a sibling:
#   · the words: frontend copy is reworded at source; a feed shown in several places reads lib/sourceLabels.ts;
#   · the boundary: core/setup_notice.SYSTEM_INTERNAL → SYSTEM_NOTICE (runtime DB errors interpolated into a message,
#     the one thing that cannot be reworded at source), read by the SAME middleware under the SAME MESSAGE_KEYS;
#   · this lock: the SAME display-copy extractor (display_copy), the SAME comment / `detail=` handling (_setup_code),
#     the SAME super-admin excusals (SETUP_SUPER_ADMIN_PAGES — NAV-verified by §SETUP — and the operator tree), the
#     SAME backend emission finder (setup_emissions) judged under the SAME is_message_key, AFTER the boundary has run.
# NOTHING IS LISTED BY HAND that the code already says. The vocabulary is DERIVED each build: schemas and tables /
# views from every CREATE in database/migrations plus data_lineage_registry's ingest tables (the ONE place code names
# a feed table); env names from config.Settings' fields and every os.getenv / os.environ / _env read in backend/app
# plus every process.env read in frontend/src. So a carrier or product code in ALL-CAPS (ATU_MI, TWP_ALL, BYOD_ACT)
# is never mistaken for an env var — only a name the code actually reads from the environment is one. A bare table
# name needs an underscore (so "stores", "employees" — English words — never trip it).
INFRA_CONFIG = os.path.join(ROOT, "backend", "app", "core", "config.py")
INFRA_VENDORS = ("Supabase", "Railway", "Vercel", "PostgREST", "PostgreSQL", "Postgres", "pg_cron")
INFRA_HOSTS = ("supabase.co", "railway.app", "vercel.app")
INFRA_FE_LABELS = "lib/sourceLabels.ts"          # the one frontend home of a feed's plain name
_CREATE_REL = re.compile(r"\bcreate\s+(?:or\s+replace\s+)?(?:materialized\s+)?(?:table|view)\s+(?:if\s+not\s+exists\s+)?"
                         r"(?:\"?([a-z_][a-z0-9_]*)\"?\.)?\"?([a-z_][a-z0-9_]*)", re.I)
_CREATE_SCHEMA = re.compile(r"\bcreate\s+schema\s+(?:if\s+not\s+exists\s+)?\"?([a-z_][a-z0-9_]*)", re.I)
_ENV_FIELD = re.compile(r"^    ([A-Z][A-Z0-9_]+)\s*:", re.M)
_ENV_READ_PY = re.compile(r"""(?:getenv|environ\.get|environ\[|_env)\(?\s*["']([A-Z][A-Z0-9_]+)["']""")
_ENV_READ_TS = re.compile(r"process\.env\.([A-Z][A-Z0-9_]+)")
# Platform-only pages beyond §SETUP's list whose SUBJECT is the platform's own configuration. Each is VERIFIED
# platform-only at every NAV occurrence (the same rbac reader §SETUP uses); one that no longer names anything is stale.
INFRA_SUPER_ADMIN_PAGES = _follow_the_screens({
    "app/(platform)/admin/tenants/page.tsx":
        "/admin/tenants — Companies (Tenants), Super Admin Toolbox: the tenant-isolation switches it explains ARE env vars",
})# Reviewed (file relative to frontend/src, a substring of the line) -> reason. Stale FAILS.
INFRA_FE_ALLOW = {}
# Reviewed (file relative to backend/app, a signature substring of the string) -> reason. Each is a string a TENANT
# never reads (a super-admin-only endpoint) or an API FIELD name the caller itself sends. Stale FAILS.
INFRA_BACKEND_ALLOW = {
    ("core/tenant_middleware.py", "PostgREST health and the connection pool"):
        "the identity-outage failure_log row is written under the PLATFORM org (_PLATFORM_ORG_ID) — no tenant reads it; "
        "its remediation names the IDENTITY_BACKEND_503 break-glass on purpose (harness_identity_backend_503 pins it)",
}


def infra_registry(fe_files=None):
    """(schemas, tables, envs) — DERIVED from the code, never listed (see the section header)."""
    schemas, tables, envs = set(), set(), set()
    for f in os.listdir(MIGRATIONS):
        if not f.endswith(".sql"):
            continue
        src = open(os.path.join(MIGRATIONS, f), encoding="utf-8", errors="ignore").read()
        schemas |= {s.lower() for s in _CREATE_SCHEMA.findall(src)}
        for s, t in _CREATE_REL.findall(src):
            if s:
                schemas.add(s.lower())
            tables.add(t.lower())
    from app.modules.commcalc import data_lineage_registry as dl
    tables |= set(dl.all_ingest_tables())
    envs |= set(_ENV_FIELD.findall(open(INFRA_CONFIG, encoding="utf-8").read()))
    for dp, _d, fs in os.walk(BE_APP):
        for f in fs:
            if f.endswith(".py"):
                envs |= set(_ENV_READ_PY.findall(open(os.path.join(dp, f), encoding="utf-8").read()))
    for lines in (fe_files if fe_files is not None else _fe_files()).values():
        envs |= set(_ENV_READ_TS.findall("\n".join(lines)))
    schemas -= {"public", "if", "or"}
    return schemas, tables, {e for e in envs if "_" in e}


def infra_regex(schemas, tables, envs):
    """ONE detector, four named classes. Case-SENSITIVE: tables are lower-case identifiers, env names exact, vendors
    capitalised — `import { supabase }` (code) and ATU_MI (a carrier code) are not hits."""
    alt = lambda xs: "|".join(sorted((re.escape(x) for x in xs), key=len, reverse=True))
    return re.compile(
        r"(?P<schema_table>(?<![\w.])(?:" + alt(schemas) + r")\.(?:" + alt(tables) + r"|[a-z][a-z0-9]*_[a-z0-9_]+|000)\b)"
        r"|(?P<table>(?<![\w.$/-])(?:" + alt(t for t in tables if "_" in t) + r")\b(?!\s*\??:|\())"
        r"|(?P<env>(?<![\w.])(?:" + alt(envs) + r"|NEXT_PUBLIC_[A-Z0-9_]+)\b|(?<![\w.])(?:"
        + alt({e.split("_")[0] for e in envs}) + r")_\*)"
        r"|(?P<vendor>\b(?:" + alt(INFRA_VENDORS) + r")\b|\b[\w-]+\.(?:" + alt(INFRA_HOSTS) + r")\b)")


_JSX_TOKEN = re.compile(r">\s*([^<>{}\s]+)\s*<")
# A table name the API sends as DATA (`target_table` / `source_table` / `table`) rendered as it came — `{r.target_table}`,
# `${drill.source_table}`, `<code>{sb.table}</code>` — is the same leak at run time. It renders through sourceLabel().
# An attribute VALUE (`value={t.source_table}`, `key={…}`) is code, not copy.
_TABLE_FIELD = re.compile(r"(?<![=\w])(?:\{|\$\{)\s*[\w.?!]*\.(?:target_table|source_table|table)\s*"
                          r"(?:\|\|\s*(?:'[^']*'|\"[^\"]*\")\s*)?\}")


def infra_segments(rel, code):
    """The display copy of a line for THIS axis: the one extractor's segments (display_copy) with `{expr}` /
    `${expr}` dropped (an identifier inside an expression is code, not copy), plus a lone token between two tags —
    `<code>RESEND_API_KEY</code>` renders even though it has no space."""
    segs = [_strip_braces(s) for s in display_copy(rel, code)]
    if rel.endswith(".tsx"):
        segs += _JSX_TOKEN.findall(code)
    return segs


def infra_scan_frontend(files, rx, excused=None, allow=None, seen_pages=None):
    """files: {rel: [lines]}. An infra identifier in a display segment, or a table field rendered raw, FAILS outside
    the excusals (§SETUP's NAV-verified super-admin pages + INFRA_SUPER_ADMIN_PAGES, the operator tree) and the
    reviewed allow list. Returns (fails, stale); `seen_pages` collects the excused pages that do name something."""
    excused = {**SETUP_SUPER_ADMIN_PAGES, **INFRA_SUPER_ADMIN_PAGES} if excused is None else excused
    allow = INFRA_FE_ALLOW if allow is None else allow
    fails, seen = [], set()
    for rel, lines in sorted(files.items()):
        if rel == SETUP_FE_HOME or rel == INFRA_FE_LABELS:
            continue
        if rel in excused or rel.startswith(SETUP_OPERATOR_TREE):
            if seen_pages is not None and any(rx.search(seg) for ln in lines for seg in infra_segments(rel, ln)):
                seen_pages.add(rel)
            continue
        for i, (ln, is_cmt) in enumerate(comment_lines(lines), 1):
            if is_cmt:
                continue
            code = _setup_code(ln)
            hit = None
            for seg in infra_segments(rel, code):
                m = rx.search(seg)
                if m:
                    hit = (m.lastgroup, m.group(0), seg[:110])
                    break
            if not hit:
                m = _TABLE_FIELD.search(code)
                if m:
                    hit = ("table_field", m.group(0), code.strip()[:110])
            if not hit:
                continue
            key = next((k for k in allow if k[0] == rel and k[1] in ln), None)
            if key:
                seen.add(key)
                continue
            fails.append((rel, i) + hit)
    return fails, [k for k in allow if k not in seen]


def infra_scan_backend(sources, rx, is_message_key, neutralize_text, allow=None):
    """Every string the backend emits under a MESSAGE key (setup_emissions — the §SETUP AST finder) is read the way a
    tenant receives it: AFTER the boundary (`neutralize_text`). An infra identifier still in it FAILS unless reviewed.
    Placeholders read as '000' (`commcalc.{t}` → `commcalc.000`). Returns (fails, stale)."""
    allow = INFRA_BACKEND_ALLOW if allow is None else allow
    fails, seen = [], set()
    for rel, src in sorted(sources.items()):
        if not (rx.search(src) or rx.search(_EMIT_PH.sub("000", src))):
            continue                                  # no identifier anywhere in the module — skip the AST pass
        for ln, text, key in setup_emissions(src, rx):
            if not is_message_key(key):
                continue
            m = rx.search(neutralize_text(_EMIT_PH.sub("000", text)))
            if not m:
                continue
            k = next((a for a in allow if a[0] == rel and a[1] in text), None)
            if k:
                seen.add(k)
                continue
            fails.append((f"{rel}:{ln}", key, m.lastgroup, m.group(0), text[:110]))
    return fails, [k for k in allow if k not in seen]


def infra_wiring(home_src, fe_label_src, tables):
    """The wires that keep this axis from un-wiring. Returns [(label, ok)]."""
    out = []
    code = _py_code(home_src)
    m = re.search(r"^def neutralize_text\(.*?(?=^def |\Z)", code, re.M | re.S)
    out.append(("IW1 the boundary's neutralize_text dereferences is_system_internal → SYSTEM_NOTICE (runtime DB errors)",
                bool(m and re.search(r"elif is_system_internal\(part\):\s*\n\s*out\.append\(SYSTEM_NOTICE\)", m.group(0)))))
    m = re.search(r"^_MARKERS\s*=\s*\((.*?)\)\n", code, re.M | re.S)
    out.append(("IW2 the byte prefilter carries the SYSTEM_INTERNAL markers (else a runtime error is never parsed)",
                bool(m and all(t in m.group(1) for t in ('b"duplicate key"', 'b"permission denied for"', 'b"postgrest"')))))
    # ── §CORE-112: the interpreter's own report is the other half of the same `{e}` ────────────────
    out.append(("IW5 the byte prefilter carries the §CORE-112 markers too (else `… : ValueError: …` is never parsed)",
                bool(m and all(t in m.group(1) for t in ('b"error:"', 'b"exception:"', 'b"traceback (most recent"')))))
    rx = re.search(r"^SYSTEM_INTERNAL\s*=\s*re\.compile\((.*?)\), re\.I\)", code, re.M | re.S)
    out.append(("IW6 SYSTEM_INTERNAL detects an exception REPORT, case-sensitively (`re.I` would make 'Terror:' and "
                "'an error:' match a customer's own copy)",
                bool(rx and "(?-i:" in rx.group(1)
                     and re.search(r"\(\?-i:.*Error\|Exception.*\)", rx.group(1)))))
    keys = set(re.findall(r"^\s+([a-z][a-z0-9_]*)\s*:", fe_label_src, re.M))
    out.append(("IW3 every key of the frontend feed-label home (lib/sourceLabels.ts) is a REGISTERED table — no stale name"
                + (f" — unknown: {sorted(keys - tables)}" if keys - tables else ""), bool(keys) and keys <= tables))
    src = open(os.path.abspath(__file__), encoding="utf-8").read()
    body = src[src.index("def infra_segments("):src.index("def infra_scan_frontend(")]
    out.append(("IW4 the infra scan dereferences the one display-copy extractor (display_copy)", "display_copy(rel, code)" in body))
    return out


def infra_guard():
    """THE INFRA-NAMES LOCK (§19.38). Returns True when green; prints its own report."""
    import io
    import contextlib
    import time
    print("\n— database / hosting names in customer-facing copy (homes: core/setup_notice.py + lib/sourceLabels.ts; §19.38) —")
    from app.core import setup_notice as sn
    ok = True
    t0 = time.perf_counter()
    fe = _fe_files()
    schemas, tables, envs = infra_registry(fe)
    rx = infra_regex(schemas, tables, envs)
    t_reg = time.perf_counter() - t0
    print(f"  ..    derived: {len(schemas)} schemas, {len(tables)} tables/views, {len(envs)} env names ({t_reg * 1000:.0f} ms)")
    ok &= _ctl("R1 the registries are derived, not empty (commcalc / storeops schemas; raw_comp_report, raw_mi, "
               "payroll_change_log tables; RESEND_API_KEY, NEXT_PUBLIC_SUPABASE_URL, GOOGLE_SERVICE_ACCOUNT_JSON env names)",
               {"commcalc", "storeops", "core"} <= schemas
               and {"raw_comp_report", "raw_mi", "payroll_change_log", "store_mapping"} <= tables
               and {"RESEND_API_KEY", "NEXT_PUBLIC_SUPABASE_URL", "GOOGLE_SERVICE_ACCOUNT_JSON"} <= envs)
    t0 = time.perf_counter()
    seen_pages = set()
    ffails, fstale = infra_scan_frontend(fe, rx, seen_pages=seen_pages)
    t_fe = time.perf_counter() - t0
    po = platform_only_hrefs()
    for rel in INFRA_SUPER_ADMIN_PAGES:
        m = _page_re.search(rel)
        if not m or m.group(1) not in po:
            ok = False
            print(f"  FAIL  excused page {rel} is NOT platform-only in NAV — a tenant can open it; fix its copy instead")
        if rel not in seen_pages:
            ok = False
            print(f"  FAIL  stale infra excusal (the page names nothing any more — remove it): {rel}")
    if ffails:
        ok = False
        print(f"  FAIL  {len(ffails)} database / hosting name(s) in rendered frontend copy:")
        for rel, i, cls, term, seg in ffails:
            print(f"        {rel}:{i}  [{cls}: {term}]  {seg}")
        print("        Fix: say it in business words (a feed's plain name: sourceLabel() in lib/sourceLabels.ts — also for a table"
              " the API sends as data); a technical detail for the platform team rides <SetupNotice detail=…/>.")
    else:
        print(f"  OK    no database / hosting names in rendered frontend copy ({len(fe)} files; excused: the §SETUP super-admin pages + "
              f"{len(INFRA_SUPER_ADMIN_PAGES)} platform-only page(s) + the operator console)")
    if fstale:
        ok = False
        print(f"  FAIL  stale frontend allow entr(ies): {fstale}")
    bsrc = _be_app_sources()
    t0 = time.perf_counter()
    bfails, bstale = infra_scan_backend(bsrc, rx, sn.is_message_key, sn.neutralize_text)
    t_be = time.perf_counter() - t0
    if bfails:
        ok = False
        print(f"  FAIL  {len(bfails)} backend message string(s) still name a database / hosting identifier AFTER the boundary:")
        for where, key, cls, term, text in bfails:
            print(f"        {where}  [{key} · {cls}: {term}]  {text!r}")
        print("        Fix: reword at source in business words (the boundary rewrites only runtime database errors).")
    else:
        print(f"  OK    every backend message-keyed string is free of database / hosting names after the boundary ({len(bsrc)} modules)")
    if bstale:
        ok = False
        print(f"  FAIL  stale backend allow entr(ies): {bstale}")
    rd = lambda p: open(p, encoding="utf-8").read() if os.path.exists(p) else ""
    home_src = rd(SETUP_BE_HOME)
    fe_labels = "\n".join(fe.get(INFRA_FE_LABELS, []))
    for label, good in infra_wiring(home_src, fe_labels, tables):
        ok &= _ctl(label, good)

    # ── the boundary's sibling detector, DB-free (the same stubbed ASGI app as §SETUP) ─────────────────────────────
    print("  — the boundary: runtime database errors (SYSTEM_INTERNAL → SYSTEM_NOTICE) —")

    class NotSuper(sn.SetupNoticeMiddleware):
        @staticmethod
        def _is_super_admin(headers):
            return False

    class Super(sn.SetupNoticeMiddleware):
        @staticmethod
        def _is_super_admin(headers):
            return True

    pg = ("Could not save the store. {'code': '23505', 'details': 'Key (org_id, code)=(f4f1, S1) already exists.', "
          "'hint': None, 'message': 'duplicate key value violates unique constraint \"stores_org_id_code_key\"'}")
    leak = json.dumps({"detail": pg}).encode()
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        _, b = _asgi_run(NotSuper, [leak])
    ok &= _ctl("S1 a PostgREST duplicate-key error dict in `detail` reaches a tenant as the lead sentence + SYSTEM_NOTICE "
               "(no constraint, column or key value)",
               json.loads(b) == {"detail": "Could not save the store. " + sn.SYSTEM_NOTICE})
    ok &= _ctl("S2 …the original goes to the server log", "stores_org_id_code_key" in err.getvalue())
    _, b = _asgi_run(Super, [leak])
    ok &= _ctl("S3 …and the platform super admin sees it unchanged", b == leak)
    samples = [
        "permission denied for table raw_mi",
        'null value in column "store_id" of relation "daily_closing" violates not-null constraint',
        "insert or update on table \"x\" violates foreign key constraint \"x_store_fkey\"",
        "invalid input syntax for type uuid: \"abc\"",
        "postgrest.exceptions.APIError: {'message': 'boom'}",
        "httpx.ConnectError: etxdalernqqtwjcrtcuj.supabase.co unreachable",
        "canceling statement due to statement timeout",
    ]
    ok &= _ctl(f"S4 each runtime shape ({len(samples)}: permission / not-null / FK / input syntax / APIError / host / timeout)"
               " is neutralized and admitted by the byte prefilter under detail and note",
               all(sn.neutralize_text("Save failed: " + s) == sn.SYSTEM_NOTICE for s in samples)
               and all(sn.may_carry_hint(json.dumps({k: "Save failed: " + s}).encode()) for s in samples for k in ("detail", "note")))
    ok &= _ctl("S5 a setup error keeps the SETUP sentence (precedence): 'relation \"commcalc.x\" does not exist' → SETUP_NOTICE",
               sn.neutralize_text('relation "commcalc.x" does not exist') == sn.SETUP_NOTICE)
    plain = ["Duplicate store code — pick another.", "Permission denied: your role cannot edit pay.",
             "Postgres-style dates (YYYY-MM-DD) only.", "The key value must be a number."]
    ok &= _ctl("S6 the app's own plain messages ('Duplicate store code', 'Permission denied: your role…') are untouched (SAME object)",
               all(sn.neutralize_text(t) is t for t in plain))
    cells = ["duplicate key value violates unique constraint", "permission denied for table x", "Supabase", "raw_mi",
             "commcalc.store_mapping", "RESEND_API_KEY"]
    rows = [{"note": c, "detail": c, "message": c, "plan": c} for c in cells]
    body = json.dumps({"rows": rows, "count": len(rows)}).encode()
    _, b = _asgi_run(NotSuper, [body])
    new, orig = sn.neutralize({"rows": rows})
    ok &= _ctl("S7 data rows whose note / detail / message cells carry database-error or infra text are never touched "
               "(byte-identical, SAME object)", b is body and orig == [] and new["rows"] is rows)

    # ── ★ §CORE-112 ★ the interpreter's own report, the other half of the same `{e}` ──────────────────────────────
    print("  — the boundary: the interpreter's own exception report (§CORE-112) —")
    reports = [
        # the two production answers, verbatim (access probe run 364, 2026-12-29, commit ff8ce37)
        "payout preview failed: ValueError: invalid literal for int() with base 10: 'or'",
        'liabilities-due failed: ValueError: Invalid isoformat string: "\' or 1=1--"',
        "could not read daily_closing: KeyError: 'store_code'",
        "TypeError: unsupported operand type(s) for +: 'int' and 'str'",
        "save failed: AttributeError: 'NoneType' object has no attribute 'data'",
        "Traceback (most recent call last):",
    ]
    ok &= _ctl(f"S8 each exception-report shape ({len(reports)}: ValueError x2 / KeyError / TypeError / AttributeError / "
               "traceback header) is neutralized and admitted by the byte prefilter under detail and note",
               all(sn.neutralize_text(t) == sn.SYSTEM_NOTICE for t in reports)
               and all(sn.may_carry_hint(json.dumps({k: t}).encode()) for t in reports for k in ("detail", "note")))
    rep = json.dumps({"detail": reports[0]}).encode()
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        _, b = _asgi_run(NotSuper, [rep])
    ok &= _ctl("S9 the measured production answer reaches a tenant as the one sentence (no exception class, no "
               "interpreter message, no handler prefix naming an internal step)",
               json.loads(b) == {"detail": sn.SYSTEM_NOTICE})
    ok &= _ctl("S10 …the original goes to the server log", "invalid literal for int" in err.getvalue())
    _, b = _asgi_run(Super, [rep])
    ok &= _ctl("S11 …and the platform super admin sees it unchanged", b == rep)
    talks = ["Error: pick a store before running this.", "An error occurred while saving — check the entry.",
             "Terror Squad is not a valid vendor name.", "The exception you requested has been recorded.",
             "Value Error Logistics LLC has no store code.", "Mirror the September plan onto October?"]
    ok &= _ctl("S12 ★ NO LOCKOUT ★ copy that only TALKS like an error ('Error: pick a store', 'an error occurred', "
               "'Terror Squad', 'Value Error Logistics') is untouched (SAME object)",
               all(sn.neutralize_text(t) is t for t in talks))

    # ── performance ──────────────────────────────────────────────────────────────────────────────────────────────
    print("  — performance —")
    big = json.dumps({"rows": [{"rep": "Miguel", "plan": "duplicate key value violates unique constraint",
                                "src": "commcalc.raw_mi on Supabase", "i": i} for i in range(40000)], "total": 40000}).encode()
    calls = {"n": 0}
    real_loads = sn._loads

    def counting(x):
        calls["n"] += 1
        return real_loads(x)

    sn._loads = counting
    try:
        t0 = time.perf_counter()
        _, b = _asgi_run(NotSuper, [big])
        dt = time.perf_counter() - t0
        ok &= _ctl(f"P4 a {len(big) / 1e6:.1f} MB body whose ROWS say 'duplicate key value violates…' / 'Supabase': never "
                   f"json.loads'd (parses: {calls['n']}), SAME bytes — {dt * 1000:.0f} ms (bound 500 ms)",
                   b is big and calls["n"] == 0 and dt < 0.5)
    finally:
        sn._loads = real_loads
    ok &= _ctl(f"P5 the static scans stay cheap — registry {t_reg:.1f}s, frontend {t_fe:.1f}s, backend {t_be:.1f}s (bound 30 s each)",
               t_reg < 30 and t_fe < 30 and t_be < 30)

    # ── negative / positive controls ─────────────────────────────────────────────────────────────────────────────
    print("  — controls —")
    page = "app/(platform)/commcalc/epay/sweep/page.tsx"
    base = fe.get(page, [])
    f0, _ = infra_scan_frontend({page: base}, rx)
    red = lambda extra, p=page, b0=base: len(infra_scan_frontend({p: b0 + extra}, rx)[0]) > len(f0)
    ok &= _ctl("I1 the shipped ePay sweep tooltip put back (title=\"… (#100614) → raw_comp_report\") → RED",
               red(['            <label style={{ gap: 6 }} title="Comprehensive Compensation Report (#100614) → raw_comp_report">']))
    ok &= _ctl("I2 a schema-qualified table in JSX text (storeops.manual_hours entries — …) → RED",
               red(["          storeops.manual_hours entries — this table is not read by payroll"]))
    ok &= _ctl("I3 an env-var name in a toast and inside <code> (RESEND_API_KEY / GOOGLE_SERVICE_ACCOUNT_JSON) → RED",
               red(["      setMsg('Email not configured — set RESEND_API_KEY first')"])
               and red(["          <li>Set <code>GOOGLE_SERVICE_ACCOUNT_JSON</code> = that JSON, then redeploy.</li>"]))
    ok &= _ctl("I4 a hosting vendor in copy ('Add it on Railway + redeploy', 'Run it in Supabase') → RED",
               red(["          is not set on the server yet. Add it on Railway + redeploy to enable auto-import."]))
    ok &= _ctl("I5 a bare table in a template literal toast (`Loaded ${n} rows into carrier_commission`) → RED",
               red(["      setMsg(`✅ Loaded ${r.saved} rows into carrier_commission for ${period}.`)"]))
    ok &= _ctl("I6 carrier / product codes in ALL-CAPS copy ('ATU_MI', 'TWP_ALL', 'BYOD_ACT', 'MA_TX', 'SIM_ONLY') → GREEN",
               not red(["          <div>Plans: ATU_MI, TWP_ALL, BYOD_ACT, MA_TX and SIM_ONLY pay the spiff.</div>"]))
    ok &= _ctl("I7 identifiers used as CODE (r.device_model in {…}, ${x.raw_mi}, a fetch key 'raw_mi', a type field, "
               "`import { supabase }`) → GREEN",
               not red(["          <td>{r.device_model || '—'} rows</td>", "      const s = `${x.raw_mi} of ${n} rows`",
                        "      api.get('/commcalc/x', { table: 'raw_mi' })", "  device_model: string | null",
                        "import { supabase, setSessionOrgId } from './supabase'"]))
    ok &= _ctl("I8 the detail for the platform team as <SetupNotice detail=\"commcalc.store_mapping\" /> → GREEN",
               not red(['        <SetupNotice detail="commcalc.store_mapping" lead="No stores yet." />']))
    ok &= _ctl("I9 a comment naming a table / env / vendor → GREEN",
               not red(["  // reads commcalc.raw_mi; RESEND_API_KEY on Railway", "  {/* raw_comp_report on Supabase */}"]))
    # The page is wherever it lives now, not wherever this line was written (§CORE-95).
    sa = _where_it_lives("app/(platform)/admin/fix-requests/page.tsx")
    ok &= _ctl("I10 a NAV-verified super-admin page (admin/fix-requests) may say 'Run this SQL in Supabase' → GREEN (excused)",
               not infra_scan_frontend({sa: fe.get(sa, []) + ["        Run this SQL in Supabase on commcalc.raw_mi"]}, rx)[0]
               and not infra_scan_frontend({"app/(operator)/operator/x/page.tsx": ["   Plan state comes from storeops.tenants on Railway"]}, rx)[0])
    _, s11 = infra_scan_frontend({}, rx, allow={("app/x.tsx", "nowhere"): "stale on purpose"})
    ok &= _ctl("I11 a stale frontend allow entry → RED", bool(s11))
    ok &= _ctl("I11b a table the API sent as data rendered raw ({r.target_table || '—'}, <code>{sb.table}</code>, "
               "`rows in ${drill.source_table}`) → RED; through sourceLabel() or as an attribute value → GREEN",
               red(["              <td>{r.target_table || '—'}</td>"]) and red(["   <b>{k}:</b> <code>{sb.table}</code> rows"])
               and red(["      : `${n} matching row(s) in ${drill.source_table}`}"])
               and not red(["              <td>{sourceLabel(r.target_table) || '—'}</td>",
                            "   <select value={t.source_table || ''} onChange={go}>"]))
    ok &= _ctl("I11c an env-var FAMILY in copy ('set WHATSAPP_* env vars') → RED",
               red(["   <div>⚠️ WhatsApp not configured — set WHATSAPP_* env vars + approve the template.</div>"]))
    bk = lambda src: infra_scan_backend({"commcalc/x.py": src}, rx, sn.is_message_key, sn.neutralize_text)[0]
    ok &= _ctl("I12 backend: an HTTPException naming commcalc.store_mapping / a note naming raw_sales / a detail naming "
               "RESEND_API_KEY / a message saying 'on Railway' → RED (each)",
               bool(bk('raise HTTPException(404, "no commcalc.store_mapping row for this store")\n'))
               and bool(bk('def f():\n    return {"note": "raw_sales carries no cost column", "rows": []}\n'))
               and bool(bk('def f():\n    raise HTTPException(503, detail="Email is off (RESEND_API_KEY unset)")\n'))
               and bool(bk('def f():\n    return {"message": "Set the key on Railway and redeploy."}\n')))
    ok &= _ctl("I13 backend: an f-string reaching into a schema (`commcalc.{table}`) → RED",
               bool(bk('def f(t):\n    raise HTTPException(500, f"could not read commcalc.{t} for this org")\n')))
    ok &= _ctl("I14 backend: a setup hint the boundary replaces whole ('run migration 502 first (commcalc.daily_closing)') → GREEN",
               not bk('def f():\n    raise HTTPException(500, "run migration 502 first (commcalc.daily_closing)")\n'))
    ok &= _ctl("I15 backend: a table name as DATA under a non-message key ({'table': 'raw_mi', 'source': 'commcalc.raw_mi'}) "
               "and a carrier code in a note ('ATU_MI pays $5') → GREEN",
               not bk('def f():\n    return {"table": "raw_mi", "source": "commcalc.raw_mi", "note": "ATU_MI pays $5 per line"}\n'))
    _, s16 = infra_scan_backend({}, rx, sn.is_message_key, sn.neutralize_text, {("commcalc/x.py", "nowhere"): "stale"})
    ok &= _ctl("I16 a stale backend allow entry → RED", bool(s16))
    w = dict(infra_wiring(home_src.replace("elif is_system_internal(part):", "elif False:"), fe_labels, tables))
    ok &= _ctl("I17 the boundary stops dereferencing is_system_internal → RED", not w[next(k for k in w if k.startswith("IW1"))])
    w = dict(infra_wiring(home_src, fe_labels + "\n  raw_no_such_table: 'x',", tables))
    ok &= _ctl("I18 a frontend feed label for a table that does not exist → RED", not w[next(k for k in w if k.startswith("IW3"))])
    w = dict(infra_wiring(home_src.replace('b"error:", b"error("', 'b"never-matches:"'), fe_labels, tables))
    ok &= _ctl("I19 the prefilter loses the §CORE-112 markers (detector present, body never parsed) → RED",
               not w[next(k for k in w if k.startswith("IW5"))])
    w = dict(infra_wiring(home_src.replace("(?-i:\\b[A-Z][A-Za-z0-9]+(?:Error|Exception)\\b)", "\\bNoSuchShape\\b"), fe_labels, tables))
    ok &= _ctl("I20 the exception-report shape is dropped, or stops being case-sensitive → RED",
               not w[next(k for k in w if k.startswith("IW6"))])
    print("  " + ("OK — the infra-names lock holds." if ok else "FAIL — the infra-names lock is open."))
    return ok


if __name__ == "__main__":
    if "--print-pos-vocab" in sys.argv:
        v = pos_vocabulary()
        print(json.dumps({"spellings": v, "regex": pos_regex(v).pattern}, indent=1))
        sys.exit(0)
    main()
