"""Account engine — assembles P&L + Balance Sheet from the deterministic chart-of-accounts
inputs, scopes them consolidated / per-company / per-store, lets Claude narrate + analyze, and
persists each as a snapshot in commcalc.account_statements.

The NUMBERS are always the deterministic `coa.build_inputs` totals (exact, reproducible). Claude
produces the narrative + analysis notes over those figures (and the #10 missed-days reasoning in
recon.py); it never originates a dollar amount that ships. If ANTHROPIC_API_KEY is unset the engine
degrades to a deterministic summary.
"""
import json
from datetime import datetime, timezone

from app.core.config import settings
from app.modules.billing import ai_model as _ai_model
from app.modules.commcalc.calculator import safe_float
from app.modules.account import coa, _period
# A CREDIT IN A COST SECTION MUST HAVE A COST TO OFFSET (owner report 2026-12-03, index
# §ACCOUNT-08). The ONE home for that test; this assembler and `statement_filter.aggregate` are
# the two paths that publish a gross profit and both dereference it rather than carrying a copy.
from app.modules.account import contra_integrity
from app.modules.account import analysis as _analysis   # 2026-10-06 — THE earned crosscheck verdict (index §19.49)
from app.modules.account.ai_limits import ACCOUNT_AI_TIMEOUT_S, ACCOUNT_AI_MAX_RETRIES
from app.modules.billing import ai_cache as _ai_cache   # 2027-01-01 — an AI answer is bought once (§CORE-121)

ORG_ID = coa.ORG_ID


def _round(x):
    return round(safe_float(x), 2)


# THE ONE WAY MONEY ENTERS A P&L LINE is `pl_booking.book` — the other half of `_scoped` below,
# which rounds ONCE where a line is READ (§ACCOUNT-09). It lives in its own module and not here
# because `coa` books through it and `coa` must stay importable with nothing but the pure
# calculator installed: every DB-free proof harness imports it, and this module reaches
# `app.core.config` for the AI client. *A layering rule is not a style preference — a lower layer
# that imports an upper one takes the upper one's whole dependency set with it.*


# ── scope resolution ────────────────────────────────────────────────────────────────────────
def _scoped(line, stores_in_scope, include_company_wide):
    """Return (amount, detail-dict) for a line under a scope.
    `stores_in_scope` = None for consolidated (all stores)."""
    by_store = line["by_store"]
    if stores_in_scope is None:
        amt = sum(by_store.values())
        # Consolidated reads the org-wide roll-up `coa.add` has always kept — byte-identical, and it
        # also picks up the few lines that write `detail` directly rather than through `add()`.
        detail = dict(line["detail"])
    else:
        amt = sum(v for s, v in by_store.items() if s in stores_in_scope)
        # ── A SCOPE EXPLAINS ITS OWN NUMBER (owner report 2026-10-07, index §4e) ─────────────────
        # This used to be `detail = {}` with the comment "detail is company-wide; only meaningful
        # consolidated" — and that is exactly the defect the owner reported: every per-company and
        # per-store snapshot stored an EMPTY drill-down, so the dropdown behind a store's summary
        # line had nothing in it, and a market/store-filtered read (which sums the matched per-store
        # snapshots in `statement_filter.aggregate`) could only ever sum empty dicts.
        # `coa.add` now records the drill label at the SAME grain as the dollars, so the detail of a
        # scope is the sum of its own stores' detail — the same stores whose dollars make `amt`.
        # Ties by construction: both sides of this `if` are driven by `stores_in_scope`.
        detail = {}
        for s in (line.get("detail_by_store") or {}):
            if s not in stores_in_scope:
                continue
            for k, v in (line["detail_by_store"][s] or {}).items():
                detail[k] = detail.get(k, 0.0) + safe_float(v)
    if include_company_wide:
        amt += line["company_wide"]
        # The company-wide dollars are already in `amt` for a consolidated read, whose `detail`
        # above is the roll-up that contains them; only a SCOPE that includes them needs them added.
        if stores_in_scope is not None:
            for k, v in (line.get("detail_company_wide") or {}).items():
                detail[k] = detail.get(k, 0.0) + safe_float(v)
    return _round(amt), {k: _round(v) for k, v in detail.items() if v}


def _assemble(inputs, journal_rows, spec, label_map, sections_def, scope, stores_in_scope,
              include_company_wide, prior_accum_ni=0.0, current_ni=None):
    """Build one statement (pl or bs) deterministically for a scope."""
    statement = "pl" if sections_def[0][1] in ("revenue",) else "balance_sheet"
    # base lines from the spec
    lines_by_section = {sec_type: [] for _, sec_type in sections_def}
    for key, label, section, kind, _grain in spec:
        if section not in lines_by_section:
            continue
        if kind in ("manual", "computed"):
            amt, detail = 0.0, {}
        else:
            amt, detail = _scoped(inputs[key], stores_in_scope, include_company_wide)
        # per-line display-label override: coa may rename a line from data (e.g. the payroll line
        # becomes "Gross Payroll" once the exact-gross system line is present). Absent → spec label,
        # so a tenant without the override is byte-identical.
        disp = (inputs.get(key) or {}).get("label") or label
        # "auto_opt" lines (e.g. Payroll Expenses) materialize ONLY when they carry a value, so a
        # tenant that never pushes them shows no empty line — byte-identical to before the line existed.
        if kind == "auto_opt" and not amt and not detail:
            continue
        # `suppress_zero` passthrough (mig 934): coa may declare that a spec line carrying $0 for
        # this org should not render (e.g. the contra-COGS rebate line when the org presents
        # rebates as income on `rebate_income`). Only suppresses an EMPTY line — any dollars or
        # drill-down detail always render. Absent → byte-identical for every tenant.
        if (inputs.get(key) or {}).get("suppress_zero") and not amt and not detail:
            continue
        row = {"key": key, "label": disp, "amount": amt, "kind": kind, "detail": detail}
        # A line may carry a NOTE explaining a figure the number alone cannot explain — specifically a
        # DECLARED zero. Ruling K3(b) requires that a period with no distributor invoice report device
        # COGS as an honest zero "with reason"; without this passthrough that zero rendered exactly
        # like a measured zero, because `detail` drops zero-valued entries and nothing else survives
        # `_assemble`. Only emitted when `coa` actually set one, so every other line and every other
        # tenant keeps a byte-identical payload.
        note = (inputs.get(key) or {}).get("note")
        if note:
            row["note"] = note
        # WHICH SOURCE booked a commission line, and the other source's figure beside it (mig 1013,
        # ledger_pnl.divergence): the P&L's drill-down back to the Commission Ledger. Only emitted
        # when coa attached it, so every other line and every other tenant keeps a byte-identical payload.
        cs = (inputs.get(key) or {}).get("commission_source")
        if cs:
            row["commission_source"] = cs
        # ★ WHICH LINES DRILL TO PEOPLE ★ (§STOREOPS-21, owner directive 2026-12-16). THE SERVER
        # SAYS SO — the page must not guess from a line key which figure is a labour figure, or the
        # day a tenant's chart gains another one the screen would silently stop offering the drill.
        # Declared ONCE in `coa.PEOPLE_DRILL_LINES`, which is itself derived from the labour
        # vocabulary the books already book those lines from.
        if key in coa.PEOPLE_DRILL_LINES:
            row["people_drill"] = True
            # ★ AND WHAT THE FIGURE IS A FIGURE *OF* ★ (§STOREOPS-21.7, owner report 2026-12-16:
            # *"only the break up is required for the store it was clicked for"*). Saying WHICH
            # lines drill was only half the answer: a statement read under a `store:` or `company:`
            # scope renders that scope's own wages, and a drill-down that names no subject is asked
            # about the whole estate — so the reader got everybody's pay for an answer about one
            # store. `stores_in_scope` is the SAME set `_scoped` just summed the amount from, so the
            # subject cannot disagree with the figure; it is not derivable from the line key, which
            # is exactly why the page must be told rather than left to guess.
            #
            # CONSOLIDATED NAMES NOTHING, deliberately: `stores_in_scope is None` means "every
            # store", which is the company drill the endpoint already serves when it is asked about
            # no store. An EMPTY LIST would mean "these zero stores" — a different claim, and the
            # one that would answer a company figure with nothing at all.
            if stores_in_scope is not None:
                row["drill_stores"] = sorted(stores_in_scope)
        lines_by_section[section].append(row)

    # fold in manual journal entries (match by label to a spec line, else append)
    for je in journal_rows:
        if (je.get("statement") or "") != statement:
            continue
        sec = (je.get("account_type") or "").strip()
        if sec not in lines_by_section:
            continue
        amt = _round(je.get("amount"))
        label = (je.get("account_line") or "Manual entry").strip()
        match = next((ln for ln in lines_by_section[sec] if ln["label"] == label), None)
        if match:
            match["amount"] = _round(match["amount"] + amt)
        else:
            lines_by_section[sec].append(
                {"key": "je_" + label.lower().replace(" ", "_")[:24], "label": label,
                 "amount": amt, "kind": "manual", "detail": {}})

    sections, sec_total = [], {}
    for name, sec_type in sections_def:
        lns = lines_by_section[sec_type]
        sub = _round(sum(l["amount"] for l in lns))
        sec_total[sec_type] = sub
        sections.append({"name": name, "type": sec_type, "lines": lns, "subtotal": sub})

    out = {"statement_type": statement, "sections": sections}
    if statement == "pl":
        rev, cogs = sec_total.get("revenue", 0), sec_total.get("cogs", 0)
        opex, other = sec_total.get("opex", 0), sec_total.get("other", 0)
        out["gross_profit"] = _round(rev - cogs)
        out["net_operating_income"] = _round(out["gross_profit"] - opex)
        out["net_income"] = _round(out["net_operating_income"] - other)
        # …AND THE STATEMENT SAYS WHETHER THAT GROSS PROFIT MEANS ANYTHING (§ACCOUNT-08). A contra
        # line is a credit with meaning only against a cost; this published the difference as
        # margin without ever asking whether the cost was there, so a month whose cost side never
        # landed read like a profitable one. DISPLAY ONLY: `annotate` attaches `integrity` and the
        # `note` the offending line already renders, and touches no amount — the figures above are
        # byte-identical, flagged or not. The statement-level sentences reach `notes` through
        # `contra_integrity.statement_notes`, which every caller that sets `pl["notes"]` includes.
        contra_integrity.annotate(out)
    else:
        # retained earnings (computed) = accumulated prior net income + this period's net income
        retained = _round(prior_accum_ni + (current_ni or 0))
        for sec in sections:
            if sec["type"] == "equity":
                for ln in sec["lines"]:
                    if ln["key"] == "retained":
                        ln["amount"] = _round(ln["amount"] + retained)
                sec["subtotal"] = _round(sum(l["amount"] for l in sec["lines"]))
                sec_total["equity"] = sec["subtotal"]
        a, l, e = sec_total.get("asset", 0), sec_total.get("liability", 0), sec_total.get("equity", 0)
        out["assets_total"], out["liabilities_total"], out["equity_total"] = a, l, e
        out["imbalance"] = _round(a - (l + e))
        out["balanced"] = abs(out["imbalance"]) < 1.0
    return out


# ── prior-period accumulation for retained earnings ──────────────────────────────────────────
def _prior_accum_ni(client, org_id, scope_key, period):
    pm, py = coa.parse_period(period)
    cur = py * 100 + pm
    total = 0.0
    try:
        rows = (client.schema("commcalc").table("account_statements")
                .select("period,statement_type,scope_key,payload,computed_at").eq("org_id", org_id)
                .eq("statement_type", "pl").eq("scope_key", scope_key).execute().data) or []
        # FRESHEST WINS, PER MONTH (index §58.9, the §19.50 rule applied to the one accumulation
        # that had never had it). This read takes EVERY month, so a month stored under both period
        # spellings — or recomputed, leaving an older row beside the new one — was added TWICE into
        # retained earnings. The dedupe is `analysis.dedupe_latest`, the one home, never a second
        # copy of "which row is this month's".
        _idx = _analysis.dedupe_latest(rows)
        # A row whose period will not parse has no month key, so the dedupe cannot judge it and
        # drops it. It is kept verbatim here: deduping must never make this read return LESS than
        # it did before (statement_filter's own read states the same rule).
        _unjudgeable = [r for r in rows if _analysis._month_key(r.get("period")) is None]
        for r in (list(_idx.values()) + _unjudgeable):
            m, y = coa.parse_period(r.get("period") or "")
            if y * 100 + m < cur:
                total += safe_float((r.get("payload") or {}).get("net_income"))
    except Exception:
        pass
    return _round(total)


# ── the answer we already paid for (index §CORE-121) ─────────────────────────────────────────
# MEASURED 2027-01-01: `account_narrative` was 98% of the platform's AI bill and the SAME three
# write-ups were re-bought every hour over byte-identical figures, because the `account-run-due`
# sweep rebuilds a stale period every 15 minutes and every rebuild bought a fresh paragraph. The
# prompt is the cache key (`billing/ai_cache`), so nothing is ever served stale: the instant one
# figure moves the digest moves and the next answer is bought. No TTL, no throttle, no cap.
#
# THE STORE IS THE SNAPSHOT ITSELF, not a second table: `account_statements.narrative` is already
# written beside the figures it describes, purged and rewritten with them, and read org-scoped. The
# digest rides in the P&L payload under a DISPLAY-ONLY key (the `feed_coverage` / `period_depth`
# precedent, index §ACCOUNT-10) so no migration is needed and no figure changes.
NARRATIVE_DIGEST_KEY = "narrative_digest"


def previous_narrative(client, org_id, period):
    """The narrative this org last stored for `period`'s consolidated P&L, in the shape
    `ai_cache.reusable_answer` reads — or None.

    ONE HOME for the read, shared by `engine.compute_and_store` and
    `statement_engine.compute_and_store`, because two copies of "what did we already pay for" is
    two places for the answer to drift. ORG-SCOPED and period-scoped by this query, which is the
    whole of the cross-tenant guarantee: `ai_cache` compares a digest and knows nothing about
    tenants, so the row it is handed must already be the caller's own.

    MUST be called BEFORE the purge-then-insert, which deletes the row this reads.
    Never raises — a read that fails is a cache miss, never a broken compute.
    """
    try:
        rows = (client.schema("commcalc").table("account_statements")
                .select("narrative,model,payload,computed_at").eq("org_id", org_id)
                .in_("period", list(_period.period_keys(period)))
                .eq("statement_type", "pl").eq("scope_key", "consolidated")
                .order("computed_at", desc=True).limit(1).execute().data) or []
    except Exception:
        return None
    if not rows:
        return None
    r = rows[0]
    payload = r.get("payload")
    return {"digest": (payload or {}).get(NARRATIVE_DIGEST_KEY) if isinstance(payload, dict) else None,
            "answer": r.get("narrative"), "model": r.get("model")}


# ── Claude narrative / analysis (numbers stay deterministic) ─────────────────────────────────
def _narrate(pl, bs, scope_label, period, previous=None):
    """Return (narrative_text, model_id, prompt_digest). Degrades to a deterministic summary if no
    API key.

    `previous` is this org's last stored narrative for this period (`previous_narrative`). When the
    prompt these figures produce is byte-identical to the one that bought `previous`, the stored
    answer is returned and NO outbound call is made — the answer is already paid for. The third
    return value is the digest to store with the new snapshot so the next build can ask the same
    question; None means "do not key this one" and the next build will buy.
    """
    if not settings.ANTHROPIC_API_KEY:
        gp = pl.get("gross_profit", 0)
        ni = pl.get("net_income", 0)
        bal = "balances" if bs.get("balanced") else f"is out of balance by {bs.get('imbalance')}"
        return (f"{scope_label} — {period}. Gross profit {gp:,.2f}; net income {ni:,.2f}. "
                f"Balance sheet {bal}. (Set ANTHROPIC_API_KEY for the full narrative.)",
                "deterministic", None)
    try:
        # SEV-1 2026-07-30 (event-loop safety). This is the SYNCHRONOUS Anthropic client, which is
        # correct ONLY because compute_and_store() runs in a WORKER THREAD: both async callers
        # (/account/compute/{period} and /account/run-due) hop via run_in_threadpool. Two rules, do
        # not break either:
        #   1. NEVER call compute_and_store() straight from an `async def`. The sync HTTP call would
        #      then run ON the single uvicorn event loop and stall EVERY endpoint (including /health)
        #      — exactly what /helpdesk/ai-assist did to the whole backend on 2026-07-30.
        #   2. Keep the explicit timeout + max_retries. The SDK defaults to 600s x 2 retries (~30
        #      min); uncapped, one stalled narrative pins a worker thread and hangs this request for
        #      half an hour. Env-tunable (ACCOUNT_AI_TIMEOUT_S / ACCOUNT_AI_MAX_RETRIES) so the
        #      operator can widen it for slow extended-thinking responses with no deploy.
        # A timeout lands in the `except` below -> "(Narrative unavailable: APITimeoutError.)". The
        # narrative is commentary only; every P&L / Balance-Sheet FIGURE is deterministic and
        # unaffected either way.
        from anthropic import Anthropic
        client = Anthropic(api_key=settings.ANTHROPIC_API_KEY,
                           timeout=ACCOUNT_AI_TIMEOUT_S, max_retries=ACCOUNT_AI_MAX_RETRIES)
        prompt = (
            "You are the financial analyst for a multi-store cellular retailer (cash-basis books). "
            "Below are a finalized, deterministically-computed Profit & Loss and Balance Sheet for one "
            "scope and period. The numbers are authoritative — do NOT recompute or change any figure. "
            "Write a concise (120-200 word) plain-English narrative for the owner: what the P&L shows "
            "(gross margin, biggest revenue and cost drivers), the net result, what the balance sheet "
            "says, and — if it is out of balance — exactly what to enter (cash/opening balances via the "
            "journal) to make Assets = Liabilities + Equity. Flag any line that looks unusually high, "
            "zero, or likely needs a manual journal entry (e.g. wages, cash, owner capital). Return ONLY "
            "the narrative text, no preamble.\n\n"
            f"SCOPE: {scope_label}  PERIOD: {period}\n\n"
            # COMPACT, not pretty-printed. `indent=2` spent input tokens on whitespace in a payload
            # no human reads — measured ~5,300 input tokens a call across 1,190 calls in December.
            # `sort_keys` makes the bytes stable across Python dict orderings, which is what lets the
            # digest below mean "the same figures" rather than "the same run".
            f"P&L:\n{json.dumps(pl, sort_keys=True)}\n\nBALANCE SHEET:\n{json.dumps(bs, sort_keys=True)}")

        # ── the answer we already paid for ────────────────────────────────────────────────────
        prompt_digest = _ai_cache.digest(prompt)
        already = _ai_cache.reusable_answer(previous, prompt_digest)
        if already is not None:
            # Deliberately NO `ai_meter.record()`: nothing was spent, and a meter row for a call
            # that never happened would bill the tenant for a paragraph we already billed them for
            # and would count against the mig-972 cap that this whole fix exists to stop exhausting.
            return (already[0], already[1], prompt_digest)

        msg = client.messages.create(
            model=_ai_model.resolve("account_narrative"),
            max_tokens=1200,
            thinking={"type": "adaptive"},
            output_config={"effort": "medium"},
            messages=[{"role": "user", "content": prompt}],
        )
        from app.modules.billing import ai_meter as _ai_meter
        _ai_meter.record("account_narrative", _ai_model.resolve("account_narrative"), msg)  # usage metering only (mig 972/973) — no auth implication
        text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text").strip()
        return (text or "(no narrative)", _ai_model.resolve("account_narrative"), prompt_digest)
    except Exception as e:
        # A FAILED ATTEMPT IS NOT AN ABSENCE (index §STOREOPS-12.6, one layer down). `record()` used
        # to be reached only on the success path, so when the platform's monthly spend cap refused
        # this call on 28-31 December the snapshot stored "(Narrative unavailable: BadRequestError.)"
        # and `core.ai_call_audit` stored NOTHING AT ALL — a 15-day hole in the one table that is
        # supposed to answer "what are we spending and why did it stop". `record()` already takes
        # `error=` for exactly this; nobody had passed it from here.
        try:
            from app.modules.billing import ai_meter as _m
            _m.record("account_narrative", _ai_model.resolve("account_narrative"),
                      error=f"{type(e).__name__}: {e}")
        except Exception:
            pass                                    # metering never breaks the feature it measures
        # No digest on a failure: returning one would store a key against a sentence the model never
        # gave, and `reusable_answer` refuses a `deterministic` answer anyway — belt and braces, so
        # one transient refusal can never be frozen into the books.
        return (f"(Narrative unavailable: {type(e).__name__}.)", "deterministic", None)


# ── public: compute + persist all scopes for a period ────────────────────────────────────────
def compute_and_store(client, org_id, period):
    """Build inputs once, assemble + persist consolidated, per-company, and per-store snapshots.
    Claude narrates the CONSOLIDATED statements (one call) to bound cost; other scopes get a
    deterministic note. Returns a summary dict."""
    inputs = coa.build_inputs(client, org_id, period)
    # EVERY stored spelling, through the one home (index §19.47). This read matched only the
    # caller's spelling while its sibling `statement_engine._journal_rows` matched both, so a month
    # entered as '2026-09' vanished from a compute invoked as 'September 2026' — the same defect
    # wearing a hat.
    journal = coa.journal_rows(client, org_id, period)
    # THE shared store→company attribution (owner bug 2026-09-02 "companies … proper information is
    # not being displayed"): exact match first (byte-identical where it used to match), then squashed
    # spelling, then unambiguous leading street number, else the default company — so a sales-feed
    # spelling drift ('1115 Liberty Ave Brooklyn, NY 11208' vs the assignment's '1115 Liberty Ave')
    # no longer leaks a store's whole month into 'Default Company'. Same matcher statement_filter
    # uses for the company-scope × store/market filter composition (coa.company_assignment).
    company_of, default_co, companies = coa.company_assignment(client, org_id)
    co_name = {c["id"]: c["name"] for c in companies}

    # every store that appears in any line — ONE home (`coa.stores_in_inputs`), because `inputs`
    # carries non-cell SIDE entries beside the line cells and this walk must know it.
    all_stores = set(coa.stores_in_inputs(inputs))

    scopes = [("consolidated", "Consolidated (all companies)", None, True)]
    for c in companies:
        cstores = {s for s in all_stores if company_of(s) == c["id"]}
        scopes.append((f"company:{c['id']}", c["name"], cstores, False))
    for s in sorted(all_stores):
        scopes.append((f"store:{s}", s, {s}, False))

    # READ BEFORE THE PURGE — the purge two lines down deletes the very row that carries the
    # narrative we already paid for (§CORE-121). Org- and period-scoped by `previous_narrative`,
    # which is the whole cross-tenant guarantee.
    _prev_narrative = previous_narrative(client, org_id, period)

    # Purge ALL prior snapshots for this period BEFORE writing the fresh set. Otherwise scopes
    # that no longer exist (e.g. a store spelling the resolver now merges into another) linger as
    # orphan rows and keep re-appearing as duplicates in the /overview scope dropdown. _persist
    # below then inserts the current scopes cleanly.
    # EVERY SPELLING, not just the caller's. The purge used to be `.eq("period", period)`, so a
    # compute invoked as '2026-09' left the 'September 2026' snapshot of the SAME month standing and
    # the dashboard then held two vintages of one month (live: this org carried both 'May 2026' and
    # '2026-05', both 'June 2026' and '2026-06'). `_persist` stores the canonical spelling, so the
    # set written below is the only one that survives (owner report 2026-10-06; index §19.47).
    client.schema("commcalc").table("account_statements").delete() \
        .eq("org_id", org_id).in_("period", list(_period.period_keys(period))).execute()

    written = 0
    for scope_key, scope_label, stores_in_scope, include_cw in scopes:
        jscope = _journal_for_scope(journal, scope_key, stores_in_scope)
        # P&L first (net income feeds retained earnings on the BS)
        # The chart comes from `coa.pl_spec_for(inputs)`, never from `coa.PL_SPEC` directly: lines a
        # TENANT declared (one per org level, §STOREOPS-09) exist only on the inputs this org built.
        pl = _assemble(inputs, jscope, coa.pl_spec_for(inputs), coa.pl_label_for(inputs),
                       [("Revenue", "revenue"), ("Cost of Goods Sold", "cogs"),
                        ("Operating Expenses", "opex"), ("Other", "other")],
                       scope_key, stores_in_scope, include_cw)
        prior = _prior_accum_ni(client, org_id, scope_key, period)
        bs = _assemble(inputs, jscope, coa.BS_SPEC, coa.BS_LABEL,
                       [("Assets", "asset"), ("Liabilities", "liability"), ("Equity", "equity")],
                       scope_key, stores_in_scope, include_cw,
                       prior_accum_ni=prior, current_ni=pl["net_income"])
        for stmt in (pl, bs):
            stmt["period"], stmt["scope_key"], stmt["scope_label"] = period, scope_key, scope_label
        pl["notes"] = _notes(scope_key, include_cw) + contra_integrity.statement_notes(pl)
        bs["notes"] = _notes(scope_key, include_cw) + (
            [] if bs["balanced"] else ["Balance sheet is not yet balanced — enter cash / opening "
                                       "balances via the Journal so Assets = Liabilities + Equity."])

        if scope_key == "consolidated":
            narrative, model, _nd = _narrate(pl, bs, scope_label, period, previous=_prev_narrative)
            # DISPLAY-ONLY key, never summed and never read as a figure (the `feed_coverage` /
            # `period_depth` precedent). It is what lets the NEXT build ask "have we already paid
            # for exactly this?" instead of buying the paragraph again.
            if _nd:
                pl[NARRATIVE_DIGEST_KEY] = _nd
        else:
            narrative, model = "", "deterministic"

        for stmt, st_type in ((pl, "pl"), (bs, "balance_sheet")):
            # The flag is EARNED, never defaulted (index §19.49). `stmt.get("balanced", True)` made
            # an unchecked P&L — which carries no `balanced` key at all — indistinguishable from a
            # passing one, so all 289 stored P&L snapshots claimed a crosscheck that never ran.
            _persist(client, org_id, period, st_type, scope_key, scope_label, stmt,
                     narrative if st_type == "pl" else "", model,
                     _analysis.statement_crosscheck(st_type, stmt)["ok"])
            written += 1

    return {"period": period, "snapshots": written, "scopes": len(scopes),
            "companies": len(companies), "stores": len(all_stores),
            "engine": "claude+deterministic" if settings.ANTHROPIC_API_KEY else "deterministic"}


def _journal_for_scope(journal, scope_key, stores_in_scope):
    """Manual entries apply to their own scope (+ consolidated). Unscoped entries (no company,
    no store) apply to the consolidated view only — they can't be attributed to a sub-scope."""
    if scope_key == "consolidated":
        return journal
    if scope_key.startswith("company:"):
        cid = scope_key.split(":", 1)[1]
        ss = stores_in_scope or set()
        return [j for j in journal if j.get("company_id") == cid or (j.get("store_address") in ss)]
    if scope_key.startswith("store:"):
        addr = scope_key.split(":", 1)[1]
        return [j for j in journal if j.get("store_address") == addr]
    return journal


def _notes(scope_key, include_cw):
    n = []
    if not include_cw:
        # Mig 1033 (owner 2026-10-01): this note used to NAME "MI/ATU residual" as company-wide by
        # nature. It never was — raw_mi carries the dealer door on every row; coa simply did not
        # read it. The note is now generic over WHATEVER a scope could not place, so it stays true
        # whether or not an org has turned residual store attribution on.
        n.append("Income whose source carries no store we can place (carrier incentives without a "
                 "matching store, an unmapped dealer door, unattributed manual entries) is shown "
                 "only in the Consolidated view.")
    n.append("Cash, fixtures and owner capital are MANUAL — enter them in the Journal. Wages = "
             "StoreOps payroll (shifts × pay rate); rep commissions, sales, VIP, reimbursements, "
             "store expenses and wages are automatic.")
    return n


def _persist(client, org_id, period, st_type, scope_key, scope_label, payload, narrative, model, ok):
    # ONE stored spelling per month — `_period.canonical_period` is the one home every ledger
    # landing already stores through, so a compute invoked as '2026-09' and one invoked as
    # 'September 2026' write the SAME row instead of two (index §19.47).
    row = {"org_id": org_id, "period": _period.canonical_period(period),
           "statement_type": st_type, "scope_key": scope_key,
           "scope_label": scope_label, "payload": payload, "narrative": narrative, "model": model,
           "crosscheck_ok": bool(ok), "computed_at": datetime.now(timezone.utc).isoformat()}
    # compute_and_store has already purged this period's snapshots, so a plain insert is clean.
    client.schema("commcalc").table("account_statements").insert(row).execute()
