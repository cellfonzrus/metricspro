"""THE ONE PLACE A RETENTION SHARE BECOMES A COUNT OF CUSTOMERS (index §COMMCALC-146).

PURE. Rows in, rows out. No DB handle, no clock, no network.

THE DEFECT THIS MODULE EXISTS TO MAKE IMPOSSIBLE, and it has already happened by hand in this
project's own analysis. The carrier states retention as a SHARE of each activation month, rounded to
four decimals; the contract's rule is a COUNT of customer accounts. 48 activations x 0.7083 is
33.9984, where the true count is 34. One working sheet rounded and another truncated, and the
truncating one reported a location as 'cannot be reached in time' against a gap of four lines it
actually held — an unreachable-looking answer manufactured out of the carrier's own rounding.

So: ONE conversion, `count_at`, and every caller dereferences it. The ratio and the funnel depth must
be read off the same integers or they will disagree, and two paths answering one question is the
duplicate defect the house rules forbid. `harness_mr_retention_feed.py` fails the build if a second
rounding of a share appears anywhere.

A COUNT OF PEOPLE IS AN INTEGER, which is why rounding is correct here rather than merely kinder:
0.7083 is the carrier's rendering of 34/48, and recovering 34 is recovering what it said, not
improving on it.

WHAT IS ABSENT IS ABSENT. A month whose seventh replenishment has not happened yet carries no 7MR
share, and that is NOT a month of zero retention. It returns None, and `measure` counts it as
nothing reached rather than as a measured nothing — the difference between 'not yet' and 'none' is
the whole reason the maturity trap caught this analysis twice.

RULE TWO: no carrier, tenant or product name appears here. The columns, the replenishment numbers and
the accounts are all data.
"""

#: The band a share may sit in. Outside it, the column was read as a percentage (70.83) rather than a
#: fraction (0.7083), and multiplying would report a location at seventy times its size. Refused
#: rather than clamped: a clamp would turn a mis-mapped column into a plausible-looking figure.
SHARE_FLOOR = 0.0
SHARE_CEILING = 1.0


class MixedOrgs(Exception):
    """Rows from more than one organization, with none named. Never resolved by picking the first."""


#: The depths the landing table (mig 1187) keeps a column for. The NAME is derived from the depth by
#: `share_column`, so a depth appears in exactly one place — adding a column for a carrier that
#: reports further out is one entry here, not a rename hunt.
STORED_DEPTHS = tuple(range(2, 13))


def share_column(replenishments):
    """The landing table's column for a depth. THE one spelling; nothing else names these columns."""
    return "mr_%02d" % int(replenishments)


def shares_from_row(row):
    """The stored per-depth columns read back as {depth: share}.

    A NULL column is ABSENT from the result, never 0.0 — a month that has not reached a depth has
    not churned at it, and conflating the two is the maturity trap that read this account's newest
    cohorts as collapse.
    """
    out = {}
    for depth in STORED_DEPTHS:
        value = (row or {}).get(share_column(depth))
        if value is not None:
            out[depth] = float(value)
    return out


def activations(row):
    """The month's activation count. Already a count in the file — never multiplied by anything."""
    return int((row or {}).get("total_activations") or 0)


def _share(row, replenishments):
    """The share for a depth, from either shape a row arrives in.

    A row read back from the landing table carries a column per depth; a row handed in by a test or
    by a future feed carries an `mr_shares` mapping. BOTH resolve here, so there is still one
    conversion and one absence rule rather than one per shape.
    """
    shares = (row or {}).get("mr_shares")
    if shares:
        for key in (replenishments, str(replenishments)):
            if key in shares and shares[key] is not None:
                return float(shares[key])
        return None
    value = (row or {}).get(share_column(replenishments))
    return None if value is None else float(value)


def count_at(row, replenishments):
    """HOW MANY OF THIS MONTH'S ACTIVATIONS REACHED `replenishments` — the one conversion.

    Returns None when the file carries no share for that depth, because a depth the month has not
    reached yet is not a depth it failed to reach.
    """
    share = _share(row, replenishments)
    if share is None:
        return None
    if share < SHARE_FLOOR or share > SHARE_CEILING:
        raise ValueError(
            f"a retention share of {share} is not a fraction between {SHARE_FLOOR} and "
            f"{SHARE_CEILING}; the column was probably read as a percentage, and multiplying it "
            "would report this location at many times its real size")
    total = activations(row)
    # round(), not int() and not floor(). See the module docstring: this is THE line the defect was.
    return min(total, int(round(total * share)))


def funnel_depths(required):
    """EVERY DEPTH A FUNNEL CAN DRAW ON, given the depths a tenant's policies REQUIRE. PURE.

    ★ THE DEFECT THIS EXISTS TO FIX, FOUND 2027-01-01 WHILE WIRING SCREEN 5 AND LIVE IN SCREEN 4.
    A planner asks "how many lines are ONE payment short, two short, three short", and each of those
    pools is the difference between two of the file's own columns. A caller that carries only the
    REQUIRED depth has no shallower column to subtract, so every pool is absent, every gap is
    unreachable, and the surface says "this band cannot be reached from here" for a location holding
    hundreds of lines one payment away. It is the worst shape of wrong answer: a confident sentence,
    with no error, that tells someone not to bother.

    ★ ONE HOME, BECAUSE THREE SURFACES ASK IT. The required depths come from the tenant's declared
    policies; the shallower ones are a property of the FEED and are `STORED_DEPTHS`, so they are read
    from there and never spelled again. A depth deeper than anything required is not carried: nobody
    asked a question it could answer.

    A caller that needs only the ratio (and no funnel) still passes its required depths alone — this
    is the FUNNEL's list, named so, so the two asks cannot be confused for one another.
    """
    wanted = sorted({int(d) for d in (required or ()) if d is not None})
    if not wanted:
        return []
    deepest = wanted[-1]
    return sorted(set(wanted) | {d for d in STORED_DEPTHS if d < deepest})


def resolver_rows(rows, *, replenishments, org_id=None):
    """The feed's rows in the shape `mr_bracket.measure` takes, with COUNTS in place of shares.

    `replenishments` is the list of depths to carry, which the CALLER takes from the tenant's own
    declared policies — never a list of house numbers. A depth nobody asked for is not invented.

    Org safety: the loader is org-scoped, and this will not quietly undo that. Rows spanning more
    than one organization with none named raise rather than being folded together, because folding
    them would add another tenant's activations into this one's denominator.
    """
    orgs = {r.get("org_id") for r in rows or () if r.get("org_id") is not None}
    if org_id is None and len(orgs) > 1:
        raise MixedOrgs(
            f"these rows carry {len(orgs)} organizations and none was named; folding them would add "
            "another organization's activations into this one's denominator")

    out = []
    for r in rows or ():
        if org_id is not None and r.get("org_id") != org_id:
            continue
        reached = {}
        for depth in replenishments or ():
            count = count_at(r, depth)
            if count is not None:
                reached[depth] = count
        out.append({
            "year": int(r.get("activation_year") or 0),
            "month": int(r.get("activation_month") or 0),
            "location": r.get("account_id"),
            "activations": activations(r),
            "reached": reached,
            # The feed states no ratio exclusion of its own; a tenant's excluded categories are
            # applied by the policy, not here.
            "ratio_excluded": int(r.get("ratio_excluded") or 0),
        })
    return out
