"""Coverage for the routes in openvols.api.routers, backed by a real (in-memory) Store.

The client fixture runs the app's lifespan so each test gets a fresh, empty
MemoryStore -- state never leaks between tests.
"""

import itertools

import fastapi.testclient
import pytest

from openvols import models
from openvols.api import auth, routers

_LOGIN_USER_BODY = {
    "first_name": "Login",
    "last_name": "User",
    "email": "login@example.org",
    "email_reminders": True,
    "phone": "+12025550182",
    "phone_reminders": True,
}


@pytest.fixture
def client(monkeypatch):
    """
    A client signed in as the bootstrap super admin, so CRUD coverage can reach
    every route. Gating is covered by the role tests at the end of this module.
    """
    monkeypatch.setenv("OPENVOLS_API_BOOTSTRAP_ADMIN_EMAIL", _LOGIN_USER_BODY["email"])
    auth.settings.cache_clear()

    # https base_url: the default Secure cookie policy means httpx's cookie
    # jar won't echo the cookie back on a later request over plain http.
    with fastapi.testclient.TestClient(routers.app, base_url="https://testserver") as client:
        client.get("/api/auth/validate", params={"token": _LOGIN_USER_BODY["email"]})
        yield client

    auth.settings.cache_clear()


@pytest.fixture
def anonymous_client():
    with fastapi.testclient.TestClient(routers.app, base_url="https://testserver") as client:
        yield client


@pytest.fixture
def dependency_down(anonymous_client):
    """Override one health dependency to report itself down, then restore it.

    dependency_overrides lives on the module-level app singleton, so an override
    left in place leaks into every later test. That is exactly what made these
    cases fail as a pair while each passed alone: the first case's dead store
    was still installed when the second case ran.
    """
    installed = []

    def install(dependency, stub):
        anonymous_client.app.dependency_overrides[dependency] = lambda: stub
        installed.append(dependency)

        return anonymous_client

    yield install

    for dependency in installed:
        anonymous_client.app.dependency_overrides.pop(dependency, None)


# ---- Payload fixtures ------------------------------------------------------
# Each *_body fixture returns a dict shaped like the corresponding request
# model. Models reference other aggregates by id (see models.py), so fixtures
# that need one (e.g. a Role's user_id) create the referenced
# resource through the API first via an *_id fixture.


@pytest.fixture
def user_body():
    return {
        "first_name": "Jane",
        "last_name": "Doe",
        "email": "jane@example.org",
        "email_reminders": True,
        "phone": "+12025550182",
        "phone_reminders": True,
    }


@pytest.fixture
def user_id(client, user_body):
    return client.post("/api/users", json=user_body).json()["id"]


@pytest.fixture
def role_body(user_id):
    return {"user_id": user_id, "type": 0}


@pytest.fixture
def location_body():
    return {
        "name": "Community Center",
        "address": "123 Main St",
        "city": "Springfield",
        "state": "IL",
        "postal_code": "62701",
        "country": "US",
    }


@pytest.fixture
def location_id(client, location_body):
    return client.post("/api/locations", json=location_body).json()["id"]


@pytest.fixture
def agreement_body():
    return {
        "title": "Volunteer Waiver",
        "description": "Standard liability waiver",
        "content": "By participating in this opportunity you agree to the terms outlined here.",
        "valid": "2026-01-01T00:00:00Z",
        "invalid": "2027-01-01T00:00:00Z",
        "cadence": "per_opportunity",
    }


@pytest.fixture
def opportunity_body(location_id, user_id):
    return {
        "title": "Park Cleanup",
        "description": (
            "Join volunteers for a community cleanup at the park: picking up litter, "
            "weeding garden beds, repainting benches, and clearing walking trails."
        ),
        "location_id": location_id,
        "start": "2026-06-01T09:00:00Z",
        "end": "2026-06-01T12:00:00Z",
        "public": True,
        "open": True,
        "cancelled": False,
        "completed": False,
        "contact_id": user_id,
        "capacity": 10,
        "notes": "",
        "auto_approve_registrants": True,
        "auto_approve_waiters": True,
    }


# ---- CRUD route coverage ----------------------------------------------------
# users/roles/locations/agreements/opportunities all share the
# same create/list/get/update/delete shape, so the coverage is parametrized
# instead of duplicated per model. Participants are covered separately below
# since registration -- not a plain create -- is how they come into being.

RESOURCES = [
    ("users", "user_body"),
    ("roles", "role_body"),
    ("locations", "location_body"),
    ("agreements", "agreement_body"),
    ("opportunities", "opportunity_body"),
]


@pytest.mark.parametrize("resource, body_fixture", RESOURCES)
def test_create(client, request, resource, body_fixture):
    body = request.getfixturevalue(body_fixture)

    response = client.post(f"/api/{resource}", json=body)

    assert response.status_code == 200
    assert response.json()["id"]


@pytest.mark.parametrize("resource, body_fixture", RESOURCES)
def test_list(client, resource, body_fixture):
    response = client.get(f"/api/{resource}")

    assert response.status_code == 200
    if resource == "users":
        # The client fixture's login user is already in the store.
        assert [u["email"] for u in response.json()["users"]] == [_LOGIN_USER_BODY["email"]]
    elif resource == "roles":
        # As is their bootstrapped super admin role.
        assert [r["type"] for r in response.json()["roles"]] == [SUPER_ADMIN.value]
    else:
        assert response.json() == {resource: []}


@pytest.mark.parametrize("resource, body_fixture", RESOURCES)
def test_get(client, request, resource, body_fixture):
    body = request.getfixturevalue(body_fixture)
    created = client.post(f"/api/{resource}", json=body).json()

    response = client.get(f"/api/{resource}/{created['id']}")

    assert response.status_code == 200
    assert response.json()["id"] == created["id"]


@pytest.mark.parametrize("resource, body_fixture", RESOURCES)
def test_get_not_found(client, resource, body_fixture):
    response = client.get(f"/api/{resource}/00000")

    assert response.status_code == 404


@pytest.mark.parametrize("resource, body_fixture", RESOURCES)
def test_update(client, request, resource, body_fixture):
    body = request.getfixturevalue(body_fixture)
    created = client.post(f"/api/{resource}", json=body).json()

    response = client.patch(f"/api/{resource}/{created['id']}", json=body)

    assert response.status_code == 200
    assert response.json()["id"] == created["id"]


def test_create_user_duplicate_email_conflicts(client):
    response = client.post("/api/users", json=_LOGIN_USER_BODY)

    assert response.status_code == 409


def test_create_user_duplicate_email_differing_case_conflicts(client):
    body = {**_LOGIN_USER_BODY, "email": "LOGIN@example.org"}

    response = client.post("/api/users", json=body)

    assert response.status_code == 409


def test_update_user_to_taken_email_conflicts(client, user_id, user_body):
    body = {**user_body, "email": _LOGIN_USER_BODY["email"]}

    response = client.patch(f"/api/users/{user_id}", json=body)

    assert response.status_code == 409


# ---- Participants / registration engine -------------------------------------


@pytest.fixture
def registered_participant(client, user_body, opportunity_body):
    """Create a user and an opportunity, then register the user for it."""
    # opportunity_body's contact already owns user_body's email.
    user = client.post("/api/users", json={**user_body, "email": "participant@example.org"}).json()
    opportunity = client.post("/api/opportunities", json=opportunity_body).json()

    response = client.post(
        "/api/participants",
        json={"user_id": user["id"], "opportunity_id": opportunity["id"]},
    )
    return response.json()


def test_register_participant(registered_participant):
    assert registered_participant["id"]
    assert registered_participant["approved"] is True  # opportunity_body has capacity=10
    assert registered_participant["cancelled"] is False


def test_get_participant(client, registered_participant):
    response = client.get(f"/api/participants/{registered_participant['id']}")

    assert response.status_code == 200
    assert response.json()["id"] == registered_participant["id"]


def test_list_participants(client, registered_participant):
    response = client.get("/api/participants")

    assert response.status_code == 200
    assert [p["id"] for p in response.json()["participants"]] == [registered_participant["id"]]


def test_update_participant(client, registered_participant):
    body = {**registered_participant, "attended": True}

    response = client.patch(f"/api/participants/{registered_participant['id']}", json=body)

    assert response.status_code == 200
    assert response.json()["attended"] is True


def test_cancel_participant(client, registered_participant):
    response = client.post(f"/api/participants/{registered_participant['id']}/cancel")

    assert response.status_code == 200
    assert response.json()["cancelled"] is True
    assert response.json()["approved"] is False


def test_registration_waitlists_over_capacity(client, user_body, opportunity_body):
    opportunity_body = {**opportunity_body, "capacity": 1}
    opportunity = client.post("/api/opportunities", json=opportunity_body).json()

    first_user = client.post("/api/users", json={**user_body, "email": "first@example.org"}).json()
    second_user = client.post(
        "/api/users", json={**user_body, "email": "second@example.org"}
    ).json()

    first = client.post(
        "/api/participants",
        json={"user_id": first_user["id"], "opportunity_id": opportunity["id"]},
    ).json()
    second = client.post(
        "/api/participants",
        json={"user_id": second_user["id"], "opportunity_id": opportunity["id"]},
    ).json()

    assert first["approved"] is True
    assert second["approved"] is False  # waitlisted, capacity is 1

    client.post(f"/api/participants/{first['id']}/cancel")

    promoted = client.get(f"/api/participants/{second['id']}").json()
    assert promoted["approved"] is True


# ---- Auth routes -------------------------------------------------------------


def test_login(client):
    response = client.post("/api/auth/login", json={"email": "jane@example.org"})

    assert response.status_code == 200


# /api/auth/validate's cookie-issuing behavior is covered in tests/unit/test_auth.py.


# ---- Route gates (#66) ------------------------------------------------------
# Every route the TDD marks authenticated, with the least role it takes. Each
# must 401 without credentials, 403 one tier below its role, and get past the
# gate at it. Bodies and ids don't matter for that -- the gate runs before the
# handler ever sees them -- so a placeholder id is enough. Routes that also
# check ownership are covered with real resources further down.

USER, MANAGER, ADMIN, SUPER_ADMIN = models.RoleType

GATED_ROUTES = [
    ("GET", "/api/users", MANAGER),
    ("GET", "/api/users/1", MANAGER),
    ("PATCH", "/api/users/1", USER),
    ("DELETE", "/api/users/1", USER),
    ("POST", "/api/roles", SUPER_ADMIN),
    ("GET", "/api/roles", USER),
    ("GET", "/api/roles/1", USER),
    ("PATCH", "/api/roles/1", SUPER_ADMIN),
    ("DELETE", "/api/roles/1", SUPER_ADMIN),
    ("POST", "/api/locations", ADMIN),
    ("PATCH", "/api/locations/1", ADMIN),
    ("POST", "/api/agreements", ADMIN),
    ("GET", "/api/agreements", MANAGER),
    ("GET", "/api/agreements/1", USER),
    ("PATCH", "/api/agreements/1", ADMIN),
    ("POST", "/api/opportunities", MANAGER),
    ("PATCH", "/api/opportunities/1", MANAGER),
    ("POST", "/api/participants", USER),
    ("GET", "/api/participants/1", MANAGER),
    ("PATCH", "/api/participants/1", MANAGER),
    ("POST", "/api/participants/1/cancel", USER),
    ("POST", "/api/api-keys", ADMIN),
    ("GET", "/api/api-keys", ADMIN),
    ("POST", "/api/api-keys/1/rotate", ADMIN),
    ("DELETE", "/api/api-keys/1", ADMIN),
]

_ELEVATED_ROUTES = [route for route in GATED_ROUTES if route[2] is not USER]
_BELOW = {MANAGER: USER, ADMIN: MANAGER, SUPER_ADMIN: ADMIN}


@pytest.fixture
def sign_in_as(client):
    """Switch `client` to a new user holding `role`, returning their id."""
    store = routers.app.state.store
    emails = (f"user{n}@example.org" for n in itertools.count())

    async def sign_in(role: models.RoleType) -> int:
        user = await store.users.create(
            models.User(
                first_name="Test",
                last_name="User",
                email=next(emails),
                email_reminders=False,
                phone_reminders=False,
            )
        )

        if role is not USER:
            await store.roles.create(models.Role(user_id=user.id, type=role))

        session = await store.sessions.create(user.id)
        # Cleared first: the jar would otherwise send the super admin's cookie too.
        client.cookies.clear()
        client.cookies.set(auth.COOKIE_NAME, session.token)

        return user.id

    return sign_in


@pytest.mark.parametrize("method, path, role", GATED_ROUTES)
def test_requires_authentication(anonymous_client, method, path, role):
    response = anonymous_client.request(method, path, json={})

    assert response.status_code == 401


@pytest.mark.parametrize("method, path, role", _ELEVATED_ROUTES)
async def test_below_role_is_403(client, sign_in_as, method, path, role):
    await sign_in_as(_BELOW[role])

    response = client.request(method, path, json={})

    assert response.status_code == 403


@pytest.mark.parametrize("method, path, role", _ELEVATED_ROUTES)
async def test_role_passes_gate(client, sign_in_as, method, path, role):
    await sign_in_as(role)

    response = client.request(method, path, json={})

    # Past the gate, a placeholder body or id fails validation or lookup.
    assert response.status_code not in (401, 403)


def test_garbage_cookie_is_401(anonymous_client):
    anonymous_client.cookies.set(auth.COOKIE_NAME, "garbage")

    response = anonymous_client.get("/api/users")

    assert response.status_code == 401


def test_public_route_works_for_anonymous_client(anonymous_client):
    response = anonymous_client.get("/api/opportunities")

    assert response.status_code == 200


# ---- Ownership: a user's own resources, or an elevated role ------------------


async def test_user_updates_own_profile(client, sign_in_as, user_body):
    user_id = await sign_in_as(USER)
    body = {**user_body, "email": "renamed@example.org"}

    response = client.patch(f"/api/users/{user_id}", json=body)

    assert response.status_code == 200


async def test_user_cannot_update_another_user(client, sign_in_as, user_id, user_body):
    await sign_in_as(MANAGER)

    response = client.patch(f"/api/users/{user_id}", json=user_body)

    assert response.status_code == 403


async def test_admin_updates_another_user(client, sign_in_as, user_id, user_body):
    await sign_in_as(ADMIN)

    response = client.patch(f"/api/users/{user_id}", json=user_body)

    assert response.status_code == 200


async def test_user_cannot_delete_another_user(client, sign_in_as, user_id):
    await sign_in_as(MANAGER)

    response = client.delete(f"/api/users/{user_id}")

    assert response.status_code == 403


@pytest.fixture
def opportunity_id(client, opportunity_body):
    return client.post("/api/opportunities", json=opportunity_body).json()["id"]


async def test_user_registers_self(client, sign_in_as, opportunity_id):
    user_id = await sign_in_as(USER)
    body = {"user_id": user_id, "opportunity_id": opportunity_id}

    response = client.post("/api/participants", json=body)

    assert response.status_code == 200


async def test_user_cannot_register_another_user(client, sign_in_as, user_id, opportunity_id):
    await sign_in_as(USER)
    body = {"user_id": user_id, "opportunity_id": opportunity_id}

    response = client.post("/api/participants", json=body)

    assert response.status_code == 403


async def test_manager_registers_another_user(client, sign_in_as, user_id, opportunity_id):
    await sign_in_as(MANAGER)
    body = {"user_id": user_id, "opportunity_id": opportunity_id}

    response = client.post("/api/participants", json=body)

    assert response.status_code == 200


async def test_user_cancels_own_registration(client, sign_in_as, opportunity_id):
    user_id = await sign_in_as(USER)
    body = {"user_id": user_id, "opportunity_id": opportunity_id}
    participant = client.post("/api/participants", json=body).json()

    response = client.post(f"/api/participants/{participant['id']}/cancel")

    assert response.status_code == 200
    assert response.json()["cancelled"] is True


async def test_user_cannot_cancel_another_registration(client, sign_in_as, registered_participant):
    await sign_in_as(USER)

    response = client.post(f"/api/participants/{registered_participant['id']}/cancel")

    assert response.status_code == 403


async def test_manager_cancels_another_registration(client, sign_in_as, registered_participant):
    await sign_in_as(MANAGER)

    response = client.post(f"/api/participants/{registered_participant['id']}/cancel")

    assert response.status_code == 200


async def test_user_cannot_approve_own_registration(client, sign_in_as, opportunity_id):
    user_id = await sign_in_as(USER)
    body = {"user_id": user_id, "opportunity_id": opportunity_id}
    participant = client.post("/api/participants", json=body).json()

    response = client.patch(
        f"/api/participants/{participant['id']}", json={**participant, "approved": True}
    )

    assert response.status_code == 403


# ---- Roles visibility -----------------------------------------------------------


@pytest.fixture
def other_role(client, user_id):
    """A role belonging to someone other than whoever signs in next."""
    return client.post("/api/roles", json={"user_id": user_id, "type": MANAGER.value}).json()


async def test_user_lists_only_own_roles(client, sign_in_as, other_role):
    user_id = await sign_in_as(MANAGER)

    roles = client.get("/api/roles").json()["roles"]

    assert [role["user_id"] for role in roles] == [user_id]


async def test_user_cannot_see_another_users_role(client, sign_in_as, other_role):
    await sign_in_as(MANAGER)

    response = client.get(f"/api/roles/{other_role['id']}")

    assert response.status_code == 404


async def test_admin_lists_every_role(client, sign_in_as, other_role):
    await sign_in_as(ADMIN)

    roles = client.get("/api/roles").json()["roles"]

    assert other_role["id"] in [role["id"] for role in roles]


async def test_admin_sees_another_users_role(client, sign_in_as, other_role):
    await sign_in_as(ADMIN)

    response = client.get(f"/api/roles/{other_role['id']}")

    assert response.status_code == 200


def test_delete_role_revokes_it(client, user_id, other_role):
    response = client.delete(f"/api/roles/{other_role['id']}")

    assert response.status_code == 204
    assert client.get(f"/api/roles/{other_role['id']}").status_code == 404


# liveness/readiness


class _DownStore:
    """A Store whose health check reports the database unreachable"""

    class health:
        @staticmethod
        async def get() -> bool:
            return False


class _DownEmailSender:
    """An EmailSender whose check reports the provider unreachable"""

    async def check(self) -> bool:
        return False


def test_liveness(anonymous_client):
    response = anonymous_client.get("/api/_health/live")

    assert response.status_code == 200
    assert response.json() == {"status": "live", "checks": {}}


def test_readiness(anonymous_client):
    response = anonymous_client.get("/api/_health/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ready", "checks": {"db": True, "email": True}}


@pytest.mark.parametrize(
    "dependency, stub, checks",
    [
        (routers.dependencies.get_store, _DownStore(), {"db": False, "email": True}),
        (routers.dependencies.get_email_sender, _DownEmailSender(), {"db": True, "email": False}),
    ],
)
def test_readiness_reports_a_down_dependency(dependency_down, dependency, stub, checks):
    # Only one dependency is overridden per case. The other stays real --
    # MemoryStore and FileEmailSender both report healthy -- which is what makes
    # the asymmetric `checks` assertion meaningful.
    client = dependency_down(dependency, stub)

    response = client.get("/api/_health/ready")

    assert response.status_code == 503
    assert response.json() == {"status": "not_ready", "checks": checks}


def test_readiness_is_healthy_after_an_override_test(anonymous_client):
    """Guards the leak: a stale dependency_overrides entry used to poison this."""
    response = anonymous_client.get("/api/_health/ready")

    assert response.status_code == 200


# ---- What GET /api/participants shows each caller -------------------------------


@pytest.fixture
def registration(client, user_id, opportunity_id):
    """user_id registered for opportunity_id, as the API returned it."""
    return client.post(
        "/api/participants", json={"user_id": user_id, "opportunity_id": opportunity_id}
    ).json()


def test_anonymous_sees_only_counts(client, registration, opportunity_id):
    client.cookies.clear()

    response = client.get("/api/participants")

    assert response.status_code == 200
    assert response.json() == {
        "counts": [{"opportunity_id": opportunity_id, "approved": 1, "waitlisted": 0}],
        "participants": [],
    }


async def test_user_sees_counts_and_own_rows(client, sign_in_as, registration, opportunity_id):
    user_id = await sign_in_as(USER)
    mine = client.post(
        "/api/participants", json={"user_id": user_id, "opportunity_id": opportunity_id}
    ).json()

    listing = client.get("/api/participants").json()

    assert listing["counts"] == [{"opportunity_id": opportunity_id, "approved": 2, "waitlisted": 0}]
    assert [p["id"] for p in listing["participants"]] == [mine["id"]]


async def test_manager_sees_every_row(client, sign_in_as, registration):
    await sign_in_as(MANAGER)

    listing = client.get("/api/participants").json()

    assert [p["id"] for p in listing["participants"]] == [registration["id"]]


def test_stale_cookie_lists_as_anonymous(client, registration):
    client.cookies.clear()
    client.cookies.set(auth.COOKIE_NAME, "expired-or-revoked")

    response = client.get("/api/participants")

    assert response.status_code == 200
    assert response.json()["participants"] == []


def test_bad_api_key_lists_as_401(client, registration):
    response = client.get("/api/participants", headers={"Authorization": "ApiKey ov_nope"})

    assert response.status_code == 401
