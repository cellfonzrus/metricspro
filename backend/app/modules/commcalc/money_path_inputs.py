"""THE ONE HOME of the PER-ORG inputs the money path resolves (index §COMMCALC-90.8).

Two facts every surface that answers *"what does this rep earn"* needs, and neither of them is a
property of the question being asked — both are properties of the TENANT:

    WHO a POS salesperson IS        ->  `rep_canon_map`      (commcalc.name_map + commcalc.rep_aliases)
    WHICH sales universe COUNTS     ->  `sales_source_mode`   (commission_org_config.sales_source, mig 306)

WHY THIS MODULE EXISTS (owner's *"a fix is a DESIGN fix"*, measured 2026-12-04 against production).
Both facts were OPTIONAL ARGUMENTS of `commission_engine.preview()` that every caller had to
remember to pass: `identity_map` and `source_mode`. The live Calculate path remembered. Of ~22
`preview()` call sites, about five threaded the identity map and almost none threaded the source
mode — and every one that forgot silently UNDERSTATED pay, because a rep whose employee-scope
assignment is pinned under their ROSTER name attaches to no plan and is SKIPPED, which on screen is
indistinguishable from a rep who earned $0.00. Measured live:

  * Vzone (`f4f1c16e…`), September 2025, plan "Flat Comission": `GET /commcalc/commission-plans/preview`
    shipped **reps=2 $880.00** where the configured plan pays **reps=4 $1,855.00** — Shweta Singh and
    The owner Singh dropped, in every period checked (Sept 2025, Sept 2026, Oct 2026), because Vzone's
    roster stores short names (`Shweta`, `SS`, `Mailk`) and the POS feed rings the full ones.
  * Luxelink (`854f6d7b…`), August 2026: the same endpoint shipped **4,117 lines $2,248.69** against
    **11,047 lines $8,729.67** — understated by **$6,480.98** — because the tenant is configured
    `sales_source='union'` and the endpoint always read `legacy`. July and October 2026 happen to
    agree, which is exactly why this class hides.

THE CLASS, NOT THE INSTANCES: *a per-org fact the money path needs was an argument a caller could
forget, instead of a fact DEREFERENCED from its one home.* So `preview()` now resolves both from
here whenever the caller does not override them, and a caller CANNOT forget.

THE CONTRACT
  * `identity_map=None`  / `source_mode=None` (or `''`) mean **RESOLVE** — read the tenant's own
    declarations. This is the default, and the lock below exists so it can never revert to "off".
  * `identity_map={}` means **NO BRIDGE**, and an explicit `source_mode='legacy'|'union'` means that
    universe, EVEN on a tenant configured otherwise. That is the escape hatch the proof harnesses
    need to run a bridge-free / legacy control, and nothing else should use it.

RULE TWO. Nothing here branches on a carrier, tenant, product or market name. A tenant's VOCABULARY
(its name_map pairs) is read from that tenant's own rows with its own `org_id` and is never defaulted
to another tenant's words: an org that declares nothing gets `{}` — *nothing declared means nothing
identified* — never the house org's bridge. The house default applies only to the POLICY
(`sales_source`), which is what a house default is legitimately for.

NO fastapi, NO router, NO settings import — only the Supabase client handed in. That is load-bearing:
`commission_engine` is driven by DB-free proof harnesses, so the module it dereferences for its
inputs has to be importable without the web stack. Every read is FULLY wrapped, so a FakeClient (or
a missing table, or a revoked grant) degrades to no-bridge / `legacy` and can never 500 a pay
surface or raise inside a payout computation.

Locked by `backend/harness_money_path_inputs_one_home.py` (behavioural: the loaders are substituted
with recording stubs and the REAL engine is driven, so the lock cannot pass while un-wired).
"""

# The sales-source vocabulary, and the HOUSE answer for a tenant that declares nothing. One home:
# `router._commission_org_config` dereferences `normalize_sales_source` for its own `sales_source`
# key rather than re-expressing the `or 'legacy'` rule, and `commission_engine._read_sales` consumes
# the normalized value.
SALES_SOURCES = ("legacy", "union")
HOUSE_SALES_SOURCE = "legacy"

_ORG_CONFIG_TABLE = "commission_org_config"
_NAME_MAP_TABLE = "name_map"
_REP_ALIASES_TABLE = "rep_aliases"
_SCHEMA = "commcalc"


def normalize_sales_source(value):
    """THE rule for reading `commission_org_config.sales_source` (mig 306). Anything absent, blank or
    outside the vocabulary is the HOUSE answer `'legacy'` — today's raw_sales-first read — so a
    missing column or a typo can never change a payout by accident."""
    v = str(value or "").strip().lower()
    return v if v in SALES_SOURCES else HOUSE_SALES_SOURCE


def read_org_config_row(client, org_id):
    """The tenant's raw `commcalc.commission_org_config` row, or `None`. Degrades to `None` on any
    failure (table absent, grant revoked, fake client). ONE query shape — `router._commission_org_config`
    reads the row through here, so the money path's two inputs and the rest of the per-org posture
    come off the same read instead of two drifting selects."""
    try:
        rows = (client.schema(_SCHEMA).table(_ORG_CONFIG_TABLE).select('*')
                .eq('org_id', org_id).limit(1).execute().data) or []
    except Exception:
        return None
    return rows[0] if rows else None


def sales_source_mode(client, org_id, cfg=None):
    """`'legacy' | 'union'` — WHICH sales universe this tenant's pay engines and commission drills
    read (mig 306). See `commission_engine._read_sales` for what each mode covers.

    `cfg` is an already-read per-org config row/dict (what `router._commission_org_config` assembles):
    pass it to SHORT-CIRCUIT the read instead of asking the database twice in one request. The
    normalization rule is the shared one either way, so the two paths cannot disagree."""
    if cfg is not None:
        try:
            return normalize_sales_source(cfg.get("sales_source"))
        except Exception:
            return HOUSE_SALES_SOURCE
    return normalize_sales_source((read_org_config_row(client, org_id) or {}).get("sales_source"))


def rep_canon_map(client, org_id):
    """`{alias(UPPER) -> canonical rep name}` — the POS→roster identity bridge, from
    `commcalc.name_map` (`epay_salesperson` -> `storeops_name`) plus `commcalc.rep_aliases`
    (the user-made merges, which OVERRIDE name_map).

    `org_id` is REQUIRED, never defaulted: this is a tenant's own VOCABULARY, and a caller that has
    not said which tenant it is asking about must not be able to get an answer (owner directive
    2026-10-30). Degrades to `{}` — *nothing declared means nothing identified* — never to another
    tenant's pairs. Never fuzzy: an alias matches or it does not."""
    m = {}
    try:
        for n in (client.schema(_SCHEMA).table(_NAME_MAP_TABLE)
                  .select('epay_salesperson,storeops_name').eq('org_id', org_id).execute().data or []):
            a = (n.get('epay_salesperson') or '').strip().upper()
            c = (n.get('storeops_name') or '').strip()
            if a and c:
                m[a] = c
    except Exception:
        pass
    try:
        for r in (client.schema(_SCHEMA).table(_REP_ALIASES_TABLE)
                  .select('alias,canonical').eq('org_id', org_id).execute().data or []):
            a = (r.get('alias') or '').strip().upper()
            c = (r.get('canonical') or '').strip()
            if a and c:
                m[a] = c
    except Exception:
        pass
    return m


def resolve(client, org_id, identity_map=None, source_mode=None, cfg=None):
    """`(identity_map, source_mode)` for one org — THE call a money path makes so it cannot forget.

    A caller's explicit value always wins: `identity_map={}` is a deliberate bridge-free run and an
    explicit `source_mode` is a deliberate universe. `None` (and `''` for the mode) means RESOLVE
    from this org's own declarations, which is the default every caller gets.

    Deliberately resolves BOTH in one call: the defect being locked out is a caller remembering one
    input and forgetting the other, so there is one function that cannot return half an answer."""
    id_map = rep_canon_map(client, org_id) if identity_map is None else identity_map
    mode = (sales_source_mode(client, org_id, cfg=cfg) if not source_mode
            else normalize_sales_source(source_mode))
    return id_map, mode
