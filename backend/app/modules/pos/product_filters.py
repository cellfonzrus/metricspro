"""THE ONE product-filter implementation behind `GET /pos/products` (owner 2026-09-24: "create product
filters on the pos page").

Both POS screens that list products — the register's product picker (`pos/sales/page.tsx`) and the
catalog (`pos/products/page.tsx`) — filter through the SAME endpoint, and the endpoint filters through
THIS module. Before it, the handler carried its own `department_id` / `system_category` / search chain
and the special-order catalog carried a second copy of the search clause; both now dereference
`search_clause` / `apply`, and `harness_pos_product_filters_lock.py` fails the build if a caller grows
its own filter chain back.

Rules:
  * Every read is org-scoped (`.eq("org_id", …)` first, before any filter).
  * An absent / blank parameter adds NO filter, so a call with none of the new params builds the exact
    query the handler built before (proved in `harness_pos_product_filters.py` §A).
  * Filters are applied SERVER-side, so they work past the 500-row list cap.
  * No carrier, tenant, POS or brand word: the values are the org's own departments, categories,
    system categories (mig 745) and free-text manufacturers; `inventory_type` / serial `status` are
    the schema's own CHECK values (mig 724 / 725).
  * A TYPED NUMBER IS A PRODUCT CODE (§POS-24). The search used to read `short_name`, `full_name`
    and `upc` only, so the number the catalog prints on every product was the one thing no till could
    search by: typing `1212` returned SIM cards carrying those digits inside their ICCID-bearing name
    and never the product coded 1212. `code_digits` / `code_terms` / `rank` are the one answer to
    "did the cashier type a code, which products does it name, and in what order does a till see
    them" — pure, so `harness_pos_product_search_code.py` proves them without a database.
"""
from app.modules.pos.catalog_suggest import _page

# The equality filters, in the order they are applied. The first two predate this module (the
# handler's own params); the rest are new. ONE tuple so the handler, the harness and the index agree.
EQ_FILTERS = ("department_id", "category_id", "system_category", "manufacturer", "inventory_type")

# pos.products.inventory_type CHECK (mig 724) — the schema's two values, not a vendor vocabulary.
INVENTORY_TYPES = ("standard", "serial")

LIST_CAP = 500          # the list cap the handler always had
_ID_CHUNK = 150         # ids per `in.(…)` so the request URL stays well under proxy limits


# How many digits a typed number may carry and still be read as a catalog code. Past this it is a
# barcode (a UPC, an ICCID, an IMEI), which keeps matching `upc` and the name as it always did.
CODE_SEARCH_MAX_DIGITS = 9
_ASCII_DIGITS = "0123456789"


def code_digits(search) -> str:
    """The digits a search names a PRODUCT CODE with, or `""` when it names none.

    A code is the whole search and nothing else: `1212` is a code, `SIM 1212` is words. A leading
    zero is refused because no row stores one — reading `0121` as 121 would answer a question the
    cashier did not ask. Non-ASCII digits are refused although Python's `isdigit()` accepts them:
    they cannot go into a PostgREST filter."""
    s = (search or "").strip()
    if not s or len(s) > CODE_SEARCH_MAX_DIGITS:
        return ""
    if any(ch not in _ASCII_DIGITS for ch in s):
        return ""
    if s[0] == "0":
        return ""
    return s


def code_terms(search) -> tuple:
    """The PostgREST `or=` terms matching a product whose code IS the typed number or BEGINS with
    it, exact first. `121` names 121, then 1210-1219, then 12100-12199, and so on — a cashier
    halfway through typing a code should be narrowing towards it, not reading SIM names."""
    d = code_digits(search)
    if not d:
        return ()
    value, width = int(d), len(d)
    terms = [f"product_code.eq.{value}"]
    for extra in range(1, CODE_SEARCH_MAX_DIGITS - width + 1):
        low = value * (10 ** extra)
        terms.append(f"and(product_code.gte.{low},product_code.lte.{low + 10 ** extra - 1})")
    return tuple(terms)


def search_clause(search):
    """The PostgREST `or=` clause the product search matches on: name, full name, UPC — and, when the
    search is a plain number, the product code (§POS-24). None for a blank search. `%` and `,` are
    stripped from the text terms — they would break out of the ilike / or grammar."""
    if not (search or "").strip():
        return None
    s = search.strip().replace("%", "").replace(",", " ")
    terms = [f"short_name.ilike.%{s}%", f"full_name.ilike.%{s}%", f"upc.ilike.%{s}%"]
    terms.extend(code_terms(search))
    return ",".join(terms)


def rank(rows, search) -> list:
    """The order a till should see search results in: the product whose code IS the typed number
    first, then the products whose code begins with it (lowest code first — the shortest completion
    of what was typed), then every other row in the order it arrived.

    Without this the list stays in `product_code desc` order, which buries a low-numbered exact match
    under every high-numbered name match: code 1212 sat below 62 SIM cards in the house catalog."""
    d = code_digits(search)
    if not d:
        return list(rows)
    exact, begins, rest = [], [], []
    for r in rows:
        code = r.get("product_code")
        text = "" if code is None else str(code)
        (exact if text == d else begins if text.startswith(d) else rest).append(r)
    begins.sort(key=lambda r: int(r.get("product_code") or 0))
    return exact + begins + rest


def clean(**params) -> dict:
    """The filters actually in force: a blank value means "any" and is dropped. Values are passed
    through un-stripped (a manufacturer is free text and must match exactly as stored)."""
    out = {}
    for k in EQ_FILTERS:
        v = params.get(k)
        if v is not None and str(v).strip():
            out[k] = v
    return out


def apply(q, filters: dict, search: str = ""):
    """Narrow an ALREADY org-scoped products query by the equality filters, then the search.
    THE one place a products query is filtered."""
    for k in EQ_FILTERS:
        if k in filters:
            q = q.eq(k, filters[k])
    clause = search_clause(search)
    if clause:
        q = q.or_(clause)
    return q


def in_stock_product_ids(client, org_id: str, store_code: str = "") -> set:
    """Products with at least one unit ON HAND: a serial unit whose status is `in_stock`, or a
    standard-stock row with `qty_on_hand > 0` — at `store_code` when given, else at any store.
    Org-scoped paged reads through catalog_suggest._page (the one paged reader)."""
    def narrow(extra):
        def w(q):
            q = extra(q)
            if store_code:
                q = q.eq("store_code", store_code)
            return q.order("id")
        return w

    serial = _page(client, "pos", "inventory_serial", "product_id", org_id, cap=200000,
                   where=narrow(lambda q: q.eq("status", "in_stock")))
    standard = _page(client, "pos", "inventory_standard", "product_id", org_id, cap=200000,
                     where=narrow(lambda q: q.gt("qty_on_hand", 0)))
    return {r.get("product_id") for r in serial + standard if r.get("product_id")}


def list_rows(client, org_id: str, *, search: str = "", active_only: bool = True,
              filters: dict | None = None, in_stock: bool = False, store_code: str = "") -> list:
    """The product rows `GET /pos/products` answers, newest product first, capped at LIST_CAP.

    Without `in_stock` this is ONE query — the handler's original chain plus any equality filters.
    With it, the on-hand product ids are read first and the same filtered query runs per id chunk;
    the chunks are merged back into one newest-first list under the same cap.

    When the search is a plain number the rows come back ranked by `rank` (§POS-24), and the promise
    is absolute: IF A PRODUCT WITH THAT CODE EXISTS IN THIS COMPANY, A SEARCH FOR THAT NUMBER
    RETURNS IT. The `product_code desc` order plus `LIST_CAP` could otherwise crowd a low-numbered
    exact match out of the page entirely, so when the capped page does not already hold it, it is
    read on its own — one extra request only in the case that would otherwise be wrong."""
    filters = filters or {}

    def base():
        q = client.schema("pos").table("products").select("*").eq("org_id", org_id)
        if active_only:
            q = q.eq("is_active", True)
        return apply(q, filters, search)

    def with_the_named_code(rows):
        """`rows`, ranked, with the exactly-coded product in front of them even when the capped page
        did not reach it. The extra read carries the SAME equality filters (a department filter must
        still exclude it) and no search clause."""
        rows = rank(rows, search)
        d = code_digits(search)
        if not d or any(str(r.get("product_code")) == d for r in rows):
            return rows
        q = client.schema("pos").table("products").select("*").eq("org_id", org_id)
        if active_only:
            q = q.eq("is_active", True)
        found = apply(q, filters, "").eq("product_code", int(d)).limit(1).execute().data or []
        return found + rows

    if not in_stock:
        rows = base().order("product_code", desc=True).limit(LIST_CAP).execute().data or []
        return with_the_named_code(rows)[:LIST_CAP]

    ids = sorted(in_stock_product_ids(client, org_id, store_code))
    rows, seen = [], set()
    for i in range(0, len(ids), _ID_CHUNK):
        for r in (base().in_("id", ids[i:i + _ID_CHUNK]).order("product_code", desc=True)
                  .limit(LIST_CAP).execute().data or []):
            if r.get("id") not in seen:
                seen.add(r.get("id"))
                rows.append(r)
    # product_code is an identity column (never NULL), so a plain numeric sort reproduces the single
    # query's `order=product_code.desc` across the merged chunks.
    rows.sort(key=lambda r: int(r.get("product_code") or 0), reverse=True)
    # An in-stock search is bounded by what is ON HAND: a product with the typed code but no units is
    # deliberately NOT rescued here, or the filter would be a lie.
    return rank(rows, search)[:LIST_CAP]


def manufacturers(client, org_id: str, active_only: bool = True) -> list:
    """The org's distinct non-blank manufacturers on its products, A→Z ignoring case — the option
    list for the Manufacturer filter. Values are returned exactly as stored so the filter's equality
    match finds them."""
    def w(q):
        if active_only:
            q = q.eq("is_active", True)
        return q.order("id")

    rows = _page(client, "pos", "products", "manufacturer", org_id, cap=200000, where=w)
    names = {r.get("manufacturer") for r in rows if (r.get("manufacturer") or "").strip()}
    return sorted(names, key=lambda s: (s.strip().lower(), s))
