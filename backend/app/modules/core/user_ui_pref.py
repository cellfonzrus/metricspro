"""── A PER-USER UI PREFERENCE — ONE home (owner 2026-11-29, index §CORE-56) ──────────────────────

OWNER 2026-11-29, of the tiled landing page: *"a checkbox against each module on the left will
either display that tile or hide that tile to reduce clutter"*. A checkbox that forgets itself the
moment you reload is not a preference, so the choice has to be STORED — and stored per PERSON, not
per tenant: two admins of the same company clutter differently.

WHAT THIS FILE IS. The one answer to "what has this user chosen about how their app looks", for
every such choice this platform will ever have. Today there is one key, `landing`, carrying the
module tiles the user turned off and whether their left module bar is pinned open. A second UI
preference is a new key in `ALLOWED_KEYS` and a new normalizer beside `_norm_landing` — never a new
table, a new endpoint or a column on `app_users`. That is the whole reason this is generic.

WHY AN ALLOW-LIST RATHER THAN A FREE JSONB BAG. A per-user key/value store that accepts any key is a
place to put anything, and within a release it holds facts that belong in a declaration — which is
the drift CLAUDE.md's "one fact, one home" rule exists to stop. `normalize()` therefore DROPS every
key it does not declare, so a row can only ever hold what this file says a preference is.

WHO IT IS FOR. The user id is the one the REQUEST'S OWN TOKEN resolved to — never a parameter, on
any route. There is deliberately no shape in this module that could read or write another person's
row: `read_pref` / `write_pref` take the caller's resolved ids and nothing else. The org is carried
too, so a login that belongs to two tenants keeps a separate choice in each — which is right,
because the modules themselves differ per tenant.

DEGRADING. Every read is best-effort: a missing table (migration 1139 not yet applied), a network
blip or a malformed row answers with the DEFAULT, which is today's behaviour — every tile shown,
menu pinned open. A landing page is never blank because a preference could not be read. A failed
WRITE is reported honestly to the caller instead (the surface says the choice applies to this visit
only); it is never swallowed into a silent success, which is the §19.41 class.

PURE half proven DB-free in `backend/harness_user_ui_pref.py`; the real route over the real app in
`backend/tests/integration/test_ui_pref_endpoint.py` (both tenants, both users).
"""

SCHEMA = "core"
TABLE = "user_ui_pref"

#: Every preference key this platform declares. An unknown key is refused, not stored.
ALLOWED_KEYS = ("landing",)

#: How many modules one user may have turned off, and the longest module name stored.
MAX_HIDDEN = 500
MAX_NAME = 120

#: The default every viewer gets until they choose otherwise — and what a failed read becomes.
#: MIRROR OF `frontend/src/lib/landing-tiles.LANDING_PREF_DEFAULT`; the two are held byte-equal by
#: `backend/harness_landing_tiles_lock.py`, because the client normalizes only to degrade a read it
#: could not make and the server is the authority.
DEFAULTS = {
    "landing": {"hidden_modules": [], "sidebar_pinned": True},
}


def is_allowed_key(key) -> bool:
    """Is this a preference this platform declares?"""
    return isinstance(key, str) and key.strip() in ALLOWED_KEYS


def default_for(key) -> dict:
    """The declared default for a key — a fresh copy, so a caller cannot mutate the declaration."""
    d = DEFAULTS.get((key or "").strip())
    if d is None:
        return {}
    return _copy(d)


def _copy(value):
    if isinstance(value, dict):
        return {k: _copy(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_copy(v) for v in value]
    return value


def _norm_landing(raw) -> dict:
    """The `landing` preference: the module tiles this user turned off, and their sidebar pin.

    Shape errors degrade to the default rather than to a blank landing — a corrupt row must not be
    able to hide a person's whole app. Idempotent, and bounded so a tampered row cannot make a
    page do unbounded work."""
    src = raw if isinstance(raw, dict) else {}
    hidden, seen = [], set()
    listed = src.get("hidden_modules")
    if isinstance(listed, list):
        for v in listed:
            if not isinstance(v, str):
                continue
            name = v.strip()
            if not name or len(name) > MAX_NAME or name in seen:
                continue
            seen.add(name)
            hidden.append(name)
            if len(hidden) >= MAX_HIDDEN:
                break
    # Anything that is not a real `False` means pinned: a missing row, an older client and a
    # tampered value all land on today's behaviour (the menu open).
    pinned = False if src.get("sidebar_pinned") is False else True
    return {"hidden_modules": hidden, "sidebar_pinned": pinned}


_NORMALIZERS = {"landing": _norm_landing}


def normalize(key, raw) -> dict:
    """Coerce anything at all into the declared shape of `key`. An undeclared key normalizes to {}
    — it is refused upstream, and this makes that refusal impossible to bypass by storing first."""
    fn = _NORMALIZERS.get((key or "").strip())
    if fn is None:
        return {}
    return fn(raw)


# ── the store ────────────────────────────────────────────────────────────────────────────────────
def read_pref(client, org_id, user_id, key) -> dict:
    """This user's stored preference, normalized. BEST-EFFORT: anything at all going wrong — the
    table absent (mig 1139 unapplied), a network failure, a malformed row — answers with the
    declared default, which is today's behaviour. Returns {"value", "stored"}: `stored` is False
    when nothing was read, so a surface can say so rather than imply a saved choice."""
    if not is_allowed_key(key):
        return {"value": {}, "stored": False}
    key = key.strip()
    try:
        rows = (client.schema(SCHEMA).table(TABLE).select("value")
                .eq("org_id", org_id).eq("user_id", user_id).eq("pref_key", key)
                .limit(1).execute().data) or []
    except Exception:
        return {"value": default_for(key), "stored": False}
    if not rows:
        return {"value": default_for(key), "stored": False}
    return {"value": normalize(key, rows[0].get("value")), "stored": True}


def write_pref(client, org_id, user_id, key, raw) -> dict:
    """Store this user's preference for `key`, normalized first. Raises whatever the client raises:
    a write that did not happen is never reported as one (§19.41). Returns the stored value."""
    if not is_allowed_key(key):
        raise ValueError("unknown preference key")
    key = key.strip()
    value = normalize(key, raw)
    (client.schema(SCHEMA).table(TABLE)
     .upsert({"org_id": org_id, "user_id": user_id, "pref_key": key, "value": value},
             on_conflict="org_id,user_id,pref_key")
     .execute())
    return value
