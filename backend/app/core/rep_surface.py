"""THE INDIVIDUAL CONTRIBUTOR'S REACH — one declaration, read by the API and by the menu. PURE.

OWNER (2026-11-04, verbatim): *"All sales reps should log in to the clock in screen, on ny logistics
Manan was able to go past it and also see the adjustment hours, this should not be allowed for any
sales reps, fix the permissions accordingly. Sales reps should have Clock in clock out / Their own
commissions / Their own schedule / Their own action plan / Help desk. Create a tiled front end for
their clock in specifically so when the sales reps or the store manager logs in they land on that
landing page … this is universal across the board."*

THE INSTANCE, measured 2026-11-04 by RUNNING the real `frontend/src/lib/rbac.ts` over the real role
shapes: `canAccessPath`'s `scope === 'self'` branch admitted any page whose URL began with a menu row
the rep could see —

    for (const g of NAV) for (const it of g.items)
      if ((path === it.href || path.startsWith(it.href + '/')) && canSeeItem(perms, it)) return true

— so the `/storeops` "Workforce Dashboard" row admitted the WHOLE `/storeops/**` subtree, 33 pages,
including `/storeops/timeclock` (Hours Adjustment: add/delete manual hours for any employee) and
`/storeops/payroll/approvals` (Hours Approval). The child page's own `scopes: ['all','market']` was
never consulted because the parent matched first. A rep with NO workforce module reached
`/helpdesk/settings` and `/reports` by the same prefix. The branch was added to cure "the tab is
there but clicking it does nothing" and was written as widening-only on purpose; the PREFIX is the
defect, not the intent.

THE CLASS (CLAUDE.md "A fix is a DESIGN fix"): **whether a viewer may use a surface was decided in
the browser, and the API had no audience of its own.** `POST /storeops/manual-hours` and its DELETE
took no `authorization` at all — any signed-in person in the org could write or delete payroll hours
for any employee — so the menu was the only gate on payroll. Three sibling routes had the same shape
and were already REPORTED unfixed on 2026-11-01 (`POST /storeops/time-off`, `POST
/storeops/shift-swaps`, `GET /hr/onboarding/employee/{id}`); they are fixed here, in the same pass,
because they are the same fact wearing a different hat.

SO: ONE declaration, here, of every surface an individual contributor may reach — its pages AND the
API paths those pages call — dereferenced by

  · the SERVER: `app.core.tenant_middleware` refuses an undeclared API path to a self-scoped caller
    before any handler runs (break-glass `REP_CONFINE=0`);
  · the MENU: `core.router._me_payload` serves `permissions.rep_surface` and `lib/rbac.ts` reads THIS
    list — `SELF_ALLOWED` is deleted, the prefix branch is gone, and the two can no longer disagree.

WHO IS CONFINED is NOT decided here. It is the one answer the platform already has —
`storeops.router.role_is_self_scoped` (scope 'self' OR a declared `people_visibility = 'self'`,
RBAC on) — the same answer the payout surfaces and `/me` ask (index §6j, §14w). A store manager is
not an individual contributor, so a store manager is NOT confined and keeps every manager feature;
only their LANDING changes (`landing_applies`).

RULE TWO: no tenant, carrier or product is named here. Every page is a NAV href
(`frontend/src/lib/rbac.ts` — the one screen→href map) and the lock pins that each one exists there.

EVERY TENANT (owner 2026-10-30): this declaration is the HOUSE POLICY of what an employee may reach,
not a tenant's vocabulary, so a house default is correct here — and it is identical for every org, by
construction, because no org_id reaches this module at all.
"""

# ── 1. THE SURFACES ───────────────────────────────────────────────────────────────────────────────
# One entry per thing an individual contributor may do. `pages` are NAV hrefs the route guard admits;
# `api` are API path prefixes allowed for every method; `api_read` are allowed for GET/HEAD only (a
# lookup a page reads but must never write); `api_except` carves a MANAGER route out of a granted
# prefix, in the same two-form grammar as `page_except` and asked FIRST, exactly as on the page side.
# `tile` marks the ones the landing page offers as tiles, in this order. `what` is the plain-words
# reason, shown in a refusal and in the index.
#
# WHY api_except EXISTS (found by the security pass on this very change, 2026-11-04). The first draft
# granted whole prefixes for every method, so `/api/v1/storeops/time-off` — granted because an
# employee ASKS for time off with a POST — also admitted `PATCH /time-off/{id}`, the manager's
# APPROVE, whose handler had no authority check of its own: a rep could approve their own leave. The
# same shape admitted `/helpdesk/config/**` (the settings PAGE was carved out and its whole API was
# not) and every closing config write. The class: A GRANT MADE FOR ONE METHOD ON A COLLECTION IS NOT
# A GRANT ON ITS MEMBERS. Both halves are fixed — the declaration no longer offers those routes, AND
# the three handlers behind them now dereference an authority check, so the refusal does not depend
# on this file being the only gate.
SURFACES = (
    {
        "key": "clock", "tile": True, "label": "Clock in / out", "icon": "⏱",
        # THE TILE'S DESTINATION, declared (see TILE DESTINATIONS below). The punch lives at the
        # kiosk, NOT at this surface's first grant — `/my` is the landing the tile sits ON.
        "tile_page": "/portal",
        "pages": ("/my/**", "/portal/**"),
        "api": ("/api/v1/storeops/timeclock",),
        "api_read": (),
        # Every route carved here is a manager/admin one the kiosk never calls, and each already
        # dereferences `_require_manager`; the carve-out means the DECLARATION does not offer them
        # either, so neither gate is the only one. `/override` is NOT carved: the kiosk calls it for
        # a manager standing at the screen, and it is manager-gated.
        "api_except": ("/api/v1/storeops/timeclock/attendance-config",
                       "/api/v1/storeops/timeclock/geo-config",
                       "/api/v1/storeops/timeclock/face-config",
                       "/api/v1/storeops/timeclock/face-retention/**",
                       "/api/v1/storeops/timeclock/lunch-config",
                       "/api/v1/storeops/timeclock/permissions/**",
                       "/api/v1/storeops/timeclock/force-clockout/**"),
        "what": "punch in and out, with the selfie / GPS evidence the tenant has switched on",
    },
    {
        "key": "commissions", "tile": True, "label": "My commissions", "icon": "💵",
        "tile_page": "/employee",
        "pages": ("/employee/**",),
        "api": (),
        "api_read": ("/api/v1/core/employee-dashboard", "/api/v1/core/portal-reports",
                     "/api/v1/storeops/my-chargebacks", "/api/v1/commcalc/coaching",
                     "/api/v1/storeops/google-reviews/my"),
        "what": "their own earnings, chargebacks and coaching for a month they choose",
    },
    {
        "key": "schedule", "tile": True, "label": "My schedule", "icon": "📅",
        # OWNER 2026-11-27: *"under employee login it does not show the employee thier own schdule"*
        # … *"it shows your next shift at the bottom on the main page it shoudl also show in schedule
        # whic his made for teh next 2 weeks or one week"*.
        #
        # THE TILE OPENS `/my/schedule`, the employee's own read of the published schedule. It used
        # to open `/storeops/timeoff` — the time-off REQUEST FORM — because the tile's link was taken
        # from `pages[0]`, and guessing a destination from the first grant is exactly the defect
        # §CORE-33.3 fixed in this same PR: the destination is DECLARED here now, so the order of
        # `pages` carries no meaning at all. The two REQUEST pages stay declared behind it, because
        # asking for time off and asking for a swap are the other half of this surface, and
        # `/my/schedule` links to both (pinned by rep-surface-nav-proof.mjs §E).
        #
        # The manager's builder (`/storeops/schedule` — the whole-roster grid, the shift writes, the
        # hours-trend report) is still NOT here and must not be: this surface gained a READ of the
        # employee's own rows, not a grant of anyone's schedule.
        "tile_page": "/my/schedule",
        "pages": ("/my/schedule", "/storeops/timeoff", "/storeops/swaps"),
        # The shift WRITES are a manager surface and are not here; `/storeops/shifts` is read-only to
        # an individual contributor, and the rows it returns are already narrowed to the people they
        # may see by `schedule_emp_ids` (§14w). Time off and shift swaps are POSTs on purpose — they
        # are how an employee ASKS — and each route now checks whose name the request carries.
        "api": ("/api/v1/storeops/time-off", "/api/v1/storeops/shift-swaps",
                "/api/v1/storeops/shift-extensions"),
        # The three grants above are the COLLECTION — the POST that ASKS. Everything BELOW each one
        # is the manager's answer (`PATCH /time-off/{id}`, `PATCH /shift-swaps/{id}`, the extension
        # decision) or an org-wide cleanup, and is carved out. This is the hole the security pass
        # found on this change: a rep could PATCH their own request to `approved`.
        "api_except": ("/api/v1/storeops/time-off/**", "/api/v1/storeops/shift-swaps/**",
                       "/api/v1/storeops/shift-extensions/**"),
        # `/api/v1/storeops/schedule` was ALSO granted here, and `_matches` is a PREFIX match, so it
        # handed every confined employee `GET /storeops/schedule/hours-trend` — the manager's
        # week-over-week scheduled-hours REPORT across their whole span. No cross-person leak (that
        # handler applies the §14w gate too, so a rep got an aggregate of their own hours), but a
        # report is a manager's and nothing an employee opens calls it: the only route under
        # `/schedule/` is hours-trend, and `/my/schedule`, `/storeops/timeoff` and `/storeops/swaps`
        # call none of it. REMOVED rather than carved out, because this module's own rule is that
        # carving something never granted is "a comment pretending to be a gate" — default deny is
        # the real refusal. Found by the security pass on 2026-11-27 (§CORE-33.2).
        # `timeoff-conflict-mode` (GET) is the org's own policy — may a shift be scheduled over
        # approved time off, warn or block. Its handler says "any signed-in caller may read"; the
        # Time off page asks it on mount to decide whether to confirm() before posting, and a rep
        # was refused it. READ only: the PUT beside it is `_require_manager`, and api_read cannot
        # carry a write (§CORE-33.6).
        "api_read": ("/api/v1/storeops/shifts", "/api/v1/storeops/timeoff-conflict-mode"),
        "what": "their own shifts, and asking for time off, a swap or an extension",
    },
    {
        "key": "action_plan", "tile": True, "label": "My action plan", "icon": "🎯",
        "tile_page": "/commcalc/targets/action-plan",
        "pages": ("/commcalc/targets/action-plan",),
        "api": (),
        "api_read": ("/api/v1/commcalc/targets",),
        "what": "the focus areas the targets engine derives for them, already self-scoped by "
                "scope_keyset (§59.7)",
    },
    {
        # OWNER 2026-11-27: *"my targets are shown on the portal and not on the employee dashboad, a
        # tile for that shoudl be there too"*. Target-vs-achieved was visible only as part of the
        # kiosk's My Dashboard tab (`<EmployeeWidgets repTargets=…>`), so the standalone screen that
        # owns the question was unreachable without a menu. §CORE-33.4.
        #
        # NO API GRANT IS ADDED. The page reads `/commcalc/targets/{period}/summary|calendar|
        # action-plan`, every one of which the action-plan surface above already grants read on —
        # a rep can call them today. Only the PAGE was missing, and it is granted EXACTLY: the rest
        # of `/commcalc/targets` (settings, report cards, the rep map, the accessory plan) stays
        # refused. The screen is already in `rbac.SELF_OWN_STORE_SURFACES`, i.e. it resolves a
        # scope-'self' viewer to their OWN store and filters per-rep rows to their own employee id,
        # so this grants a view that was designed for exactly this viewer.
        # THE CARD THAT COULD NOT LOAD (owner 2026-11-27, §CORE-33.6). The page carries an Inventory
        # aging card, and `GET /commcalc/my-shelf` was not granted — so the one screen this tile
        # exists to open told the rep "This is not part of your access" in a red box. The read is
        # THEIR OWN shelf by construction: the handler resolves the devices through
        # `storeops.scope_keyset(authorization)`, the evidence-based span of the stores this login
        # actually works at, and it was built (owner 2026-10-26) for exactly this viewer — *"it
        # should be on every sales reps daSHBOARDS WHEN TEHY LOG IN"*. GET only.
        "key": "targets", "tile": True, "label": "My targets", "icon": "📈",
        "tile_page": "/commcalc/targets/my",
        "pages": ("/commcalc/targets/my",),
        "api": (),
        "api_read": ("/api/v1/commcalc/my-shelf",),
        "what": "their own target against what they have achieved this month, for their own store",
    },
    {
        # OWNER 2026-12-02: *"in teh system what the targets wil be based on tier 1 2 and 3 to make
        # it easy for the reps to understand"* — which tier this rep is on, measured in BOXES PER 100
        # SCHEDULED HOURS, and how many more boxes reach the next one. Index §COMMCALC-88.
        #
        # ITS OWN SURFACE, not a second page on "My targets", and the reason is mechanical rather
        # than tidy: AN API GRANT BELONGS TO A SURFACE, so a page folded into another surface keeps
        # that surface's grants alive after the page that actually needs them is switched off. Added
        # here to `targets`, it left `GET /commcalc/my-shelf` granted when an admin closed the one
        # page carrying the shelf card, because `surface_switched_off` requires EVERY page of a
        # surface to be off. That is the §CORE-33.7 lesson in the other direction, and §6e3 caught it.
        #
        # THE API IS GRANTED IN THE SAME BREATH AS THE PAGE. §CORE-33.6 is the class: a page granted
        # whose API is refused is a rep opening their targets and reading "This is not part of your
        # access" where their numbers should be. GET only.
        #
        # AND THE READ IS THEIRS BY CONSTRUCTION. The handler dereferences `_caller_rep_identity`
        # (§CORE-33.5) and, for a self-scoped caller, selects under the ROSTER's own name for that
        # login — never under the `rep` the request supplied — so `?rep=<colleague>` is answered with
        # the caller's own row, and the unmeasured roster the response carries names nobody but them.
        # A self caller we cannot place on the roster is told so and shown NOTHING, never everybody.
        "key": "tier_target", "tile": True, "label": "My tier target", "icon": "🪜",
        "tile_page": "/my/targets",
        "pages": ("/my/targets",),
        "api": (),
        "api_read": ("/api/v1/commcalc/rep-tier-targets",),
        "what": "which tier their boxes-per-100-scheduled-hours puts them on, and how many more "
                "boxes reach the next one — from their plan's own tier rows",
    },
    {
        # OWNER 2026-11-27: *"every sales rep should be show which phones ar sititng in thier store
        # inventory hwere they are currenly clocked in so they an address those on a top priortiy."*
        #
        # ITS OWN TILE, not a card on another screen. The shelf was a card on My targets — so when a
        # tenant switched My Targets off for its reps (NY LOGISTICS did, the same afternoon), the
        # shelf went with it. A thing the owner wants every rep to see on sign-in cannot hang off a
        # screen an admin may close for an unrelated reason. §CORE-33.7.
        #
        # The read is the same ONE endpoint the card used; what changed is WHERE it looks — the store
        # of the punch the rep is inside right now (`storeops.timeclock`), falling back to the store
        # their login/roster says is theirs. Hidden for a business type with no phone inventory
        # through the tenant's own `nav_hidden`, never a vertical key here.
        "key": "shelf", "tile": True, "label": "Phones on my shelf", "icon": "📦",
        "tile_page": "/commcalc/asset/my-shelf",
        "pages": ("/commcalc/asset/my-shelf",),
        "api": (),
        "api_read": ("/api/v1/commcalc/my-shelf",),
        "what": "the phones in the store they are clocked into, oldest first, with days left to sell",
    },
    {
        # OWNER 2026-11-27: *"the device history is also missing from alis dashbpard"*, two reports
        # after *"device history look up is not rwequired ont eh portal"* — and both are right,
        # because they are about DIFFERENT KINDS OF TENANT. The lookup is already declared as a page
        # the UPS-store business type hides (mig 1020) and the wireless one does not, so this grant
        # is subtracted for one and kept for the other by the tenant's own row. It was removed from
        # the kiosk on 2026-11-27 (§CORE-33.3) because the API refused it to an employee; the fix for
        # "the browser must not offer what the API refuses" is to grant the surface the rep is meant
        # to have, not to leave a wireless rep without the one lookup they use at the counter.
        #
        # NO MONEY. The per-period commission/rebate table in that payload is gated by the
        # `device_commission` data grant, which no confined employee holds — so a rep gets the
        # device, when it was sold, how long it has been active and the upgrade prompt, and the money
        # section is simply absent. Pinned by harness_rep_surface A24.
        "key": "device_history", "tile": True, "label": "Device lookup", "icon": "🔍",
        "tile_page": "/commcalc/device-history",
        "pages": ("/commcalc/device-history",),
        "api": (),
        "api_read": ("/api/v1/commcalc/device-history",),
        "what": "what a phone in front of them is — sold by us or not, and when it is due an upgrade",
    },
    {
        "key": "helpdesk", "tile": True, "label": "Help desk", "icon": "🎫",
        "tile_page": "/helpdesk",
        "pages": ("/helpdesk/**",),
        # The ticket list, a ticket and raising one are an employee's; the two manager screens
        # inside the same subtree are NOT, and the carve-out is stated where the grant is made.
        "page_except": ("/helpdesk/settings", "/helpdesk/dashboard"),
        # GRANTED BY WHAT THE SCREENS CALL, not by the module with holes punched in it (§CORE-33.6).
        # This was `"/api/v1/helpdesk"` — the WHOLE module, every method — with `/config/**` and
        # `/support/**` carved back out. Two problems with that shape, and the second one was a live
        # defect: (a) every helpdesk route shipped from now on is granted to every employee until
        # somebody remembers to carve it, and (b) the carve-out is absolute and asked FIRST, so
        # `/config/bootstrap` — the ticket form's own vocabulary (categories, priorities, statuses)
        # which all three employee screens fetch on mount — was refused. Raising a ticket is the
        # feature; its drop-downs are part of it.
        #
        # So: the ticket itself (list, one ticket, its comments, attachments, escalate — the prefix
        # match covers the members) for every method, and the form vocabulary READ-ONLY. The
        # settings writes, the agent console and the manager dashboard stats are simply never
        # granted, which is a real refusal rather than a carve-out that reads like one.
        "api": ("/api/v1/helpdesk/tickets",),
        "api_read": ("/api/v1/helpdesk/config/bootstrap",),
        "what": "raising and following their own tickets",
    },
    {
        "key": "dropoff", "tile": True, "label": "Barcode rescue", "icon": "🏷",
        "tile_page": "/storeops/dropoff-barcode",
        # OWNER 2026-11-20: *"Grant the sales rep this and also give step by step instructions on
        # the page when the sales rep is ready to take a picture of the items."* The person who
        # takes a return over the counter and finds the carrier barcode unscannable IS the rep; a
        # rescue only a manager can run is a package that stays on the shelf. A sixth tile, after
        # the owner's original five, because a confined employee has no menu row to find it by.
        "pages": ("/storeops/dropoff-barcode",),
        # The rescue itself: read a photograph, and draw a barcode for a reference a PERSON has
        # confirmed. Each is an EXACT route with nothing below it in the router, and each writes
        # only its own audit row — whose whole purpose is to say which employee confirmed which
        # reference, so a rep writing one is the feature working, not a hole in it.
        "api": ("/api/v1/storeops/dropoff-label/read",
                "/api/v1/storeops/dropoff-label/read-batch",
                "/api/v1/storeops/dropoff-label/barcode",
                "/api/v1/storeops/dropoff-label/barcodes",
                ),
        # READ-ONLY: the tenant's declared label types, which the screen needs to match printed
        # text, and the renderer a print dialog reloads (it reads and writes nothing).
        "api_read": ("/api/v1/storeops/dropoff-label/profiles",
                     "/api/v1/storeops/dropoff-label/barcode.svg"),
        # `profiles` is a COLLECTION, and this module's own rule is that a grant on a collection is
        # not a grant on its members: `DELETE /profiles/{id}` retires one of the tenant's
        # declarations, which is an admin act. The read-only grant already refuses it by METHOD;
        # carved anyway so the refusal does not rest on that single fact, and so a later widening
        # of this prefix cannot quietly carry it. Both handlers behind it ALSO ask their own
        # authority (`dropoff_label_api._require_manager_act`), so neither gate is the only one.
        "api_except": ("/api/v1/storeops/dropoff-label/profiles/**",),
        # NOT GRANTED, and so refused by default deny rather than by a carve-out: `/scans`, the
        # whole organisation's rescue record across every store. A rep rescues the package in front
        # of them; reading what every other store took in is a report, and reports are a manager's.
        "what": "rescuing a drop-off package whose carrier barcode will not scan — photograph the "
                "label, confirm the reference, print a code that scans",
    },
    # ── Surfaces an employee already has that the owner did not list, kept DELIBERATELY and named
    #    here so the keeping is a decision on the record rather than an omission. Each is reported to
    #    the owner with the PR; removing one is a one-line edit of this tuple and nothing else.
    {
        "key": "own_paperwork", "tile": False, "label": "My paperwork", "icon": "📄",
        "pages": (),
        "api": ("/api/v1/hr/onboarding/me",),
        "api_read": (),
        "what": "their OWN onboarding record only — the /me family resolves the person from the "
                "token, so there is no employee id to pass (the by-id route is manager-gated)",
    },
    {
        "key": "closing", "tile": True, "label": "Daily closing", "icon": "🧾",
        # OWNER 2026-11-27: *"daily closing tile is missing from their landing page but on teh portal
        # is seen"*. The closing form was reachable only as a panel inside the `/portal` kiosk, so a
        # rep who had already clocked in had to go back to the clock screen to file the close — and a
        # confined employee has no menu to find it by. It gets a tile, and the ONE page that hosts
        # the same shared `<ClosingSubmitForm>`.
        #
        # EXACT, not a subtree, and that is the whole safety of it: `/closing` is a 30-screen
        # subsystem (recon, deposits, variances, every store's cash position, the tender config). The
        # grammar's exact form admits that page and NOTHING else, so nothing below or beside it moves.
        # No API grant changes either — the page makes exactly the calls already granted below, which
        # the kiosk panel has been making all along.
        "tile_page": "/closing/submit",
        "pages": ("/closing/submit",),
        # Named routes, not the `/api/v1/closing` prefix the first draft granted: that prefix also
        # admitted every tender/cash/deposit/sweep CONFIG write and the chargeback decisions. These
        # are exactly the calls `components/ClosingSubmitForm.tsx` makes, nothing more.
        "api": ("/api/v1/closing/row", "/api/v1/closing/envelope-photo",
                "/api/v1/closing/metric-lines"),
        # …and `/row/{id}` PATCH/DELETE is the manager's edit of a filed row, not the kiosk's submit.
        "api_except": ("/api/v1/closing/row/**",),
        "api_read": ("/api/v1/closing/days", "/api/v1/closing/resume", "/api/v1/closing/stores",
                     "/api/v1/closing/tender-config", "/api/v1/closing/count-config",
                     "/api/v1/closing/metric-catalog", "/api/v1/closing/metric-lines",
                     "/api/v1/closing/expense-categories", "/api/v1/closing/envelope-config",
                     "/api/v1/closing/entry-quality/me"),
        "what": "submitting the store's daily closing from the kiosk, which reps already do "
                "(ClosingSubmitForm is on the clock-in screen) — removing it would stop closings",
    },
    {
        # Tiled 2026-11-27 with the targets report above, for the same reason: it was GRANTED and
        # unreachable. A confined employee has no menu row, so a granted page with no tile can be
        # opened only by typing its address. No permission changes — the page and its API were
        # already granted; the tile is how a person finds them.
        "key": "chat", "tile": True, "label": "Chat", "icon": "💬",
        "tile_page": "/chat",
        "pages": ("/chat/**",),
        "api": ("/api/v1/chat",),
        "api_except": ("/api/v1/chat/admin/**",),
        "api_read": (),
        "what": "in-app messaging, which is how an employee reaches their manager",
    },
    {
        "key": "training", "tile": True, "label": "Training", "icon": "🎓",
        "tile_page": "/training",
        "pages": ("/training/**",),
        # ★ THE ROUTER IS NOT THE SURFACE (access probe run 367, 2027-01-01, index §CORE-122). ★
        # This read `api: ("/api/v1/core/training",)` — a bare router root for EVERY method, so all
        # SEVEN operations the training router mounts were granted to every confined employee on
        # every tenant: the recording scripts (`/scripts`, `/script/{slug}`), the authoring writes
        # (`POST /tours`, `DELETE /tours/{tour_id}`) and `POST /seed`, which reseeds the PLATFORM
        # DEFAULT tour set and is super-admin-only. Each handler refuses on its own, so the only
        # thing standing between a confined employee and the platform's own tour seed was a gate
        # inside the handler — the declaration said yes. The POS surface below states this rule in
        # its own comment ("`/api/v1/pos` as a prefix would have admitted the bulk importer"); this
        # surface is the one that did not follow it.
        # A walk-through is something an employee READS. `api_read` on `/tours` is the two reads the
        # page makes — GET /tours and GET /tours/{slug} — and nothing beside them.
        "api": (),
        "api_read": ("/api/v1/core/training/tours",),
        "what": "the training assignments the platform gives them",
    },
    {
        # ★ NO LOCKOUT ★ — `never_off` keeps this one surface out of the admin's switch (see
        # `surface_switched_off`). A role whose password page is switched off cannot complete a
        # forced reset, so it cannot sign in to have the switch put back.
        "key": "password", "tile": True, "label": "My password", "icon": "🔑", "never_off": True,
        "tile_page": "/account/password",
        "pages": ("/account/password/**",),
        "api": ("/api/v1/core/me",),
        "api_read": (),
        "what": "changing their own password — never refusable, or a forced reset would strand them",
    },
    {
        # ── THE TILL (owner ask 2026-12-19, index §POS-23) ───────────────────────────────────────
        # Owner, verbatim: *"Open the POs for all sales rep in Cellfonz r us boost and create a cash
        # register open and close process for all stores"*. A sales rep IS the person who rings the
        # sale, and a confined rep could not reach the register at all: `/pos/sales` was not declared
        # here, so every one of the till's calls was refused by this gate before the handler saw it.
        #
        # ★ THE LIVE DEFECT THIS FIXES IS NOT ONE TENANT'S ★ — measured 2026-12-19 on production:
        # one tenant's `sales_rep` role already carried `modules.pos = true` on the Roles screen and
        # its reps STILL could not open the till, because the module switch and this declaration are
        # two answers to "may a rep use the POS" and only one of them was consulted. Granting the
        # surface without reading the switch would have been the same defect facing the other way.
        #
        # `module` IS THE SECOND SUBTRACTION, and it is declared, not inferred (see
        # `surface_switched_off`). A surface that NAMES its module is off until that role's own
        # permissions row says the module is on — default deny, because this grant reaches money.
        # Every surface above names none and is byte-identical. This is the lever the admin already
        # has: a per-tenant config ROW, never per-tenant code (RULE TWO).
        "key": "register", "tile": True, "label": "Register", "icon": "🛒", "module": "pos",
        "tile_page": "/pos/sales",
        # EXACT, not a subtree. `/pos` is a 20-screen subsystem — vendors, purchase orders, the
        # import, the settings, the reports. The exact form admits the till and nothing beside it.
        "pages": ("/pos/sales",),
        # Exactly the calls the till makes, named rather than prefixed. `/api/v1/pos` as a prefix
        # would have admitted the bulk importer, the vendor registry and the settings writes.
        "api": ("/api/v1/pos/sales/checkout", "/api/v1/pos/register/open",
                "/api/v1/pos/register/close", "/api/v1/pos/customers",
                "/api/v1/pos/held-sale", "/api/v1/pos/working-store"),
        # …and a sale that is already rung is a manager's business: editing it moves what a customer
        # owes, voiding it stops them owing it, and both have their own authority checks (§POS-12,
        # §POS-17). A rep rings sales; they do not amend or void them. `/customers/**` carries the
        # PII reveal and the W-9 override, neither of which is a cashier's.
        "api_except": ("/api/v1/pos/sales/{sale_id}/**", "/api/v1/pos/customers/**",
                       "/api/v1/pos/register/close/**"),
        "api_read": ("/api/v1/pos/catalog", "/api/v1/pos/products", "/api/v1/pos/settings",
                     "/api/v1/pos/tender-types", "/api/v1/pos/device-conditions",
                     "/api/v1/pos/tax-codes/resolve", "/api/v1/pos/register/session",
                     "/api/v1/pos/register/drawer-cash", "/api/v1/pos/register/close-sheet",
                     "/api/v1/pos/sales", "/api/v1/pos/working-store"),
        "what": "ringing a sale at the till, opening the register with the cash they declare and "
                "closing it on a counted sheet — the job of the person standing at the counter",
    },
)

# ── 2. UNIVERSAL — what ANY signed-in person's browser must reach whatever their role ─────────────
# The identity/shell calls every page makes before it can render anything. Refusing one of these
# would not confine a rep, it would lock them out, so they are declared apart from the surfaces and
# are never conditional. ★ NO LOCKOUT ★ (index §22).
#
# ★ A UNIVERSAL GRANT IS AN OPERATION, NEVER A PATH (OWNER DIRECTIVE 2026-12-09, §CORE-75) ★
# Found by the daily access probe, module `core`, signed in as two real confined sales reps. This was
# two tuples of PATHS fed to `_matches`, which is a SUBTREE match, and the write tuple was matched for
# EVERY METHOD. Two facts rode on one — WHICH path, and WHICH operation on it — so the deployed route
# table serves 39 operations inside these grants' neighbourhoods, 26 of them the shell, and EIGHT of
# the other 13 were granted anyway:
#
#   PUT  /api/v1/core/auth-config     the PLATFORM-WIDE master login-enforcement switch
#   GET  /api/v1/core/failures        the admin Failure Logs, and its grouped / config / review ops
#   GET  /api/v1/core/export-event    the super-admin register of who exported what
#
# The gate built to confine an employee answered True for every one of them, for every confined
# employee of every tenant. Nothing leaked, because each of those handlers holds its own gate — which
# is the whole point: the layer that is supposed to be the confinement was not the thing confining,
# and one forgetful handler under one of these paths would have been reachable with no control noticing.
#
# So each entry names its PATH, the METHODS it grants, and whether the grant reaches the path's
# CHILDREN. A subtree grant enumerates the children it covers and the neighbours it deliberately does
# NOT, so a route mounted under one tomorrow FAILS THE BUILD (harness_rep_surface_lock §6j) instead of
# inheriting a grant nobody reviewed.
ANY_METHOD = "*"


def _universal(path, methods, subtree=False, also=(), not_mine=(), why=""):
    """One universal grant. `also` are the child paths the subtree knowingly covers; `not_mine` are
    the operations served in this neighbourhood that are NOT universal, as "METHOD /path"."""
    return {"path": path, "methods": tuple(methods), "subtree": bool(subtree),
            "also": tuple(also), "not_mine": tuple(not_mine), "why": why}


UNIVERSAL_OPS = (
    _universal("/api/v1/core/me", (ANY_METHOD,), subtree=True, also=(
        "/api/v1/core/me/2fa", "/api/v1/core/me/2fa/settings", "/api/v1/core/me/2fa/start",
        "/api/v1/core/me/2fa/verify", "/api/v1/core/me/password-changed", "/api/v1/core/me/phone",
        "/api/v1/core/me/phone/verify", "/api/v1/core/me/set-password"),
        why="their own identity, 2FA, password and phone. Every operation here is about the CALLER, "
            "which is why this one grant is deliberately a subtree and every method"),
    _universal("/api/v1/core/bootstrap", ("GET",),
               why="the one post-sign-in call that replaces the login waterfall"),
    _universal("/api/v1/core/auth-config", ("GET",),
               not_mine=("PUT /api/v1/core/auth-config",),
               why="the login screen's own config. ★ The PUT is the PLATFORM-WIDE master switch "
                   "(storeops.app_config is a global singleton) and is super-admin only: granting it "
                   "here let any confined employee of any tenant reach the call that turns login "
                   "enforcement off for EVERYBODY"),
    _universal("/api/v1/core/my-tenants", ("GET",), why="which tenants this person may switch to"),
    _universal("/api/v1/core/pending-connections", ("GET",), why="an invitation waiting for them"),
    _universal("/api/v1/core/connect-tenant", ("POST",), why="accepting one"),
    _universal("/api/v1/core/disable-and-switch", ("POST",), why="leaving one"),
    _universal("/api/v1/core/failures", ("POST",), not_mine=(
        "GET /api/v1/core/failures", "GET /api/v1/core/failures/grouped",
        "GET /api/v1/core/failures/config", "PUT /api/v1/core/failures/config",
        "POST /api/v1/core/failures/bulk-review", "PATCH /api/v1/core/failures/{fid}"),
        why="the browser's own error report, which every page may file. ★ The read, the grouped "
            "triage, the config and the review are the ADMIN /failures page and are not the shell"),
    _universal("/api/v1/health", ("GET",), why="the liveness probe"),
    # THE EXPORT GOVERNANCE LOG (Security Controls item 7). Saving a sheet as a PDF is an export, and
    # an export this platform does not record is the gap that control exists to close. `governExport`
    # fails OPEN, so without this grant the file still saves and simply goes UNLOGGED — the worst of
    # the two outcomes.
    #
    # DECLARED HERE, NOT ON A SURFACE, since 2026-11-27. It lived inside the `dropoff` surface's own
    # `api` tuple, beside a comment in this file promising that removing a surface is "a one-line
    # edit of this tuple and nothing else" — so retiring the barcode-rescue tile would have made
    # every OTHER granted page's exports save unlogged, silently. Export governance is not one
    # surface's business: it belongs to every granted page that carries an Export button, which is
    # what a universal grant means. Raised by the security pass on PR #755; no viewer gains or loses
    # reach, because `api_allowed` already unions every surface for every caller.
    _universal("/api/v1/core/export-event", ("POST",),
               not_mine=("GET /api/v1/core/export-event",),
               why="FILING an export in the governance log. The GET is the super-admin register of "
                   "who exported what, and is not the shell"),
    # ── the read-only shell calls ────────────────────────────────────────────────────────────────
    _universal("/api/v1/commcalc/nav-config", ("GET",), why="the menu itself"),
    # ★ WITHDRAWN BY OWNER DIRECTIVE 2027-01-02: "No employee see import health". ★
    #
    # `GET /api/v1/commcalc/setup-documents/gate` was declared here as "the setup confinement the
    # shell asks about", and it is NOT the shell: `setup-gate.setupGateApplies` has always answered
    # `isCompanyAdmin && !isPlatformAdmin`, so the (platform) layout never asks it of a confined
    # employee, and its handler asks `import_health._gate`, which refuses anyone who is not a
    # company admin. The universal list and the handler's own gate disagreed, and for 25 days the
    # access probe reported the disagreement every time it probed `commcalc` (run 343 onward,
    # index §CORE-42.11). The owner ruled: drop the grant rather than widen the page.
    #
    # ★ NO LOCKOUT ★ — nothing is taken from anybody. A confined employee's browser never made this
    # call, and a company admin is not confined by `RepSurfaceMiddleware` at all, so the people who
    # use the setup wizard reach it exactly as before. What changes is what the platform would GRANT
    # if that handler's gate were ever removed.
    #
    # The general fact this instance taught, locked in §6l of `harness_rep_surface_lock.py`: a
    # universal grant is what EVERY signed-in person must reach, so an operation whose own handler
    # asks an administrator-only gate can never be one.
    _universal("/api/v1/storeops/payroll/clock-gate", ("GET",),
               why="the clock-variance confinement the shell asks about"),
    _universal("/api/v1/core/tenant-settings", ("GET",),
               not_mine=("PUT /api/v1/core/tenant-settings",),
               why="the tenant's work-week / pay period. The PUT is the admin's to make"),
    _universal("/api/v1/storeops/stores", ("GET",), subtree=True,
               also=("/api/v1/storeops/stores/geo-pins",),
               not_mine=("POST /api/v1/storeops/stores", "POST /api/v1/storeops/stores/bulk",
                         "PATCH /api/v1/storeops/stores/{store_id}",
                         "PUT /api/v1/storeops/stores/{store_code}/geo-pin"),
               why="the store picker every surface above uses. `geo-pins` is the punch screen's own "
                   "geofence read, scoped to the tenant — it was riding this subtree undeclared, and is "
                   "declared now because the punch screen genuinely needs it"),
    _universal("/api/v1/storeops/employees/visible", ("GET",),
               why="already narrowed server-side to who they may see"),
    _universal("/api/v1/storeops/org/my-span", ("GET",), why="their own span"),
    _universal("/api/v1/storeops/org/my-team", ("GET",), why="their own team"),
)


def universal_for(path, method="GET"):
    """THE one home for "is this operation the shell every signed-in person must reach". Returns the
    grant that admits it, or None. Asked by `api_allowed`, `surface_for_api` and the locks — nobody
    carries their own match."""
    p, m = _norm(path), (method or "GET").upper()
    for o in UNIVERSAL_OPS:
        base = _norm(o["path"])
        if p != base and not (o["subtree"] and p.startswith(base + "/")):
            continue
        if ANY_METHOD in o["methods"] or m in o["methods"]:
            return o
        # HEAD / OPTIONS ride a declared GET: they are the same read, asked without a body.
        if m in _READ_METHODS and "GET" in o["methods"]:
            return o
    return None


def universal_neighbourhood(op_paths):
    """Every operation the given route table serves inside a universal grant's path or subtree, as
    ("METHOD /path", granted). The lock pins this so a NEW route under a grant cannot inherit it
    silently; `op_paths` is an iterable of (method, path) from `core.route_table`."""
    out = {}
    for m, p in op_paths:
        n = _norm(p)
        for o in UNIVERSAL_OPS:
            base = _norm(o["path"])
            if n == base or n.startswith(base + "/"):
                out[f"{(m or '').upper()} {n}"] = universal_for(n, m) is not None
                break
    return out


def surface_grant_bases(surface):
    """The API path bases one SURFACE grants from, as (base, reads_only). `api` admits every
    method; `api_read` admits GET/HEAD/OPTIONS only, and that difference IS a declared refusal of
    the writes underneath, so the neighbourhood has to carry it."""
    out = [(_norm(b), False) for b in (surface.get("api") or ())]
    out += [(_norm(b), True) for b in (surface.get("api_read") or ())]
    return tuple(out)


def surface_reach_perms(surface):
    """The role row that measures a surface's OWN reach. A surface that declares a module is
    default-deny (`module_off`), so asking the ceiling with no row at all answers "refused" for
    every operation it mounts and a census taken that way can never see an over-grant. This turns
    on that surface's module and nothing else — it is a measuring instrument, never a grant."""
    module = surface.get("module")
    return {ROLE_MODULE_KEY: {module: True}} if module else None


def surface_neighbourhood(op_paths):
    """Every operation the given route table serves inside a SURFACE grant's base, per surface, as
    {key: {"METHOD /path": reason}}. `op_paths` is an iterable of (method, path) from
    `core.route_table`. The reasons are the THREE ways the declaration can answer:

        "granted"    the gate admits it for a confined employee
        "carved"     an `api_except` carve-out refuses it — a refusal the surface DECLARES
        "read_only"  a write under an `api_read` base — the method restriction doing its job

    ★ WHY THIS EXISTS (access probe run 367, 2027-01-01, index §CORE-122). ★ A grant is a PATH
    BASE, so what it reaches is whatever the application mounts under it — which the declaration
    cannot know and only the route table can answer. §CORE-75 measured exactly this for the
    UNIVERSAL grants after the probe found the Failure Logs' six admin operations inside one; the
    per-surface grants were left as bare prefixes, and `training` was granting its whole router,
    `POST /seed` included. The census is pinned in `harness_rep_surface.py` §H so that a route
    mounted under a grant tomorrow fails the build until somebody rules on it."""
    out = {}
    for s in SURFACES:
        perms = surface_reach_perms(s)
        bases = surface_grant_bases(s)
        if not bases:
            continue
        for m, p in op_paths:
            n, meth = _norm(p), (m or "").upper()
            hit = [ro for base, ro in bases if n == base or n.startswith(base + "/")]
            if not hit:
                continue
            if api_allowed(n, meth, role_perms=perms):
                reason = "granted"
            elif any(_api_except_matches(n, e) for e in api_exceptions()):
                reason = "carved"
            elif all(hit) and meth not in _READ_METHODS:
                reason = "read_only"
            else:
                reason = "unruled"
            out.setdefault(s["key"], {})[f"{meth} {n}"] = reason
    return out


# ── 3. THE LANDING ────────────────────────────────────────────────────────────────────────────────
# The page a confined employee AND a store manager land on (owner: "when the sales reps or the store
# manager logs in they land on that landing page"). A store manager is not confined — only their
# landing changes — so the two facts are deliberately separate names.
LANDING_PAGE = "/my"
# WHO LANDS THERE is derived from the role's own CONFIG, never from a role NAME, because a role name
# is a tenant's word and this must hold for every tenant: an individual contributor (the reps), and
# any role whose scope is a single store (the store managers — "the store manager logs in they land
# on that landing page"). A market/company role keeps the landing its role row declares.
LANDING_SCOPES = ("store",)


def landing_applies(is_individual_contributor, scope=None):
    """Does the tiled landing replace this viewer's configured home?"""
    return bool(is_individual_contributor) or str(scope or "") in LANDING_SCOPES

_READ_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def _norm(path):
    p = str(path or "").split("?")[0].rstrip("/")
    return p or "/"


def _matches(path, prefixes):
    p = _norm(path)
    for pre in prefixes:
        pre = _norm(pre)
        if p == pre or p.startswith(pre + "/"):
            return True
    return False


# ── TILE DESTINATIONS ─────────────────────────────────────────────────────────────────────────────
# A `pages` entry is a PERMISSION PATTERN, not an address: `"/employee/**"` says "that page and
# everything below it". A browser cannot navigate to a pattern.
#
# THE DEFECT THIS EXISTS TO KILL (reported 2026-11-27 by the owner, on NY Logistics and then on every
# tenant): `tiles()` published `pages[0]` verbatim as the tile's link, so "My commissions" linked to
# the literal `/employee/**` and "Clock in / out" to `/my/**`. Both are the app's 404. The gate could
# not catch it — `page_allowed("/employee/**")` is TRUE, because the literal `/**` reads as a child
# of `/employee` and the subtree grant admits its children. A default-deny gate answers a
# wrong-SHAPED question with a confident yes.
#
# TWO facts were being guessed from one, and both are now declared:
#   1. the ADDRESS of a pattern — `tile_page()` below is its one home, dereferenced by `tiles()` AND
#      by the locks, so no caller carries its own `[:-3]`;
#   2. WHICH page a tile opens — never "the first grant". The clock's first grant is `/my`, the
#      landing the tile sits on; the punch is at `/portal`. Every tiled surface states its own
#      `tile_page`, and there is NO fallback to `pages[0]`: a tile that has not said where it goes
#      must not be able to answer.
def tile_page(entry):
    """The navigable address of a page-grammar entry. `"/helpdesk/**"` → `"/helpdesk"` (a page
    subtree includes its base, see `page_allowed`), an exact entry is already its own address."""
    e = str(entry or "")
    return _norm(e[: -len(SUBTREE)]) if e.endswith(SUBTREE) else _norm(e)


def tiles(role_perms=None, nav_hidden=None):
    """The landing page's tiles, in declaration order. Label, icon, page and plain-words `what`.
    `page` is an ADDRESS a browser can open, never a permission pattern.

    `role_perms` is the role's own permissions row. A tile whose destination that role has switched
    off is not published — the same subtraction the page list and the API gate make, from the same
    one answer, so the landing page cannot offer a door the server has closed."""
    return tuple({"key": s["key"], "label": s["label"], "icon": s["icon"],
                  "page": tile_page(s["tile_page"]) if s.get("tile_page") else None,
                  "what": s["what"]}
                 for s in SURFACES
                 if s.get("tile") and not module_off(s, role_perms)
                 and (s.get("never_off")
                      or not page_off(tile_page(s.get("tile_page") or ""),
                                      role_perms, nav_hidden)))


# ── THE ADMIN'S OWN SWITCH — A GRANT HERE IS A MAXIMUM, NEVER A MANDATE ──────────────────────────
# OWNER 2026-11-27: *"i disaables my targets from ny logistics sales reps but it still shows up"*.
# He had turned My Targets off for that role on the Roles screen, and the tile stayed, the page
# opened and the API answered.
#
# THE CLASS, stated so nobody re-derives it. This module was built to stop a confined employee
# reaching a manager screen, so it answers ONE question — "is this page/route part of an individual
# contributor's surface?" — and it answered it as the WHOLE truth: `canSeeItem` hands a confined
# viewer straight to `repPageAllowed` and the API gate asks `api_allowed` alone, so the per-function
# switches an admin ticks for that role were never consulted for the one kind of viewer whose menu
# is built from this file. A tenant's own administrator could not take away what this declaration
# gave. A ceiling read as a floor.
#
# DELIBERATELY ONE-DIRECTIONAL. A switch here can only SUBTRACT. An admin ticking a page ON for a
# confined role does not widen their reach past this declaration — widening by configuration is
# exactly what §CORE-33 exists to prevent, and the API gate would refuse what the menu offered. So
# `False` closes a surface and nothing else opens one.
#
# WHAT A SWITCH IS. `roles.permissions["pages"]["/commcalc/targets/my"] is False` — the per-function
# override the Roles screen already writes, keyed by the page's NAV href, which is the same key
# `canSeeItem` reads for every other viewer. No new storage, no new vocabulary, no migration.
ROLE_PAGE_SWITCH_KEY = "pages"
#: AND the MODULE map on the same row — `roles.permissions["modules"]["pos"] is True` — which the
#: Roles screen has always written and which this file never read (§POS-23). A surface that declares
#: `module` is granted only while this says so; every other surface ignores it. Same storage, same
#: vocabulary, no migration.
ROLE_MODULE_KEY = "modules"


def switched_off(role_perms, address):
    """Has this role's own per-function switch turned this page address OFF? Only an explicit
    `False` counts: an absent key and a `True` both leave the declaration exactly as it is."""
    sw = (role_perms or {}).get(ROLE_PAGE_SWITCH_KEY)
    if not isinstance(sw, dict):
        return False
    return sw.get(_norm(address)) is False


# ── AND THE TENANT'S BUSINESS TYPE ───────────────────────────────────────────────────────────────
# OWNER 2026-11-27: *"barcode resue does not belong to the wireless stors it is only for the ups
# store"*, checking a rep of the NY LOGISTICS tenant — which is registered as The UPS Store.
#
# THE CLASS, and it is the third subtraction this file has had to learn: WHAT A TENANT IS was already
# declared (`core.tenant_vertical.nav_hidden`, index §35) and already obeyed by the sidebar through
# `verticals.href_hidden` — the tiles simply never asked. A business type that hides a page cannot
# have a tile that opens it, or the one viewer with no menu is the only one still offered it.
#
# Dereferenced, never re-derived: `nav_hidden` reaches `/me` on the SAME tenant payload the nav gate
# reads, and the matching rule is `verticals.href_hidden` itself — this file spells no vertical key
# and no page of one (RULE TWO), which is why the UPS/wireless split is a config row and not code.
def page_off(address, role_perms=None, nav_hidden=None):
    """THE one answer to "is this page subtracted for this viewer": the ROLE's own switch, or the
    TENANT's business type. Both can only subtract — neither can open a page the declaration
    refuses. Nothing else may ask either question."""
    if switched_off(role_perms, address):
        return True
    if nav_hidden:
        from app.modules.core import verticals as _vert    # pure matching rule, no I/O
        return bool(_vert.href_hidden(_norm(address), nav_hidden))
    return False


def module_off(surface, role_perms):
    """Has this role's permissions row withheld the MODULE a surface declares? Only a surface that
    NAMES a module is asked (§POS-23) — every other surface answers False, byte-identical.

    DEFAULT DENY, which is the opposite posture to the per-page switch above and deliberately so: a
    page switch SUBTRACTS a screen a role already has, while a declared module is the admin's own
    statement that this role does this job. An absent key is not a yes. The register declares one
    because its grant reaches a cash drawer and a customer's money.

    `never_off` wins, as everywhere else (★ NO LOCKOUT ★)."""
    module = surface.get("module")
    if not module or surface.get("never_off"):
        return False
    modules = (role_perms or {}).get(ROLE_MODULE_KEY)
    if not isinstance(modules, dict):
        return True
    value = modules.get(module)
    if isinstance(value, bool):
        return not value
    return str(value or "").strip().lower() not in ("true", "t", "1", "yes", "on")


def surface_switched_off(surface, role_perms, nav_hidden=None):
    """Is this whole surface off for this role? Only when EVERY page it declares is switched off —
    denying the time-off REQUEST FORM must not also take away the schedule it sits beside. A
    surface marked `never_off` is never off (★ NO LOCKOUT ★: a forced password change must not be
    switchable, or the role it is switched off for cannot sign in and fix anything).

    A surface that declares a MODULE is also off while the role's row withholds it (`module_off`),
    and that one is asked even when no switches were read at all — an absent permissions row is an
    absent grant for a surface that asked to be granted explicitly."""
    if surface.get("never_off"):
        return False
    if module_off(surface, role_perms):
        return True
    if not role_perms and not nav_hidden:
        return False
    addrs = [tile_page(p) for p in (surface.get("pages") or ())]
    if not addrs:
        return False
    return all(page_off(a, role_perms, nav_hidden) for a in addrs)


# ── PAGE GRAMMAR ──────────────────────────────────────────────────────────────────────────────────
# A `pages` entry is one of exactly two things, and nothing is implied:
#   "/storeops/timeoff"   EXACT — that page and no other. A page's NEIGHBOURS are never implied.
#   "/helpdesk/**"        that page AND everything below it (a ticket's own page, a flowchart).
# `page_except` carves a manager screen out of a subtree, stated beside the grant that would
# otherwise admit it. There is no third form and no prefix match on a page's PARENT — the parent
# prefix is the defect this module exists to kill.
SUBTREE = "/**"


def pages(role_perms=None, nav_hidden=None):
    """Every page entry a confined employee may open, deduped, in declaration order — in the grammar
    above. This is the list `/me` hands the browser; `lib/rbac.ts` holds no copy of it.

    With `role_perms`, a page this role has switched off is dropped — one page at a time, so an
    admin can close the time-off form without closing the schedule beside it."""
    out, seen = [], set()
    for s in SURFACES:
        # A surface whose declared MODULE this role's row withholds publishes no page at all — the
        # same one answer the tiles and the API gate ask, so the three cannot disagree (§POS-23).
        if module_off(s, role_perms):
            continue
        for p in s["pages"]:
            if s.get("never_off") or not page_off(tile_page(p), role_perms, nav_hidden):
                if p not in seen:
                    seen.add(p)
                    out.append(p)
    return tuple(out)


def page_exceptions():
    """Every manager screen carved out of a declared subtree."""
    out = []
    for s in SURFACES:
        out.extend(s.get("page_except") or ())
    return tuple(out)


def _page_entry_matches(path, entry):
    p, e = _norm(path), str(entry or "")
    if e.endswith(SUBTREE):
        base = _norm(e[: -len(SUBTREE)])
        return p == base or p.startswith(base + "/")
    return p == _norm(e)


def page_allowed(path, role_perms=None, nav_hidden=None):
    """May a confined employee open this PAGE? One of the declared entries must match in the grammar
    above, and no carve-out may. `/my/**` admits `/my/anything`; `/helpdesk/**` does NOT admit
    `/helpdesk/settings`; `/storeops/timeoff` does NOT admit `/storeops/timeclock`. With
    `role_perms`, a page that role has switched off is not among the entries."""
    if any(_page_entry_matches(path, e) for e in page_exceptions()):
        return False
    return any(_page_entry_matches(path, e) for e in pages(role_perms, nav_hidden))


def _api_except_matches(path, entry):
    """A carve-out entry against a path. Two forms, and the `/**` one differs from the page side ON
    PURPOSE: `"/api/v1/storeops/time-off/**"` is everything STRICTLY BELOW that collection, not the
    collection itself, because the grant being carved IS the collection — the POST that asks. A page
    subtree includes its base (`/helpdesk/**` is the ticket list too); an API member carve-out must
    not, or carving the approve would also refuse the ask. An exact entry is that path alone."""
    p, e = _norm(path), str(entry or "")
    if e.endswith(SUBTREE):
        return p.startswith(_norm(e[: -len(SUBTREE)]) + "/")
    return p == _norm(e)


def api_exceptions():
    """Every manager route carved out of a granted API prefix, in the grammar above."""
    out = []
    for s in SURFACES:
        out.extend(s.get("api_except") or ())
    return tuple(out)


def api_allowed(path, method="GET", role_perms=None, nav_hidden=None):
    """May a confined employee's browser call this API path with this method? DEFAULT DENY.

    A carve-out is asked FIRST and refuses outright, exactly as `page_allowed` does — a grant made
    for the POST that ASKS must never carry the PATCH that ANSWERS. The carve-out is absolute
    rather than per-surface: a route one surface calls a manager's is not an employee's because a
    second grant happens to overlap it.

    With `role_perms`, a surface whose every page this role has switched off grants nothing: the
    screen is gone, so the calls it makes are not this role's either. The UNIVERSAL calls are never
    subtracted — they are the shell, and refusing one would lock the person out rather than confine
    them (★ NO LOCKOUT ★)."""
    m = (method or "GET").upper()
    if any(_api_except_matches(path, e) for e in api_exceptions()):
        return False
    if universal_for(path, m) is not None:
        return True
    for s in SURFACES:
        if surface_switched_off(s, role_perms, nav_hidden):
            continue
        if _matches(path, s["api"]):
            return True
        if m in _READ_METHODS and _matches(path, s["api_read"]):
            return True
    return False


def surface_for_api(path, method="GET", role_perms=None, nav_hidden=None):
    """Which declared surface admits this API path (for a trace / an explanation). None when none
    does, which is exactly when the gate refuses."""
    m = (method or "GET").upper()
    if any(_api_except_matches(path, e) for e in api_exceptions()):
        return None
    if universal_for(path, m) is not None:
        return "universal"
    for s in SURFACES:
        if surface_switched_off(s, role_perms, nav_hidden):
            continue
        if _matches(path, s["api"]) or (m in _READ_METHODS and _matches(path, s["api_read"])):
            return s["key"]
    return None


def api_switchable(path, method="GET"):
    """Could a ROLE's own switch close this API path? True only when the path is granted by a
    surface that has pages and is not `never_off` — i.e. when the answer depends on the role's
    permissions row and the gate therefore has to read it.

    This exists for the API middleware's hot path, which asks `api_allowed` BEFORE it resolves any
    identity: a universal shell call stays I/O-free, and only a surface call pays for the role read.
    Without it, honouring the switch would have meant an identity resolution on every request."""
    if not api_allowed(path, method):
        return False                      # already refused; nothing left for a switch to close
    key = surface_for_api(path, method)
    if key in (None, "universal"):
        return False
    for s in SURFACES:
        if s["key"] == key:
            return bool(s.get("pages")) and not s.get("never_off")
    return False


def refusal(path, method="GET", role_perms=None, nav_hidden=None):
    """The sentence a refused caller is told. It names what they CAN do rather than what they cannot,
    because the person reading it is an employee who has done nothing wrong."""
    labels = ", ".join(t["label"] for t in tiles(role_perms, nav_hidden))
    return (f"This is not part of your access. {method} {_norm(path)} belongs to a manager screen. "
            f"What you can use: {labels}.")


def viewer_payload(is_individual_contributor, scope=None, role_perms=None, nav_hidden=None):
    """What `/me` carries, or None for a viewer neither confined nor landed — so an older browser and
    a market/company role are byte-identical to today. The browser never re-derives either fact:
    `confined` says whether its reach is this list, `landing` says where it drops them."""
    confined = bool(is_individual_contributor)
    if not landing_applies(confined, scope):
        return None
    out = {"confined": confined, "landing": LANDING_PAGE, "tiles": [dict(t) for t in tiles(role_perms, nav_hidden)]}
    if confined:
        out["page_except"] = list(page_exceptions())
    # A store manager lands here but is NOT confined, so handing them a page allowlist would be a
    # second, wrong answer about their reach. Only a confined viewer gets one.
    if confined:
        out["pages"] = list(pages(role_perms, nav_hidden))
    return out
