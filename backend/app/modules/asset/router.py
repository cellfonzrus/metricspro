from fastapi import APIRouter, UploadFile, File, HTTPException
from datetime import datetime, timezone
import re
from typing import Any
from app.core.database import get_supabase
from app.core.schemas import LaxModel
from app.modules.asset.market_filter import (
    NO_MARKET_SENTINEL, _apply_market_filter, _market_matches, _store_list,
    resolve_market_for_rpc,
)
# §53 — ONE home for "what kind of finding is this, and how bad": every writer of
# `commcalc.flags` dereferences the registry instead of spelling its own severity.
from app.modules.commcalc import flag_registry as _reg
from app.modules.commcalc import line_class as _lc   # THE add-a-line predicate (index §59)
# §CORE-17.3l — WHERE DID THIS DEVICE-ASSET FIGURE COME FROM. Every drill-down on these reports is
# the shared panel's, declared once; the endpoints below ATTACH it and fold nothing of their own.
from app.modules.asset import device_asset_drilldown as _dd

router = APIRouter()
ORG_ID = "00000000-0000-0000-0000-000000000001"

def sb():
    return get_supabase()


# ── asset-2: transactional staging-swap for the ledger upload (mig 300) ───────────────────────
# Today's wipe-and-replace is a plain DELETE-then-batched-INSERT straight into the LIVE
# commcalc.asset_ledger with no try/except around the insert loop — if (say) batch 3 of 9 fails,
# the org's old rows are already gone and the remaining batches never run, leaving a PARTIAL
# ledger. Fix: stage every row into an org-scoped scratch table first (same batched-insert code,
# so a failure there never touches the live table), then swap it into asset_ledger with ONE
# Postgres function call (mig 300's commcalc.asset_ledger_swap_from_staging) — PostgREST wraps a
# single RPC call in one transaction, so the function's internal delete+insert either both land
# or neither does. Degrades to today's exact direct-write behavior (loudly logged) if mig 300
# hasn't been run yet — see _staging_available().
_ASSET_STAGING_TABLE = "asset_ledger_staging"
_ASSET_SWAP_RPC = "asset_ledger_swap_from_staging"
# PostgREST's "this relation/function doesn't exist" error signatures (schema-cache miss because
# the migration hasn't been run) — used to tell "mig 300 not applied yet" apart from a real data
# error surfaced by the swap function itself (which must NOT be swallowed).
_MISSING_SCHEMA_MARKERS = ("PGRST202", "PGRST205", "PGRST203", "schema cache", "does not exist")


def _is_missing_schema_error(exc: Exception) -> bool:
    s = str(exc)
    return any(m in s for m in _MISSING_SCHEMA_MARKERS)


def _staging_available(client) -> bool:
    """Cheap probe: does commcalc.asset_ledger_staging exist (i.e. was mig 300 run)? Returns
    False on ANY error — a transient probe failure just means this one upload takes the already-
    proven legacy path; the next upload probes again, so we never hard-fail an upload over a
    flaky check."""
    try:
        client.schema("commcalc").table(_ASSET_STAGING_TABLE).select("org_id").limit(1).execute()
        return True
    except Exception:
        return False


def _log_degraded_upload_mode(client, org_id: str, reason: str):
    """Loud, best-effort warning that this upload used the non-atomic legacy path (mig 300 missing
    or its RPC unreachable). Never raises — logging must not be able to fail an otherwise-good
    upload."""
    msg = (
        "Asset ledger upload used the LEGACY non-atomic delete+insert path "
        f"({reason}) — run migration 300_asset_ledger_staging_swap.sql in the Supabase SQL "
        "Editor to enable the atomic staging-swap (until then, a failed batch mid-upload can "
        "leave a PARTIAL ledger)."
    )
    print(f"[asset upload] WARNING org={org_id}: {msg}")
    try:
        client.schema("core").table("failure_log").insert({
            "org_id": org_id,
            "category": "asset_upload_degraded_mode",
            "severity": "warning",
            "source": "asset/upload",
            "message": msg,
            "remediation": "Run migration 300_asset_ledger_staging_swap.sql (Supabase SQL Editor).",
        }).execute()
    except Exception as _e:
        # core.failure_log itself may not exist (mig 112 not run) — the print above is the floor.
        print(f"[asset upload] failure_log write also failed: {_e}")


# settings-audit (2026-07-26): a general-purpose sibling to _log_degraded_upload_mode for the OTHER
# post-ingest pipeline steps (market backfill / selling-price backfill / flag syncs) — today those
# only `print()` on failure, so an admin has zero way to learn one degraded short of reading Railway
# logs. Writing a core.failure_log row makes the SAME failure visible to
# attention.py's `_p_asset_pipeline_issues` provider (login-popup surfaced) and to /failures.
# Never raises. Respects storeops.tenants.failure_log_disabled_categories (mig 112) — the same
# per-tenant opt-out core.router.py's own POST /failures honors — so a tenant that has explicitly
# muted a category via that admin UI doesn't get it re-surfaced here through a side door.
def _log_asset_pipeline_issue(client, org_id: str, category: str, message: str):
    try:
        t = (client.schema("storeops").table("tenants")
             .select("failure_log_disabled_categories").eq("org_id", org_id)
             .limit(1).execute().data) or []
        disabled = [str(d).strip().lower() for d in ((t[0].get("failure_log_disabled_categories")
                    if t else None) or [])]
        if category.strip().lower() in disabled:
            print(f"[asset upload] {category} logging suppressed by tenant preference org={org_id}")
            return
    except Exception:
        pass   # tenants table / column missing — fail open (still log), never fail open on writing
    print(f"[asset upload] WARNING org={org_id} [{category}]: {message}")
    try:
        client.schema("core").table("failure_log").insert({
            "org_id": org_id,
            "category": category,
            "severity": "warning",
            "source": "asset/upload",
            "message": message,
            "remediation": "Open the Asset Ledger page and re-run the upload; if this keeps "
                           "happening, share this message with an engineer.",
        }).execute()
    except Exception as _e:
        print(f"[asset upload] failure_log write also failed: {_e}")


def _stage_and_swap_ledger(client, org_id: str, rows: list[dict]) -> str:
    """Ingest `rows` into the org-scoped staging table (same 500-row batches as before), then
    atomically swap them into commcalc.asset_ledger via the mig-300 RPC. If any staging batch
    raises, the LIVE ledger is never touched — this only cleans up the partial stage and
    re-raises so the caller (upload endpoint) reports the failure loudly. Falls back to the
    legacy direct-write path (with a loud log) if the RPC specifically doesn't exist yet."""
    # Clear any stale rows left by a previous failed attempt for this org before restaging.
    client.schema("commcalc").table(_ASSET_STAGING_TABLE).delete().eq("org_id", org_id).execute()
    try:
        for i in range(0, len(rows), 500):
            client.schema("commcalc").table(_ASSET_STAGING_TABLE) \
                .insert(rows[i:i + 500]).execute()
    except Exception:
        # Partial stage — the LIVE ledger was NEVER touched. Clean the scratch rows so a retry
        # starts clean, then re-raise: this is a real data/parse problem, not a missing-migration
        # one, so it must surface to the caller, not be silently downgraded.
        try:
            client.schema("commcalc").table(_ASSET_STAGING_TABLE) \
                .delete().eq("org_id", org_id).execute()
        except Exception:
            pass
        raise

    try:
        resp = client.schema("commcalc").rpc(_ASSET_SWAP_RPC, {
            "p_org_id": org_id,
            "p_expected_rows": len(rows),
        }).execute()
    except Exception as e:
        if _is_missing_schema_error(e):
            # mig 300's table exists (we just staged into it) but the function doesn't — an
            # inconsistent/partial migration apply. Fall back to legacy so the upload still
            # completes; staged rows are orphaned scratch data, harmless, cleared on next attempt.
            _log_degraded_upload_mode(client, org_id, f"asset_ledger_swap_from_staging RPC missing: {e}")
            client.schema("commcalc").table("asset_ledger").delete().eq("org_id", org_id).execute()
            for i in range(0, len(rows), 500):
                client.schema("commcalc").table("asset_ledger").insert(rows[i:i + 500]).execute()
            try:
                client.schema("commcalc").table(_ASSET_STAGING_TABLE) \
                    .delete().eq("org_id", org_id).execute()
            except Exception:
                pass
            return "legacy_direct"
        # A real failure INSIDE the swap function (e.g. its own row-count guard) rolls back its
        # own transaction automatically — the live ledger is untouched. Surface it; do not
        # silently fall back to a raw write over real data trouble.
        raise

    data = resp.data
    swapped = None
    if isinstance(data, list) and data:
        swapped = data[0].get("rows_swapped")
    elif isinstance(data, dict):
        swapped = data.get("rows_swapped")
    if swapped is not None and int(swapped) != len(rows):
        raise RuntimeError(
            f"Asset ledger replace row-count mismatch: staged {len(rows)}, swapped {swapped}"
        )
    return "staged_swap"


def process_asset_ledger_bytes(file_bytes: bytes, org_id: str) -> dict:
    """Parse Asset_Lending.xlsx bytes → refresh commcalc.asset_ledger via an org-scoped
    STAGING-TABLE + ATOMIC-SWAP (mig 300; see _stage_and_swap_ledger) → backfill market +
    selling price + sync appeal/RMA/undercharge flags. Shared by the manual upload AND the VIP
    auto-sweep — signature is a load-bearing cross-module import (commcalc/vip_sweep.py) and must
    not change. Raises ValueError if the file parses to zero rows (so an empty/bad download never
    wipes the ledger). Falls back to the pre-mig-300 direct delete+insert (loudly logged) if the
    staging infra hasn't been migrated in yet — see _staging_available()."""
    from app.modules.asset.asset_parser import parse_asset_ledger
    rows = parse_asset_ledger(file_bytes, org_id)
    if not rows:
        raise ValueError("No rows parsed from Asset_Lending file")

    client = sb()
    if _staging_available(client):
        swap_mode = _stage_and_swap_ledger(client, org_id, rows)
    else:
        _log_degraded_upload_mode(client, org_id, "commcalc.asset_ledger_staging table missing")
        client.schema("commcalc").table("asset_ledger").delete().eq("org_id", org_id).execute()
        for i in range(0, len(rows), 500):
            client.schema("commcalc").table("asset_ledger").insert(rows[i:i + 500]).execute()
        swap_mode = "legacy_direct"

    # settings-audit (2026-07-26): _backfill_market used to run UNGUARDED — an exception here (e.g.
    # a transient read error on commcalc.store_mapping) would propagate straight out of this
    # function and skip selling-price backfill + every flag sync below it, even though the ledger
    # swap above had already succeeded. Now resilient AND surfaced, matching its four siblings.
    try:
        _backfill_market(client, org_id)
    except Exception as _e:
        _log_asset_pipeline_issue(
            client, org_id, "asset_market_backfill_failed",
            f"Market backfill did not finish on the last upload ({_e}). Some rows may have no "
            f"market (or a stale one), which drops them out of market-filtered asset reports "
            f"(Charges Dashboard, RMA, Aging, Owed-Weekly).")
    try:
        _backfill_selling_price(client, org_id)
    except Exception as _e:
        _log_asset_pipeline_issue(
            client, org_id, "asset_selling_price_backfill_failed",
            f"Selling-price backfill failed on the last upload (run migration "
            f"009_asset_selling_price.sql?): {_e}")
    try:
        _sync_appeal_flags(client, org_id)
    except Exception as _e:
        _log_asset_pipeline_issue(
            client, org_id, "asset_appeal_flag_sync_failed",
            f"Appeal flag sync failed on the last upload — Appeals & Denied Payments flags were "
            f"not refreshed: {_e}")
    try:
        _sync_rma_flags(client, org_id)
    except Exception as _e:
        _log_asset_pipeline_issue(
            client, org_id, "asset_rma_flag_sync_failed",
            f"RMA flag sync failed on the last upload — RMA flags were not refreshed: {_e}")
    try:
        _sync_undercharge_flags(client, org_id)
    except Exception as _e:
        _log_asset_pipeline_issue(
            client, org_id, "asset_undercharge_flag_sync_failed",
            f"Undercharge flag sync failed on the last upload: {_e}")
    # THE POST-LANDING HOOK (§6l / §COMMCALC-41). `asset_ledger` is the device payable ledger's main input,
    # and until 2026-10-27 nothing downstream of this landing was told: measured that day, the payable ledger
    # had last been built 2026-09-04 while this feed was four days old, so every "what is owed" surface read
    # empty. The hook is the ONE place that decides what a landing makes stale; this call states no build and
    # no period of its own, and never raises into the upload. There is no month here — the Asset Lending file
    # is a point-in-time snapshot of the whole shelf — so `periods` is empty by design and only the org-scoped
    # builds are queued.
    from app.modules.commcalc import auto_calc as _auto
    auto = _auto.landed(client, org_id, table="asset_ledger", periods=[], source="asset_ledger_upload",
                        rows=len(rows))
    return {"rows_imported": len(rows), "swap_mode": swap_mode, "auto_calc": auto}


@router.post("/upload")
async def upload_asset_ledger(file: UploadFile = File(...), org_id: str = ORG_ID):
    """Upload Asset_Lending.xlsx — stages then atomically swaps into the org's ledger (mig 300;
    falls back to legacy clear-then-reinsert if that migration hasn't run yet)."""
    file_bytes = await file.read()
    try:
        res = process_asset_ledger_bytes(file_bytes, org_id)
    except Exception as e:
        import traceback
        raise HTTPException(status_code=400, detail=f"Parse error: {e}\n{traceback.format_exc()}")
    return {"status": "ok", "rows_imported": res["rows_imported"], "swap_mode": res.get("swap_mode")}


# Stores whose asset address differs from store_mapping, plus the two not in it.
MARKET_OVERRIDES = {
    "1 S 60th St": "PA",
    "116-36 Springfield Blvd": "LI",
    "1598 Mt Ephraim Ave": "PA",
    "1710 W 4Th Street": "PA",
    "2778 Mount Ephraim Ave": "PA",
    "2778 Mt Ephraim Ave": "PA",
    "4712 White Plains Road": "NYC",
    "5135 Bergenline Ave": "NJ",
    "5619 N Broad St": "PA",
    "5619 N Broad Street": "PA",
    "586 Main Ave": "NJ",
    "6507 Castor Ave": "PA",
    "652 Communipaw Ave": "NJ",
}

# 2026-07-27 market-filter-dropdown bug: "1800 Great Neck Rd" was assigned market LI in
# store_mapping but never showed under the LI filter on any asset report (store filter worked
# fine). Root cause: `_backfill_market` only ever runs at UPLOAD time and matched addresses via a
# bare `.strip().lower()` — no tolerance for the same real-world address being spelled two ways
# (exactly the failure class this file's own MARKET_OVERRIDES dict was hand-patching one store at
# a time: "2778 Mount Ephraim Ave" vs "2778 Mt Ephraim Ave", "5619 N Broad St" vs "...Street").
# `_normalize_addr` generalizes that: casefold, collapse whitespace, drop punctuation, and fold the
# common street-suffix/direction abbreviations both ways so "1800 Great Neck Rd" and
# "1800 Great Neck Road" (or "Rd." with a period, or double-spaced) resolve to the same key. This
# is matching-only — it never changes what's stored (asset_ledger.market and store_mapping.market
# keep whatever casing/text the source system used), so it stays honest, not "magic."
_ADDR_WORD_FOLD = {
    "street": "st", "avenue": "ave", "road": "rd", "boulevard": "blvd", "drive": "dr",
    "lane": "ln", "court": "ct", "place": "pl", "parkway": "pkwy", "highway": "hwy",
    "square": "sq", "terrace": "ter", "circle": "cir", "mount": "mt", "north": "n",
    "south": "s", "east": "e", "west": "w", "saint": "st",
}


def _normalize_addr(s: str) -> str:
    """Loose, honest address key for store-text MATCHING (see comment above MARKET_OVERRIDES).
    NOT a geocoder — just case/whitespace/punctuation folding plus a small, fixed, visible
    street-suffix/direction abbreviation map. Two addresses that fold to the same key are treated
    as the same store; anything it can't resolve is left for MARKET_OVERRIDES or the market-gap
    attention item, never silently guessed at. Gate-1-reviewed as conservative-and-correct for
    MATCHING specifically (no hyphen folding) — do not add a hyphen fold here; that's
    `_grouping_key` below, a DISPLAY-only extension used for report rollups, never for deciding a
    store's market."""
    s = (s or "").strip().lower()
    s = re.sub(r"[.,#]", " ", s)          # "Rd." / "Rd," / "Ste #3" -> plain separators
    s = re.sub(r"\s+", " ", s).strip()
    words = [_ADDR_WORD_FOLD.get(w, w) for w in s.split(" ")]
    return " ".join(words)


def _grouping_key(s: str) -> str:
    """DISPLAY-ONLY grouping key for per-store REPORTS (on-inventory-by-store, the store picker on
    Aging, and GET /filter-options' `store_groups`) — 2026-07-28 owner-driven addition, built on
    real prod examples of fragmented per-store totals: "116-36 Springfield Blvd"(3 rows) +
    "11636 Springfield Blvd"(68 rows), "5619 N Broad St"(38) + "5619 N Broad Street"(2), "652
    Communipaw Ave"(64) + "652 Communipaw Avenue"(7).

    Extends `_normalize_addr` with exactly ONE additional, targeted fold: a digit-HYPHEN-digit
    house-number token ("116-36" -> "11636", the Queens-style hyphenated house-number convention)
    collapses to plain digits. General hyphens elsewhere are untouched. This is DELIBERATELY not
    folded into `_normalize_addr` itself — Gate-1 confirmed that function's current conservatism is
    correct for deciding a store's MARKET, and a hyphen fold there could theoretically merge two
    genuinely different addresses that happen to share a hyphenated-number shape. Grouping for
    DISPLAY is a lower-stakes operation (worst case: two rows shown together with a correct,
    summed total and an honest "also seen as" annotation — never a wrong market, never a rewritten
    ledger row) so the extra fold is safe to apply only here."""
    return re.sub(r"(\d+)-(\d+)", r"\1\2", _normalize_addr(s))


def _store_mapping_market_index(client, org_id: str):
    """(exact addr(lower,strip) -> market, normalized addr -> market, exact_conflicts,
    norm_conflicts) from store_mapping — the live canon, read fresh on every call so a market
    edited AFTER the last upload is picked up the moment someone calls _backfill_market again
    (manually via /resync-market, or the next upload).

    2026-07-28 fix (Gate-1 NIT-2): a matching key (exact OR normalized) with TWO OR MORE
    store_mapping rows disagreeing on market is a genuine data-quality conflict, not something to
    arbitrary-pick a winner for. Such a key is EXCLUDED from the returned `exact`/`norm` maps
    entirely and instead listed in `exact_conflicts`/`norm_conflicts` (each:
    `{"key":..., "markets": {market: [addresses...]}}`) so `_backfill_market` can skip those stores
    and report them rather than silently (and arbitrarily) picking whichever row the query happened
    to return first."""
    sm = client.schema("commcalc").table("store_mapping") \
        .select("store_address,market").eq("org_id", org_id).execute().data or []
    # 2026-09-03 (canonical-resolution convergence, "1115 Liberty Ave"/LI class): storeops.stores
    # rows join the candidate pool alongside store_mapping, so a market spelled only on the
    # operational roster still backfills. Address-keyed candidates + the SAME NIT-2 conflict
    # machinery below — a disagreement between the two vocabularies is EXCLUDED and reported,
    # never arbitrary-picked (fail closed, exactly like same-table conflicts).
    try:
        so_rows = (client.schema("storeops").table("stores")
                   .select("address,market").eq("org_id", org_id).execute().data) or []
    except Exception:
        so_rows = []
    exact_candidates: dict = {}
    norm_candidates: dict = {}
    for m in list(sm) + [{"store_address": s.get("address"), "market": s.get("market")}
                         for s in so_rows]:
        mk = m.get("market")
        if not mk:
            continue
        addr = (m.get("store_address") or "").strip()
        if not addr:
            continue
        ek = addr.lower()
        exact_candidates.setdefault(ek, {}).setdefault(mk, []).append(addr)
        nk = _normalize_addr(addr)
        if nk:
            norm_candidates.setdefault(nk, {}).setdefault(mk, []).append(addr)

    def _split(candidates):
        resolved, conflicts = {}, []
        for key, by_market in candidates.items():
            if len(by_market) == 1:
                resolved[key] = next(iter(by_market))
            else:
                conflicts.append({"key": key, "markets": by_market})
        return resolved, conflicts

    exact, exact_conflicts = _split(exact_candidates)
    norm, norm_conflicts = _split(norm_candidates)
    return exact, norm, exact_conflicts, norm_conflicts


_MARKET_OVERRIDES_NORM = None  # lazily built once per process; MARKET_OVERRIDES is a static dict


def _market_overrides_norm() -> dict:
    global _MARKET_OVERRIDES_NORM
    if _MARKET_OVERRIDES_NORM is None:
        _MARKET_OVERRIDES_NORM = {_normalize_addr(k): v for k, v in MARKET_OVERRIDES.items()}
    return _MARKET_OVERRIDES_NORM


def _resolve_store_market(store: str, exact: dict, norm: dict,
                          exact_conflicts=frozenset(), norm_conflicts=frozenset()):
    """One store's market: exact store_mapping match, then normalized store_mapping match, then
    exact MARKET_OVERRIDES, then normalized MARKET_OVERRIDES. First hit wins.

    Returns (market_or_None, conflicted_bool). `exact_conflicts`/`norm_conflicts` are sets of KEYS
    (not the full detail — see `_store_mapping_market_index`). If the store's exact or normalized
    key is a known conflict, resolution STOPS there and returns (None, True) — it never silently
    falls through to a lower-priority source on an ambiguous key, and never arbitrary-picks."""
    if not store:
        return None, False
    ek = store.strip().lower()
    if ek in exact_conflicts:
        return None, True
    if ek in exact:
        return exact[ek], False
    nk = _normalize_addr(store)
    if nk in norm_conflicts:
        return None, True
    if nk in norm:
        return norm[nk], False
    ov = MARKET_OVERRIDES.get(store) or _market_overrides_norm().get(nk)
    return (ov, False) if ov else (None, False)


def _backfill_market(client, org_id: str) -> dict:
    """Populate asset_ledger.market for every distinct store text on this org's ledger: exact
    match to store_mapping, then normalized match, then MARKET_OVERRIDES (exact, then normalized).

    Re-runnable at any time (upload calls this automatically; POST /asset/resync-market calls it
    on demand) — it always re-reads store_mapping fresh, so a market that was only just set/edited
    (in Settings -> Stores, or via StoreOps Admin propagating into store_mapping) gets picked up
    without needing a full ledger re-upload. Returns stats instead of nothing so a caller (the
    resync endpoint) can tell the admin what actually changed.

    2026-07-28 fix (Gate-1 NIT-3): each resolved store's UPDATE is scoped to rows where
    `market IS DISTINCT FROM <resolved>` (implemented as two disjoint queries — IS NULL, and
    IS NOT NULL AND != resolved — since PostgREST/SQL `.neq()` never matches NULL) rather than a
    single first-seen-row comparison. A store with a MIXED market state across its own rows (some
    already correct, some stale from a bug/partial-resync before this fix existed) now self-heals
    every stale row instead of no-op'ing the whole store because the first row happened to already
    match. Still idempotent: if every row already matches, both scoped queries touch zero rows."""
    exact, norm, exact_conflicts, norm_conflicts = _store_mapping_market_index(client, org_id)
    exact_conflict_keys = {c["key"] for c in exact_conflicts}
    norm_conflict_keys = {c["key"] for c in norm_conflicts}

    # Distinct asset stores.
    stores: set = set()
    page = 0; PAGE = 1000
    while True:
        start = page * PAGE
        chunk = client.schema("commcalc").table("asset_ledger") \
            .select("store").eq("org_id", org_id) \
            .range(start, start + PAGE - 1).execute().data or []
        for r in chunk:
            if r.get("store"):
                stores.add(r["store"])
        if len(chunk) < PAGE:
            break
        page += 1
        if page > 100:
            break

    updated_stores, updated_rows = [], 0
    unmapped_stores = []
    conflict_stores = []
    for store in stores:
        market, conflicted = _resolve_store_market(store, exact, norm, exact_conflict_keys, norm_conflict_keys)
        if conflicted:
            conflict_stores.append(store)
            continue
        if not market:
            unmapped_stores.append(store)
            continue
        # WHERE market IS DISTINCT FROM <market>, as two disjoint scoped updates (NIT-3).
        resp_null = client.schema("commcalc").table("asset_ledger") \
            .update({"market": market}).eq("org_id", org_id).eq("store", store) \
            .is_("market", "null").execute()
        resp_diff = client.schema("commcalc").table("asset_ledger") \
            .update({"market": market}).eq("org_id", org_id).eq("store", store) \
            .neq("market", market).execute()
        n = len(resp_null.data or []) + len(resp_diff.data or [])
        if n:
            updated_stores.append({"store": store, "market": market, "rows": n})
            updated_rows += n

    return {
        "distinct_stores": len(stores),
        "stores_updated": len(updated_stores),
        "rows_updated": updated_rows,
        "updated": updated_stores,
        "stores_unmapped": len(unmapped_stores),
        "unmapped_examples": sorted(unmapped_stores)[:10],
        "stores_conflicted": len(conflict_stores),
        "conflicted_examples": sorted(conflict_stores)[:10],
        "market_conflicts": (exact_conflicts + norm_conflicts)[:10],
    }


def _canon_by_grouping_key(client, org_id: str) -> dict:
    """grouping_key -> ONE canonical commcalc.store_mapping.store_address, for the DISPLAY-name
    step of `_build_store_display_groups`. When more than one distinct store_mapping address folds
    to the same grouping key (a store_mapping data-quality question of its own, not this helper's
    job to adjudicate), picks the alphabetically-first deterministically rather than guessing."""
    sm = client.schema("commcalc").table("store_mapping") \
        .select("store_address").eq("org_id", org_id).execute().data or []
    by_key: dict = {}
    for m in sm:
        addr = (m.get("store_address") or "").strip()
        if addr:
            by_key.setdefault(_grouping_key(addr), set()).add(addr)
    return {k: sorted(v)[0] for k, v in by_key.items()}


def _build_store_display_groups(store_counts: dict, store_markets: dict, canon_by_key: dict) -> dict:
    """DISPLAY-LEVEL variant merging for per-store reports (2026-07-28 owner-driven addition, real
    prod examples: "116-36 Springfield Blvd"+"11636 Springfield Blvd", "5619 N Broad St"+"...
    Street", "652 Communipaw Ave"+"...Avenue"). Groups raw asset_ledger store strings by
    `_grouping_key` (see its docstring — a DISPLAY-only extra fold on top of `_normalize_addr`,
    never used for market matching). `commcalc.asset_ledger.store` is NEVER rewritten — this only
    shapes what a report/picker SHOWS.

    Honesty rule (same as the market-matching conflict fix, NIT-2): a group whose members carry
    CONFLICTING non-null markets is NEVER merged — each such store is returned as its own singleton
    group instead, so two genuinely different stores that happen to share a grouping key are always
    surfaced separately, never silently combined.

    Args:
      store_counts:  {raw_store: row_count} — used only as a "most frequent variant" tie-break when
                     there's no unambiguous store_mapping canonical name for the group.
      store_markets: {raw_store: market_or_None} — the store's OWN currently-resolved market (e.g.
                     read straight off asset_ledger.market post-backfill; no re-derivation here).
      canon_by_key:  from `_canon_by_grouping_key` — preferred display name when available.

    Returns {raw_store: {"key","display","variants","also_seen_as","market"}}, one entry per raw
    store text in `store_counts`, so a caller can look up any row's group directly."""
    by_key: dict = {}
    for store in store_counts:
        by_key.setdefault(_grouping_key(store), []).append(store)

    result: dict = {}
    for key, members in by_key.items():
        member_markets = {store_markets.get(s) for s in members if store_markets.get(s)}
        if len(members) > 1 and len(member_markets) > 1:
            # Conflicting non-null markets under one grouping key -> never merge (NIT-2 honesty rule).
            for store in members:
                result[store] = {"key": f"{key}::{store}", "display": store, "variants": [store],
                                 "also_seen_as": [], "market": store_markets.get(store)}
            continue
        variants = sorted(set(members))
        canon = canon_by_key.get(key)
        display = canon if canon else max(variants, key=lambda s: (store_counts.get(s, 0), s))
        market = next(iter(member_markets)) if member_markets else None
        for store in members:
            result[store] = {"key": key, "display": display, "variants": variants,
                             "also_seen_as": [v for v in variants if v != display], "market": market}
    return result


def _store_canon_map(client, org_id: str) -> dict:
    """Lowercased store_mapping.store_address -> canonical address. Used to resolve a b2bsoft
    export's raw store text onto the same canonical store key the rest of the app (including the
    Account module's Balance Sheet, via coa.py's store_resolver) uses, so a $ value lands under
    one consistent store bucket instead of a second, mis-spelled one. Never drops a store —
    callers fall back to the raw trimmed string when there's no match (an unmapped store is still
    worth keeping, just uncanonicalized)."""
    sm = client.schema("commcalc").table("store_mapping") \
        .select("store_address").eq("org_id", org_id).execute().data or []
    return {(m.get("store_address") or "").strip().lower(): (m.get("store_address") or "").strip()
            for m in sm if m.get("store_address")}


def _canon_store(raw: str, addr_map: dict) -> str:
    s = (raw or "").strip()
    return addr_map.get(s.lower(), s) if s else s


def _iso_date_key(s) -> str | None:
    """First 10 chars of a value that actually look like an ISO YYYY-MM-DD date, else None.
    Used only to compare two as_of_date strings lexically (ISO dates sort correctly as plain
    strings) — never raises, never guesses on a malformed value (asset-8 review, 2026-07-30:
    a b2b-inventory upload's swept_value should never silently regress the Balance Sheet to a
    stale count because an admin re-uploaded an OLDER export after a newer one already landed;
    if either date can't be read as ISO, the guard fails OPEN — i.e. does not block the write —
    same "never let an edge case break an already-working upload" posture as the surrounding
    try/except)."""
    s = str(s or "").strip()
    if len(s) >= 10 and s[4] == "-" and s[7] == "-" and s[:10].replace("-", "").isdigit():
        return s[:10]
    return None


# ── "(no market)" bucket (2026-07-27 market-filter-dropdown fix) ──────────────────────────────
# Rows that never matched store_mapping/MARKET_OVERRIDES (the asset_market_gap admin-attention
# item) carry NO market — before this fix, that meant they were invisible from EVERY market
# filter: not returned for any real market AND unreachable even by an admin who specifically wants
# to find them, because "" means "no filter" everywhere in this file. NO_MARKET_SENTINEL is a
# reserved market value (never a real market name) a caller can pass to explicitly select those
# rows, so the gap is investigable from the report UI itself, not just the login popup.
#
# NO_MARKET_SENTINEL / _apply_market_filter / _market_matches / _store_list / resolve_market_for_rpc
# now live in market_filter.py (2026-07-29 dedupe — see that file's module docstring) and are
# imported above; re-exported here as module attributes unchanged so every existing caller in this
# file (and the harnesses, which access them as `router.NO_MARKET_SENTINEL` etc.) keeps working
# byte-identically.


@router.post("/resync-market")
async def resync_market(org_id: str = ORG_ID):
    """Re-stamp asset_ledger.market from the CURRENT commcalc.store_mapping (+ MARKET_OVERRIDES),
    on demand — without waiting for the next full ledger upload. Closes the gap this package fixed:
    _backfill_market previously only ran inline during upload, so a market added/edited in Settings
    -> Stores (or propagated from StoreOps Admin) AFTER the last upload never reached the
    denormalized asset_ledger.market column, and rows for that store silently dropped out of every
    market-filtered report even though the store filter still worked (the exact "1800 Great Neck
    Rd" bug this endpoint exists to let an admin fix with one click instead of a re-upload)."""
    client = sb()
    stats = _backfill_market(client, org_id)
    return {"ok": True, **stats}


@router.get("/summary")
async def get_asset_summary(org_id: str = ORG_ID, store: str = "", market: str = "",
                            date_from: str = "", date_to: str = ""):
    """High-level totals + breakdowns for the summary dashboard.
    Optional dashboard filters: store, market, acquired_date range (date_from/date_to)."""
    client = sb()
    q = client.schema("commcalc").table("asset_ledger") \
        .select("status,category,owed_to_vip,on_inventory,reimbursement,commissions,total_owed,total_reimbursed,store,market,acquired_date") \
        .eq("org_id", org_id)
    if store:
        q = q.eq("store", store)
    q = _apply_market_filter(q, market)
    if date_from:
        q = q.gte("acquired_date", date_from)
    if date_to:
        q = q.lte("acquired_date", date_to)
    resp = q.execute()

    rows = resp.data or []
    if not rows:
        return {"loaded": False}

    total_rows = len(rows)
    total_fees = sum(float(r.get("commissions") or 0) for r in rows)
    # open balance = owed_to_vip for Open status only. The status value and the On-Inventory
    # predicate below are dereferenced from the drill-down declaration (§CORE-17.3l), which is their
    # ONE home — so each card and the panel behind it count the same rows by construction.
    total_open = sum(float(r.get("owed_to_vip") or 0) for r in rows
                     if (r.get("status") or "") == _dd.OPEN_STATUS)
    # reimbursed = sum of reimbursement col (actual Boost payments received)
    total_reimbursed = sum(float(r.get("reimbursement") or 0) for r in rows)
    # all-time owed = all owed_to_vip
    total_owed = sum(float(r.get("owed_to_vip") or 0) for r in rows)
    # on inventory = owed_to_vip for On Inventory category
    on_inventory = sum(float(r.get("owed_to_vip") or 0) for r in rows
                       if _dd.counts_as_on_inventory(r.get("category")))

    # By status
    by_status: dict = {}
    for r in rows:
        s = r.get("status") or "Unknown"
        if s not in by_status:
            by_status[s] = {"count": 0, "owed": 0, "reimbursed": 0, "fees": 0}
        by_status[s]["count"] += 1
        by_status[s]["owed"] += float(r.get("owed_to_vip") or 0)
        by_status[s]["reimbursed"] += float(r.get("reimbursement") or 0)
        by_status[s]["fees"] += float(r.get("commissions") or 0)

    # By category
    by_category: dict = {}
    for r in rows:
        c = r.get("category") or "Unknown"
        if c not in by_category:
            by_category[c] = {"count": 0, "owed": 0, "fees": 0}
        by_category[c]["count"] += 1
        by_category[c]["owed"] += float(r.get("owed_to_vip") or 0)
        by_category[c]["fees"] += float(r.get("commissions") or 0)

    out = {
        "loaded": True,
        "total_rows": total_rows,
        "total_fees": round(total_fees, 2),
        "total_open_balance": round(total_open, 2),
        "total_reimbursed": round(total_reimbursed, 2),
        "total_owed_alltime": round(total_owed, 2),
        "on_inventory": round(on_inventory, 2),
        "by_status": by_status,
        "by_category": by_category,
    }
    # §CORE-17.3l — the five cards open to the By-Status / By-Category rows they were folded over.
    # Folded from the SAME `out` the response serves, so a card and its evidence cannot disagree.
    out["drilldown"] = _dd.ledger_drilldowns(out)
    return out


@router.get("/category-detail")
def get_category_detail(
    category: str,
    org_id: str = ORG_ID,
    limit: int = 500,
    offset: int = 0,
    store: str = "",
    market: str = "",
    date_from: str = "",
    date_to: str = "",
):
    """Drill-down for one category: status breakdown (all rows) + paginated device rows.
    Honors the dashboard filters: store, market, acquired_date range."""
    client = sb()

    def _af(q):
        if store:
            q = q.eq("store", store)
        q = _apply_market_filter(q, market)
        if date_from:
            q = q.gte("acquired_date", date_from)
        if date_to:
            q = q.lte("acquired_date", date_to)
        return q

    # Pull every row in this category for an accurate status tally.
    # Select only the light columns needed for the breakdown.
    tally_rows = []
    page = 0
    PAGE = 1000
    while True:
        start = page * PAGE
        resp = _af(client.schema("commcalc").table("asset_ledger") \
            .select("status,owed_to_vip,reimbursement,commissions") \
            .eq("org_id", org_id).eq("category", category)) \
            .range(start, start + PAGE - 1).execute()
        chunk = resp.data or []
        tally_rows.extend(chunk)
        if len(chunk) < PAGE:
            break
        page += 1
        if page > 100:  # hard safety stop (100k rows)
            break

    by_status: dict = {}
    for r in tally_rows:
        s = r.get("status") or "Unknown"
        if s not in by_status:
            by_status[s] = {"count": 0, "owed": 0, "reimbursed": 0, "fees": 0}
        by_status[s]["count"] += 1
        by_status[s]["owed"] += float(r.get("owed_to_vip") or 0)
        by_status[s]["reimbursed"] += float(r.get("reimbursement") or 0)
        by_status[s]["fees"] += float(r.get("commissions") or 0)
    for s in by_status:
        by_status[s]["owed"] = round(by_status[s]["owed"], 2)
        by_status[s]["reimbursed"] = round(by_status[s]["reimbursed"], 2)
        by_status[s]["fees"] = round(by_status[s]["fees"], 2)

    # Paginated device rows for the table.
    rows_resp = _af(client.schema("commcalc").table("asset_ledger") \
        .select("id,store,esn_imei,phone_number,device_model,contract_type,status,date_sold,sfid,owed_to_vip,reimbursement,commissions,selling_price,notes") \
        .eq("org_id", org_id).eq("category", category)) \
        .order("date_sold", desc=True).range(offset, offset + limit - 1).execute()

    rows = _attach_vip_invoices(client, org_id, rows_resp.data or [])

    return {
        "category": category,
        "total_in_category": len(tally_rows),
        "by_status": by_status,
        "rows": rows,
        "offset": offset,
        "limit": limit,
    }


# ── filter-options-aggregate hardening (2026-07-30 failure_log triage, migration 311) ─────────
# GET /filter-options used to be an unguarded SEQUENTIAL fetch-all loop (up to 100 x 1000-row
# .range() pages against the 43k+-row ledger just to derive distinct store/market values) — a
# CLAUDE.md/AGENT_CONTRACT §6 convention violation (aggregate in Postgres, never fetch-all-then-
# filter in Python) and, per the 2026-07-30 triage, each of those ~44 round trips was an
# independent chance to hit the platform-wide stale-pooled-connection failure class (one prod 500
# on 7/29 traced to this exact endpoint). `_filter_options_via_rpc` calls the new Postgres
# aggregate (migration 311, commcalc.asset_filter_options — ONE round trip) and feature-detects
# whether it has been run yet (same `_is_missing_schema_error` helper the asset-2 staging-swap
# package already uses), falling back to the exact legacy scan (kept verbatim as
# `_filter_options_legacy_scan`, never deleted) so this endpoint can never 500 for a not-yet-run
# migration. Both paths return the identical shape consumed below — the rest of the function
# (store_groups building, "(no market)" bucket, response shape) is completely unchanged.
def _filter_options_legacy_scan(client, org_id):
    """Pre-migration-311 fallback: the original sequential fetch-all-pages scan of asset_ledger,
    kept byte-for-byte so behavior stays identical (and provably byte-identical against the RPC
    path — see harness_asset_filter_options_aggregate.py) until migration 311 is run. Not on the
    happy path once the RPC is live; exists purely as the graceful-degrade route."""
    rows = []
    page = 0; PAGE = 1000
    while True:
        start = page * PAGE
        chunk = client.schema("commcalc").table("asset_ledger") \
            .select("store,market").eq("org_id", org_id) \
            .range(start, start + PAGE - 1).execute().data or []
        rows.extend(chunk)
        if len(chunk) < PAGE:
            break
        page += 1
        if page > 100:
            break
    markets = set()
    store_to_market = {}
    store_counts: dict = {}
    no_market_count = 0
    for r in rows:
        s = r.get("store")
        if r.get("market"):
            markets.add(r["market"])
        elif s:
            no_market_count += 1
        if s:
            store_to_market[s] = r.get("market")
            store_counts[s] = store_counts.get(s, 0) + 1
    return {
        "markets": sorted(markets),
        "store_to_market": store_to_market,
        "store_counts": store_counts,
        "no_market_count": no_market_count,
    }


def _filter_options_via_rpc(client, org_id):
    """ONE round trip via commcalc.asset_filter_options (migration 311) instead of the legacy
    scan's ~44. Returns the same shape as _filter_options_legacy_scan, or None if the migration
    hasn't been run yet (caller falls back to the legacy scan — never a 500 for a missing
    migration, per AGENT_CONTRACT §5's degrade-gracefully rule)."""
    try:
        res = client.schema("commcalc").rpc(
            "asset_filter_options", {"p_org_id": org_id}
        ).execute()
    except Exception as exc:
        if _is_missing_schema_error(exc):
            return None
        raise
    data = res.data or []
    if not data:
        return {"markets": [], "store_to_market": {}, "store_counts": {}, "no_market_count": 0}
    row = data[0]
    stores_raw = row.get("stores") or []
    store_to_market = {s["store"]: s.get("market") for s in stores_raw if s.get("store")}
    store_counts = {s["store"]: s.get("row_count", 0) for s in stores_raw if s.get("store")}
    return {
        "markets": sorted(row.get("markets") or []),
        "store_to_market": store_to_market,
        "store_counts": store_counts,
        "no_market_count": row.get("no_market_count") or 0,
    }


def _registry_stores(client, org_id: str):
    """The tenant's FULL registered store roster (commcalc.store_mapping — kept in sync with
    storeops.stores by storeops' `_sync_store_mapping`/`_sync_store_mapping_update` on every
    create/edit), regardless of whether the store has any asset_ledger rows yet.

    2026-08-04 owner report: "i added cellular services as a store but it does not appear in the
    store list in the borrowed lending store list." Root cause: every /filter-options consumer
    (including the Borrowed-Money pickers) was built from `stores`/`markets` above, which are
    derived ENTIRELY from asset_ledger — a brand-new store that has never had a device financed
    through it (exactly the case for a store borrowing money to buy its FIRST inventory) can never
    appear. This is additive-only: `stores`/`markets`/`store_groups`/`no_market_count` on the
    response below are UNCHANGED, so every existing report-filter consumer (which correctly wants
    "only stores with data") stays byte-identical. Best-effort: a lookup failure here must never
    break the ledger-derived response the rest of the app depends on."""
    try:
        rows = client.schema("commcalc").table("store_mapping") \
            .select("store_address,market,is_active").eq("org_id", org_id).execute().data or []
    except Exception:
        rows = []
    # Blank markets inherit from THE canonical union resolver (core.scope; 2026-09-03 LI-class fix).
    try:
        from app.core import scope as _cscope
        _reg_resolve_market, _ = _cscope.store_market_resolver(client, org_id)
    except Exception:
        _cscope = None
        _reg_resolve_market = lambda s: ""
    out = []
    seen = set()
    for r in rows:
        if r.get("is_active") is False:
            continue
        addr = (r.get("store_address") or "").strip()
        if not addr or addr.lower() in seen:
            continue
        seen.add(addr.lower())
        out.append({"store": addr, "market": r.get("market") or _reg_resolve_market(addr) or None})
    # ADDITIVE (2026-09-04 owner "B-1115/LI — fixed as a design", same class as the 2026-08-04
    # "cellular services" report that created this function): a store registered ONLY in
    # storeops.stores (live house B-1115 "1115 Liberty Ave" — no store_mapping row) was still
    # missing from this FULL-roster list. The registry is now the canonical UNION index
    # (store_mapping spelling preferred, storeops address for mapping-less stores).
    if _cscope is not None:
        try:
            for s in (_cscope.market_index(client, org_id).get("stores") or []):
                addr = (s.get("address") or s.get("store_code") or "").strip()
                if not addr or addr.lower() in seen:
                    continue
                seen.add(addr.lower())
                out.append({"store": addr,
                            "market": (s.get("market") or "").strip() or _reg_resolve_market(addr) or None})
        except Exception as e:
            print(f"WARN asset _registry_stores union overlay failed: {e}")
    out.sort(key=lambda s: s["store"])
    return out


@router.get("/filter-options")
async def get_filter_options(org_id: str = ORG_ID):
    """Distinct stores + markets for the report dropdowns. Postgres-aggregated (migration 311)
    with an automatic, transparent fall back to the legacy per-row scan pre-migration — see the
    block comment above _filter_options_legacy_scan."""
    client = sb()
    agg = _filter_options_via_rpc(client, org_id)
    if agg is None:
        agg = _filter_options_legacy_scan(client, org_id)
    markets = agg["markets"]
    store_to_market = agg["store_to_market"]
    store_counts: dict = agg["store_counts"]
    no_market_count = agg["no_market_count"]
    stores = [{"store": k, "market": v} for k, v in store_to_market.items()]
    stores.sort(key=lambda x: x["store"])

    # store_groups (2026-07-28 owner-driven addition): DISPLAY-level variant merging, additive —
    # `stores`/`markets` above are UNCHANGED (every existing single-select picker keeps working
    # byte-identically). Only Aging and On-Inventory (the two pages with multi-select + comma-
    # joined .in_() store filtering already built this package) adopt `store_groups`; a group's
    # `variants` list is exactly what the frontend joins with commas into the existing `store` param
    # when that group is picked — no new backend filtering logic needed for the picker itself.
    # Best-effort: a grouping bug must never break the stores/markets response other pages depend on.
    try:
        canon_by_key = _canon_by_grouping_key(client, org_id)
        grouped = _build_store_display_groups(store_counts, store_to_market, canon_by_key)
        seen_keys, store_groups = set(), []
        for s in stores:
            g = grouped.get(s["store"])
            if not g or g["key"] in seen_keys:
                continue
            seen_keys.add(g["key"])
            store_groups.append({**g, "row_count": sum(store_counts.get(v, 0) for v in g["variants"])})
        store_groups.sort(key=lambda g: g["display"])
    except Exception:
        store_groups = []

    # "(no market)" bucket (2026-07-27 fix): tell the caller how many rows have no market so a
    # report page can offer an explicit "(no market)" option (value NO_MARKET_SENTINEL) in its
    # market picker instead of those rows being unreachable from every market filter.
    # ADDITIVE (2026-08-04): the full store REGISTRY (commcalc.store_mapping), independent of
    # whether a store has any asset_ledger rows yet — see _registry_stores. `stores` above stays
    # ledger-derived and unchanged for every existing consumer; a picker that needs a brand-new,
    # not-yet-financing store (Borrowed Money's borrower/lender pickers) unions the two client-side.
    registry_stores = _registry_stores(client, org_id)
    # §13c enumeration doctrine (owner 2026-09-04, B-1115/LI class): the market dropdown serves the
    # org's FULL canonical vocabulary ∪ the ledger's own stamps — a market typed on a brand-new store
    # is offered before its first device ever books here (an empty pick is honest; a missing option
    # is the defect). Ledger-only stamps are preserved verbatim, so nothing existing disappears.
    try:
        from app.core import scope as _cscope
        markets = _cscope.org_market_options(client, org_id, markets)
    except Exception as e:
        print(f"WARN asset filter-options canonical vocabulary union failed: {e}")
        markets = sorted(markets)
    return {"markets": markets, "stores": stores, "store_groups": store_groups,
            "no_market_count": no_market_count, "no_market_value": NO_MARKET_SENTINEL,
            "registry_stores": registry_stores}


# ── Inter-store borrowed-money tracking (#6 / roadmap 6a) ─────────────────────
# A store can fund asset purchases with money borrowed from another store. Each
# borrowing is a debt (borrower owes lender); paybacks reduce the outstanding.
def _borrow_store_market(client, org_id):
    """store(lower) -> market, from asset_ledger (so a new borrowing inherits the
    borrower store's market for the reconciliation filters)."""
    m = {}
    page = 0; PAGE = 1000
    while True:
        chunk = client.schema("commcalc").table("asset_ledger").select("store,market") \
            .eq("org_id", org_id).range(page * PAGE, page * PAGE + PAGE - 1).execute().data or []
        for r in chunk:
            if r.get("store") and r.get("market"):
                m.setdefault((r["store"] or "").strip().lower(), r["market"])
        if len(chunk) < PAGE or page > 100:
            break
        page += 1
    return m


def _borrowings_with_outstanding(client, org_id):
    """All borrowings joined with their payments → repaid + outstanding per loan."""
    loans = client.schema("commcalc").table("store_borrowings").select("*") \
        .eq("org_id", org_id).order("borrowed_date", desc=True).execute().data or []
    pays = client.schema("commcalc").table("store_borrowing_payments").select("*") \
        .eq("org_id", org_id).execute().data or []
    paid_by_loan = {}
    pays_by_loan = {}
    for p in pays:
        lid = p.get("borrowing_id")
        paid_by_loan[lid] = paid_by_loan.get(lid, 0.0) + float(p.get("amount") or 0)
        pays_by_loan.setdefault(lid, []).append(p)
    out = []
    for l in loans:
        amt = float(l.get("amount") or 0)
        repaid = round(paid_by_loan.get(l["id"], 0.0), 2)
        outstanding = round(amt - repaid, 2)
        out.append({**l, "amount": round(amt, 2), "repaid": repaid,
                    "outstanding": outstanding, "settled": outstanding <= 0.005,
                    "payments": sorted(pays_by_loan.get(l["id"], []),
                                       key=lambda p: p.get("paid_date") or "")})
    return out


@router.get("/borrowings")
def list_borrowings(org_id: str = ORG_ID, store: str = "", market: str = "", status: str = ""):
    """Borrowing ledger. Filters: store (matches borrower OR lender), market (borrower),
    status open|settled. Each row carries repaid + outstanding + its payments."""
    rows = _borrowings_with_outstanding(sb(), org_id)
    if store:
        rows = [r for r in rows if store in (r.get("borrower_store"), r.get("lender_store"))]
    rows = [r for r in rows if _market_matches(r.get("market"), market)]
    if status == "open":
        rows = [r for r in rows if not r["settled"]]
    elif status == "settled":
        rows = [r for r in rows if r["settled"]]
    tot_borrowed = round(sum(r["amount"] for r in rows), 2)
    tot_repaid = round(sum(r["repaid"] for r in rows), 2)
    out = {"borrowings": rows, "count": len(rows),
           "total_borrowed": tot_borrowed, "total_repaid": tot_repaid,
           "total_outstanding": round(tot_borrowed - tot_repaid, 2)}
    # §CORE-17.3l — the three money figures open to the loans themselves, each naming whether its
    # figure came out of the loan or out of its paybacks. The Outstanding headline is subtracted at
    # the TOTAL here while every loan carries its OWN outstanding, so that panel's tie-out really
    # compares the two ways of reaching the number (§CORE-17.3k).
    out["drilldown"] = _dd.borrowings_drilldowns(out)
    return out


class BorrowingCreateIn(LaxModel):
    borrower_store: str = ""
    lender_store: str = ""
    amount: Any = None          # handler validates → 400 (keep its exact message, not a 422)
    market: str = ""
    borrowed_date: str = ""
    note: str = ""


@router.post("/borrowings")
def create_borrowing(body: BorrowingCreateIn, org_id: str = ORG_ID):
    """Log a borrowing. Body: {borrower_store, lender_store, amount, borrowed_date?, note?,
    market?}. Market defaults to the borrower store's market."""
    borrower = (body.borrower_store or "").strip()
    lender = (body.lender_store or "").strip()
    if not borrower or not lender:
        raise HTTPException(400, "borrower_store and lender_store required")
    if borrower == lender:
        raise HTTPException(400, "borrower and lender must be different stores")
    try:
        amount = float(body.amount)
    except (TypeError, ValueError):
        raise HTTPException(400, "amount must be a number")
    if amount <= 0:
        raise HTTPException(400, "amount must be greater than 0")
    market = (body.market or "").strip() or \
        _borrow_store_market(sb(), org_id).get(borrower.lower())
    row = {
        "org_id": org_id, "borrower_store": borrower, "lender_store": lender,
        "market": market, "amount": amount,
        "borrowed_date": body.borrowed_date or datetime.now(timezone.utc).date().isoformat(),
        "note": (body.note or "").strip() or None,
    }
    r = sb().schema("commcalc").table("store_borrowings").insert(row).execute()
    return (r.data or [row])[0]


class BorrowingUpdateIn(LaxModel):
    borrower_store: str = ""
    lender_store: str = ""
    market: str = ""
    amount: Any = None
    borrowed_date: str = ""
    note: str = ""


@router.patch("/borrowings/{borrowing_id}")
def update_borrowing(borrowing_id: str, body: BorrowingUpdateIn, org_id: str = ORG_ID):
    """Edit a borrowing (borrower/lender/amount/date/note/market)."""
    fields = ("borrower_store", "lender_store", "market", "amount", "borrowed_date", "note")
    # PATCH: update only the keys actually sent (model_fields_set preserves the old "in body" check).
    sent = body.model_fields_set
    row = {k: getattr(body, k) for k in fields if k in sent}
    if "amount" in row:
        try:
            row["amount"] = float(row["amount"])
        except (TypeError, ValueError):
            raise HTTPException(400, "amount must be a number")
    if not row:
        raise HTTPException(400, "no valid fields to update")
    r = sb().schema("commcalc").table("store_borrowings").update(row) \
        .eq("id", borrowing_id).eq("org_id", org_id).execute()
    if not r.data:
        raise HTTPException(404, "borrowing not found")
    return r.data[0]


@router.delete("/borrowings/{borrowing_id}")
def delete_borrowing(borrowing_id: str, org_id: str = ORG_ID):
    """Delete a borrowing (its payments cascade)."""
    sb().schema("commcalc").table("store_borrowings").delete() \
        .eq("id", borrowing_id).eq("org_id", org_id).execute()
    return {"deleted": borrowing_id}


class BorrowingPaymentIn(LaxModel):
    amount: Any = None
    paid_date: str = ""
    note: str = ""


@router.post("/borrowings/{borrowing_id}/payment")
def add_borrowing_payment(borrowing_id: str, body: BorrowingPaymentIn, org_id: str = ORG_ID):
    """Record a payback against a borrowing. Body: {amount, paid_date?, note?}."""
    try:
        amount = float(body.amount)
    except (TypeError, ValueError):
        raise HTTPException(400, "amount must be a number")
    if amount <= 0:
        raise HTTPException(400, "amount must be greater than 0")
    loan = sb().schema("commcalc").table("store_borrowings").select("id") \
        .eq("id", borrowing_id).eq("org_id", org_id).limit(1).execute().data or []
    if not loan:
        raise HTTPException(404, "borrowing not found")
    row = {
        "org_id": org_id, "borrowing_id": borrowing_id, "amount": amount,
        "paid_date": body.paid_date or datetime.now(timezone.utc).date().isoformat(),
        "note": (body.note or "").strip() or None,
    }
    r = sb().schema("commcalc").table("store_borrowing_payments").insert(row).execute()
    return (r.data or [row])[0]


@router.delete("/borrowing-payment/{payment_id}")
def delete_borrowing_payment(payment_id: str, org_id: str = ORG_ID):
    """Undo a payback."""
    sb().schema("commcalc").table("store_borrowing_payments").delete() \
        .eq("id", payment_id).eq("org_id", org_id).execute()
    return {"deleted": payment_id}


@router.get("/borrowings/summary")
def borrowings_summary(org_id: str = ORG_ID, store: str = "", market: str = ""):
    """Reconciliation: who owes whom, and net position per store. Filters store/market."""
    rows = _borrowings_with_outstanding(sb(), org_id)
    rows = [r for r in rows if _market_matches(r.get("market"), market)]
    if store:
        rows = [r for r in rows if store in (r.get("borrower_store"), r.get("lender_store"))]
    # who owes whom (borrower -> lender) with outstanding > 0
    pair = {}
    for r in rows:
        k = (r["borrower_store"], r["lender_store"])
        d = pair.setdefault(k, {"borrower_store": r["borrower_store"], "lender_store": r["lender_store"],
                                "market": r.get("market"), "borrowed": 0.0, "repaid": 0.0,
                                "outstanding": 0.0, "loans": 0})
        d["borrowed"] += r["amount"]; d["repaid"] += r["repaid"]
        d["outstanding"] += r["outstanding"]; d["loans"] += 1
    pairs = [{**v, "borrowed": round(v["borrowed"], 2), "repaid": round(v["repaid"], 2),
              "outstanding": round(v["outstanding"], 2)} for v in pair.values()]
    pairs.sort(key=lambda x: -x["outstanding"])
    # per-store net: owes (as borrower) vs owed (as lender)
    by_store = {}
    for r in rows:
        b = by_store.setdefault(r["borrower_store"], {"store": r["borrower_store"], "owes": 0.0, "owed": 0.0})
        b["owes"] += r["outstanding"]
        l = by_store.setdefault(r["lender_store"], {"store": r["lender_store"], "owes": 0.0, "owed": 0.0})
        l["owed"] += r["outstanding"]
    net = [{"store": v["store"], "owes": round(v["owes"], 2), "owed": round(v["owed"], 2),
            "net": round(v["owed"] - v["owes"], 2)} for v in by_store.values()]
    net.sort(key=lambda x: -abs(x["net"]))
    return {"pairs": pairs, "by_store": net,
            "total_outstanding": round(sum(p["outstanding"] for p in pairs), 2)}


# ── On-inventory ↔ b2bsoft inventory reconciliation (#7) ──────────────────────
INV_BUCKETS = ["iphone", "android", "tablet", "watch", "hotspot"]


# The bucket classifier now lives in a leaf module so the commcalc Inventory-Aging ingest can bucket a
# file into the SAME five device types this recon compares against, without a second copy of the rules.
from .inventory_buckets import inv_bucket as _inv_bucket        # noqa: E402  (kept at its original spot)


def _asset_oninv_by_bucket(client, org_id, store="", market=""):
    """Per-store counts of On-Inventory (unsold) devices in each of the 5 buckets,
    classified from device_model."""
    rows = []
    page = 0; PAGE = 1000
    while True:
        q = client.schema("commcalc").table("asset_ledger") \
            .select("store,market,device_model") \
            .eq("org_id", org_id).is_("date_sold", "null").ilike("category", "%On Inventory%")
        if store:
            q = q.eq("store", store)
        q = _apply_market_filter(q, market)
        chunk = q.range(page * PAGE, page * PAGE + PAGE - 1).execute().data or []
        rows.extend(chunk)
        if len(chunk) < PAGE or page > 50:
            break
        page += 1
    by_store = {}
    # A DEVICE THE LEDGER HOLDS THAT THIS COMPARISON CANNOT SEE (§CORE-17.3l, live defect 2). A model
    # that classifies into none of the five types is dropped from every bucket, so the ASSET side of
    # the recon runs short and the gap reads as missing POS stock. It is STILL dropped — the figures
    # are untouched, and which stores appear is unchanged, because this count is kept OUTSIDE
    # `by_store` on purpose — but the number now travels to the drill-down, which shows the reader
    # the hole instead of hiding it.
    unclassified = {}
    for r in rows:
        b = _inv_bucket(r.get("device_model"))
        s = r.get("store") or "(unknown)"
        if not b:
            unclassified[s] = unclassified.get(s, 0) + 1
            continue
        d = by_store.setdefault(s, {"store": s, "market": r.get("market"),
                                    **{k: 0 for k in INV_BUCKETS}})
        if not d["market"] and r.get("market"):
            d["market"] = r.get("market")
        d[b] += 1
    return by_store, unclassified


@router.get("/inventory-recon")
async def inventory_recon(org_id: str = ORG_ID, store: str = "", market: str = "", as_of: str = ""):
    """Reconcile asset On-Inventory (classified into iphone/android/tablet/watch/hotspot)
    against the latest b2bsoft inventory snapshot, per store + category. Differences
    (asset − b2b) surface per cell; b2b stores not seen in asset are surfaced separately."""
    client = sb()
    asset, asset_unclassified = _asset_oninv_by_bucket(client, org_id, store, market)

    # b2b side: pick the snapshot date (latest unless as_of given)
    q = client.schema("commcalc").table("b2b_inventory").select("*").eq("org_id", org_id)
    b2b_rows = q.execute().data or []
    dates = sorted({r.get("as_of_date") for r in b2b_rows if r.get("as_of_date")}, reverse=True)
    snap = as_of or (dates[0] if dates else "")
    b2b = {}
    for r in b2b_rows:
        if snap and r.get("as_of_date") != snap:
            continue
        s = r.get("store") or "(unknown)"
        cat = (r.get("category") or "").lower()
        if cat not in INV_BUCKETS:
            cat = _inv_bucket(cat)
        if not cat:
            continue
        d = b2b.setdefault(s, {k: 0 for k in INV_BUCKETS})
        d[cat] += int(r.get("qty") or 0)
    if store:
        b2b = {k: v for k, v in b2b.items() if k == store}

    out = []
    all_stores = set(asset) | set(b2b)
    for s in sorted(all_stores):
        a = asset.get(s, {"store": s, "market": None, **{k: 0 for k in INV_BUCKETS}})
        bb = b2b.get(s, {k: 0 for k in INV_BUCKETS})
        cats = {}
        total_abs = 0
        for k in INV_BUCKETS:
            av, bv = int(a.get(k, 0)), int(bb.get(k, 0))
            cats[k] = {"asset": av, "b2b": bv, "diff": av - bv}
            total_abs += abs(av - bv)
        out.append({"store": s, "market": a.get("market"), "categories": cats,
                    "total_abs_diff": total_abs, "in_asset": s in asset, "in_b2b": s in b2b,
                    # Additive, and counted into nothing: how many of this store's ledger devices
                    # this comparison cannot see at all (§CORE-17.3l, live defect 2).
                    "asset_unclassified": asset_unclassified.get(s, 0)})
    out.sort(key=lambda r: -r["total_abs_diff"])
    resp = {
        "as_of": snap, "available_dates": dates, "b2b_loaded": bool(b2b_rows),
        "buckets": INV_BUCKETS, "rows": out,
        "mismatch_stores": sum(1 for r in out if r["total_abs_diff"] > 0),
        "total_abs_diff": sum(r["total_abs_diff"] for r in out),
        "b2b_only_stores": sorted([r["store"] for r in out if r["in_b2b"] and not r["in_asset"]]),
    }
    # §CORE-17.3l — the unit disagreement opens to the stores it was folded over, each naming the
    # side(s) of the comparison it was really read out of. No panel at all until the POS snapshot is
    # loaded: with one side absent the "difference" is not a comparison.
    resp["drilldown"] = _dd.inventory_recon_drilldowns(resp)
    return resp


class UploadB2bInventoryIn(LaxModel):
    as_of_date: Any = None
    rows: Any = None


@router.post("/b2b-inventory/upload")
def upload_b2b_inventory(body: UploadB2bInventoryIn, org_id: str = ORG_ID):
    """Manual b2bsoft inventory load (until the portal sweep is wired). Body:
    {as_of_date, rows:[{store, category, qty, value?}]}. Category is normalized to a bucket;
    unmappable categories are skipped + reported (for the qty/category recon below). Replaces
    that date's b2b_inventory snapshot.

    LINK — Balance Sheet inventory value (asset-8, 2026-07-15, OWNER REPORT "Inventory values
    are not showing because inventory aging is not importing from b2b"). Root cause traced
    end-to-end: the asset module's own /aging (Inventory Aging) report is entirely VIP-ledger
    sourced (asset_ledger.acquired_date) and was never b2b-dependent — it already works. The real
    gap is the Balance Sheet inventory line (account/coa.py), which reads
    commcalc.inventory_value (swept_value/manual_value) with an asset_ledger fallback: a
    non-Boost tenant (e.g. a Total-only dealer with few/no VIP-financed on-hand devices) has a
    thin asset_ledger fallback AND an empty inventory_value (the b2bsoft portal-sweep that would
    populate it — commcalc/b2b_sweep.py, mod-commission-owned — is either not configured or,
    once wired, parses 0 stores against that tenant's real export shape), so the BS inventory
    line is genuinely near-empty, not just stale. Fix: when an uploaded row ALSO carries a $
    value (most b2bsoft/POS "Inventory Aging" exports have a cost/retail column alongside qty),
    aggregate it per store — canonicalized through store_mapping so it lands under the SAME
    store key the rest of the app uses, org-scoped — and upsert it into
    commcalc.inventory_value, the exact same table + shape (org_id, store, swept_value,
    as_of_date, source) the portal-sweep would have written, and what the Balance Sheet + the
    Account module's Inventory Values page (/accounts/inventory) already read. This value total
    is independent of category/qty mapping (a row can be unmappable to one of the 5 recon
    buckets — e.g. "Accessory" or "SIM Kit" — and still count toward the store's on-hand $
    value), and independent of whether asset_ledger has any rows for this org at all, so it
    works uniformly for every tenant, not just Boost/VIP ones. Degrades silently if
    commcalc.inventory_value doesn't exist yet (pre-migration-026 tenant) — the qty/category
    recon upload below is unaffected either way."""
    as_of = (body.as_of_date or "").strip()
    if not as_of:
        raise HTTPException(400, "as_of_date required")
    rows = body.rows or []
    if not isinstance(rows, list) or not rows:
        raise HTTPException(400, "rows[] required")
    client = sb()
    addr_map = _store_canon_map(client, org_id)
    agg = {}
    value_by_store = {}
    skipped = []
    for i, r in enumerate(rows):
        s_raw = (str(r.get("store") or "")).strip()
        s = _canon_store(s_raw, addr_map)
        bucket = _inv_bucket(r.get("category"))
        try:
            qty = int(float(r.get("qty")))
        except (TypeError, ValueError):
            qty = None
        val = None
        if r.get("value") not in (None, ""):
            try:
                val = float(str(r.get("value")).replace("$", "").replace(",", "").strip())
            except (TypeError, ValueError):
                val = None
        if s and val is not None:
            value_by_store[s] = value_by_store.get(s, 0.0) + val
        if not s or not bucket or qty is None:
            skipped.append({"row": i + 1, "store": s_raw, "category": r.get("category")})
            continue
        agg[(s, bucket)] = agg.get((s, bucket), 0) + qty
    # Replace this date's snapshot, then insert the aggregated rows.
    client.schema("commcalc").table("b2b_inventory").delete() \
        .eq("org_id", org_id).eq("as_of_date", as_of).execute()
    payload = [{"org_id": org_id, "store": s, "category": b, "qty": q,
                "as_of_date": as_of, "source": "upload"} for (s, b), q in agg.items()]
    if payload:
        client.schema("commcalc").table("b2b_inventory").insert(payload).execute()

    # LINK — write the $ value side into commcalc.inventory_value (Balance Sheet). Best-effort:
    # a tenant that hasn't run migration 026 yet still gets the qty/category recon above.
    inventory_value_stores = 0
    inventory_value_total = 0.0
    inventory_value_skipped_stale = []
    if value_by_store:
        try:
            new_key = _iso_date_key(as_of)
            existing_as_of = {}
            if new_key:
                # One batched read of the stores this upload actually touches — never a full-table
                # scan — so an out-of-order re-upload can be detected before it overwrites a newer
                # swept_value. Read-only; degrades to "no existing data" (never blocks) on any error.
                try:
                    ex_rows = (client.schema("commcalc").table("inventory_value")
                               .select("store,as_of_date").eq("org_id", org_id)
                               .in_("store", list(value_by_store.keys())).execute().data) or []
                    existing_as_of = {r.get("store"): r.get("as_of_date") for r in ex_rows}
                except Exception:
                    existing_as_of = {}
            for store_key, total in value_by_store.items():
                exist_key = _iso_date_key(existing_as_of.get(store_key))
                if new_key and exist_key and exist_key > new_key:
                    # This store's Balance Sheet swept_value is already sourced from a NEWER
                    # export than the one being uploaded now — never regress it to a stale count.
                    # (manual_value, if an admin has set one, is untouched either way — this
                    # endpoint's upsert payload never includes that column.)
                    inventory_value_skipped_stale.append({"store": store_key,
                                                           "existing_as_of_date": existing_as_of.get(store_key),
                                                           "attempted_as_of_date": as_of})
                    continue
                rec = {"org_id": org_id, "store": store_key, "swept_value": round(total, 2),
                       "as_of_date": as_of, "source": "asset_b2b_upload",
                       "updated_at": datetime.now(timezone.utc).isoformat()}
                client.schema("commcalc").table("inventory_value") \
                    .upsert(rec, on_conflict="org_id,store").execute()
            inventory_value_stores = len(value_by_store) - len(inventory_value_skipped_stale)
            inventory_value_total = round(sum(v for k, v in value_by_store.items()
                                              if k not in {s["store"] for s in inventory_value_skipped_stale}), 2)
        except Exception as _e:
            # commcalc.inventory_value may not exist yet (migration 026 not run for this tenant) —
            # never let that break the qty/category recon upload above, which already succeeded.
            print(f"[asset b2b-inventory upload] inventory_value write skipped (mig 026 not run?): {_e}")

    return {"loaded": len(payload), "skipped": len(skipped), "as_of_date": as_of,
            "skipped_rows": skipped[:20],
            "inventory_value_stores": inventory_value_stores,
            "inventory_value_total": inventory_value_total,
            "inventory_value_skipped_stale": inventory_value_skipped_stale}


@router.post("/sync-inventory-flags")
async def sync_inventory_flags(org_id: str = ORG_ID):
    """Flag stores whose asset On-Inventory disagrees with the POS snapshot, per category."""
    recon = await inventory_recon(org_id=org_id)
    client = sb()
    from app.modules.commcalc import report_labels as _report_labels
    pos = _report_labels.pos_term(client, org_id)   # the tenant's POS name in copy — never a vendor spelled here
    as_of = recon.get("as_of") or ""
    period, pm, py = "Inventory", None, None
    if as_of:
        try:
            py, pm, _ = [int(x) for x in str(as_of)[:10].split("-")]
            period = datetime(py, pm, 1).strftime("%B %Y")
        except Exception:
            pass
    client.schema("commcalc").table("flags").delete() \
        .eq("org_id", org_id).eq("source", "inventory_recon").execute()
    out = []
    for r in recon["rows"]:
        for k in INV_BUCKETS:
            diff = r["categories"][k]["diff"]
            if diff == 0:
                continue
            a, b = r["categories"][k]["asset"], r["categories"][k]["b2b"]
            out.append({
                "org_id": org_id, "period": period, "period_month": pm, "period_year": py,
                "flag_type": f"Inventory mismatch — {k}", "source": "inventory_recon",
                "severity": "warning", "store_address": r["store"],
                "amount": abs(diff),
                "description": f"{r['store']} {k}: asset on-inventory {a} vs {pos} {b} "
                               f"({'+' if diff > 0 else ''}{diff}) as of {as_of}"
                               + (f" [{r['market']}]" if r.get("market") else ""),
            })
    # ONE home for what a finding's severity means (index §53): this module graded its findings
    # `critical` / `warning` while the biggest writer of the same table graded HIGH / MEDIUM / LOW,
    # so the Flags page's colour map (keyed on the upper-case four) rendered every row here grey.
    # `stamp` keeps this module's own judgement and puts it on the one scale.
    _reg.stamp(out)
    if out:
        for i in range(0, len(out), 500):
            client.schema("commcalc").table("flags").insert(out[i:i + 500]).execute()
    return {"flagged": len(out), "as_of": as_of, "b2b_loaded": recon["b2b_loaded"]}


@router.get("/owed-weekly")
async def get_owed_weekly(
    thursday: str,   # NOTE: this is the billing FRIDAY date (YYYY-MM-DD), matched against
                     # asset_ledger.billing_friday. The param/field is historically named
                     # `thursday`; kept for backward-compat with stored notify subscriptions.
    org_id: str = ORG_ID,
    store: str = "",
    market: str = "",
    weeks_ahead: int = 8,
    limit: int = 200,
    offset: int = 0,
):
    """VIP weekly collection report for a chosen billing Friday, plus upcoming forecast.
    VIP bills on Friday; `thursday` carries the Friday date (legacy name)."""
    from datetime import datetime, timedelta
    client = sb()

    # market / store accept a single value OR a comma-separated list (multi-select filter).
    store_list = [s.strip() for s in store.split(",") if s.strip()]
    market_list = [m.strip() for m in market.split(",") if m.strip()]

    def base(select_cols):
        q = client.schema("commcalc").table("asset_ledger").select(select_cols).eq("org_id", org_id)
        if store_list:
            q = q.in_("store", store_list)
        if market_list:
            q = q.in_("market", market_list)
        return q

    def fetch_all(select_cols, apply_filter):
        out = []
        page = 0; PAGE = 1000
        while True:
            start = page * PAGE
            q = apply_filter(base(select_cols)).range(start, start + PAGE - 1)
            chunk = q.execute().data or []
            out.extend(chunk)
            if len(chunk) < PAGE:
                break
            page += 1
            if page > 50:
                break
        return out

    # Devices billing on the selected Thursday
    due_rows = fetch_all(
        "store,market,bill_path,owed_to_vip",
        lambda q: q.eq("billing_friday", thursday),
    )

    sold_c = sold_o = aging_c = aging_o = 0.0
    store_map = {}
    for r in due_rows:
        o = float(r.get("owed_to_vip") or 0)
        is_aging = r.get("bill_path") == "aging"
        if is_aging:
            aging_c += 1; aging_o += o
        else:
            sold_c += 1; sold_o += o
        s = r.get("store") or "\u2014"
        if s not in store_map:
            store_map[s] = {"store": s, "market": r.get("market"),
                            "sold_count": 0, "sold_owed": 0.0,
                            "aging_count": 0, "aging_owed": 0.0}
        if is_aging:
            store_map[s]["aging_count"] += 1; store_map[s]["aging_owed"] += o
        else:
            store_map[s]["sold_count"] += 1; store_map[s]["sold_owed"] += o

    by_store = []
    for s in store_map.values():
        s["sold_owed"] = round(s["sold_owed"], 2)
        s["aging_owed"] = round(s["aging_owed"], 2)
        s["total_owed"] = round(s["sold_owed"] + s["aging_owed"], 2)
        by_store.append(s)
    by_store.sort(key=lambda x: x["total_owed"], reverse=True)

    due_this_week = {
        "sold":  {"count": int(sold_c),  "owed": round(sold_o, 2)},
        "aging": {"count": int(aging_c), "owed": round(aging_o, 2)},
        "total": {"count": int(sold_c + aging_c), "owed": round(sold_o + aging_o, 2)},
    }

    # Upcoming Thursdays forecast
    th = datetime.strptime(thursday, "%Y-%m-%d").date()
    end = (th + timedelta(weeks=weeks_ahead)).isoformat()
    up_rows = fetch_all(
        "bill_path,owed_to_vip,billing_friday",
        lambda q: q.gt("billing_friday", thursday).lte("billing_friday", end),
    )
    up_map = {}
    for r in up_rows:
        t = r.get("billing_friday")
        if not t:
            continue
        if t not in up_map:
            up_map[t] = {"thursday": t, "sold_owed": 0.0, "aging_owed": 0.0, "count": 0}
        o = float(r.get("owed_to_vip") or 0)
        up_map[t]["count"] += 1
        if r.get("bill_path") == "aging":
            up_map[t]["aging_owed"] += o
        else:
            up_map[t]["sold_owed"] += o
    upcoming = []
    for t in sorted(up_map.keys()):
        e = up_map[t]
        e["sold_owed"] = round(e["sold_owed"], 2)
        e["aging_owed"] = round(e["aging_owed"], 2)
        e["total_owed"] = round(e["sold_owed"] + e["aging_owed"], 2)
        upcoming.append(e)

    # Device rows for the selected Thursday (paginated)
    rows_resp = base("id,store,market,esn_imei,phone_number,device_model,contract_type,status,date_sold,due_date,bill_path,owed_to_vip") \
        .eq("billing_friday", thursday).order("owed_to_vip", desc=True) \
        .range(offset, offset + limit - 1).execute()
    week_rows = _attach_vip_invoices(client, org_id, rows_resp.data or [])

    from app.modules.payables import billing_period as _bp
    out = {
        "thursday": thursday,
        "filters": {"store": store or None, "market": market or None},
        "due_this_week": due_this_week,
        "by_store": by_store,
        "upcoming": upcoming,
        "rows": week_rows,
        "total_due_rows": len(due_rows),
        "offset": offset,
        "limit": limit,
        # WHAT ANSWERED, NAMED (§COMMCALC-34). The consignment ledger stamps the billing day itself,
        # so where it has rows for this period that stamp IS the period and nothing recomputes it.
        "period_source": "stored_column",
        "period_basis": _bp.BASIS_PERIOD_FIELD,
    }

    # ── A WEEKLY FRIDAY IS NOT A UNIVERSAL FACT ABOUT OWING MONEY (owner report: "Weekly Owed to
    #    Distributor does not show anything in luxelink"). Everything above reads
    #    `asset_ledger.billing_friday` — one carrier's weekly consignment rhythm, stamped by one
    #    carrier's portal sweep, on one carrier's table. MEASURED 2026-10-26: Luxelink has 0 rows
    #    there, so every figure above was a sum over an empty set and the screen said so by saying
    #    nothing. §COMMCALC-26.1's class, arriving on a fifth surface.
    #
    #    THE DECLARATION WINS WHERE IT EXISTS; A MEASUREMENT DECIDES WHERE IT DOES NOT. A carrier
    #    that declares the column carrying its billing day keeps the path above, byte for byte. For
    #    any other carrier the money is read through the ONE shared owed read — the SAME read the
    #    Daily Owed surface uses, so the week cannot total what the day disagrees with — and grouped
    #    by that carrier's own declared cadence. Nothing here derives the money a second time.
    if not due_rows:
        try:
            from app.modules.payables import owed_read as _owed_r
            from app.modules.payables import unsold_inventory as _unsold_w
            from app.modules.commcalc import date_window as _dw_w
            _, maps = _unsold_w.load_policies(client, org_id)
            # The period the reader selected, as a window: for a weekly carrier the seven days
            # ending on the chosen day, and for a per-invoice carrier the same seven days, because
            # that is the span the reader asked about either way. The cadence decides how the money
            # inside it is GROUPED, never which days were asked for.
            cad = _bp.resolve_cadence(maps[0] if maps else None)
            w_start, w_end = _bp.week_window(thursday)
            win = _dw_w.resolve_window(w_start or "", w_end or thursday, 0)
            # The market half of the same filter bar, resolved through the canonical
            # store->market home (§13a / RULE FIVE) rather than a column — the ledger rows carry no
            # `market`, exactly as §COMMCALC-26.5 found on the aging report. A market selection the
            # resolver cannot answer narrows nothing rather than silently dropping every row.
            _market_of_store = None
            if market_list:
                try:
                    from app.core import scope as _cscope
                    _resolve_mkt_w, _ = _cscope.store_market_resolver(client, org_id)
                    _market_of_store = lambda st: _resolve_mkt_w(st)
                except Exception as _mex:
                    print(f"WARN owed-weekly fallback market filter unresolved: {_mex}")
            got = _owed_r.dated_owed(client, org_id, win,
                                     want_store=((lambda st: str(st or "").strip().lower() in
                                                  {x.lower() for x in store_list})
                                                 if store_list else None),
                                     want_markets=({m.lower() for m in market_list}
                                                   if (market_list and _market_of_store) else None),
                                     market_of=_market_of_store,
                                     store_filtered=bool(store_list))
            rolled = _bp.roll_up(got["rows"], cad,
                                  amount_of=lambda r: r.get("owed"),
                                  count_of=lambda r: r.get("count") or 1)
            out["declared_period"] = {
                "cadence": rolled["cadence"], "weekday": rolled["weekday"],
                "declared": rolled["cadence_declared"],
                "window": {"start": w_start, "end": w_end},
                "periods": rolled["periods"], "total_owed": rolled["total"],
                "unplaced_rows": rolled["unplaced_rows"],
                "unplaced_amount": rolled["unplaced_amount"],
                "bases": rolled["bases"], "note": rolled["note"],
                # The grain CHANGES on the fallback source and that is said out loud: the processor's
                # feed carries no IMEI, so these are order lines and there is no device to drill to.
                "source": got["source"], "grain": got["grain"], "source_note": got["note"],
                "entities": got["entities"],
            }
            if got["source"]:
                out["period_source"] = "shared_owed_read"
                out["period_basis"] = (rolled["periods"][0]["basis"] if rolled["periods"]
                                       else _bp.BASIS_NO_DATE)
        except Exception as ex:
            # A fallback that cannot be read is REPORTED, never read as "nothing is owed"
            # (§COMMCALC-29). The consignment figures above are unaffected.
            print(f"WARN owed-weekly declared-cadence roll-up unavailable: {ex}")
            out["declared_period"] = {"error": "unavailable", "periods": [], "total_owed": None}

    # §CORE-17.3l — the three KPIs open to the By-Store rows for THIS billing Friday. The device
    # COUNTS beside them carry no panel of their own: every panel row already states both of them.
    out["drilldown"] = _dd.owed_weekly_drilldowns(out)
    return out


# Cap on the number of distinct device_model rows returned by the aging per-model breakdown —
# generous (most stores show well under this), but honestly labeled if a real tenant ever exceeds
# it (see "by_model_meta" below) rather than silently truncating with no signal.
_AGING_MODEL_CAP = 300


@router.get("/aging")
async def get_aging(
    org_id: str = ORG_ID,
    store: str = "",         # comma-separated multi-select (RULE FIVE), same convention as /owed-weekly
    market: str = "",        # single value; NO_MARKET_SENTINEL selects the "(no market)" bucket
    month: int = None,
    year: int = None,
    date_from: str = "",     # acquired_date range (2026-07-28 addition) — narrows which devices are
    date_to: str = "",       # INCLUDED; bucket age is always computed AS OF TODAY, never off this range
):
    """Unsold On-Inventory aging report. Buckets by days since acquired_date (as of today).
    Optional month/year OR date_from/date_to narrows to devices ACQUIRED in that window (both are
    acquired_date filters; month/year kept for the existing UI, date_from/date_to for a free range —
    combine at your own risk, they AND together). Also returns footer totals (total $ amount, total
    phones outstanding) and a per-device-model breakdown, all recomputed for the ACTIVE filters."""
    from datetime import date
    client = sb()
    store_list = _store_list(store)

    def _acq_in_period(r):
        a = r.get("acquired_date")
        if month is None and year is None:
            return True
        if not a:
            return False
        try:
            py, pm, _ = [int(x) for x in str(a)[:10].split("-")]
        except Exception:
            return False
        if year is not None and int(year) != py:
            return False
        if month is not None and int(month) != pm:
            return False
        return True

    def fetch(extra):
        out = []
        page = 0; PAGE = 1000
        while True:
            start = page * PAGE
            q = client.schema("commcalc").table("asset_ledger") \
                .select("id,store,market,esn_imei,phone_number,device_model,category,status,acquired_date,due_date,date_sold,owed_to_vip,reimbursement,selling_price") \
                .eq("org_id", org_id).is_("date_sold", "null").ilike("category", "%On Inventory%")
            if len(store_list) == 1:
                q = q.eq("store", store_list[0])
            elif store_list:
                q = q.in_("store", store_list)
            q = _apply_market_filter(q, market)
            if date_from:
                q = q.gte("acquired_date", date_from)
            if date_to:
                q = q.lte("acquired_date", date_to)
            q = extra(q).range(start, start + PAGE - 1)
            chunk = q.execute().data or []
            out.extend(chunk)
            if len(chunk) < PAGE:
                break
            page += 1
            if page > 50:
                break
        return out

    # ── WHICH FEED ANSWERS "STILL UNSOLD" IS DECLARED, NOT ASSUMED (owner report 2026-10-22:
    #    "under Luxelink it is using Boost - it should not"). This report read `asset_ledger` and
    #    nothing else — the Boost/VIP consignment snapshot — so a Total tenant (0 asset_ledger rows,
    #    0 vip_invoices, 4,288 rows in the carrier-agnostic per-IMEI ledger) got an empty screen
    #    explaining that the program does not apply to them. The source is now each carrier's own
    #    `payable_source_map.unsold_source` (mig 1091), read through the ONE home for it
    #    (payables/unsold_inventory) which also owns the shape — never a second derivation.
    #
    #    AND WHICH CARRIERS ARE THIS TENANT'S IS DECLARED TOO (owner report 2026-11-29: *"i ran
    #    performance overview and it showed me total in boost tenat"*). A map left behind by a
    #    replaced carrier row was still being shown as a carrier — on this report's window banner,
    #    which prints the SHORTEST declared window and so told a 60-day tenant to sell within 12
    #    days, and on every surface quoting the per-carrier fold. The gate is the one home's
    #    (`unsold_inventory.load_carrier_gate`), and the rows it did NOT treat as this tenant's are
    #    published below in words rather than silently missing.
    from app.modules.payables import unsold_inventory as _unsold
    from app.modules.commcalc import device_aging_policy as _aging
    carrier_gate = _unsold.load_carrier_gate(client, org_id)
    maps = carrier_gate["maps"]
    policies = _unsold.policies_from(maps)
    rows = [r for r in fetch(lambda q: q) if _acq_in_period(r)]
    ledger_maps = _unsold.ledger_sourced_maps(maps)
    ledger_rows = []
    if ledger_maps:
        try:
            ledger_rows = _unsold.fetch_unsold_from_ledger(
                client, org_id, [m.get("carrier_id") for m in ledger_maps], date_from, date_to)
            if store_list:
                _want = {str(x).strip().lower() for x in store_list}
                ledger_rows = [r for r in ledger_rows
                               if str(r.get("store") or "").strip().lower() in _want]
            # A ledger row has no `market` column, so the market filter cannot be a query predicate
            # the way it is on asset_ledger. It is RESOLVED through the canonical store->market
            # resolver (core.scope §13a) — the same home the payables screen stamps its market from
            # — so a market selection narrows both sources identically instead of silently letting
            # every ledger-sourced device through.
            if market:
                try:
                    from app.core import scope as _cscope
                    _resolve_mkt, _ = _cscope.store_market_resolver(client, org_id)
                    _mw = str(market).strip().lower()
                    _no_mkt = _mw == str(NO_MARKET_SENTINEL).strip().lower()
                    def _in_market(r):
                        mk = str(_resolve_mkt(r.get("store")) or "").strip().lower()
                        return (not mk) if _no_mkt else (mk == _mw)
                    ledger_rows = [r for r in ledger_rows if _in_market(r)]
                    for r in ledger_rows:
                        r["market"] = _resolve_mkt(r.get("store")) or None
                except Exception as ex:
                    print(f"WARN aging ledger market filter unresolved: {ex}")
            ledger_rows = [r for r in ledger_rows if _acq_in_period(r)]
        except Exception as ex:
            print(f"WARN aging ledger source failed: {ex}")
            ledger_rows = []
    rows = rows + ledger_rows
    today = date.today()

    # THE LADDER IS THE CARRIER'S (mig 1091). It used to be the literals `< 45 / 45-60 / > 60`,
    # written here and again in commcalc/device_history, which is one carrier's contract shown to
    # every tenant. With no declared window the house default yields 45/60 — byte-identical.
    house_policy = _aging.resolve_policy()

    def _policy(r):
        return _unsold.policy_for(policies, r.get("carrier_id")) if r.get("carrier_id") else house_policy

    def days_aged(r):
        return _aging.days_held(r.get("acquired_date"), today)

    buckets = {
        "under45": {"count": 0, "owed": 0.0, "rows": []},
        "warn":    {"count": 0, "owed": 0.0, "rows": []},   # 45-60
        "missed":  {"count": 0, "owed": 0.0, "rows": []},   # >60
    }
    zero_rows = []          # plain On Inventory, $0 owed
    unknown_age_rows = []   # owed>0 but acquired_date is NULL/unparseable — can't bucket by age,
                             # but it's REAL outstanding inventory (Gate-1 NIT-1: these used to be
                             # silently dropped from every total here while on-inventory-by-store
                             # counted them — an explicit bucket now keeps the two reconciling).

    for r in rows:
        owed = float(r.get("owed_to_vip") or 0)
        if owed <= 0:
            r["_bucket"] = "zero"
            zero_rows.append(r)
            continue
        d = days_aged(r)
        r["days_aged"] = d
        if d is None:
            r["_bucket"] = "unknown_age"
            unknown_age_rows.append(r)
            continue
        b = _aging.bucket(d, _policy(r))        # the carrier's declared edges, one comparison
        r["_bucket"] = b
        buckets[b]["count"] += 1
        buckets[b]["owed"] += owed
        buckets[b]["rows"].append(r)

    for b in buckets.values():
        b["owed"] = round(b["owed"], 2)
        b["rows"].sort(key=lambda x: (x.get("days_aged") or 0), reverse=True)
    unknown_age_owed = round(sum(float(r.get("owed_to_vip") or 0) for r in unknown_age_rows), 2)

    # Attach VIP invoice # + date to every device row we return (in place).
    zero_returned = zero_rows[:500]
    unknown_age_returned = unknown_age_rows[:500]
    _attach_vip_invoices(client, org_id,
                         buckets["under45"]["rows"] + buckets["warn"]["rows"]
                         + buckets["missed"]["rows"] + zero_returned + unknown_age_returned)
    _attach_investigation(client, org_id,
                          buckets["under45"]["rows"] + buckets["warn"]["rows"]
                          + buckets["missed"]["rows"] + zero_returned + unknown_age_returned)

    # data freshness: max FileDate from raw_row
    fd = None
    sample = client.schema("commcalc").table("asset_ledger") \
        .select("raw_row").eq("org_id", org_id).limit(1).execute().data or []
    if sample and sample[0].get("raw_row"):
        fd = sample[0]["raw_row"].get("FileDate")
        if fd:
            fd = str(fd)[:10]

    # ── Footer totals (2026-07-28 addition, NIT-1 2026-07-28): total $ amount + total phones
    # outstanding, over EVERY filtered row — the 3 aged buckets, the $0 zero-inventory rows, AND
    # the unknown-age rows ("outstanding" means "still unsold on this filter", not just the ones
    # with billing risk or a known age — an owed>0 row with no usable acquired_date is still real
    # outstanding inventory, and on-inventory-by-store already counts it in ITS totals, so aging
    # must too or the two reports silently disagree). $ column choice: owed_to_vip — the SAME
    # column every other asset report (Charges Dashboard, RMA, Owed-Weekly) already treats as the
    # device's $ value/exposure. selling_price (retail sale price) and reimbursement/commissions
    # don't apply to an unsold on-inventory device the way owed_to_vip does, so this is the one
    # honest choice, not a guess — labeled explicitly in the response so the column is never
    # ambiguous to whoever reads it.
    all_rows = (buckets["under45"]["rows"] + buckets["warn"]["rows"] + buckets["missed"]["rows"]
               + zero_rows + unknown_age_rows)
    # THE UNIVERSAL HIGHLIGHT (owner 2026-10-22: "if the imei is not sold then the device has to be
    # paid out of pocket whch needs to be highlighted universally"). ONE verdict home, so the flag
    # means the same thing here, on the payables screen and anywhere else a device is shown — and a
    # device whose dates cannot answer is `null`, which the screen renders as unknown, never settled.
    oop = _unsold.stamp_aging(all_rows, policies, today)
    # ── AGE OVER EVERY UNSOLD DEVICE (owner 2026-10-22: "the aging report should show whatever is
    #    not sold after purchasing with how many days they have been on the inventory").
    #    `buckets` above counts only devices with owed > 0 — which is a BILLING-exposure read, and on
    #    the house org that is 865 of 1,755 unsold on-inventory devices: the other 890 carry $0 owed
    #    and were aged nowhere at all. Aging is about TIME, so this is the full population, derived
    #    from the SAME stamp and the SAME ladder. `buckets` is deliberately left untouched so the
    #    `flagged_owed` figure other surfaces reconcile against does not move in this change;
    #    `buckets` is a strict SUBSET of this.
    age_buckets = {k: {"count": 0, "owed": 0.0} for k, _l, _r in _aging.bucket_ladder(house_policy)}
    age_buckets[_aging.BUCKET_UNKNOWN] = {"count": 0, "owed": 0.0}
    for r in all_rows:
        b = r.get("aging_bucket") or _aging.BUCKET_UNKNOWN
        if b not in age_buckets:
            age_buckets[b] = {"count": 0, "owed": 0.0}
        age_buckets[b]["count"] += 1
        try:
            age_buckets[b]["owed"] += float(r.get("owed_to_vip") or 0)
        except (TypeError, ValueError):
            pass
    for v in age_buckets.values():
        v["owed"] = round(v["owed"], 2)
    total_amount = round(sum(float(r.get("owed_to_vip") or 0) for r in all_rows), 2)
    total_phones_outstanding = len(all_rows)

    # ── Per-device-model breakdown (2026-07-28 addition): count of phones per model, split by
    # aging bucket (incl. unknown_age), honoring every active filter above (same `all_rows`, not a
    # fresh query).
    model_map: dict = {}
    for r in all_rows:
        model = r.get("device_model") or "(unknown model)"
        d = model_map.setdefault(model, {"device_model": model, "under45": 0, "warn": 0,
                                         "missed": 0, "zero": 0, "unknown_age": 0,
                                         "total": 0, "owed": 0.0})
        b = r.get("_bucket") or "zero"
        if b not in d:
            b = "zero"
        d[b] += 1
        d["total"] += 1
        d["owed"] += float(r.get("owed_to_vip") or 0)
    by_model = sorted(model_map.values(), key=lambda x: x["total"], reverse=True)
    for m in by_model:
        m["owed"] = round(m["owed"], 2)
    by_model_total = len(by_model)
    by_model_shown = by_model[:_AGING_MODEL_CAP]

    out = {
        "today": today.isoformat(),
        "data_as_of": fd,
        "buckets": buckets,
        "zero_inventory": {"count": len(zero_rows), "rows": zero_returned},
        "unknown_age": {"count": len(unknown_age_rows), "owed": unknown_age_owed,
                        "rows": unknown_age_returned},
        "totals": {
            "flagged_count": sum(b["count"] for b in buckets.values()),
            "flagged_owed": round(sum(b["owed"] for b in buckets.values()), 2),
            "total_amount": total_amount,
            "total_amount_column": "owed_to_vip",
            "total_phones_outstanding": total_phones_outstanding,
        },
        # What the dealer must fund themselves, counted and priced, plus the rows no date could
        # judge — surfaced rather than folded into either side.
        "out_of_pocket": oop,
        # Every unsold device, aged. `buckets` above is the owed>0 subset — see the comment there.
        "age_buckets": age_buckets,
        "age_buckets_basis": ("every unsold device, bucketed by days held on the carrier's own "
                              "declared window. `buckets` counts only devices with owed > 0 "
                              "(a billing-exposure read) and is a subset of this."),
        # EVERY UNSOLD DEVICE, AGED PER CARRIER against that carrier's own declared window
        # (owner report 2026-11-17: *"the inventory aging is not correct it shows all devices out
        # of the [carrier]'s day window"*). Folded by the ONE home that owns carrier attribution
        # (`payables/unsold_inventory.aging_by_carrier`) over the SAME `all_rows` and the SAME
        # stamp as `age_buckets` above, so this is a per-carrier CUT of that population and not a
        # second aging derivation. `buckets` — the owed > 0 billing subset — is deliberately not
        # what this reads: a caller that quotes the subset as the shelf reports every device as
        # past its window, which is exactly the defect this was reported for.
        "aging_by_carrier": _unsold.aging_by_carrier(all_rows, policies, maps, today=today),
        # The window each carrier declared, so the screen can print the right deadline instead of
        # one carrier's. `declared` False = the house default answered.
        # WHICH CARRIERS THIS TENANT DECLARES, and which payment-source rows were therefore not
        # read as a carrier of its own — so an absent row is an ANSWER on the screen and not a gap.
        "carrier_gate": {
            "declared": carrier_gate["declared"],
            "nothing_declared": carrier_gate["nothing_declared"],
            # A READ THAT FAILED IS NOT A CONFIGURATION ANSWER. Both states identify no carrier, but
            # only one of them is the tenant's own setup, and a screen that cannot tell them apart
            # tells an administrator to add a carrier they have already added.
            "declaration_unreadable": carrier_gate["declaration_unreadable"],
            "not_this_company": carrier_gate["dropped"],
        },
        "aging_policy": {
            "house": house_policy,
            "by_carrier": [{"carrier_id": m.get("carrier_id"), "label": m.get("label"),
                            "unsold_source": (m.get("unsold_source") or "source_table"),
                            **_unsold.policy_for(policies, m.get("carrier_id"))} for m in maps],
        },
        "sources": {"asset_ledger": len(rows) - len(ledger_rows),
                    "payable_ledger": len(ledger_rows)},
        "by_model": by_model_shown,
        "by_model_meta": {"total_models": by_model_total, "shown": len(by_model_shown),
                          "omitted": max(0, by_model_total - len(by_model_shown))},
        # NO SETUP INTERNALS IN THIS SENTENCE (§19.36): it leaves the API, so it names what the
        # buckets MEAN, never the migration or column a declared window is stored in. The numbers
        # themselves travel in `aging_policy` above, where a screen can read them per carrier.
        "bucket_basis": ("A date range narrows which devices are INCLUDED; the aging bucket is "
                         "always computed AS OF TODAY, not the filter range, and its EDGES are "
                         "each carrier's own declared selling window rather than a single ladder "
                         "for every carrier. A device with an amount owed but no usable purchase "
                         "date lands in 'unknown_age', not silently dropped."),
        "filters": {"store": store or None, "market": market or None, "month": month, "year": year,
                    "date_from": date_from or None, "date_to": date_to or None},
    }
    # §CORE-17.3y — EVERY BAND OPENS TO ITS OWN DEVICES (owner ask 2026-10-26, quoting this page's
    # own banner: "124 devices in the 9-12 day window ... need a drill donw for these , whic store
    # market date range etc"). The declaration is `device_asset_drilldown`'s, folded over
    # `all_rows` — the UNCAPPED population this endpoint just built — rather than over the response,
    # whose zero-owed and unknown-age lists are capped for payload size. Pass the response instead
    # and every panel still works; its tie-out is then honestly over a page of the devices.
    out["drilldown"] = _dd.aging_drilldowns(out, all_rows)
    return out


def _attach_investigation(client, org_id, rows):
    """Attach physically_missing + investigation_remark to device rows (by ESN/IMEI) from the side
    asset_investigation table. Best-effort so a not-yet-run migration can't break the report."""
    imeis = [r.get("esn_imei") for r in rows if r.get("esn_imei")]
    if not imeis:
        return
    inv = {}
    try:
        for i in range(0, len(imeis), 300):
            chunk = (client.schema("commcalc").table("asset_investigation")
                     .select("esn_imei,physically_missing,remark,investigated_by,updated_at")
                     .eq("org_id", org_id).in_("esn_imei", imeis[i:i + 300]).execute().data) or []
            for x in chunk:
                inv[x.get("esn_imei")] = x
    except Exception:
        return
    for r in rows:
        x = inv.get(r.get("esn_imei"))
        r["physically_missing"] = bool(x and x.get("physically_missing"))
        r["investigation_remark"] = (x or {}).get("remark") or ""


class SetInvestigationIn(LaxModel):
    esn_imei: Any = None
    physically_missing: Any = None
    remark: Any = None
    investigated_by: Any = None


@router.post("/investigation")
def set_investigation(body: SetInvestigationIn, org_id: str = ORG_ID):
    """Record an aging investigation for a device (physically-missing flag + remark). Upsert by ESN/IMEI
    so it survives asset_ledger re-uploads."""
    client = sb()
    imei = (body.esn_imei or "").strip()
    if not imei:
        raise HTTPException(400, "esn_imei required")
    row = {"org_id": org_id, "esn_imei": imei,
           "physically_missing": bool(body.physically_missing),
           "remark": (body.remark or "").strip() or None,
           "investigated_by": (body.investigated_by or "").strip() or None,
           "updated_at": datetime.now(timezone.utc).isoformat()}
    client.schema("commcalc").table("asset_investigation").upsert(row, on_conflict="org_id,esn_imei").execute()
    return {"ok": True, "esn_imei": imei, "physically_missing": row["physically_missing"]}


@router.get("/missing-phones")
def get_missing_phones(org_id: str = ORG_ID, store: str = "", market: str = ""):
    """Devices a user flagged as physically MISSING during aging investigation, joined to asset_ledger
    for device detail + the owed-to-distributor exposure. The list to investigate."""
    client = sb()
    flagged = (client.schema("commcalc").table("asset_investigation")
               .select("esn_imei,remark,investigated_by,updated_at")
               .eq("org_id", org_id).eq("physically_missing", True).limit(50000).execute().data) or []
    by_imei = {f.get("esn_imei"): f for f in flagged if f.get("esn_imei")}
    if not by_imei:
        return {"rows": [], "count": 0, "owed_total": 0.0}
    imeis = list(by_imei)
    dev = []
    for i in range(0, len(imeis), 300):
        dev.extend((client.schema("commcalc").table("asset_ledger")
                    .select("store,market,esn_imei,phone_number,device_model,category,status,acquired_date,due_date,owed_to_vip")
                    .eq("org_id", org_id).in_("esn_imei", imeis[i:i + 300]).execute().data) or [])
    seen, out = set(), []
    for r in dev:
        im = r.get("esn_imei")
        if im in seen:
            continue
        seen.add(im)
        if store and r.get("store") != store:
            continue
        if market and not _market_matches(r.get("market"), market):
            continue
        f = by_imei.get(im, {})
        out.append({**r, "remark": f.get("remark") or "", "investigated_by": f.get("investigated_by"),
                    "flagged_at": f.get("updated_at")})
    # flagged devices no longer in the ledger (dropped off a later upload) — still surface them
    if not (store or market):
        in_ledger = {r.get("esn_imei") for r in dev}
        for im, f in by_imei.items():
            if im not in in_ledger:
                out.append({"esn_imei": im, "store": None, "market": None, "device_model": None,
                            "owed_to_vip": None, "not_in_ledger": True, "remark": f.get("remark") or "",
                            "investigated_by": f.get("investigated_by"), "flagged_at": f.get("updated_at")})
    out.sort(key=lambda x: -(float(x.get("owed_to_vip") or 0)))
    return {"rows": out, "count": len(out),
            "owed_total": round(sum(float(r.get("owed_to_vip") or 0) for r in out), 2)}


@router.get("/aging-rebate")
def get_aging_rebate(org_id: str = ORG_ID, store: str = "", market: str = ""):
    """Devices STILL in Inventory Aging (unsold On-Inventory) but for which a REBATE was received — i.e.
    they were effectively sold/activated, so they can be taken OUT of inventory. Each is matched to its
    ePay rebate (raw_payment_detail by IMEI, with the rebate date) and to a sale (raw_sales serial). A
    rebate with NO matching sale on record is flagged for investigation."""
    client = sb()

    def _fl(v):
        try:
            return float(v or 0)
        except Exception:
            return 0.0

    def base(cols):
        q = (client.schema("commcalc").table("asset_ledger").select(cols).eq("org_id", org_id)
             .is_("date_sold", "null").ilike("category", "%On Inventory%"))
        if store:
            q = q.eq("store", store)
        q = _apply_market_filter(q, market)
        return q
    rows, page = [], 0
    while True:
        chunk = (base("store,market,esn_imei,phone_number,device_model,category,status,acquired_date,due_date,owed_to_vip,reimbursement")
                 .range(page * 1000, page * 1000 + 999).execute().data) or []
        rows.extend(chunk)
        if len(chunk) < 1000 or page > 50:
            break
        page += 1

    cand = [r for r in rows if _fl(r.get("reimbursement")) > 0]   # rebate received but still in inventory
    imeis = [str(r.get("esn_imei") or "").strip() for r in cand if r.get("esn_imei")]
    rebate_by_imei, sale_by_imei = {}, {}
    for i in range(0, len(imeis), 200):
        batch = imeis[i:i + 200]
        try:
            for p in (client.schema("commcalc").table("raw_payment_detail")
                      .select("imei,amount,payment_date").eq("org_id", org_id).in_("imei", batch).execute().data or []):
                im = str(p.get("imei") or "").strip()
                if not im:
                    continue
                d = rebate_by_imei.setdefault(im, {"amount": 0.0, "dates": set()})
                d["amount"] += _fl(p.get("amount"))
                if p.get("payment_date"):
                    d["dates"].add(str(p.get("payment_date"))[:10])
        except Exception:
            pass
        try:
            for s in (client.schema("commcalc").table("raw_sales")
                      .select("serial_1,trans_date,product_desc").eq("org_id", org_id).in_("serial_1", batch).execute().data or []):
                im = str(s.get("serial_1") or "").strip()
                if im and im not in sale_by_imei:
                    sale_by_imei[im] = {"trans_date": str(s.get("trans_date") or "")[:10], "product_desc": s.get("product_desc")}
        except Exception:
            pass

    out = []
    for r in cand:
        im = str(r.get("esn_imei") or "").strip()
        reb = rebate_by_imei.get(im)
        sale = sale_by_imei.get(im)
        reb_dates = sorted(reb["dates"]) if reb else []
        out.append({
            "esn_imei": im, "store": r.get("store"), "market": r.get("market"),
            "device_model": r.get("device_model"), "acquired_date": r.get("acquired_date"),
            "owed_to_vip": round(_fl(r.get("owed_to_vip")), 2), "rebate": round(_fl(r.get("reimbursement")), 2),
            "rebate_date": reb_dates[-1] if reb_dates else None,
            "sale_found": bool(sale), "sale_date": (sale or {}).get("trans_date"),
            "unmatched": not bool(sale),   # rebate received but NO sale on record for this IMEI → investigate
        })
    out.sort(key=lambda x: (0 if x["unmatched"] else 1, -(x["owed_to_vip"] or 0)))
    return {"rows": out, "count": len(out),
            "totals": {"rebate": round(sum(x["rebate"] for x in out), 2),
                       "owed": round(sum(x["owed_to_vip"] for x in out), 2),
                       "unmatched": sum(1 for x in out if x["unmatched"]), "stores": len({x["store"] for x in out})}}


@router.get("/on-inventory-by-store")
async def get_on_inventory_by_store(
    org_id: str = ORG_ID,
    store: str = "",         # comma-separated multi-select (RULE FIVE) — same convention as /aging
    market: str = "",        # single value; NO_MARKET_SENTINEL selects the "(no market)" bucket
    month: int = None,
    year: int = None,
    date_from: str = "",     # acquired_date range (2026-07-28, standard-filters pass) — same
    date_to: str = "",       # semantics as /aging: narrows INCLUSION, bucket math stays AS-OF-TODAY
):
    """On-Inventory exposure rolled up per store: how many unsold devices each store holds
    and the $ owed to VIP, with the same aging buckets as the Inventory Aging report
    (<45 / 45-60 WARN / >60 MISSED, measured from acquired_date as of today). Optional
    month/year OR date_from/date_to narrows to devices ACQUIRED in that window. Numbers reconcile
    with /aging (same predicate, same bucket math, same "(no market)" handling)."""
    from datetime import date
    client = sb()
    store_list = _store_list(store)

    def _acq_in_period(r):
        a = r.get("acquired_date")
        if month is None and year is None:
            return True
        if not a:
            return False
        try:
            py, pm, _ = [int(x) for x in str(a)[:10].split("-")]
        except Exception:
            return False
        if year is not None and int(year) != py:
            return False
        if month is not None and int(month) != pm:
            return False
        return True

    rows = []
    page = 0; PAGE = 1000
    while True:
        start = page * PAGE
        q = client.schema("commcalc").table("asset_ledger") \
            .select("store,market,acquired_date,owed_to_vip") \
            .eq("org_id", org_id).is_("date_sold", "null").ilike("category", "%On Inventory%")
        if len(store_list) == 1:
            q = q.eq("store", store_list[0])
        elif store_list:
            q = q.in_("store", store_list)
        q = _apply_market_filter(q, market)
        if date_from:
            q = q.gte("acquired_date", date_from)
        if date_to:
            q = q.lte("acquired_date", date_to)
        chunk = q.range(start, start + PAGE - 1).execute().data or []
        rows.extend(chunk)
        if len(chunk) < PAGE:
            break
        page += 1
        if page > 50:
            break
    rows = [r for r in rows if _acq_in_period(r)]
    today = date.today()
    from app.modules.commcalc import device_aging_policy as _aging
    from app.modules.payables import unsold_inventory as _unsold
    policies, _maps = _unsold.load_policies(client, org_id)

    def days_aged(a):
        return _aging.days_held(a, today)

    def blank(s, mkt):
        return {"store": s, "market": mkt, "count": 0, "owed": 0.0,
                "under45_count": 0, "under45_owed": 0.0,
                "warn_count": 0, "warn_owed": 0.0,
                "missed_count": 0, "missed_owed": 0.0,
                "zero_count": 0,
                "unknown_age_count": 0, "unknown_age_owed": 0.0}   # NIT-1: explicit, not silently folded

    by_store: dict = {}
    for r in rows:
        s = r.get("store") or "(unknown)"
        row = by_store.setdefault(s, blank(s, r.get("market")))
        if not row["market"] and r.get("market"):
            row["market"] = r.get("market")
        owed = float(r.get("owed_to_vip") or 0)
        row["count"] += 1
        if owed <= 0:
            row["zero_count"] += 1
            continue
        row["owed"] += owed
        d = days_aged(r.get("acquired_date"))
        if d is None:
            row["unknown_age_count"] += 1
            row["unknown_age_owed"] += owed
            continue
        # THE THIRD COPY OF THE SAME LADDER (found 2026-10-22 by the lock that bans it, not by
        # reading). /on-inventory-by-store bucketed with its own literals beside /aging's and
        # device_history's, so a declared window would have reached two of the three and this one
        # would have gone on showing Boost's 60 days to every tenant. It dereferences the one home
        # too; with nothing declared the edges are 45/60, byte-identical to the literals above.
        bk = _aging.bucket(d, _unsold.policy_for(policies, r.get("carrier_id")))
        row[f"{bk}_count"] += 1
        row[f"{bk}_owed"] += owed

    stores = []
    for v in by_store.values():
        for k in ("owed", "under45_owed", "warn_owed", "missed_owed", "unknown_age_owed"):
            v[k] = round(v[k], 2)
        stores.append(v)

    # ── DISPLAY-LEVEL variant merging (2026-07-28 owner-driven addition, real prod examples:
    # "116-36 Springfield Blvd"(3)+"11636 Springfield Blvd"(68), "5619 N Broad St"(38)+"...
    # Street"(2), "652 Communipaw Ave"(64)+"...Avenue"(7)). Sums every numeric field across raw
    # spelling variants of the same real store into ONE row; ledger data (asset_ledger.store) is
    # NEVER rewritten — this is a response-shaping step only, after all the per-store math above.
    # Never merges a group whose members carry CONFLICTING markets (NIT-2 honesty rule) — best
    # effort, a grouping bug must never break the underlying per-store report.
    NUMERIC_INT = ("count", "under45_count", "warn_count", "missed_count", "zero_count", "unknown_age_count")
    NUMERIC_MONEY = ("owed", "under45_owed", "warn_owed", "missed_owed", "unknown_age_owed")
    try:
        store_counts_for_group = {s["store"]: s["count"] for s in stores}
        store_markets_for_group = {s["store"]: s["market"] for s in stores}
        canon_by_key = _canon_by_grouping_key(client, org_id)
        grouped = _build_store_display_groups(store_counts_for_group, store_markets_for_group, canon_by_key)
        merged: dict = {}
        for s in stores:
            g = grouped.get(s["store"]) or {"key": s["store"], "display": s["store"],
                                            "variants": [s["store"]], "also_seen_as": [], "market": s["market"]}
            m = merged.setdefault(g["key"], {"store": g["display"], "market": g["market"],
                                             "also_seen_as": g["also_seen_as"],
                                             **{k: 0 for k in NUMERIC_INT}, **{k: 0.0 for k in NUMERIC_MONEY}})
            for k in NUMERIC_INT:
                m[k] += s.get(k, 0)
            for k in NUMERIC_MONEY:
                m[k] = round(m[k] + s.get(k, 0.0), 2)
        stores = list(merged.values())
    except Exception:
        pass  # display grouping is best-effort; fall back to the un-merged per-raw-store list

    stores.sort(key=lambda x: x["owed"], reverse=True)

    # data freshness: max FileDate from raw_row (same signal the Aging report uses)
    fd = None
    sample = client.schema("commcalc").table("asset_ledger") \
        .select("raw_row").eq("org_id", org_id).limit(1).execute().data or []
    if sample and sample[0].get("raw_row"):
        fd = sample[0]["raw_row"].get("FileDate")
        if fd:
            fd = str(fd)[:10]

    # total_amount/total_phones_outstanding (2026-07-28 standard-filters pass): same money-column
    # choice as /aging (owed_to_vip — the column every asset report already treats as device $
    # value/exposure) and the same "count every on-inventory row matching the active filters,
    # including $0 ones" semantics, so the two reports' footer totals always reconcile with each
    # other for the same filter combination. Kept alongside the original `owed`/`device_count` keys
    # (unchanged) so nothing already reading this endpoint breaks.
    device_count = sum(s["count"] for s in stores)
    total_amount = round(sum(s["owed"] for s in stores), 2)
    totals = {
        "store_count": len(stores),
        "device_count": device_count,
        "owed": total_amount,
        "missed_owed": round(sum(s["missed_owed"] for s in stores), 2),
        "warn_owed": round(sum(s["warn_owed"] for s in stores), 2),
        "zero_count": sum(s["zero_count"] for s in stores),
        "unknown_age_count": sum(s["unknown_age_count"] for s in stores),
        "unknown_age_owed": round(sum(s["unknown_age_owed"] for s in stores), 2),
        "total_amount": total_amount,
        "total_amount_column": "owed_to_vip",
        "total_phones_outstanding": device_count,
    }
    out = {
        "today": today.isoformat(), "data_as_of": fd, "stores": stores, "totals": totals,
        "bucket_basis": ("acquired_date / date range narrows which devices are INCLUDED; the "
                         "aging bucket (<45 / 45-60 / >60 days) is always computed AS OF TODAY, "
                         "not the filter range. Rows with owed_to_vip > 0 but no usable "
                         "acquired_date land in unknown_age_count/owed per store, not silently "
                         "dropped (device_count/total_amount already include them)."),
        "filters": {"store": store or None, "market": market or None, "month": month, "year": year,
                    "date_from": date_from or None, "date_to": date_to or None},
    }
    # §CORE-17.3l — every figure on the strip and in the table footer opens to the per-store rows it
    # was folded over. Folded from the SAME `stores`/`totals` the response serves.
    out["drilldown"] = _dd.on_inventory_drilldowns(out)
    return out


# ---- Asset charge classification (single source of truth) ----
CHARGE_GROUPS = {
    "vip_fees":      ["PROCESSING FEE", "SHIPPING", "SIM KIT"],
    "stock_balance": ["Stock Balancing"],
    "appeals":       ["Appeal Denied. Details in Boost Appeals Status",
                      "Re-Escalation",
                      "Over 10 Days Missing Reimbursement (CheckElevate/Submit Appeal)",
                      "Missing 1st MRC",
                      "Failed Activation. Check Boost Payment Status"],
    "recon_oddity":  ["Phone Number Paid to Different ESN", "No Elevate Data. Received Commissions",
                      "Non-Promo Elevate Coupon", "Exchange/Return"],
}
GROUP_LABELS = {
    "vip_fees": "Distributor Fees", "stock_balance": "Stock Balancing / Returns",
    "appeals": "Appeals & Denied Payments", "recon_oddity": "Reconciliation Oddities",
}

def _cat_to_group(cat: str):
    for g, cats in CHARGE_GROUPS.items():
        if cat in cats:
            return g
    return None


def _fetch_asset_rows(client, org_id, store="", market="", select="*"):
    rows = []
    page = 0; PAGE = 1000
    while True:
        start = page * PAGE
        q = client.schema("commcalc").table("asset_ledger").select(select).eq("org_id", org_id)
        if store:
            q = q.eq("store", store)
        q = _apply_market_filter(q, market)
        chunk = q.range(start, start + PAGE - 1).execute().data or []
        rows.extend(chunk)
        if len(chunk) < PAGE:
            break
        page += 1
        if page > 60:
            break
    return rows


def _row_period_date(r):
    """Date that places a charge in a period: PAYG > date_sold > acquired."""
    return r.get("payg_date") or r.get("date_sold") or r.get("acquired_date")


def _in_period(r, month=None, year=None, week_friday=None):
    if week_friday:
        bf = r.get("billing_friday")
        return str(bf)[:10] == week_friday if bf else False
    if year is None and month is None:
        return True
    d = _row_period_date(r)
    if not d:
        return False
    try:
        py, pm, _ = [int(x) for x in str(d)[:10].split("-")]
    except Exception:
        return False
    if year is not None and int(year) != py:
        return False
    if month is not None and int(month) != pm:
        return False
    return True


# ─────────────────────────────────────────────────────────────────────────────
# HOTSHEET EXPECTED-vs-PAID RECONCILIATION
# For each ACTIVATED device, compare the ACTUAL Boost reimbursement
# (asset_ledger.reimbursement) against the EXPECTED promo from the pricing hotsheet
# (commcalc.hotsheet) for that device_model, effective as of the device's
# acquired_date, on the promo column selected by the activation type (contract_type).
# Read-only report; the flag-sync is a separate manual POST (no auto-write).
# ─────────────────────────────────────────────────────────────────────────────

# contract_type -> which hotsheet promo column is "expected".
# Precedence Upgrade > AAL > Port-In > Non-Port, derived from the commission engine's
# contract-type taxonomy (commcalc/calculator.py). The combined-type precedence
# (e.g. "Port-In Add A Line" -> AAL) is the ONE business assumption here — flip the
# order below if Boost's hotsheet treats those as Port-In instead.
#
# THE AAL TEST IS DEREFERENCED, not spelled (owner directive "a fix is a DESIGN fix",
# 2026-10-08). It was `"add a line" in ct or ct == "aal" or ct.endswith(" aal")` — the only
# other answer on the platform to "is this an add-a-line", and a bare contract_type
# substring invisible to a tenant whose POS carries the fact elsewhere. It now asks the ONE
# home, `line_class.is_add_a_line`, over the org's configured fields and words. Verified
# byte-identical over ALL 34 non-blank contract_type values live on the platform
# (harness_add_a_line_one_home.py §C pins the equivalence), so no promo column moves.
#
# THE UPGRADE / PORT TESTS BELOW ARE THE SAME KIND OF COPY AND ARE DELIBERATELY LEFT.
# `line_class.activation_class` would answer them, but NOT identically: its precedence is
# byod > upgrade > port, so 'BYOD Upgrade' and 'BYOD Port' would move from promo_upgrade /
# promo_port_in to promo_non_port. This report compares an EXPECTED reimbursement against a
# received one, so that is a money change and is surfaced for the owner's decision rather
# than ridden in on an unrelated PR. Tracked in index §59 "known second copy".
def _promo_type(contract_type, line_rules=None):
    ct = (contract_type or "").strip()
    ctl = ct.lower()
    if not ct:
        return None
    if "upgrade" in ctl:
        return "promo_upgrade"
    if _lc.is_add_a_line({"contract_type": ct}, line_rules):
        return "promo_aal"
    if "port" in ctl:                # port-in: new line, number ported
        return "promo_port_in"
    return "promo_non_port"          # plain Activation / non-ported new line / BYOD

_PROMO_LABEL = {
    "promo_port_in": "Port-In", "promo_non_port": "Non-Port",
    "promo_upgrade": "Upgrade", "promo_aal": "AAL",
}


def _norm_model(s):
    return " ".join((s or "").strip().lower().split())


def _hotsheet_lookup(client, org_id):
    """norm_model -> list of (effective_date 'YYYY-MM-DD', {promo_*: raw}) sorted ascending."""
    rows = (client.schema("commcalc").table("hotsheet")
            .select("device_model,effective_date,promo_port_in,promo_non_port,promo_upgrade,promo_aal")
            .eq("org_id", org_id).execute().data) or []
    by_model = {}
    for r in rows:
        m = _norm_model(r.get("device_model"))
        if not m:
            continue
        by_model.setdefault(m, []).append((
            str(r.get("effective_date") or "")[:10],
            {k: r.get(k) for k in ("promo_port_in", "promo_non_port", "promo_upgrade", "promo_aal")},
        ))
    for m in by_model:
        by_model[m].sort(key=lambda t: t[0])
    return by_model


def _effective_promos(entries, acquired_date):
    """Pick the hotsheet row effective as-of acquired_date (latest effective_date <= acquired_date;
    fall back to the earliest hotsheet if the device predates every one)."""
    if not entries:
        return None, None
    a = str(acquired_date or "")[:10]
    chosen = None
    for eff, promos in entries:                      # ascending
        if a and eff and eff <= a:
            chosen = (eff, promos)
        elif not a:
            chosen = (eff, promos)
    if chosen is None:
        chosen = entries[0]                          # older than any hotsheet -> earliest
    return chosen[1], chosen[0]


def _compute_hotsheet_recon(client, org_id, store="", market="", month=None, year=None, tolerance=1.0):
    hs = _hotsheet_lookup(client, org_id)
    hotsheet_loaded = bool(hs)
    # THE ORG'S activation-type rules, resolved ONCE for the whole recon and threaded into
    # `_promo_type` below. Dereferencing `line_class.is_add_a_line` while passing it no rules would be
    # a nominal fix only — the home would answer with the HOUSE words and a tenant whose POS carries
    # the fact in its category path would be no better served than by the bare substring this
    # replaced. That half-measure is the §19.18 trap (a registry written but not wired), so the rules
    # are read here. Lazy import: commcalc.router is heavy and importing it at module scope would
    # couple the two routers. Adaptive like every other config reader — a failure degrades to the
    # house words and never raises, which is exactly today's behaviour.
    try:
        from app.modules.commcalc.router import _accessory_config, _line_rules_of
        _line_rules = _line_rules_of(_accessory_config(client, org_id))
    except Exception:
        _line_rules = None
    rows = _fetch_asset_rows(
        client, org_id, store=store, market=market,
        select=("store,market,esn_imei,phone_number,device_model,contract_type,"
                "category,status,date_sold,acquired_date,reimbursement,owed_to_vip"),
    )

    def _in_period(r):
        if month is None and year is None:
            return True
        a = r.get("acquired_date")
        if not a:
            return False
        try:
            py, pm, _ = [int(x) for x in str(a)[:10].split("-")]
        except Exception:
            return False
        if year is not None and int(year) != py:
            return False
        if month is not None and int(month) != pm:
            return False
        return True

    tol = float(tolerance or 0)
    buckets = ["matched", "underpaid", "overpaid", "no_expected", "no_hotsheet", "unmapped_type"]
    summary = {b: {"count": 0, "expected": 0.0, "actual": 0.0, "variance": 0.0} for b in buckets}
    by_type = {}
    items = []
    unmatched_models = {}
    model_display = {}
    unmapped_types = {}
    skipped_unactivated = 0

    def _accum(bucket, expected, actual, ptype, is_under):
        s = summary[bucket]
        s["count"] += 1
        s["expected"] += expected
        s["actual"] += actual
        s["variance"] += (actual - expected)
        if ptype:
            lbl = _PROMO_LABEL[ptype]
            t = by_type.setdefault(lbl, {"count": 0, "expected": 0.0, "actual": 0.0,
                                         "variance": 0.0, "underpaid_count": 0})
            t["count"] += 1
            t["expected"] += expected
            t["actual"] += actual
            t["variance"] += (actual - expected)
            if is_under:
                t["underpaid_count"] += 1

    for r in rows:
        if not _in_period(r):
            continue
        # Exclude pure unsold On-Inventory (never activated -> no reimbursement expected).
        # Same definition as the On-Inventory report: date_sold null AND category ~ On Inventory.
        if (not r.get("date_sold")) and ("on inventory" in (r.get("category") or "").lower()):
            skipped_unactivated += 1
            continue

        ct = (r.get("contract_type") or "").strip()
        ptype = _promo_type(ct, _line_rules)
        actual = float(r.get("reimbursement") or 0)
        model = r.get("device_model") or ""
        nm = _norm_model(model)
        model_display.setdefault(nm, model)

        item = {
            "store": r.get("store"), "market": r.get("market"),
            "imei": r.get("esn_imei"), "mdn": r.get("phone_number"),
            "device_model": model, "contract_type": ct,
            "promo_type": _PROMO_LABEL.get(ptype) if ptype else None,
            "acquired_date": (str(r.get("acquired_date"))[:10] if r.get("acquired_date") else None),
            "actual": round(actual, 2), "expected": None, "variance": None,
            "effective_date": None, "bucket": None,
        }

        if ptype is None:
            item["bucket"] = "unmapped_type"
            if ct:
                unmapped_types[ct] = unmapped_types.get(ct, 0) + 1
            _accum("unmapped_type", 0.0, actual, None, False)
            items.append(item)
            continue

        entries = hs.get(nm)
        if not entries:
            item["bucket"] = "no_hotsheet"
            unmatched_models[nm] = unmatched_models.get(nm, 0) + 1
            _accum("no_hotsheet", 0.0, actual, ptype, False)
            items.append(item)
            continue

        promos, eff = _effective_promos(entries, r.get("acquired_date"))
        item["effective_date"] = eff
        exp_raw = promos.get(ptype) if promos else None
        if exp_raw is None or str(exp_raw).strip() == "":
            item["bucket"] = "no_expected"
            _accum("no_expected", 0.0, actual, ptype, False)
            items.append(item)
            continue

        expected = float(exp_raw or 0)
        variance = round(actual - expected, 2)
        item["expected"] = round(expected, 2)
        item["variance"] = variance
        if abs(variance) <= tol:
            bucket = "matched"
        elif actual < expected:
            bucket = "underpaid"
        else:
            bucket = "overpaid"
        item["bucket"] = bucket
        _accum(bucket, expected, actual, ptype, bucket == "underpaid")
        items.append(item)

    for b in summary:
        for k in ("expected", "actual", "variance"):
            summary[b][k] = round(summary[b][k], 2)
    for lbl in by_type:
        for k in ("expected", "actual", "variance"):
            by_type[lbl][k] = round(by_type[lbl][k], 2)

    return {
        "hotsheet_loaded": hotsheet_loaded,
        "tolerance": tol,
        "device_count": len(items),
        "skipped_unactivated": skipped_unactivated,
        "summary": summary,
        "underpaid_total": round(-summary["underpaid"]["variance"], 2),   # positive $ shortfall
        "overpaid_total": round(summary["overpaid"]["variance"], 2),
        "by_type": [{"promo_type": k, **v} for k, v in sorted(by_type.items())],
        "items": items,
        "unmatched_models": sorted(
            [{"device_model": model_display.get(m, m), "count": c} for m, c in unmatched_models.items()],
            key=lambda x: -x["count"])[:200],
        "unmapped_contract_types": sorted(
            [{"contract_type": t, "count": c} for t, c in unmapped_types.items()],
            key=lambda x: -x["count"]),
    }


@router.get("/hotsheet-recon")
def hotsheet_recon(org_id: str = ORG_ID, store: str = "", market: str = "",
                         month: int = None, year: int = None, tolerance: float = 1.0):
    """Expected (pricing hotsheet promo) vs actual (Boost reimbursement) per activated device.
    Buckets: matched / underpaid / overpaid / no_expected (model on hotsheet but blank for that
    promo type) / no_hotsheet (model not on any hotsheet) / unmapped_type. The promo column is
    chosen from contract_type (Upgrade>AAL>Port-In>Non-Port). Unsold On-Inventory is excluded."""
    return _compute_hotsheet_recon(sb(), org_id, store=store, market=market,
                                   month=month, year=year, tolerance=tolerance)


def _sync_hotsheet_flags(client, org_id, tolerance=1.0):
    """Underpaid devices -> commcalc.flags (delete-first by source then insert).
    actual==0 & expected>0 -> critical (Boost paid nothing); partial short -> warning."""
    import datetime as _dt
    recon = _compute_hotsheet_recon(client, org_id, tolerance=tolerance)
    flags = []
    for it in recon["items"]:
        if it.get("bucket") != "underpaid":
            continue
        expected = float(it.get("expected") or 0)
        actual = float(it.get("actual") or 0)
        shortfall = round(expected - actual, 2)
        sev = "critical" if actual <= 0 < expected else "warning"
        d = it.get("acquired_date")
        period, pm, py = "Unknown", None, None
        if d:
            try:
                py, pm, _ = [int(x) for x in str(d)[:10].split("-")]
                period = _dt.date(py, pm, 1).strftime("%B %Y")
            except Exception:
                pass
        flags.append({
            "org_id": org_id, "period": period, "period_month": pm, "period_year": py,
            "flag_type": "Hotsheet Underpayment", "source": "asset_hotsheet",
            "severity": sev, "store_address": it.get("store"),
            "imei": it.get("imei"), "mdn": it.get("mdn"),
            "amount": shortfall, "phone_model": it.get("device_model"),
            "description": (f"{it.get('promo_type') or '?'} promo: hotsheet expected {expected:.2f}, "
                            f"Carrier reimbursed {actual:.2f} (short {shortfall:.2f})"),
        })
    # ONE home for what a finding's severity means (index §53): this module graded its findings
    # `critical` / `warning` while the biggest writer of the same table graded HIGH / MEDIUM / LOW,
    # so the Flags page's colour map (keyed on the upper-case four) rendered every row here grey.
    # `stamp` keeps this module's own judgement and puts it on the one scale.
    _reg.stamp(flags)
    client.schema("commcalc").table("flags").delete() \
        .eq("org_id", org_id).eq("source", "asset_hotsheet").execute()
    for i in range(0, len(flags), 500):
        client.schema("commcalc").table("flags").insert(flags[i:i + 500]).execute()
    return len(flags)


@router.post("/sync-hotsheet-flags")
def sync_hotsheet_flags(org_id: str = ORG_ID, tolerance: float = 1.0):
    """Manually write hotsheet-underpayment flags (opt-in; not auto-run on upload)."""
    return {"flags_written": _sync_hotsheet_flags(sb(), org_id, tolerance)}


@router.get("/charges-summary")
async def get_charges_summary(org_id: str = ORG_ID, store: str = "", market: str = "", month: int = None, year: int = None, week_friday: str = ""):
    """Charge groups + Total Loss via Postgres aggregation (fast). Totals only — no row lists."""
    client = sb()
    # NO_MARKET_SENTINEL ("(no market)" bucket): the RPC's p_market does an exact SQL match, which
    # can never select NULL/blank rows. Fetch unfiltered-by-market and keep only the falsy-market
    # rows in Python instead of teaching the (already-verified-in-prod, mig 304) SQL function a new
    # NULL-handling branch — same "don't touch verified aggregate SQL for a filter-only change"
    # caution as the Friday billing trigger, just lower stakes.
    p_market, is_no_market = resolve_market_for_rpc(market)
    params = {
        "p_org_id": org_id,
        "p_store": store or None,
        "p_market": p_market,
        "p_month": month,
        "p_year": year,
        "p_week_friday": week_friday or None,
    }
    agg = client.schema("commcalc").rpc("asset_charges_summary", params).execute().data or []
    if is_no_market:
        agg = [row for row in agg if not row.get("market")]

    groups = {}
    for gk in CHARGE_GROUPS:
        groups[gk] = {"key": gk, "label": GROUP_LABELS[gk],
                      "count": 0, "owed": 0.0, "by_category": {}, "by_store": {}}

    for row in agg:
        gk = _cat_to_group(row.get("category") or "")
        if not gk:
            continue
        cnt = int(row.get("cnt") or 0)
        owed = float(row.get("owed") or 0)
        G = groups[gk]
        G["count"] += cnt
        G["owed"] += owed
        c = row.get("category") or "Unknown"
        G["by_category"].setdefault(c, {"category": c, "count": 0, "owed": 0.0})
        G["by_category"][c]["count"] += cnt
        G["by_category"][c]["owed"] += owed
        s = row.get("store") or "—"
        G["by_store"].setdefault(s, {"store": s, "market": row.get("market"), "count": 0, "owed": 0.0})
        G["by_store"][s]["count"] += cnt
        G["by_store"][s]["owed"] += owed

    for G in groups.values():
        G["owed"] = round(G["owed"], 2)
        G["by_category"] = sorted(({**v, "owed": round(v["owed"], 2)} for v in G["by_category"].values()),
                                  key=lambda x: x["owed"], reverse=True)
        G["by_store"] = sorted(({**v, "owed": round(v["owed"], 2)} for v in G["by_store"].values()),
                               key=lambda x: x["owed"], reverse=True)

    # Total Loss = denied appeals owed + RMA net loss (unreimbursed full + shortfall).
    # THE PER-ROW RMA RULE IS DEREFERENCED, NOT RESTATED (§CORE-17.3l). It used to be folded inline
    # here, so the drill-down behind the tile would have had to spell the same three branches a
    # second time — the copied-fact defect in its smallest form. `device_asset_drilldown.rma_net_loss`
    # is now its one home and returns the RAW net, so this stays ONE `round` over the raw sum and the
    # figure is byte-identical to what it has always been.
    appeals_loss = round(sum(v["owed"] for v in groups[_dd.APPEALS_GROUP]["by_category"]), 2)
    rma_loss = round(sum(_dd.rma_net_loss(row) for row in agg if _dd.is_rma_row(row)), 2)

    total_loss = {"total": round(appeals_loss + rma_loss, 2),
                  "appeals": appeals_loss, "rma": rma_loss}
    return {
        "groups": groups,
        "total_loss": total_loss,
        # The five group tiles and BOTH halves of the Total Loss headline open to the store-category
        # rows the aggregate returned. The headline TOTAL serves no panel: it is composed from the two
        # figures beside it, so no set of rows adds up to it (§CORE-17.3h).
        "drilldown": _dd.charges_drilldowns(agg, groups, total_loss, group_of=_cat_to_group),
        "filters": {"store": store or None, "market": market or None, "month": month, "year": year, "week_friday": week_friday or None},
    }


def _epay_evidence(epay):
    """Compact one-line summary of a device's ePay Payment Detail lines, grouped by
    payment type. e.g. 'ePay paid $123.45 (MI $80.00; ATU $43.45)'. Empty list → ''."""
    if not epay:
        return ""
    sums = {}
    for p in epay:
        t = p.get("type") or "—"
        sums[t] = sums.get(t, 0.0) + float(p.get("amount") or 0)
    total = round(sum(sums.values()), 2)
    parts = [f"{t} ${a:,.2f}" for t, a in sorted(sums.items(), key=lambda x: -x[1])]
    tail = "; ".join(parts[:4]) + (f"; +{len(parts) - 4} more" if len(parts) > 4 else "")
    return f"ePay paid ${total:,.2f} ({tail})"


def _appeal_reason(r, epay=None, epay_loaded=False):
    """Human-readable reason an appeal row is a loss. There is no single denial-reason
    column, so we build it from the category plus the concrete raw_row signals when present
    (notably 'PN paid to ESN', i.e. the phone number's credit was paid against a DIFFERENT
    device), and — when the ePay Payment Detail Report is loaded — the actual payments Boost
    made for this device (joined by IMEI), which is the true per-appeal evidence."""
    cat = (r.get("category") or "").strip()
    raw = r.get("raw_row") or {}
    pn_esn = (raw.get("PN paid to ESN") or "").strip() if raw.get("PN paid to ESN") else ""
    reimb_pn = (raw.get("Reimbursement on PN") or "").strip() if raw.get("Reimbursement on PN") else ""
    pn_note = ""
    if pn_esn:
        pn_note = f"phone number's credit paid to a different ESN ({pn_esn})"
        if reimb_pn:
            pn_note += f", ${reimb_pn} reimbursed there"
    base = {
        "Re-Escalation": "Re-escalation submitted to Carrier — awaiting decision",
        "Missing 1st MRC": "Missing 1st month recurring charge (1st MRC) — no Carrier payment received",
        "Failed Activation. Check Boost Payment Status": "Failed activation — check Carrier payment status",
        "Over 10 Days Missing Reimbursement (CheckElevate/Submit Appeal)":
            "Over 10 days missing reimbursement — check Elevate / submit appeal",
    }.get(cat)
    # Concrete ePay evidence (when the Payment Detail Report is loaded): what Boost actually
    # paid for this device, or that nothing was paid — the true per-appeal denial signal.
    ev = _epay_evidence(epay)
    if ev:
        epay_note = ev
    elif epay_loaded:
        epay_note = "ePay: no payment found for this device"
    else:
        epay_note = ""

    if cat.startswith("Appeal Denied"):
        reason = (f"Appeal denied — {pn_note}." if pn_note else "Appeal denied.")
        reason += f" {epay_note}." if epay_note else " See Carrier Payment Detail Report (ePay)."
        return reason
    if base:
        parts = [base]
    else:
        parts = [cat or "—"]
    if pn_note:
        parts.append(pn_note)
    if epay_note:
        parts.append(epay_note)
    return " · ".join(parts)


@router.get("/charge-rows")
async def get_charge_rows(
    group: str,
    org_id: str = ORG_ID,
    store: str = "",
    market: str = "",
    month: int = None,
    year: int = None,
    week_friday: str = "",
    limit: int = 500,
    offset: int = 0,
):
    """Per-device line items for one charge group (appeals / vip_fees / stock_balance / recon_oddity).

    Returns IMEI/ESN, store, market, device and the period date so the charge-group
    report pages can show real line items (the /charges-summary endpoint is totals-only).
    Filtered by store / market / period; period filter mirrors _in_period().
    """
    cats = CHARGE_GROUPS.get(group)
    if not cats:
        raise HTTPException(status_code=400, detail=f"Unknown charge group '{group}'")
    client = sb()

    # Pull every row in this group's categories (bounded subset, not the whole ledger),
    # honoring store/market filters in the query; period is filtered in Python below.
    # For appeals we also need raw_row to derive the denial reason.
    sel = ("id,store,market,esn_imei,phone_number,device_model,category,status,"
           "date_sold,payg_date,acquired_date,billing_friday,owed_to_vip,reimbursement,commissions,selling_price,notes")
    if group == "appeals":
        sel += ",raw_row"
    rows = []
    page = 0; PAGE = 1000
    while True:
        start = page * PAGE
        q = client.schema("commcalc").table("asset_ledger") \
            .select(sel) \
            .eq("org_id", org_id).in_("category", cats)
        if store:
            q = q.eq("store", store)
        q = _apply_market_filter(q, market)
        chunk = q.range(start, start + PAGE - 1).execute().data or []
        rows.extend(chunk)
        if len(chunk) < PAGE:
            break
        page += 1
        if page > 60:
            break

    # Period filter (same rules as the summary): PAYG > date_sold > acquired, or billing_friday for week.
    if week_friday or month is not None or year is not None:
        rows = [r for r in rows if _in_period(r, month=month, year=year, week_friday=week_friday or None)]

    # Attach the period date used for placement so the report can show it.
    for r in rows:
        r["period_date"] = _row_period_date(r)

    rows.sort(key=lambda x: float(x.get("owed_to_vip") or 0), reverse=True)

    total = len(rows)
    total_owed = round(sum(float(r.get("owed_to_vip") or 0) for r in rows), 2)
    page_rows = _attach_vip_invoices(client, org_id, rows[offset:offset + limit])

    # Appeals: derive the denial reason — joining the ePay Payment Detail Report (by IMEI)
    # for the true per-appeal evidence (what Boost actually paid) — then drop bulky raw_row.
    epay_loaded = False
    if group == "appeals":
        epay_loaded = _epay_has_data(client, org_id)
        epay_map = _epay_payments_map(client, org_id, [r.get("esn_imei") for r in page_rows])
        for r in page_rows:
            pays = epay_map.get(_norm_imei(r.get("esn_imei")), [])
            r["epay_payments"] = pays
            r["denial_reason"] = _appeal_reason(r, pays, epay_loaded)
            r.pop("raw_row", None)

    return {
        "group": group,
        "label": GROUP_LABELS.get(group, group),
        "rows": page_rows,
        "total": total,
        "total_owed": total_owed,
        "offset": offset,
        "limit": limit,
        "epay_loaded": epay_loaded,
        "filters": {"store": store or None, "market": market or None,
                    "month": month, "year": year, "week_friday": week_friday or None},
    }


def _sync_appeal_flags(client, org_id):
    """Write appeal-group asset rows into commcalc.flags (delete-first + insert, keyed on source)."""
    rows = _fetch_asset_rows(
        client, org_id, select="store,esn_imei,phone_number,device_model,category,owed_to_vip,payg_date,date_sold,acquired_date",
    )
    appeal_cats = set(CHARGE_GROUPS["appeals"])
    flags = []
    for r in rows:
        if (r.get("category") or "") not in appeal_cats:
            continue
        d = r.get("payg_date") or r.get("date_sold") or r.get("acquired_date")
        period = "Unknown"; pm = None; py = None
        if d:
            try:
                py, pm, _ = [int(x) for x in str(d)[:10].split("-")]
                period = __import__("datetime").date(py, pm, 1).strftime("%B %Y")
            except Exception:
                pass
        flags.append({
            "org_id": org_id, "period": period, "period_month": pm, "period_year": py,
            "flag_type": "Asset Appeal / Denied Payment", "source": "asset_appeal",
            "severity": "critical", "store_address": r.get("store"),
            "imei": r.get("esn_imei"), "mdn": r.get("phone_number"),
            "amount": float(r.get("owed_to_vip") or 0),
            "phone_model": r.get("device_model"),
            "description": f"Carrier {r.get('category')} — potential unpaid/denied amount",
        })

    # delete-first then plain insert (dedup pattern)
    # ONE home for what a finding's severity means (index §53): this module graded its findings
    # `critical` / `warning` while the biggest writer of the same table graded HIGH / MEDIUM / LOW,
    # so the Flags page's colour map (keyed on the upper-case four) rendered every row here grey.
    # `stamp` keeps this module's own judgement and puts it on the one scale.
    _reg.stamp(flags)
    client.schema("commcalc").table("flags").delete() \
        .eq("org_id", org_id).eq("source", "asset_appeal").execute()
    for i in range(0, len(flags), 500):
        client.schema("commcalc").table("flags").insert(flags[i:i+500]).execute()
    return len(flags)


@router.post("/sync-appeal-flags")
def sync_appeal_flags(org_id: str = ORG_ID):
    """Manual refresh: rewrite appeal flags from current asset data."""
    client = sb()
    n = _sync_appeal_flags(client, org_id)
    return {"status": "ok", "appeal_flags_written": n}


def _classify_rma(r):
    """Return (bucket, owed, reimb) for an RMA row. bucket in full/short/none."""
    try: owed = float(r.get("owed_to_vip") or 0)
    except Exception: owed = 0.0
    try: reimb = float(r.get("reimbursement") or 0)
    except Exception: reimb = 0.0
    rd = r.get("reimbursement_date")
    has_date = rd not in (None, "", "nan", "NaT", "None")
    got = reimb > 0 or has_date
    if not got:
        return "none", owed, reimb
    if reimb < owed - 0.01:
        return "short", owed, reimb
    return "full", owed, reimb


@router.get("/rma")
async def get_rma(org_id: str = ORG_ID, store: str = "", market: str = "", month: int = None, year: int = None):
    """RMA reconciliation via Postgres aggregation. Buckets from per-device rows for accuracy.
    Optional month/year narrows to devices SOLD in that period (date_sold)."""
    client = sb()

    def _sold_in_period(r):
        if month is None and year is None:
            return True
        ds = r.get("date_sold")
        if not ds:
            return False
        try:
            py, pm, _ = [int(x) for x in str(ds)[:10].split("-")]
        except Exception:
            return False
        if year is not None and int(year) != py:
            return False
        if month is not None and int(month) != pm:
            return False
        return True
    # We still need per-device classification (short vs none vs full), so fetch only RMA rows.
    rows = []
    page = 0; PAGE = 1000
    while True:
        start = page * PAGE
        q = client.schema("commcalc").table("asset_ledger") \
            .select("id,store,market,esn_imei,phone_number,device_model,category,status,date_sold,owed_to_vip,reimbursement,reimbursement_date,selling_price") \
            .eq("org_id", org_id).eq("category", "RMA")
        if store:
            q = q.eq("store", store)
        q = _apply_market_filter(q, market)
        chunk = q.range(start, start + PAGE - 1).execute().data or []
        rows.extend(chunk)
        if len(chunk) < PAGE:
            break
        page += 1
        if page > 10:
            break

    rows = [r for r in rows if _sold_in_period(r)]

    buckets = {k: {"count": 0, "owed": 0.0, "reimb": 0.0, "rows": []} for k in ("full", "short", "none")}
    for r in rows:
        b, owed, reimb = _classify_rma(r)
        r["_bucket"] = b
        r["_shortfall"] = round(owed - reimb, 2) if b in ("short", "none") else 0.0
        buckets[b]["count"] += 1
        buckets[b]["owed"] += owed
        buckets[b]["reimb"] += reimb
        buckets[b]["rows"].append(r)

    for b in buckets.values():
        b["owed"] = round(b["owed"], 2)
        b["reimb"] = round(b["reimb"], 2)
        b["rows"].sort(key=lambda x: float(x.get("owed_to_vip") or 0), reverse=True)

    net_loss = round(buckets["none"]["owed"] + (buckets["short"]["owed"] - buckets["short"]["reimb"]), 2)

    # Attach VIP invoice # + date to every device row we return (in place).
    _attach_vip_invoices(client, org_id,
                         buckets["full"]["rows"] + buckets["short"]["rows"] + buckets["none"]["rows"])

    return {
        "buckets": buckets,
        "net_loss": net_loss,
        "total_rma": len(rows),
        "filters": {"store": store or None, "market": market or None},
    }


def _sync_rma_flags(client, org_id):
    """Write RMA flags: not-reimbursed=critical, short=warning. Delete-first + insert."""
    rows = _fetch_asset_rows(
        client, org_id,
        select="store,esn_imei,phone_number,device_model,category,status,date_sold,owed_to_vip,reimbursement,reimbursement_date,payg_date,acquired_date",
    )
    flags = []
    for r in rows:
        if (r.get("category") or "") != "RMA":
            continue
        b, owed, reimb = _classify_rma(r)
        if b == "full":
            continue
        sev = "critical" if b == "none" else "warning"
        d = r.get("date_sold") or r.get("payg_date") or r.get("acquired_date")
        period = "Unknown"; pm = None; py = None
        if d:
            try:
                py, pm, _ = [int(x) for x in str(d)[:10].split("-")]
                period = __import__("datetime").date(py, pm, 1).strftime("%B %Y")
            except Exception:
                pass
        shortfall = round(owed - reimb, 2)
        desc = ("RMA not reimbursed — full amount uncredited" if b == "none"
                else f"RMA short-paid — owed {owed}, reimbursed {reimb} (short {shortfall})")
        flags.append({
            "org_id": org_id, "period": period, "period_month": pm, "period_year": py,
            "flag_type": "RMA Reimbursement Gap", "source": "asset_rma",
            "severity": sev, "store_address": r.get("store"),
            "imei": r.get("esn_imei"), "mdn": r.get("phone_number"),
            "amount": shortfall, "phone_model": r.get("device_model"),
            "description": desc,
        })

    # ONE home for what a finding's severity means (index §53): this module graded its findings
    # `critical` / `warning` while the biggest writer of the same table graded HIGH / MEDIUM / LOW,
    # so the Flags page's colour map (keyed on the upper-case four) rendered every row here grey.
    # `stamp` keeps this module's own judgement and puts it on the one scale.
    _reg.stamp(flags)
    client.schema("commcalc").table("flags").delete() \
        .eq("org_id", org_id).eq("source", "asset_rma").execute()
    for i in range(0, len(flags), 500):
        client.schema("commcalc").table("flags").insert(flags[i:i+500]).execute()
    return len(flags)


@router.post("/sync-rma-flags")
def sync_rma_flags(org_id: str = ORG_ID):
    """Manual refresh of RMA flags."""
    client = sb()
    n = _sync_rma_flags(client, org_id)
    return {"status": "ok", "rma_flags_written": n}


# ── Selling price (from sales) + undercharge flag ────────────────────────────
def _norm_imei(v):
    s = str(v or "").strip().upper()
    if s.endswith(".0"):
        s = s[:-2]
    return s


def _epay_has_data(client, org_id):
    """True iff the ePay Payment Detail Report has any rows for this org. Lets callers say
    'no payment found' (meaningful) vs stay silent (table simply not loaded)."""
    try:
        d = client.schema("commcalc").table("raw_payment_detail") \
            .select("id").eq("org_id", org_id).limit(1).execute().data or []
        return bool(d)
    except Exception:
        return False


def _epay_payments_map(client, org_id, imeis):
    """For a bounded page of asset IMEIs (asset_ledger.esn_imei), the ePay payments Boost
    made for that device, from commcalc.raw_payment_detail joined on `imei` (across ALL
    periods so the device's full payment history is captured). Returns {norm_imei: [
    {type, amount, date, period}, ...]} sorted by date. Mirrors _vip_invoice_map: queries
    raw + normalized + '.0' variants via chunked .in_() so the page stays bounded and fast."""
    keys = {_norm_imei(i) for i in imeis if i}
    if not keys:
        return {}
    candidates = set()
    for i in imeis:
        if not i:
            continue
        candidates.add(str(i).strip())   # raw
        n = _norm_imei(i)
        candidates.add(n)                # normalized
        candidates.add(n + ".0")         # in case ePay stored a trailing .0
    candidates.discard("")
    cand = list(candidates)
    out = {}
    for j in range(0, len(cand), 200):
        chunk = client.schema("commcalc").table("raw_payment_detail") \
            .select("imei,payment_type,amount,payment_date,period") \
            .eq("org_id", org_id).in_("imei", cand[j:j + 200]).execute().data or []
        for r in chunk:
            k = _norm_imei(r.get("imei"))
            if k not in keys:
                continue
            out.setdefault(k, []).append({
                "type": (r.get("payment_type") or "").strip() or "—",
                "amount": round(float(r.get("amount") or 0), 2),
                "date": (str(r.get("payment_date"))[:10] if r.get("payment_date") else None),
                "period": r.get("period"),
            })
    for k in out:
        out[k].sort(key=lambda p: (p["date"] or ""))
    return out


def _vip_invoice_map(client, org_id, imeis):
    """For a bounded page of asset IMEIs (asset_ledger.esn_imei), the VIP invoice (# + date)
    the device appears on, from commcalc.vip_invoice_devices. The asset "ESN/IMEI" column
    is what VIP stores as the device SERIAL (verified: ~99.6% of asset IMEIs match
    vip_invoice_devices.serial; the VIP `imei` column is a different identifier and matches
    almost nothing), so we join on `serial`. Keyed by normalized value. When a device is on
    more than one invoice, keeps the earliest (the original device-purchase invoice).

    Queries by raw + normalized variants via .in_() (the page is small, so this is bounded
    and fast — no full 46k-row device scan). Mirrors _imei_salesperson_map."""
    keys = {_norm_imei(i) for i in imeis if i}
    if not keys:
        return {}
    candidates = set()
    for i in imeis:
        if not i:
            continue
        candidates.add(str(i).strip())   # raw
        n = _norm_imei(i)
        candidates.add(n)                # normalized (trimmed, upper, .0 stripped)
        candidates.add(n + ".0")         # in case VIP stored the value with a trailing .0
    candidates.discard("")
    cand = list(candidates)
    out = {}  # norm_imei -> (created_on_str, invoice_number)
    for j in range(0, len(cand), 200):  # chunk .in_() to keep request URLs sane
        chunk = client.schema("commcalc").table("vip_invoice_devices") \
            .select("serial,invoice_number,created_on") \
            .eq("org_id", org_id).in_("serial", cand[j:j + 200]).execute().data or []
        for r in chunk:
            k = _norm_imei(r.get("serial"))
            if k not in keys:
                continue
            d = str(r.get("created_on") or "")
            prev = out.get(k)
            # keep the earliest invoice with a date; fall back to filling a missing date
            if prev is None or (d and (not prev[0] or d < prev[0])):
                out[k] = (d, r.get("invoice_number"))
    return {
        k: {"vip_invoice_number": v[1], "vip_invoice_date": (v[0][:10] if v[0] else None)}
        for k, v in out.items()
    }


def _attach_vip_invoices(client, org_id, rows):
    """Decorate asset rows in place with vip_invoice_number / vip_invoice_date (None if no
    matching VIP invoice). `rows` must carry esn_imei. Safe on empty / no-overlap."""
    if not rows:
        return rows
    vip_map = _vip_invoice_map(client, org_id, [r.get("esn_imei") for r in rows])
    for r in rows:
        v = vip_map.get(_norm_imei(r.get("esn_imei")))
        r["vip_invoice_number"] = v["vip_invoice_number"] if v else None
        r["vip_invoice_date"] = v["vip_invoice_date"] if v else None
    return rows


def _backfill_selling_price(client, org_id):
    """Set asset_ledger.selling_price from raw_sales (device-line Ext Price by IMEI),
    via the Postgres RPC (one UPDATE...FROM join — fast). Returns rows updated."""
    res = client.schema("commcalc").rpc(
        "backfill_asset_selling_price", {"p_org_id": org_id}).execute()
    return res.data if isinstance(res.data, int) else (res.data or 0)


def _imei_salesperson_map(client, org_id, imeis):
    """For the (few) flagged IMEIs, the rep on the priciest matching sales line."""
    want = {_norm_imei(i) for i in imeis if i}
    if not want:
        return {}
    out = {}  # imei_key -> (price, salesperson)
    page = 0
    PAGE = 1000
    while True:
        start = page * PAGE
        chunk = client.schema("commcalc").table("raw_sales") \
            .select("serial_1,ext_price,salesperson,voided,trans_type") \
            .eq("org_id", org_id).range(start, start + PAGE - 1).execute().data or []
        for r in chunk:
            if str(r.get("voided") or "").upper() == "YES" or str(r.get("trans_type") or "") == "Return":
                continue
            k = _norm_imei(r.get("serial_1"))
            if k not in want:
                continue
            try:
                p = float(r.get("ext_price") or 0)
            except Exception:
                p = 0.0
            if k not in out or p > out[k][0]:
                out[k] = (p, r.get("salesperson"))
        if len(chunk) < PAGE:
            break
        page += 1
        if page > 200:
            break
    return {k: v[1] for k, v in out.items()}


def _sync_undercharge_flags(client, org_id):
    """Flag sold devices where cost (owed_to_vip) > reimbursement + selling_price.
    Only devices that were actually sold (have a selling_price match). Delete-first + insert."""
    rows = _fetch_asset_rows(
        client, org_id,
        select="store,esn_imei,phone_number,device_model,category,status,date_sold,"
               "owed_to_vip,reimbursement,selling_price,payg_date,acquired_date",
    )
    candidates = []
    for r in rows:
        if not r.get("esn_imei"):
            continue
        sp = r.get("selling_price")
        if sp is None:  # no matching sale → can't judge the charge
            continue
        try:
            cost = float(r.get("owed_to_vip") or 0)
            reimb = float(r.get("reimbursement") or 0)
            sell = float(sp or 0)
        except Exception:
            continue
        if cost <= 0:
            continue
        gap = round(cost - reimb - sell, 2)
        if gap > 0.01:  # undercharge / uncovered cost
            r["_gap"] = gap
            r["_cost"] = cost
            r["_reimb"] = reimb
            r["_sell"] = sell
            candidates.append(r)

    sp_map = _imei_salesperson_map(client, org_id, [r["esn_imei"] for r in candidates])

    flags = []
    for r in candidates:
        gap = r["_gap"]
        d = r.get("date_sold") or r.get("payg_date") or r.get("acquired_date")
        period = "Unknown"; pm = None; py = None
        if d:
            try:
                py, pm, _ = [int(x) for x in str(d)[:10].split("-")]
                period = __import__("datetime").date(py, pm, 1).strftime("%B %Y")
            except Exception:
                pass
        sev = "critical" if gap >= 100 else "warning"
        rep = sp_map.get(_norm_imei(r.get("esn_imei")))
        flags.append({
            "org_id": org_id, "period": period, "period_month": pm, "period_year": py,
            "flag_type": "Device Undercharge", "source": "asset_undercharge",
            "severity": sev, "store_address": r.get("store"),
            "epay_salesperson": rep,
            "imei": r.get("esn_imei"), "mdn": r.get("phone_number"),
            "amount": gap, "phone_model": r.get("device_model"),
            "description": (f"Cost {r['_cost']:.2f} > reimbursement {r['_reimb']:.2f} + "
                            f"selling price {r['_sell']:.2f} — uncovered {gap:.2f}"),
            "coaching_note": (f"This device cost {r['_cost']:.2f}. After reimbursement "
                              f"({r['_reimb']:.2f}) and the customer price ({r['_sell']:.2f}), "
                              f"{gap:.2f} of the cost was not recovered. Coach "
                              f"{rep or 'the rep'} to charge enough to cover device cost less "
                              f"reimbursement."),
        })

    # ONE home for what a finding's severity means (index §53): this module graded its findings
    # `critical` / `warning` while the biggest writer of the same table graded HIGH / MEDIUM / LOW,
    # so the Flags page's colour map (keyed on the upper-case four) rendered every row here grey.
    # `stamp` keeps this module's own judgement and puts it on the one scale.
    _reg.stamp(flags)
    client.schema("commcalc").table("flags").delete() \
        .eq("org_id", org_id).eq("source", "asset_undercharge").execute()
    for i in range(0, len(flags), 500):
        client.schema("commcalc").table("flags").insert(flags[i:i+500]).execute()
    return len(flags)


@router.post("/backfill-selling-price")
def backfill_selling_price(org_id: str = ORG_ID):
    """Manual refresh: re-pull selling prices from sales, then re-sync undercharge flags.
    Run after uploading new sales data without re-uploading the asset file."""
    client = sb()
    updated = _backfill_selling_price(client, org_id)
    flags = _sync_undercharge_flags(client, org_id)
    return {"status": "ok", "rows_priced": updated, "undercharge_flags_written": flags}


@router.post("/sync-undercharge-flags")
def sync_undercharge_flags(org_id: str = ORG_ID):
    """Manual refresh of undercharge flags from current selling_price values."""
    client = sb()
    n = _sync_undercharge_flags(client, org_id)
    return {"status": "ok", "undercharge_flags_written": n}


@router.get("/ledger")
def get_asset_ledger(
    org_id: str = ORG_ID,
    status: str = "",
    category: str = "",
    search: str = "",
    limit: int = 200,
    offset: int = 0,
):
    """Paginated ledger with optional filters."""
    client = sb()
    q = client.schema("commcalc").table("asset_ledger") \
        .select("id,esn_imei,phone_number,contract_type,category,status,date_sold,sfid,owed_to_vip,on_inventory,reimbursement,commissions,total_owed,total_reimbursed,selling_price,store,market,notes") \
        .eq("org_id", org_id)

    if status:
        q = q.eq("status", status)
    if category:
        q = q.eq("category", category)
    if search:
        q = q.ilike("esn_imei", f"%{search}%")

    q = q.order("date_sold", desc=True).range(offset, offset + limit - 1)
    resp = q.execute()
    return {"rows": resp.data or [], "offset": offset, "limit": limit}


# ── Marketplace Purchases (VidaPay "MA - Marketplace Handset Fulfillment Orders") ──────────────
# OWNER REQUEST 2026-07-15: "similar to the asset landing which shows the purchases" — a purchases/
# landing-style view over the report mod-commission's report-pull engine now ingests
# (backend/app/modules/commcalc/report_pull.py) into commcalc.raw_ma_fulfillment (mig 083). This
# module reads it ONLY via the purpose-named read view commcalc.raw_ma_marketplace_orders
# (migration 207, mod-commission-owned) — never the raw table directly, so a future column/shape
# change to raw_ma_fulfillment has one seam to fix. Org-scoped throughout. No migration needed here
# (band 300-399 untouched) — this is a read-only report over an existing view.
_MP_VIEW = "raw_ma_marketplace_orders"
_MP_COLS = ("id,date_ordered,date_filled,date_shipped,order_number,order_status,order_type,"
            "tspid,business_name,business_address,city,state,zip,product_name,"
            "number_ordered,price,tracking_number")


def _mp_fetch_rows(client, org_id: str, cols: str, date_from: str = "", date_to: str = "",
                    status: str = "", order_type: str = ""):
    """Paginated, org-scoped fetch from the marketplace-orders view. SQL-level filters for the
    real columns (date range on date_ordered, order_status, order_type exact match — all three are
    picked from values this same view returns via the filter-options endpoint below, so an exact
    match always hits). `business` is deliberately NOT filtered here — it's resolved through
    _canon_store/_store_canon_map in Python by the caller, because the raw business_address text
    can vary in spelling across rows for what is really the same store (same precedent as
    _backfill_market's own resolution), so filtering by canonical name has to happen after that
    resolution, not as a raw-text SQL match.
    Returns None (not []) when the view/table doesn't exist yet (migration 207 not run, or the
    VidaPay report pull has never populated it for this org) — callers turn that into
    `available: false` instead of a 500, and the frontend shows a "run the VidaPay pull" note."""
    rows, page, PAGE = [], 0, 1000
    while True:
        start = page * PAGE
        q = client.schema("commcalc").table(_MP_VIEW).select(cols).eq("org_id", org_id)
        if date_from:
            q = q.gte("date_ordered", date_from)
        if date_to:
            q = q.lte("date_ordered", date_to)
        if status:
            q = q.eq("order_status", status)
        if order_type:
            q = q.eq("order_type", order_type)
        try:
            chunk = q.range(start, start + PAGE - 1).execute().data or []
        except Exception as e:
            if _is_missing_schema_error(e):
                return None
            raise
        rows.extend(chunk)
        if len(chunk) < PAGE:
            break
        page += 1
        if page > 100:
            break
    return rows


def _mp_num(v):
    try:
        return float(v or 0)
    except Exception:
        return 0.0


@router.get("/marketplace-purchases")
def get_marketplace_purchases(org_id: str = ORG_ID, date_from: str = "", date_to: str = "",
                                     business: str = "", status: str = "", order_type: str = ""):
    """Marketplace/handset-fulfillment purchase orders — the VidaPay 'MA - Marketplace Handset
    Fulfillment Orders' report, pulled by the commission report-pull engine and read here via the
    org-scoped view commcalc.raw_ma_marketplace_orders (mig 207). Asset-landing-style: per-order
    rows (date ordered/filled/shipped, order #, status, order type, product, qty, price, tracking
    #, business/store), filterable by date range / business / status / order type. Degrades to
    `available: false` (empty rows, no error) if the view isn't there yet — pre-mig-207, or the
    report pull has never run for this org — instead of a 500, per contract §5 (a missing
    migration must never break an unrelated page)."""
    client = sb()
    raw_rows = _mp_fetch_rows(client, org_id, _MP_COLS, date_from, date_to, status, order_type)
    if raw_rows is None:
        return {"available": False, "rows": [], "count": 0,
                "totals": {"orders": 0, "qty": 0.0, "price": 0.0}, "by_status": {},
                "note": "No marketplace orders yet — run the VidaPay report pull to populate this view."}

    addr_map = _store_canon_map(client, org_id)
    rows = []
    by_status: dict = {}
    total_qty = 0.0
    total_price = 0.0
    for r in raw_rows:
        biz_addr = r.get("business_address") or ""
        canon = _canon_store(biz_addr, addr_map) if biz_addr else (r.get("business_name") or "")
        if business and canon != business:
            continue
        qty = _mp_num(r.get("number_ordered"))
        price = _mp_num(r.get("price"))
        total_qty += qty
        total_price += price
        st = r.get("order_status") or "(unknown)"
        b = by_status.setdefault(st, {"count": 0, "qty": 0.0, "price": 0.0})
        b["count"] += 1
        b["qty"] += qty
        b["price"] += price
        rows.append({**r, "store": canon})

    rows.sort(key=lambda x: (x.get("date_ordered") or ""), reverse=True)
    for _st, b in by_status.items():
        b["qty"] = round(b["qty"], 2)
        b["price"] = round(b["price"], 2)

    return {"available": True, "rows": rows, "count": len(rows),
            "totals": {"orders": len(rows), "qty": round(total_qty, 2), "price": round(total_price, 2)},
            "by_status": by_status}


@router.get("/marketplace-purchases/filter-options")
def get_marketplace_purchases_filter_options(org_id: str = ORG_ID):
    """Distinct businesses (canonicalized through store_mapping)/statuses/order-types for the page's
    picker filters (RULE THREE — dropdown over existing values, never free text). Degrades to
    `available: false` (empty lists) if the view doesn't exist yet."""
    client = sb()
    raw_rows = _mp_fetch_rows(client, org_id, "business_name,business_address,order_status,order_type")
    if raw_rows is None:
        return {"available": False, "businesses": [], "statuses": [], "order_types": []}

    addr_map = _store_canon_map(client, org_id)
    businesses, statuses, order_types = set(), set(), set()
    for r in raw_rows:
        biz_addr = r.get("business_address") or ""
        canon = _canon_store(biz_addr, addr_map) if biz_addr else (r.get("business_name") or "")
        if canon:
            businesses.add(canon)
        if r.get("order_status"):
            statuses.add(r["order_status"])
        if r.get("order_type"):
            order_types.add(r["order_type"])
    return {"available": True, "businesses": sorted(businesses),
            "statuses": sorted(statuses), "order_types": sorted(order_types)}


# ── Purchase Orders (asset-11, mig 301) — proposed PO / receiving / sold-tally / aging ────────────
# Own file (purchase_orders.py, same package) so this router.py diff stays a 2-line mount; every PO
# endpoint lands under the SAME /api/v1/asset prefix main.py already registers — no main.py change.
from app.modules.asset.purchase_orders import router as _po_router  # noqa: E402
router.include_router(_po_router)

# ── settings-audit (2026-07-26) — admin-attention providers (no router; import-time registration
# only, mirrors the include above). See attention.py's module docstring for what each check does
# and why it's not a duplicate of the centrally-derived checks in core/import_health.py.
from app.modules.asset import attention as _asset_attention  # noqa: F401,E402

# ── On-Inventory 3-Way Rebate Recon (2026-07-28, OWNER DIRECTIVE, mig 310) — own file (same
# precedent as purchase_orders.py above) so this router.py diff stays a 2-line mount; every endpoint
# lands under the SAME /api/v1/asset prefix. Self-registers its own admin-attention provider at
# import time — see oninv_recon.py's module docstring for why that's not done via attention.py.
from app.modules.asset.oninv_recon import router as _oninv_recon_router  # noqa: E402
router.include_router(_oninv_recon_router)

# ── Upcoming Invoice Payment Due (2026-08-05, OWNER DIRECTIVE) — own file (same precedent as
# purchase_orders.py/oninv_recon.py) so this router.py diff stays a 2-line mount; every endpoint
# lands under the SAME /api/v1/asset prefix. See invoice_due.py's module docstring for the
# Phase-1 feasibility finding (the named "handset ordering report" cannot source this; built
# instead against vip_invoices/vip_invoice_devices + asset_ledger + raw_payment_detail).
from app.modules.asset.invoice_due import router as _invoice_due_router  # noqa: E402
router.include_router(_invoice_due_router)


