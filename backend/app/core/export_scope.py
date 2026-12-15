"""WHICH FILTERS PRODUCED THIS FILE — one home for the sentence an export stamps on itself.

THE DEFECT THIS EXISTS FOR (index §CORE-85, reported 2026-12-14). The owner exported Executive MTD
for December 2026 twice, one minute apart, and read the two files as one report contradicting
itself: 16 stores / 466 activations / $111,089.06 against 1 store / 4 activations / $656.84. Both
files were right. The first was filtered to markets NYC + NJ + LI, the second to store
"1115 Liberty Ave" AND rep "Mehmood, Kashif" — both reproduced to the cent by running the real
`_exec_mtd` against production. Nothing in either file said so, because the only thing an export has
ever recorded about itself is ``Exported by <who> • <when> • MetricsPro``.

THE CLASS, not the instance. A figure must say what it rests on; the same class as §58.8 (the GP
figure that did not say the declaration behind it had expired) and §48.11 (a gap chip that said
"vs declared" while sitting on the declared basis). The fix is therefore not "print the markets in
the Executive MTD footer" — it is that EVERY export names its own scope, from the one value the
shared filter bar already drives (`frontend/src/lib/standard-filters.describeStandardFilters`), so a
filter the bar can set cannot be a filter the footer omits.

WHY THE SENTENCE IS BUILT HERE. The watermark is server-derived on purpose: the caller does not get
to decide who it says exported the file. The scope is now part of the same claim, so it is recorded
on the audited ``core.export_event`` row and printed from the SAME value. A browser-built footer
would be a second copy of one fact, which is the divergence RULE "one fact, one home" forbids.

THREE STATES, AND THE DISTINCTION BETWEEN THE LAST TWO IS THE POINT
  * a list of items  -> the file was narrowed, and the footer says how;
  * an EMPTY list    -> the surface DECLARED its filters and none were active -> "none (all rows
                        in scope)";
  * NOT DECLARED     -> the surface does not report its filters -> "not recorded by this report".
    Never "none". A surface that has not been wired must not have "everything" put in its mouth:
    zero is the plausible-looking answer, which is how this class of defect hides (owner directive
    2026-10-30, "nothing declared means nothing identified, and the surface says so").

EVERYTHING HERE IS PURE AND TOTAL. The scope arrives from a browser, so it is untrusted input: the
functions never raise, and anything unusable degrades to NOT DECLARED rather than to "none" — an
export must not be lost over its own footer, and a malformed footer must not be allowed to assert a
narrowing that nobody applied.
"""

# What the footer may spend. The watermark shares a PDF page footer and one spreadsheet cell with the
# who/when, so the scope is bounded rather than allowed to run off the page. The AUDITED ROW keeps
# the complete pick (see `normalize`), so bounding the sentence loses no evidence.
MAX_SENTENCE = 400
#: How many picked values are listed before the rest are counted. Six names tell two runs apart,
#: which is what the footer is for; forty would not fit and would not read.
MAX_VALUES_LISTED = 6
#: Defensive caps on untrusted input — a scope is a handful of controls, not a payload.
MAX_ITEMS = 12
MAX_LABEL = 40
MAX_VALUE = 80

_NOT_DECLARED = "Filters: not recorded by this report"
_NONE_ACTIVE = "Filters: none (all rows in scope)"

# The sentence's own punctuation. A label or value carrying these would read as a second field of the
# watermark, so they are stripped from BOTH — the text survives, its ability to punctuate does not.
_RESERVED = ("·", "=", "•", "\n", "\r", "\t")


def _clean(text, limit: int) -> str:
    """A browser-supplied string, reduced to something that cannot punctuate like our own fields."""
    s = str(text)
    for ch in _RESERVED:
        s = s.replace(ch, " ")
    return " ".join(s.split())[:limit].strip()


def normalize(scope):
    """The scope as the AUDIT ROW stores it: the complete pick, cleaned, with the three states kept
    apart. Returns a list (possibly empty) when the caller declared its filters, or None when it did
    not — or when what arrived cannot be read as a scope at all, which is exactly as unrecorded.

    Deliberately does NOT abbreviate: `sentence` bounds what gets PRINTED, while the stored row keeps
    every value, because the row is the evidence somebody later re-runs the export from.
    """
    if scope is None or isinstance(scope, (str, bytes)):
        return None
    try:
        items = list(scope)
    except TypeError:
        return None
    out = []
    for item in items[:MAX_ITEMS]:
        if not isinstance(item, dict):
            # One malformed item makes the whole scope untrustworthy: we cannot tell whether it was a
            # filter that failed to describe itself, and guessing "none" would assert a narrowing
            # nobody applied. Refuse the lot.
            return None
        label = _clean(item.get("label") or "", MAX_LABEL)
        if not label:
            return None
        values = item.get("values")
        if values is None:
            values = []
        if isinstance(values, (str, bytes)) or not hasattr(values, "__iter__"):
            return None
        vals = [v for v in (_clean(x, MAX_VALUE) for x in values if x is not None) if v]
        if not vals:
            continue        # a control with nothing picked is not a filter; it is simply not in the list
        out.append({"label": label, "values": vals})
    return out


def sentence(scope) -> str:
    """The one line an exported file carries about its own scope. Always a non-empty string."""
    items = normalize(scope)
    if items is None:
        return _NOT_DECLARED
    if not items:
        return _NONE_ACTIVE
    parts = []
    for item in items:
        vals = item["values"]
        if len(vals) > MAX_VALUES_LISTED:
            shown = ", ".join(vals[:MAX_VALUES_LISTED])
            text = f"{shown}, and {len(vals) - MAX_VALUES_LISTED} more ({len(vals)} total)"
        else:
            text = ", ".join(vals)
        parts.append(f"{item['label']} = {text}")
    return f"Filters: {' · '.join(parts)}"[:MAX_SENTENCE]
