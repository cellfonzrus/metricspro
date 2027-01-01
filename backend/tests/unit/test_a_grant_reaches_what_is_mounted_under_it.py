"""A surface grant reaches whatever the application mounts under it (index §CORE-122).

ACCESS PROBE RUN 367, 2027-01-01, module `core`, as two real confined NY LOGISTICS sales reps:

    GET /api/v1/core/training/scripts
      -> 403 {"detail":"The recording scripts are for administrators."}

The 403 was right. The DECLARATION was the defect: `rep_surface` granted the bare router root
`"api": ("/api/v1/core/training",)` for every method, so all seven operations of the training
router — the recording scripts, the authoring writes and `POST /seed`, which reseeds the PLATFORM
DEFAULT walk-throughs and is super-admin only — were a confined employee's on every tenant. Each one
refuses inside its own handler, which is why no control saw it: only the handler said no.

These state the rule the declaration has to satisfy, and the one it must NOT break (★ NO LOCKOUT ★:
the employee keeps the walk-throughs their own Training page shows them).
"""
from app.core import rep_surface as rs

TRAINING_NOT_THEIRS = [
    ("GET", "/api/v1/core/training/scripts"),
    ("GET", "/api/v1/core/training/script/{slug}"),
    ("POST", "/api/v1/core/training/tours"),
    ("DELETE", "/api/v1/core/training/tours/{tour_id}"),
    ("POST", "/api/v1/core/training/seed"),
]


class TestTheTrainingGrant:
    def test_the_five_authoring_operations_are_refused(self):
        for method, path in TRAINING_NOT_THEIRS:
            assert rs.api_allowed(path, method) is False, f"{method} {path}"

    def test_the_employees_own_walkthrough_reads_are_granted(self):
        assert rs.api_allowed("/api/v1/core/training/tours", "GET")
        assert rs.api_allowed("/api/v1/core/training/tours/{slug}", "GET")

    def test_a_read_grant_is_reads_only(self):
        assert rs.api_allowed("/api/v1/core/training/tours", "POST") is False
        assert rs.api_allowed("/api/v1/core/training/tours", "DELETE") is False

    def test_the_surface_no_longer_names_a_bare_router_root(self):
        training = next(s for s in rs.SURFACES if s["key"] == "training")
        assert "/api/v1/core/training" not in (training.get("api") or ())


class TestTheNeighbourhood:
    """`surface_neighbourhood` is asked of a route table, so each answer is proved by an input
    chosen to produce it rather than by whatever production happens to serve today."""

    def test_granted_carved_and_read_only_are_each_produced(self):
        hood = rs.surface_neighbourhood([
            ("GET", "/api/v1/core/training/tours"),
            ("POST", "/api/v1/core/training/tours"),
            ("GET", "/api/v1/chat/channels"),
            ("POST", "/api/v1/chat/admin/retention"),
        ])
        assert hood["training"]["GET /api/v1/core/training/tours"] == "granted"
        assert hood["training"]["POST /api/v1/core/training/tours"] == "read_only"
        assert hood["chat"]["GET /api/v1/chat/channels"] == "granted"
        assert hood["chat"]["POST /api/v1/chat/admin/retention"] == "carved"

    def test_an_operation_outside_every_grant_is_in_nobodys_neighbourhood(self):
        assert rs.surface_neighbourhood([("GET", "/api/v1/core/training/scripts"),
                                         ("POST", "/api/v1/core/training/seed"),
                                         ("GET", "/api/v1/account/analysis")]) == {}

    def test_a_module_gated_surface_can_be_measured_at_all(self):
        """`register` is default-deny until the role's row turns the POS module on (§POS-23), so a
        census taken with no row reads every POS operation as refused and could never see an
        over-grant. The instrument turns that one module on and nothing else."""
        ops = [("POST", "/api/v1/pos/sales/checkout")]
        assert rs.api_allowed("/api/v1/pos/sales/checkout", "POST") is False
        assert rs.surface_neighbourhood(ops)["register"][
            "POST /api/v1/pos/sales/checkout"] == "granted"

    def test_the_instrument_grants_nothing_by_itself(self):
        """Measuring must not move the gate: the perms row it builds turns on one module and is
        never handed to a caller."""
        training = next(s for s in rs.SURFACES if s["key"] == "training")
        assert rs.surface_reach_perms(training) is None
        register = next(s for s in rs.SURFACES if s["key"] == "register")
        assert rs.surface_reach_perms(register) == {rs.ROLE_MODULE_KEY: {"pos": True}}
