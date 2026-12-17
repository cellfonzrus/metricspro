"""
CommCalc Commission Calculator
All business logic in Python - verified formulas
"""
from typing import Any
import re

from app.modules.commcalc import setup_fee_pay as _sfp

# ONE shared voided token set for pay + display (owner 2026-07-25) — see gp_report.VOID_TOKENS.
from app.modules.commcalc.gp_report import is_voided as _is_voided, VOID_TOKENS as _VOID_TOKENS

DEVICE_DEPTS = {'Android - XP', 'IPHONE - XP', 'TABLET - XP'}

# ── ACTIVATION TYPE: THE ONE PREDICATE (2026-09-21) ───────────────────────────────────────────────
# The token lists that lived here (PREMIUM_ACT / BYOD_ACT / UPGRADE_ACT / _PREMIUM_KEYS) are now the
# HOUSE DEFAULTS of `line_class.HOUSE_TOKENS`, and the classification reads the org's OWN rules
# (accessory_config.activation_details_rules: which FIELDS carry the fact, which TOKENS name each
# class). A POS whose export has no Contract Type column carries the type in the category path or
# the product name; before this, every such tenant earned zero activations here, silently.
# BYTE-IDENTICAL BY CONSTRUCTION under house defaults: `harness_line_class.py` replays the retired
# classifier over every contract-type spelling in the seeds and asserts equality.
from app.modules.commcalc import line_class as _lc
from app.modules.commcalc import kpi_failing as _kpi_failing  # THE built-in KPI set (one home; pure, stdlib)
from app.modules.commcalc import boost_terms as _boost_terms  # THE Boost engine's resolved terms (one home; pure)
from app.modules.commcalc import trade_in_basis as _tib  # THE trade-in basis (one home; pure)
from app.modules.commcalc import kpi_gate as _kpi_gate  # THE KPI qualification gate (one home; pure)
from app.modules.commcalc import achievement_bonus as _bonus  # flat awards for reaching a level (one home; pure)
from app.modules.commcalc import spiff_units as _spiff_units  # WHICH RECORD counts a per-unit spiff (one home; pure)
from app.modules.core import person_identity as _person  # THE order-free person key new joins use (§CORE-08)


def classify_line(row, rules=None):
    """The ONE classifier, over a SALE LINE (a row dict) and the org's resolved rules
    (`line_class.resolve_rules`; None = house defaults). Returns 'byod' | 'upgrade' | 'premium' | None
    — the vocabulary commissions, targets and the Sales Report sum on. None = not a phone-activation
    line (an accessory, a bill payment, a feature)."""
    return _lc.classify_line(row, rules)


def classify_contract_type(ct, rules=None):
    """Compatibility alias: classify a bare CONTRACT-TYPE value (or a whole row) through the one
    predicate. Kept for the proof harnesses that inject a classifier; no app module calls it — every
    caller passes the ROW (`classify_line`), because the fact may live in another column."""
    if isinstance(ct, dict):
        return _lc.classify_line(ct, rules)
    return _lc.classify_line({'contract_type': ct}, rules)

def parse_period(period: str) -> dict:
    months = {
        'january':1,'february':2,'march':3,'april':4,
        'may':5,'june':6,'july':7,'august':8,
        'september':9,'october':10,'november':11,'december':12
    }
    parts = period.lower().split()
    return {
        'month': months.get(parts[0], 1),
        'year': int(parts[1]) if len(parts) > 1 else 2026
    }

def safe_float(v) -> float:
    """Parse a report cell into a float, returning 0.0 for anything unparseable.

    CURRENCY-AWARE (owner 2026-08-30): b2bsoft's "Sales Transaction Details Legacy New with all columns"
    export writes money as TEXT — "$40.00", "1,234.56", accounting negatives "($42.50)". The old
    `float(v or 0)` threw on the "$"/comma and silently returned 0.0, so EVERY Ext Price / GP / Tax read
    as zero: the dollars vanished AND the daily feed's price-coverage guard saw "0 priced rows incoming"
    and refused the whole file every sweep — so nothing after the format switch imported at all. Strip a
    leading currency symbol, thousands commas and surrounding whitespace, and read (…) as a negative,
    before giving up. A genuinely non-numeric cell still returns 0.0 (unchanged); the only values whose
    result changes are currency-formatted strings that used to (wrongly) become 0."""
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        pass
    try:
        s = str(v).strip()
        if not s:
            return 0.0
        neg = s[0] == '(' and s[-1] == ')'   # accounting negative: ($42.50)
        if neg:
            s = s[1:-1].strip()
        for ch in ('$', '£', '€', ','):
            s = s.replace(ch, '')
        s = s.strip()
        if s in ('', '-', '.', '-.', '+'):
            return 0.0
        f = float(s)
        return -f if neg else f
    except (TypeError, ValueError):
        return 0.0


def safe_int(v):
    """Parse a report cell into a Python int, for a column typed INTEGER in Postgres.

    WHY THIS EXISTS (2026-08-09). Every mapper reached for safe_float, which returns a FLOAT even
    for a whole number ('1' -> 1.0). PostgREST serialises that as `1.0`, and Postgres rejects it
    against an integer column:
        invalid input syntax for type integer: "1.0"   (SQLSTATE 22P02)
    That killed the comp upload on ROW 0 — i.e. every row, not a data oddity — the moment the real
    comp mapper was wired into the manual upload path.

    Returns None for blank/unparseable input rather than 0, because on these reports an ABSENT
    quantity is not a quantity of zero, and the columns are nullable. Accepts the Excel float
    spellings the exports actually produce ('1', '1.0', 1.0, ' 2 '). A genuinely fractional value
    is NOT silently truncated — it returns None so the row lands with a NULL you can find, instead
    of quietly rounding a number somebody may later multiply by a rate.
    """
    if v is None:
        return None
    s = str(v).strip()
    if not s or s.lower() in ("nan", "none", "nat", "null"):
        return None
    try:
        f = float(s.replace(",", ""))
    except (TypeError, ValueError):
        return None
    i = int(f)
    return i if i == f else None


def calc_rep_commissions(
    sales: list[dict],
    pay_detail: list[dict], 
    dlar_rep: list[dict],
    dlar_store: list[dict],
    mi_rows: list[dict],
    catalog: list[dict],
    cfg: dict,
    store_mapping: list[dict],
    shifts: list[dict],
    employees: list[dict],
    stores: list[dict],
    period: str,
    name_map: list[dict],
    carrier_mode: str = 'boost',
    metric_keys=None,
    declared_units_by_person=None,
) -> dict:
    """Main calculation function - returns commissions, flags, kpis"""
    
    pm = parse_period(period)
    period_month = pm['month']
    period_year = pm['year']
    
    # ── Config ──────────────────────────────────────────────
    # ONE HOME (2026-10-05). The literal dict that stood here — every rate, spiff and tier threshold
    # with its exact `or` / `is not None` fallback — is now `boost_terms.resolve_terms`, because the
    # employee-facing Payout Structure PDF has to print these SAME numbers and a second copy would
    # print a rate this engine does not pay. Same keys, same order, same fallbacks (including the two
    # known `or 0.10` quirks, documented there): this is a dereference, not a rate change.
    G = _boost_terms.resolve_terms(cfg)
    # WHICH RECORD COUNTS A PER-UNIT SPIFF (§COMMCALC-125). Both are the TENANT'S OWN words, so both
    # are passed in and neither has a house list behind it: a run that did not ask the org identifies
    # nothing and every spiff is reported unanswered rather than silently paid from another tenant's
    # vocabulary (owner directive 2026-10-30).
    _metric_keys = {str(k).strip() for k in (metric_keys or ()) if str(k or "").strip()}
    _declared_units = declared_units_by_person or {}
    _declared_matched = set()
    # Configurable accessory classification (mig 092/093): POS departments/categories/product-keywords
    # that are accessories. Empty → the historical default department 'Ondigo', so pay is unchanged
    # until it's configured. Product keywords cover POS feeds that carry no dept/category.
    _acc_depts = {str(d).strip().lower() for d in (cfg.get('accessory_departments') or []) if str(d).strip()}
    _acc_cats = {str(c).strip().lower() for c in (cfg.get('accessory_categories') or []) if str(c).strip()}
    _acc_kws = {str(k).strip().lower() for k in (cfg.get('accessory_product_keywords') or []) if str(k).strip()}
    # DEVICE SET-UP FEE recognition (owner 2026-08-01). Historically this was the hard-coded literal
    # `'Device Setup Charge' in product` RIGHT HERE on the pay path, while the REPORT path
    # (router._is_setup_fee, mig 217) read the tenant's own `accessory_config.setup_fee_keywords`. So a
    # tenant who edited that list moved every report and NOT their pay. Both now read the SAME list.
    # BYTE-IDENTICAL BY CONSTRUCTION: the default mode is `legacy_case_sensitive`, which reproduces the
    # old predicate exactly, and the default list IS ['Device Setup Charge']. A tenant only gets the
    # looser (report-shaped) matching by explicitly choosing it — because unifying two classifiers that
    # disagree on case is a MONEY change (see setup_fee_pay.divergence(), which measures it first).
    _setup_kws = _sfp.normalize_keywords(cfg.get('setup_fee_keywords'))
    _setup_mode = str(cfg.get('setup_fee_match_mode') or 'legacy_case_sensitive').strip().lower()
    # ACTIVATION-TYPE rules (2026-09-21): the org's resolved line_class rules, or the house defaults.
    _line_rules = cfg.get('line_class_rules') if isinstance(cfg.get('line_class_rules'), dict) else None
    if not _acc_depts and not _acc_cats and not _acc_kws:
        _acc_depts = {'ondigo'}
    # Configurable ACIMA-lease tender (mig 094): which Tender Type value(s) mark an ACIMA lease
    # (substring, e.g. 'financing'). Empty → the historical default substring 'acima'.
    _acima_tenders = {str(t).strip().lower() for t in (cfg.get('acima_tenders') or []) if str(t).strip()} or {'acima'}
    # TRADE-IN BASIS (owner ruling 2026-10-12, decision card "Point of sale"; index §TODO). WHICH
    # RECORD answers "did a trade-in happen" is now the org's declared fact with ONE home — the till
    # (`pos`, the house default), the carrier statement (`carrier`, the historic basis), or whichever
    # shows more (`higher`). The engine used to carry the answer itself: it counted payment-detail
    # rows whose type contained 'trade', so a month the carrier had not reimbursed yet paid $0 for
    # trade-ins the stores really did (Jun-Aug 2026 paid $0 against 31 real August trade-ins; Boost
    # only began emitting the type in September). A carrier's reimbursement record is not a record of
    # what the store did. Nothing here names a carrier, tenant or department — RULE TWO.
    _trade_basis = _tib.resolve_basis(cfg.get('trade_in_basis'))
    _trade_decl = _tib.resolve_declaration(cfg)
    _trade_pay_types = _tib.resolve_carrier_payment_types(cfg)

    def _is_acc(dept, cat, product=''):
        d = (dept or '').strip().lower()
        c = (cat or '').strip().lower()
        if d in _acc_depts:
            return True
        if c and c in _acc_cats:
            return True
        if _acc_kws:
            p = (product or '').strip().lower()
            if p and any(k in p for k in _acc_kws):
                return True
        return False
    # The seven keys, their config columns and their defaults are ONE fact with ONE home
    # (kpi_failing.BUILTIN_KPI_DEFS), which router.ACTION_KPI_DEFS and the KPI registry fallback read
    # too. They used to be written out here a second time, so a change reaching the display set and
    # not this one would have moved the SHOWN score away from the PAID score with nothing failing.
    # Same keys, same columns, same defaults, same order — this is a dereference, not a rule change.
    # THE TENANT'S OWN REGISTRY DRIVES THE PAID SCORE (owner "do the pay engine and registry fix",
    # 2026-09-26; index §19.28). The engine used to score the built-in seven for EVERY tenant, ignoring
    # `commcalc.carrier_kpi_metric` entirely — so a tenant whose registry defines 17 door-report metrics
    # was tiered on seven metrics it does not have, and its KPI screens could never be driven from the
    # registry without reading a score against something else. `cfg['kpi_defs']` is `router._kpi_defs`
    # (org + carrier), threaded exactly the way `line_class_rules` is; `resolve_defs` falls back to the
    # built-in seven, so an org with no registry rows — and the house org, whose registry IS the seven —
    # is BYTE-IDENTICAL (`harness_kpi_vintage.py` §B/§D).
    _KPI_DEFS = _kpi_failing.resolve_defs(cfg.get('kpi_defs'))
    # WHICH COLUMN FILLS EACH KPI, WITH THIS ORG'S OWN DECLARATIONS ON TOP (owner 2026-12-17,
    # §COMMCALC-136). `cfg['kpi_feed_columns']` is `{metric_key: column}` from
    # `carrier_kpi_metric.feed_column` (migration 1171), threaded exactly the way `kpi_defs` is.
    # NULL everywhere — which is every tenant until one maps a KPI — gives back the house maps
    # byte-identical, so no existing payout moves. A column the feed does not carry is reported in
    # `ignored` and NOT obeyed: a mapping that cannot be read must leave the metric at `no_data`
    # rather than quietly scoring nothing while a screen shows a mapping.
    # THE MAPS ARRIVE ALREADY FOLDED, from `router._calc_inputs`, which dereferences the one home
    # (`dlar_metric_catalog.effective_column_maps`). The engine does not import the catalog itself:
    # that module imports the DLAR sweep, which imports `requests`, and this engine must stay
    # importable with no HTTP client at all — a DB-free proof harness has none, and a mechanism a
    # caller cannot import is a mechanism that caller does not have (§19.28b). Absent (every
    # DB-free replay), `None` leaves `rep_kpi_values` on its own house maps, byte-identical.
    _KPI_MAPS = cfg.get('kpi_column_maps') if isinstance(cfg.get('kpi_column_maps'), dict) else {}
    # Targets: the per-period payout_config column wins over the definition's default. The `or dflt`
    # fallback is preserved verbatim, including its known quirk that a stored 0 falls back to the
    # default. A metric with NEITHER a stored target nor a default is left OUT of this map on purpose —
    # `kpi_failing.evaluate` then skips it, because a metric with no target cannot fail anyone. It is
    # NOT given a target of 0, which every value would "meet".
    # ONE HOME (2026-10-05) — the same move as `G` above. The document prints the bar an employee is
    # measured against, so the bar is resolved in ONE place. `boost_terms.resolve_kpi_targets` carries
    # this loop verbatim, both rules intact: the per-period column wins over the definition default
    # (`or dflt`, stored-0-falls-back quirk preserved), and a FALSY target is NO target — the metric is
    # left out of the map rather than given a bar of 0 that every value would "meet".
    KPI = _boost_terms.resolve_kpi_targets(cfg, _KPI_DEFS)
    # Measured values for metrics no carrier feed fills — `commcalc.kpi_actual`, already scoped to this
    # org + period by the caller: {store_key: {metric_key: value}}. EMPTY platform-wide as at 2026-09-26,
    # so this is inert until a tenant types or emails one in.
    _KPI_ACTUALS = cfg.get('kpi_actuals') if isinstance(cfg.get('kpi_actuals'), dict) else {}
    # THE SAME TABLE AT EMPLOYEE GRAIN. `commcalc.kpi_actual.scope` has allowed 'rep' since mig 853 and
    # NOTHING read it: `router._kpi_actuals_by_store` drops every non-store row, so a KPI a tenant
    # measures PER PERSON (the owner's "unlock health check", 2026-12-11) could be typed in and reach
    # no reader. It is keyed {REP(UPPER): {metric_key: value}} by the caller and merged OVER the store
    # map per rep below, so a person's own measurement wins over their store's roll-down — the grain
    # rule `kpi_failing.rep_kpi_values` already states. Empty → byte-identical.
    _KPI_ACTUALS_REP = cfg.get('kpi_actuals_rep') if isinstance(cfg.get('kpi_actuals_rep'), dict) else {}
    # THE QUALIFICATION GATE (owner 2026-12-11, §COMMCALC-120) — read off the row that GOVERNS this
    # month (`boost_terms.config_in_force`, resolved by the caller). OFF unless the tenant declared it,
    # which is every row in production today, so every payout below is unchanged until one does.
    _GATE = _kpi_gate.policy(cfg)
    # THE ACHIEVEMENT AWARDS IN FORCE FOR THIS MONTH (owner directive 2026-12-11, §COMMCALC-122) —
    # *"3 is the minimum to qualify for the spiff of $10 only for the month of December"*. Resolved
    # ONCE per run, not per rep: whether a declaration is in force is a fact about the PERIOD.
    # The tenant's own measured vocabulary is passed, so an award naming a metric this tenant is not
    # measured on is REPORTED rather than judged against a number nobody computes — and there is no
    # house list of metric names behind it (owner directive 2026-10-30).
    _AWARDS, _AWARDS_IGNORED = _bonus.resolve_awards(
        G.get('achievement_bonuses'), period, {d[0] for d in _KPI_DEFS})

    def _rep_actuals(rep):
        """The measured actuals this rep is scored against — their store's, with their OWN on top."""
        store_vals = _KPI_ACTUALS.get(str(rep['store']).strip()) or {}
        own = (_KPI_ACTUALS_REP.get(str(rep['name']).strip().upper())
               or _KPI_ACTUALS_REP.get(str(rep.get('storeops_name') or '').strip().upper()) or {})
        if not own:
            return store_vals or None
        return {**store_vals, **own}


    # ── Name map ─────────────────────────────────────────────
    name_lookup = {}  # epay_login → storeops_name
    for n in name_map:
        if n.get('epay_login'):
            name_lookup[n['epay_login'].lower()] = n.get('storeops_name','')
    
    # ── Payment categories ────────────────────────────────────
    # (passed in via pay_detail which already has categories resolved)
    
    # ── Catalog cost map ──────────────────────────────────────
    cat_cost = {}
    for c in catalog:
        pid = c.get('product_id')
        cost = c.get('cost')
        if pid and cost:
            cat_cost[float(pid)] = float(cost)
    
    # ── Filter valid sales ────────────────────────────────────
    # VOIDED (owner 2026-07-25): the SHARED token set — 'YES' plus the 'true'/'1'/'void'/'voided'
    # variants every display surface already excluded. A feed emitting a variant used to be PAID here
    # while being excluded from the Sales Report it reconciles against.
    valid = [
        r for r in sales
        if not _is_voided(r.get('voided'))
        and str(r.get('trans_type','')).strip() != 'Return'
    ]
    
    # ── DLAR lookups ──────────────────────────────────────────
    dlar_rep_by_name = {}
    for d in dlar_rep:
        name = str(d.get('rep_name','')).upper()
        if name: dlar_rep_by_name[name] = d
    
    dlar_store_by_num = {}
    for d in dlar_store:
        addr = str(d.get('address','')).strip()
        num = addr.split(' ')[0] if addr else ''
        if num: dlar_store_by_num[num] = d
    
    # ── Store targets ─────────────────────────────────────────
    store_target_by_code = {}
    for s in stores:
        code = str(s.get('store_code','')).upper()
        if code: store_target_by_code[code] = float(s.get('monthly_target') or 0)
    
    # ── Store mapping ─────────────────────────────────────────
    store_map_by_addr = {}
    for s in store_mapping:
        addr = str(s.get('store_address','')).lower().strip()
        if addr: store_map_by_addr[addr] = s
    
    # ── Accessory targets from shifts ────────────────────────
    rep_acc_targets = {}
    if G['acc_target_on'] and shifts and employees:
        # Filter shifts to period month
        period_shifts = [
            s for s in shifts
            if s.get('shift_date') and not s.get('is_deleted', False)
        ]
        # Store total hours
        store_total_hours = {}
        for s in period_shifts:
            sc = str(s.get('store_code','')).upper()
            store_total_hours[sc] = store_total_hours.get(sc, 0) + safe_float(s.get('scheduled_hours'))
        # Rep hours
        emp_by_name = {str(e.get('name','')).upper(): e for e in employees if e.get('name')}
        for emp in employees:
            rep_name = str(emp.get('epay_salesperson') or emp.get('name') or '').upper()
            if not rep_name: continue
            emp_name = str(emp.get('name','')).upper()
            emp_shifts = [s for s in period_shifts if str(s.get('employee_name','')).upper() == emp_name]
            rep_hours = sum(safe_float(s.get('scheduled_hours')) for s in emp_shifts)
            store_code = str(emp.get('home_store','') or (emp_shifts[0].get('store_code','') if emp_shifts else '')).upper()
            store_total = store_total_hours.get(store_code, 0)
            store_target = store_target_by_code.get(store_code, 0)
            if store_total > 0 and store_target > 0:
                rep_acc_targets[rep_name] = (store_target / store_total) * rep_hours
    
    # ── THE COUNT UNIT (2026-09-25) ─────────────────────────────
    # What one activation / upgrade IS comes from line_class — the org's `event.count_unit`:
    # 'transaction' (house default: the distinct trans ids below, byte-identical) or 'event' (one per
    # phone line on the invoice). The trans-id spelling stays this path's own ('.0' trimmed).
    _units = _lc.activation_units(
        valid, _line_rules, txn_of=lambda _r: str(_r.get('trans_id', '')).replace('.0', '').strip(),
        require_txn=False)
    # ── THE READY APP DENOMINATOR (owner ruling 2026-09-27) ─────────────────────────────────────
    # *"Denominator should be the total of new activations excluding upgrade and swap as reported in exec
    # mats - data source is the same for all reports"*. ONE derivation, in line_class, over the SAME
    # `_units` this engine pays on — so the number that scores the rep cannot differ from the number that
    # pays them, nor from the number Executive MTD prints. Which basis the rate uses is CONFIG
    # (`payout_config.kpi_boostapp_basis`, mig 1029); the default is the pre-ruling `feed_prepaid`, so a
    # closed month is never re-scored by shipping this and the flip is the owner's config row.
    #
    # WHICH PERIOD'S DECLARATION APPLIES IS NOT DECIDED HERE (defect measured 2026-11-29). This read
    # the basis off the ONE row for the period being calculated, so the owner's ruling — stored on the
    # September 2026 row — applied to September and EVAPORATED in October, which carried NULL, and in
    # November, which has no row at all. Both fell back to `feed_prepaid`, whose denominator stopped
    # arriving from the portal in July 2026, so Carrier App % went blank on every rep in both months
    # while its numerator arrived in full. A policy is not a month's figure: the declaration IN FORCE
    # for a period is `kpi_failing.basis_in_force`'s single answer, and this engine dereferences it.
    # A caller that threads no declarations gets its own period's row, which is byte-identical to the
    # line this replaces.
    _boostapp_decls = cfg.get('boostapp_basis_declarations')
    if _boostapp_decls is None:
        _boostapp_decls = [{'period': period, 'kpi_boostapp_basis': cfg.get('kpi_boostapp_basis')}]
    _boostapp_in_force = _kpi_failing.basis_in_force(_boostapp_decls, period)
    _boostapp_basis = _boostapp_in_force['basis']
    _newact = _lc.new_activation_units(
        valid, _line_rules, units=_units,
        txn_of=lambda _r: str(_r.get('trans_id', '')).replace('.0', '').strip(), require_txn=False)
    _newact_units = _newact['units']

    def _boostapp_rate_basis(_rep, _basis_name):
        """{metric_key: denominator} for the DERIVED rep-grain rates, or {} on the legacy basis.

        `{}` means "I have no basis to offer", and `kpi_failing.rep_kpi_values` then reads the stored
        `boost_app_pct` exactly as it always has — which is why shipping this moves nothing until the
        tenant's `kpi_boostapp_basis` says otherwise."""
        if _basis_name != _kpi_failing.BOOSTAPP_BASIS_EXEC:
            return {}
        return {'boostapp': len(_rep.get('newact_set') or ())}

    # ── Build rep map ─────────────────────────────────────────
    rep_map = {}
    for _vi, r in enumerate(valid):
        login = str(r.get('user_login','')).lower().strip()
        rep = str(r.get('salesperson','')).strip()
        if not rep or rep.lower().strip() == 'admin': continue
        key = rep.upper()
        if key not in rep_map:
            rep_map[key] = {
                'name': rep, 'login': login,
                'store': str(r.get('store','')).strip(),
                'storeops_name': name_lookup.get(login,''),
                'prem_set': set(), 'byod_set': set(), 'upg_set': set(), 'newact_set': set(),
                'acc_gp': 0, 'setup_fee_gp': 0, 'acc_sales': 0, 'setup_fee_sales': 0, 'trade_ins': 0,
                'sales': []
            }
        entry = rep_map[key]
        entry['sales'].append(r)
        tid = str(r.get('trans_id','')).replace('.0','').strip()
        gp = safe_float(r.get('gp'))
        ext = safe_float(r.get('ext_price'))
        ct = str(r.get('contract_type','')).strip()
        dept = str(r.get('department','')).strip()
        cat = str(r.get('category','')).strip()
        product = str(r.get('product_desc','')).strip()
        
        # THE one predicate over the whole ROW with the org's rules (cfg['line_class_rules'], threaded by
        # the caller from _accessory_config['line_rules']; None = house defaults = today's behaviour).
        _u = _units[_vi]
        _cls, _uid = (_u[0], _u[1]) if _u else (None, None)
        if _cls == 'byod': entry['byod_set'].add(_uid)
        elif _cls == 'upgrade': entry['upg_set'].add(_uid)
        elif _cls == 'premium': entry['prem_set'].add(_uid)
        # the owner's denominator, per rep, from the one derivation above (never re-classified here)
        if _uid is not None and _uid in _newact_units:
            entry['newact_set'].add(_uid)
        
        if _is_acc(dept, cat, product):
            entry['acc_gp'] += gp
            entry['acc_sales'] += ext
        if _sfp.is_setup_fee(product, _setup_kws, _setup_mode):
            entry['setup_fee_gp'] += gp
            entry['setup_fee_sales'] += ext
        
    # ── Include DLAR reps with no sales yet (other markets) ──────
    for d in dlar_rep:
        dname = str(d.get('rep_name','')).strip()
        if not dname: continue
        key = dname.upper()
        if key not in rep_map:
            rep_map[key] = {
                'name': dname, 'login': '',
                'store': str(d.get('store','') or ''),
                'storeops_name': '',
                'prem_set': set(), 'byod_set': set(), 'upg_set': set(), 'newact_set': set(),
                'acc_gp': 0, 'setup_fee_gp': 0, 'acc_sales': 0, 'setup_fee_sales': 0, 'trade_ins': 0,
                'sales': []
            }

    # ── Payment lookups ───────────────────────────────────────
    pay_by_login = {}  # login → {comm, reimb, mdf, chb}
    for p in pay_detail:
        login = str(p.get('rep_username','')).lower().strip()
        cat = str(p.get('category','')).strip()
        amt = safe_float(p.get('amount'))
        if login not in pay_by_login:
            pay_by_login[login] = {'comm':0,'reimb':0,'mdf':0,'chb':0,'trades':0}
        if cat == 'Commission': pay_by_login[login]['comm'] += amt
        elif cat == 'Re-imbursement': pay_by_login[login]['reimb'] += amt
        elif cat == 'MDF': pay_by_login[login]['mdf'] += amt
        elif cat == 'Chargeback': pay_by_login[login]['chb'] += amt
        # Count trade-ins keyed by login (rep_username), resolved to the rep via rep['login'] in the
        # per-rep loop — the SAME path comm/reimb already use (pay_by_login.get(rep['login'])). The old
        # code did rep_map.get(login.upper()), but rep_map is keyed by salesperson NAME, so it ~always
        # missed and trade-in spiff was silently $0 for every rep.
        # THE one predicate for "the statement records a trade-in" (declared token, one home). The
        # engine groups by login as it goes, so it takes the per-row predicate; the home's own
        # aggregate dereferences the same function, so there is no second answer to drift from.
        if _tib.is_carrier_trade_in(p, _trade_pay_types):
            pay_by_login[login]['trades'] += 1
    
    # ── Calculate per rep ─────────────────────────────────────
    # ── Non-Boost carriers: pay ONLY from configurable Commission Plans / Payout Schedules ──────
    # The Boost KPI-tier + flat-spiff model does NOT apply to other carriers (e.g. Total). Emit a
    # ZEROED base row per rep found in this period's sales so (a) un-planned reps earn $0 instead of
    # Boost pay, and (b) no Boost line-items/tier are shown. _apply_new_engines() then REPLACES
    # total_payout with each rep's assigned plan (+ installments). Boost tenants never reach this
    # branch (carrier_mode defaults to 'boost'), so their pay stays byte-identical.
    if carrier_mode != 'boost':
        plan_rows = []
        _plan_score = {}
        for key, rep in rep_map.items():
            _dr = dlar_rep_by_name.get(rep['name'].upper())
            _sr = dlar_store_by_num.get(str(rep['store']).split(' ')[0])
            _vals, _ = _kpi_failing.rep_kpi_values(
                _KPI_DEFS, rep_row=_dr, store_row=_sr,
                actuals=_rep_actuals(rep),
                rep_columns=_KPI_MAPS.get('rep'), store_columns=_KPI_MAPS.get('store'),
                basis=_boostapp_rate_basis(rep, _boostapp_basis))
            _m, _t, _ev, _nd = _kpi_failing.score(_vals, _KPI_DEFS, KPI)
            # THE GATE APPLIES TO EVERY TENANT, NOT ONE (owner 2026-12-11). A plan tenant is still not
            # KPI-TIERED — the ladder below stays 1.0 — but if this tenant has DECLARED a qualification
            # gate, a rep who does not clear it does not get paid, and the plan engine's payout is
            # scaled where it lands (`router._apply_engine_components_to_row` dereferences
            # `kpi_gate.row_multiplier`). With no declaration the verdict does not apply, the tier
            # stays the literal 1.0 it has always been and no gate column is written at all.
            _plan_score[key] = (_m, _t, _vals,
                                _kpi_gate.verdict(_GATE, _vals, KPI, _KPI_DEFS))
        for key, rep in rep_map.items():
            plan_rows.append({
                'period': period,
                'period_month': period_month,
                'period_year': period_year,
                'epay_salesperson': rep['name'],
                'storeops_name': rep['storeops_name'],
                'store': rep['store'],
                # A PLAN TENANT IS NOT KPI-TIERED — `tier` stays 1.0 and the plan engine sets the
                # money. Its registry metrics are scored INFORMATIONALLY (owner 2026-09-26): the same
                # one resolver, the same honest denominator, so the KPI screens can be driven from the
                # registry without a score ever becoming a multiplier here. A metric nothing fed is
                # `None` → `no_data` → outside the denominator, never a failed zero. With nothing fed,
                # this is `0 of 0` — never "0 of 17", which is the reading the owner refused.
                # the gate is the only thing that can move a plan row's tier off 1.0, and only for a
                # tenant that declared one (`gated_tier` returns what it is given otherwise)
                'tier': _kpi_gate.gated_tier(1.0, _plan_score[key][3]),
                'tier_source': 'plan',
                'kpis_met': _plan_score[key][0],
                'total_kpis': _plan_score[key][1],
                'kpi_values': _plan_score[key][2],
                'premium_acts': len(rep['prem_set']),
                'byod_acts': len(rep['byod_set']),
                'upgrade_acts': len(rep['upg_set']),
                'premium_comm': 0,
                'byod_comm': 0,
                'upgrade_comm': 0,
                'acc_comm': 0,
                'setup_fee_comm': 0,
                'trade_in_comm': 0,
                'acima_comm': 0,
                'custom_comm': 0,
                'acc_target': 0,
                'subtotal': 0,
                'total_payout': 0,
                'boost_commission': None,
                'boost_reimbursement': None,
                'calculated_by': 'api_v1',
            })
            _kpi_gate.stamp(plan_rows[-1], _plan_score[key][3])
            # THE AWARD REACHES A PLAN TENANT TOO (§COMMCALC-122). A plan REPLACES the spiff subtotal,
            # so a figure added to `total_payout` here would be overwritten; the award is STAMPED and
            # `router._apply_engine_components_to_row` adds it where the plan amount lands — the same
            # shape the gate already uses, and the same reason (a feature that only reaches the Boost
            # branch reaches half the tenants).
            #
            # NO PAY-BASIS COUNTS ARE PASSED, deliberately and honestly: this branch computes none
            # (every component is a zeroed skeleton), so an award on a metric with a declared pay
            # basis is judged on the KPI score here. That is the only number this branch measured,
            # and inventing a till count it never computed would be worse than saying so.
            _pb_total, _pb_rows = _bonus.compute(_AWARDS, _plan_score[key][2], None)
            _bonus.stamp(plan_rows[-1], _pb_total, _pb_rows,
                         _kpi_gate.gated_tier(1.0, _plan_score[key][3]))
        return {
            'commissions': plan_rows,
            'period': period,
            'reps': len(plan_rows),
            'total_payout': 0.0,
            'achievement_bonus_paid': round(sum(_bonus.row_amount(r) for r in plan_rows), 2),
            'achievement_bonus_awards': len(_AWARDS),
            'achievement_bonus_ignored': _AWARDS_IGNORED,
        }

    comm_rows = []
    # Every till trade-in that reached SOME rep. What is left over is real money the store earned
    # that no rep can be paid for (the engine skips a row with a blank / admin `salesperson`), so it
    # is REPORTED below rather than disappearing into a smaller count — a data defect is never
    # "fixed" by code that hides it.
    _trade_resolved_txns = set()
    
    for key, rep in rep_map.items():
        pa = len(rep['prem_set'])
        ba = len(rep['byod_set'])
        ua = len(rep['upg_set'])
        
        prem_comm    = pa * G['premium_flat']
        byod_comm    = ba * (G['byod_flat'] + G['byod_extra'])
        upg_comm     = ua * G['upgrade_flat']
        # Accessory + setup-fee commission paid on SALES (ext price), not GP — the B2B export's
        # accessory/setup lines often carry no cost so GP-based pay was near-zero (user decision
        # 2026-06-17). Rate unchanged (acc_rate / setup_fee_rate, default 10%). acc_gp is kept
        # for the accessory-target check above.
        acc_comm     = rep['acc_sales'] * G['acc_rate']
        setup_comm   = rep['setup_fee_sales'] * G['setup_rate']
        # THE DECLARED BASIS DECIDES WHICH RECORD PAYS (one home: `trade_in_basis`). The POS count is
        # DISTINCT trans_id over this rep's OWN already-resolved sales rows — the engine's rep map is
        # the resolver, so no second salesperson->rep mapping is introduced, and the dedupe mirrors
        # `acima_count` below (summing lines over-pays; one trade-in is one transaction, many rows).
        _trade_pos = _tib.pos_trade_in_txns(rep['sales'], _trade_decl)
        _trade_resolved_txns |= _trade_pos
        _trade_carrier = pay_by_login.get(rep['login'], {}).get('trades', 0)
        rep['trade_ins'], _trade_which = _tib.count_for_pay(
            _trade_basis, len(_trade_pos), _trade_carrier)
        rep['trade_in_basis'] = _trade_which
        trade_comm   = rep['trade_ins'] * G['trade_in_spiff']
        
        # ACIMA lease spiff — paid PER ACIMA TENDERED. The tender shows up as
        # "ACIMA" / "ACIMA Lease" / "Acima Leasing" in raw_sales.tender_type, never the
        # literal "financing" — the old exact-match made acima_count always 0 ($0 for everyone).
        # Count DISTINCT transactions (by trans_id), NOT line items — one ACIMA tender is one
        # transaction but many raw_sales line rows (this codebase's line-item multiplicity). Summing
        # rows over-paid: e.g. Ali had 20 acima line items → $500 when it was a handful of real
        # tenders. Mirrors the prem_set/byod_set/upg_set trans_id dedupe above.
        acima_count = len({
            str(s.get('trans_id', '')).replace('.0', '').strip()
            for s in rep['sales']
            if any(at in str(s.get('tender_type', '')).lower() for at in _acima_tenders)
        })
        acima_comm = acima_count * G['acima_spiff']
        
        # ── Custom spiffs — WHICH RECORD COUNTS THE UNITS IS DECLARED (§COMMCALC-125) ─────────
        # The loop that stood here could count from exactly one record: a sale LINE whose category or
        # department equalled the spiff's own name. A tenant whose sales report does not cover a
        # thing it pays for (measured 2026-12-14: zero lines, ever, for one of two new payables)
        # could therefore declare the spiff and pay nobody, and a tenant whose report DOES cover one
        # had no way to say so. `spiff_units` is the one home for that choice, and this is a
        # dereference: a spiff with no declared source resolves to `name:<its own name>`, which is
        # the identical count, so no live declaration moves. Which person's declaration answers is
        # keyed on the ROSTER spelling through `person_identity.folded_token_key` — the house key —
        # never on a second folding of the same name.
        custom_comm = 0.0
        _cs_detail = []
        _who_key = _person.folded_token_key(rep['storeops_name'] or rep['name'])
        _rep_declared = (_declared_units or {}).get(_who_key) or {}
        _declared_matched.add(_who_key)
        for cs in G['custom_spiffs']:
            _ans = _spiff_units.units_for(cs, sale_rows=rep['sales'],
                                          declared_units=_rep_declared,
                                          catalog_keys=_metric_keys)
            _amt = _spiff_units.pay(_ans, cs.get('rate'))
            custom_comm += _amt
            # EVERY declaration is recorded, paid or not — an unfinished or unanswerable spiff that
            # vanished from the record would read as a tenant who never declared it.
            _cs_detail.append({'name': str(cs.get('name') or ''), 'rate': safe_float(cs.get('rate')) or 0.0,
                               'units': _ans['units'], 'record': _ans['record'], 'source': _ans['source'],
                               'answered': _ans['answered'], 'why': _ans['why'], 'amount': _amt})
        custom_comm = round(custom_comm, 2)
        
        subtotal = prem_comm + byod_comm + upg_comm + acc_comm + setup_comm + trade_comm + acima_comm + custom_comm
        
        # ── KPI Tier ───────────────────────────────────────────
        tier = 1.0
        kpi_vals = {}
        kpis_met = 0
        total_kpis = 0

        if not G['straight']:
            dr = dlar_rep_by_name.get(rep['name'].upper())
            store_num = str(rep['store']).split(' ')[0]
            sr = dlar_store_by_num.get(store_num)

            if dr or sr:
                # ONE RESOLVER, ONE SCORER (owner defect 2026-09-26; index §19.28). Which column carries
                # a KPI, and at which grain, used to be a literal HERE — `dr.get('atu_pct')`,
                # `dr.get('device_insurance_pct') or dr.get('protect_pct')`, the store roll-down for
                # familyplan/tmr3/aal — a second home for the fact `kpi_failing.STORE_KPI_COLUMNS`
                # already held, at a grain nothing locked. Both maps now live in `kpi_failing`
                # (`REP_DLAR_COLUMNS` / `STORE_KPI_COLUMNS`) and this is a dereference.
                #
                # AND NO FABRICATED ZERO. `safe_float(None)` returned 0.0, so an ABSENT measurement was
                # scored as a failure at 0% against the target and counted in a denominator of a literal
                # 7. `rep_kpi_values` keeps `None` as `None` and `score` reports it as `no_data`, outside
                # the met-count. Byte-identical whenever every metric has a value — which is every live
                # Boost row written to date.
                kpi_vals, _kpi_src = _kpi_failing.rep_kpi_values(
                    _KPI_DEFS, rep_row=dr, store_row=sr,
                    actuals=_rep_actuals(rep),
                    rep_columns=_KPI_MAPS.get('rep'), store_columns=_KPI_MAPS.get('store'),
                    basis=_boostapp_rate_basis(rep, _boostapp_basis))
                # `kpi_values` carries a key per SCORED metric with None where nothing fed it, so the
                # no_data list is derivable by every reader through `kpi_failing.evaluate` and is not
                # duplicated into the stored row (`rep_commissions` has no column for it, and a second
                # copy of a derivable fact is the divergence this whole change is about).
                kpis_met, total_kpis, _ev, _nd = _kpi_failing.score(kpi_vals, _KPI_DEFS, KPI)

            if kpis_met >= G['t100']: tier = 1.0
            elif kpis_met >= G['t75']: tier = G['t75pct']
            else: tier = G['t50pct']
            
            # Accessory target check
            if G['acc_target_on']:
                rep_upper = rep['name'].upper()
                acc_target = rep_acc_targets.get(rep_upper, 0)
                if acc_target > 0 and rep['acc_gp'] < acc_target:
                    tier = min(tier, G['t75pct'])

        # ── THE QUALIFICATION GATE — AFTER the ladder, never instead of it (owner 2026-12-11) ─────
        # *"selected kpis to be achieved at a certain level to even qualify to get paid the commission
        # , and once they qualify they will get their 50% 75% or 100%"*. So the ladder above runs
        # exactly as it always has and the gate can only CAP what it produced: `gated_tier` returns the
        # tier it was given unless this tenant declared a gate, the declaration is complete, and this
        # rep missed it — then the declared floor (0.0 by default). The KPI met-count is NOT touched:
        # the gate withholds pay, it does not re-score anybody.
        #
        # STRAIGHT-LINE MODE resolves no KPI value for anyone, so a gate declared beside it has nothing
        # to measure. That is reported on the row rather than being allowed to zero an entire payroll
        # off measurements that were never taken.
        _gate_v = (_kpi_gate.unscored(
                       _GATE, "This business pays straight-line (no KPI tier), so the qualification "
                              "gate has no KPI measurement to check and nothing is withheld. Turn "
                              "straight-line off under Payout Settings to use the gate.")
                   if G['straight'] else
                   _kpi_gate.verdict(_GATE, kpi_vals, KPI, _KPI_DEFS))
        tier = _kpi_gate.gated_tier(tier, _gate_v)

        # ── THE ACHIEVEMENT AWARD — AFTER the tier, never inside the subtotal (§COMMCALC-122) ────
        # A flat sum is a flat sum. Inside `subtotal` it would be multiplied by the rep's KPI tier,
        # and 32 of the house org's 35 December 2026 reps sit at 0.50, so a declared $10 would have
        # reached them as $5.00 — not what "the spiff of $10" says. The GATE is the one multiplier
        # that still applies, because its declared meaning is whether the rep qualifies to be paid at
        # all; `gated_tier(1.0, …)` IS that multiplier, read from the gate's own home rather than
        # recomputed, and it is 1.0 for every tenant that has not declared a gate.
        #
        # WHICH RECORD COUNTS: `trade_ins` is passed because it is the money answer the engine has
        # ALREADY resolved through `trade_in_basis` (owner ruling 2026-10-12: the till). Only metrics
        # named in `achievement_bonus.PAY_BASIS_METRICS` read it; everything else is judged on the
        # KPI score, so this is a dereference of an existing ruling, not a second count.
        _bonus_total, _bonus_rows = _bonus.compute(
            _AWARDS, kpi_vals, {'trade_ins': rep.get('trade_ins')})
        _bonus_mult = _kpi_gate.gated_tier(1.0, _gate_v)
        _bonus_paid = round(_bonus_total * _bonus_mult, 2)

        pr = pay_by_login.get(rep['login'], {})
        
        comm_rows.append({
            'period': period,
            'period_month': period_month,
            'period_year': period_year,
            'epay_salesperson': rep['name'],
            'storeops_name': rep['storeops_name'],
            'store': rep['store'],
            'tier': tier,
            'tier_source': 'dlar',
            'kpis_met': kpis_met,
            # THE HONEST DENOMINATOR — the metrics actually MEASURED, not the literal 7 this used to be.
            # "3 of 7" when six were measured accuses a rep of a failure nobody observed.
            'total_kpis': total_kpis,
            'kpi_values': kpi_vals,
            'premium_acts': pa,
            'byod_acts': ba,
            'upgrade_acts': ua,
            'premium_comm': prem_comm,
            'byod_comm': byod_comm,
            'upgrade_comm': upg_comm,
            'acc_comm': acc_comm,
            'setup_fee_comm': setup_comm,
            'trade_in_comm': trade_comm,
            'acima_comm': acima_comm,
            'custom_comm': custom_comm,
            'custom_spiff_detail': _cs_detail or None,
            'acc_target': rep_acc_targets.get(rep['name'].upper(), 0),
            'subtotal': subtotal,
            'total_payout': subtotal * tier + _bonus_paid,
            'boost_commission': pr.get('comm'),
            'boost_reimbursement': pr.get('reimb'),
            'calculated_by': 'api_v1',
        })
        _kpi_gate.stamp(comm_rows[-1], _gate_v)
        _bonus.stamp(comm_rows[-1], _bonus_total, _bonus_rows, _bonus_mult)
    
    # THE COUNT TRAVELS WITH ITS BASIS, and the leftovers travel with it (§66's shape: a number whose
    # basis the reader cannot see invites a last-resort placement being read as evidence).
    # `trade_in_unresolved` is till trade-ins that reached no rep — a defect to report, never to hide.
    _trade_unresolved = _tib.unresolved_pos_count(valid, _trade_resolved_txns, _trade_decl)
    return {
        'commissions': comm_rows,
        'period': period,
        'reps': len(comm_rows),
        'total_payout': sum(r['total_payout'] for r in comm_rows),
        'trade_in_basis': _trade_basis,
        'trade_in_paid': sum(r.get('trade_in_comm') or 0 for r in comm_rows),
        'trade_in_unresolved': _trade_unresolved,
        # WHAT THE AWARDS COST AND WHAT WAS NOT UNDERSTOOD, reported together — an award whose
        # declaration is unfinished pays nothing and must be VISIBLE, not silently absent.
        'achievement_bonus_paid': round(sum(_bonus.row_amount(r) for r in comm_rows), 2),
        'achievement_bonus_awards': len(_AWARDS),
        'achievement_bonus_ignored': _AWARDS_IGNORED,
        # A DECLARATION THAT REACHED NO REP IS A DEFECT TO REPORT, never to hide — the shape
        # `trade_in_unresolved` above already has. A person who typed a count at closing and is not
        # on this run's pay roster has been paid nothing for it, and only this says so.
        'spiff_declared_unmatched': sorted(
            k for k in (_declared_units or {}) if k not in _declared_matched),
        'spiff_records': sorted({d['record'] for r in comm_rows
                                 for d in (r.get('custom_spiff_detail') or [])}),
    }
