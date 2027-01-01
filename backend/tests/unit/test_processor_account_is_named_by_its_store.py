"""A PROCESSOR ACCOUNT IS NAMED BY ITS STORE — one answer, every MA surface (owner ask 2026-12-15).

Owner, of /commcalc/ma-overview-recon: *"MA Overview — cross-check has store id in the drop down
list of account and not the store name"*.

THE CLASS, not the instance. "What is this processor account called to a human" had TWO private
answers and neither lived with the index that knows:

  • `/commcalc/ma-commission` folded `{id: store or account_name or id}` inline in the router,
    dereferencing the mig-314 index (`ma_store_pnl.canonical_store_index`) — the right answer, in a
    private copy.
  • `/commcalc/ma-overview-recon` folded `{id: account_name or id}` inside `ma_overview.compute`,
    which never read the index at all — so its picker listed bare ids.

`account_name` on the transaction feed is the LEGAL ENTITY, not the store: measured live
2026-12-15, six of the tenant's 24 accounts all carry "Novawave Communications INC", so a picker
labelled from it names no store at all. Every one of those 24 accounts resolves through the index.

These tests pin the ONE fold both surfaces now dereference. They are about NAMING only — no money,
no payout, no store ATTRIBUTION decision (that stays `account_store_index`'s, gated by
`pl_ma_store_attribution`): a picker's label must be readable whether or not an org books per store.
"""
import pytest

from app.modules.account import ma_store_pnl as msp
from app.core.source_segment import source_segment  # noqa: E402


class TestTheLabelFold:
    """PURE: account id + what is known about it → the words a picker shows."""

    def test_the_store_wins_over_the_legal_entity(self):
        # The whole defect in one assertion: both facts present, the STORE is the label.
        assert msp.account_display_label(
            "168876", store="218-80 Hempstead Avenue",
            account_name="Novawave Communications INC") == "218-80 Hempstead Avenue"

    def test_an_unresolved_account_says_what_it_does_know_and_keeps_its_id(self):
        # NOTHING RESOLVED MEANS NOTHING IDENTIFIED (directive 2026-10-30): the entity name is not
        # the store, so it is shown AS the entity, with the id that identifies the account kept.
        assert msp.account_display_label(
            "999999", store=None,
            account_name="Novawave Communications INC") == "Novawave Communications INC (999999)"

    def test_an_account_with_nothing_known_is_its_own_id_never_a_blank(self):
        assert msp.account_display_label("170405") == "170405"
        assert msp.account_display_label("170405", store="", account_name="  ") == "170405"

    def test_a_blank_account_id_is_not_a_label(self):
        assert msp.account_display_label("") == ""
        assert msp.account_display_label(None) == ""

    def test_whitespace_is_stripped_so_one_store_never_renders_as_two(self):
        assert msp.account_display_label(" 168876 ", store="  531 Utica Ave  ") == "531 Utica Ave"


class TestTheOptionList:
    """PURE: the ids a surface holds + the org's own index → the option rows a picker renders."""

    IDX = {"168876": "218-80 Hempstead Avenue", "169288": "531 Utica Ave"}
    NAMES = {"168876": "Novawave Communications INC", "999999": "Novawave Communications INC"}

    def test_every_account_gets_one_option_labelled_by_its_store(self):
        opts = msp.account_display_options(["169288", "168876"], store_index=self.IDX,
                                           account_names=self.NAMES)
        assert [o["id"] for o in opts] == ["168876", "169288"]          # sorted by label
        assert [o["label"] for o in opts] == ["218-80 Hempstead Avenue", "531 Utica Ave"]

    def test_an_option_carries_the_facts_behind_its_label(self):
        # The caller renders a hint ("168876 · Novawave…") without re-deriving anything.
        o = msp.account_display_options(["168876"], store_index=self.IDX,
                                        account_names=self.NAMES)[0]
        assert o["store"] == "218-80 Hempstead Avenue"
        assert o["account_name"] == "Novawave Communications INC"
        assert o["resolved"] is True

    def test_an_unresolved_account_is_offered_and_says_so(self):
        # It is a real account with real rows — dropping it would make its rows unfilterable.
        o = msp.account_display_options(["999999"], store_index=self.IDX,
                                        account_names=self.NAMES)[0]
        assert o["id"] == "999999"
        assert o["store"] is None
        assert o["resolved"] is False

    def test_no_index_offers_every_account_and_claims_no_store(self):
        # An unreadable index degrades to ids — NEVER to another tenant's words.
        opts = msp.account_display_options(["169288"], store_index=None, account_names=None)
        assert opts == [{"id": "169288", "label": "169288", "store": None,
                         "account_name": None, "market": None, "resolved": False}]

    def test_blank_and_duplicate_ids_collapse(self):
        opts = msp.account_display_options(["168876", " 168876 ", "", None],
                                           store_index=self.IDX)
        assert len(opts) == 1

    def test_the_market_rides_along_when_the_caller_can_resolve_one(self):
        opts = msp.account_display_options(["168876"], store_index=self.IDX,
                                           market_of=lambda s: "LI" if "Hempstead" in s else "")
        assert opts[0]["market"] == "LI"

    def test_a_market_resolver_that_raises_never_breaks_the_picker(self):
        def boom(_s):
            raise RuntimeError("index unreadable")
        opts = msp.account_display_options(["168876"], store_index=self.IDX, market_of=boom)
        assert opts[0]["market"] is None
        assert opts[0]["label"] == "218-80 Hempstead Avenue"


class TestOneTenantsWordsNeverReachAnother:
    """The 2026-10-30 rule: a vocabulary is the ORG's, and a default is banned here."""

    def test_the_index_is_a_required_argument_with_no_house_fallback(self):
        import inspect
        sig = inspect.signature(msp.account_display_options)
        assert "store_index" in sig.parameters
        # Explicitly passing another org's index must be the ONLY way one appears.
        assert sig.parameters["store_index"].default is None

    def test_two_orgs_indexes_do_not_leak_into_each_other(self):
        a = msp.account_display_options(["1"], store_index={"1": "A Street"})
        b = msp.account_display_options(["1"], store_index={"1": "B Street"})
        assert a[0]["label"] == "A Street" and b[0]["label"] == "B Street"


# ── THE LOCK ─────────────────────────────────────────────────────────────────────────────────────
# CLAUDE.md: a design fix ships with a check that FAILS THE BUILD if a caller stops dereferencing the
# shared fact, or if a second copy appears. Both halves are here, source-text, because the question
# is wiring rather than behaviour — and both were proven red by hand against the pre-fix source.
import ast
import pathlib

_ROOT = pathlib.Path(msp.__file__).resolve().parents[3]
_SURFACES = {
    "ma_overview.compute": ("app/modules/commcalc/ma_overview.py", "compute"),
    "router.ma_commission_summary": ("app/modules/commcalc/router.py", "ma_commission_summary"),
}


def _function_source(rel_path, func_name):
    """The named function's OWN body, not its module's. §58.10's post-mortem: a lock that asks
    whether the MODULE mentions a name passes while the wiring sits in the wrong function."""
    path = _ROOT / rel_path
    src = path.read_text(encoding="utf-8")
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == func_name:
            return source_segment(src, node) or ""
    raise AssertionError(f"{rel_path} no longer defines {func_name}() — the lock cannot check it")


@pytest.mark.parametrize("surface", sorted(_SURFACES))
def test_both_ma_surfaces_dereference_the_one_fold(surface):
    rel, func = _SURFACES[surface]
    body = _function_source(rel, func)
    assert ("account_display_options" in body or "_account_options(" in body), (
        f"{surface} must name a processor account through ma_store_pnl.account_display_options")


@pytest.mark.parametrize("surface", sorted(_SURFACES))
def test_no_surface_grows_a_second_label_fold(surface):
    """A SECOND COPY IS A FUTURE DIVERGENCE. The inline fold this fix removed read
    `account_name or id` — the shape that made the picker a list of ids, because the entity name is
    not the store. Any re-appearance of an `or`-chain ending in the raw account id inside these two
    functions is that copy coming back."""
    rel, func = _SURFACES[surface]
    body = _function_source(rel, func)
    squashed = " ".join(body.split())
    for needle in ("account_name or", "acct_names.get(a) or a", 'get("account_name") or k'):
        assert needle not in squashed, (
            f"{surface} is folding a label of its own again ({needle!r}) — "
            "ma_store_pnl.account_display_options is the one answer")


def test_the_one_fold_lives_with_the_index_it_reads():
    """The fold must stay in the module that OWNS the account→store index: a label that lives
    somewhere else is a label that can be computed without the index, which is how it drifted."""
    body = _function_source("app/modules/account/ma_store_pnl.py", "load_account_display_options")
    assert "canonical_store_index" in body
