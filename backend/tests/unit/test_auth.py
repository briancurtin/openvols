"""
Coverage for openvols.api.auth: cookie mechanics and API keys.

Cookie-authenticated access is exercised end to end via the protected routes in
tests/unit/test_routes.py; this module covers the cookie flags /api/auth/validate
and /api/auth/logout set, and the /api/api-keys routes and Authorization header.
"""

import http.cookies
from datetime import UTC, datetime, timedelta

import fastapi.testclient
import pytest

from openvols import data, models
from openvols.api import auth, routers


@pytest.fixture
def client():
    # https base_url: the default Secure cookie policy means httpx's cookie
    # jar won't echo the cookie back on a later request over plain http.
    with fastapi.testclient.TestClient(routers.app, base_url="https://testserver") as client:
        yield client


@pytest.fixture(autouse=True)
def _reset_auth_settings():
    """Every test starts from the default (Secure) cookie policy."""
    auth.settings.cache_clear()
    yield
    auth.settings.cache_clear()


@pytest.fixture
def user_id(client):
    body = {
        "first_name": "Jane",
        "last_name": "Doe",
        "email": "jane@example.org",
        "email_reminders": True,
        "phone": "+12025550182",
        "phone_reminders": True,
    }
    return client.post("/api/users", json=body).json()["id"]


def _cookie(response) -> http.cookies.Morsel:
    jar = http.cookies.SimpleCookie()
    jar.load(response.headers["set-cookie"])
    return jar[auth.COOKIE_NAME]


def test_validate_known_email_issues_session_cookie(client, user_id):
    response = client.get("/api/auth/validate", params={"token": "jane@example.org"})

    assert response.status_code == 200

    cookie = _cookie(response)
    assert cookie.value
    assert cookie["httponly"]
    assert cookie["samesite"] == "lax"
    assert cookie["secure"]
    assert cookie["path"] == "/"
    # 14 days, allowing a few seconds of test execution slack.
    assert abs(int(cookie["max-age"]) - 14 * 24 * 60 * 60) < 5


def test_validate_unknown_email_is_404_with_no_cookie(client):
    response = client.get("/api/auth/validate", params={"token": "nobody@example.org"})

    assert response.status_code == 404
    assert "set-cookie" not in response.headers


def test_validate_respects_insecure_cookie_setting(monkeypatch, client, user_id):
    monkeypatch.setenv("OPENVOLS_API_COOKIE_SECURE", "false")
    auth.settings.cache_clear()

    response = client.get("/api/auth/validate", params={"token": "jane@example.org"})

    cookie = _cookie(response)
    assert not cookie["secure"]
    assert cookie["httponly"]
    assert cookie["samesite"] == "lax"
    assert cookie["path"] == "/"


# ---- Logout -------------------------------------------------------------------


def test_logout_clears_cookie_with_matching_attributes(client, user_id):
    client.get("/api/auth/validate", params={"token": "jane@example.org"})

    response = client.post("/api/auth/logout")

    assert response.status_code == 204
    cleared = _cookie(response)
    assert int(cleared["max-age"]) <= 0
    assert cleared["httponly"]
    assert cleared["samesite"] == "lax"
    assert cleared["secure"]
    assert cleared["path"] == "/"


async def test_logout_deletes_the_session_row(client, user_id):
    validate = client.get("/api/auth/validate", params={"token": "jane@example.org"})
    token = validate.cookies[auth.COOKIE_NAME]

    client.post("/api/auth/logout")

    store = routers.app.state.store
    with pytest.raises(data.InvalidSessionError):
        await store.sessions.get(token)


async def test_logout_with_invalid_token(client, user_id):
    validate = client.get("/api/auth/validate", params={"token": "jane@example.org"})
    validate.cookies[auth.COOKIE_NAME] = "invalid-token"

    client.post("/api/auth/logout")


async def test_logout_without_token(client, user_id):
    validate = client.get("/api/auth/validate", params={"token": "jane@example.org"})
    validate.cookies[auth.COOKIE_NAME] = None

    client.post("/api/auth/logout")


def test_logout_invalidates_session_for_protected_routes(client, user_id):
    client.get("/api/auth/validate", params={"token": "jane@example.org"})
    client.post("/api/auth/logout")

    response = client.get("/api/users")

    assert response.status_code == 401


def test_logout_with_no_cookie_is_204(client):
    response = client.post("/api/auth/logout")

    assert response.status_code == 204


def test_logout_twice_is_204_both_times(client, user_id):
    client.get("/api/auth/validate", params={"token": "jane@example.org"})

    first = client.post("/api/auth/logout")
    second = client.post("/api/auth/logout")

    assert first.status_code == 204
    assert second.status_code == 204


# ---- Current user -------------------------------------------------------------


def test_me_returns_the_session_user(client, user_id):
    client.get("/api/auth/validate", params={"token": "jane@example.org"})

    response = client.get("/api/auth/me")

    assert response.status_code == 200

    me = response.json()

    assert me["id"] == user_id
    assert me["email"] == "jane@example.org"
    assert me["role"] == models.RoleType.USER.value


def test_me_reports_highest_granted_role(client, user_id):
    client.get("/api/auth/validate", params={"token": "jane@example.org"})
    client.post("/api/roles", json={"user_id": user_id, "type": models.RoleType.MANAGER.value})

    response = client.get("/api/auth/me")

    assert response.json()["role"] == models.RoleType.MANAGER.value


def test_me_without_credentials_is_401(client):
    response = client.get("/api/auth/me")

    assert response.status_code == 401


def test_me_after_logout_is_401(client, user_id):
    client.get("/api/auth/validate", params={"token": "jane@example.org"})
    client.post("/api/auth/logout")

    response = client.get("/api/auth/me")

    assert response.status_code == 401


# ---- API keys -----------------------------------------------------------------


def _expires(days: int = 30) -> str:
    return (datetime.now(UTC) + timedelta(days=days)).isoformat()


@pytest.fixture
def logged_in(client, user_id):
    client.get("/api/auth/validate", params={"token": "jane@example.org"})

    return client


@pytest.fixture
def api_key(logged_in):
    response = logged_in.post("/api/api-keys", json={"name": "cia", "expires": _expires()})

    assert response.status_code == 201

    return response.json()


def test_create_api_key_returns_key_once(logged_in, api_key, user_id):
    assert api_key["key"].startswith("ov_")
    assert api_key["prefix"] == api_key["key"][:8]
    assert api_key["user_id"] == user_id
    assert api_key["name"] == "cia"
    assert api_key["role"] == models.RoleType.USER.value

    listed = logged_in.get("/api/api-keys").json()["api_keys"]

    assert [key["id"] for key in listed] == [api_key["id"]]
    assert "key" not in listed[0]


def test_api_key_reaches_protected_route_without_cookie(client, api_key):
    client.cookies.clear()

    response = client.get("/api/users", headers={"Authorization": f"ApiKey {api_key['key']}"})

    assert response.status_code == 200


def test_me_with_api_key(client, api_key, user_id):
    client.cookies.clear()

    response = client.get("/api/auth/me", headers={"Authorization": f"ApiKey {api_key['key']}"})

    assert response.status_code == 200
    assert response.json()["id"] == user_id


def test_api_key_scheme_is_case_insensitive(client, api_key):
    client.cookies.clear()

    response = client.get("/api/users", headers={"Authorization": f"apikey {api_key['key']}"})

    assert response.status_code == 200


@pytest.mark.parametrize(
    "authorization",
    ["Bearer {key}", "ApiKey ov_not-a-real-key", "ApiKey", "{key}"],
)
def test_bad_authorization_header_is_401(client, api_key, authorization):
    client.cookies.clear()
    header = authorization.format(key=api_key["key"])

    response = client.get("/api/users", headers={"Authorization": header})

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "ApiKey"


def test_invalid_api_key_does_not_fall_back_to_cookie(logged_in, api_key):
    response = logged_in.get("/api/users", headers={"Authorization": "ApiKey ov_not-a-real-key"})

    assert response.status_code == 401


def test_revoked_api_key_is_401(logged_in, api_key):
    response = logged_in.delete(f"/api/api-keys/{api_key['id']}")

    assert response.status_code == 204

    logged_in.cookies.clear()
    response = logged_in.get("/api/users", headers={"Authorization": f"ApiKey {api_key['key']}"})

    assert response.status_code == 401


def test_delete_unknown_api_key_is_404(logged_in):
    response = logged_in.delete("/api/api-keys/999999")

    assert response.status_code == 404


def test_api_key_cannot_manage_api_keys(logged_in, api_key):
    logged_in.cookies.clear()
    logged_in.headers["Authorization"] = f"ApiKey {api_key['key']}"

    # The key itself works, so the 401s below are about the routes.
    assert logged_in.get("/api/users").status_code == 200

    create = logged_in.post("/api/api-keys", json={"name": "x", "expires": _expires()})
    listing = logged_in.get("/api/api-keys")
    delete = logged_in.delete(f"/api/api-keys/{api_key['id']}")
    rotate = logged_in.post(f"/api/api-keys/{api_key['id']}/rotate", json={"expires": _expires(1)})

    assert create.status_code == 401
    assert listing.status_code == 401
    assert delete.status_code == 401
    assert rotate.status_code == 401


def test_api_key_routes_require_authentication(client):
    response = client.get("/api/api-keys")

    assert response.status_code == 401


@pytest.mark.parametrize("days", [-1, 366])
def test_create_api_key_with_out_of_range_expiry_is_422(logged_in, days):
    response = logged_in.post("/api/api-keys", json={"name": "bad", "expires": _expires(days)})

    assert response.status_code == 422


def test_create_api_key_above_users_role_is_403(logged_in):
    body = {"name": "escalate", "role": models.RoleType.ADMIN.value, "expires": _expires()}

    response = logged_in.post("/api/api-keys", json=body)

    assert response.status_code == 403


def test_create_api_key_with_held_role(logged_in, user_id):
    role = {"user_id": user_id, "type": models.RoleType.MANAGER.value}

    assert logged_in.post("/api/roles", json=role).status_code == 200

    body = {"name": "manager", "role": models.RoleType.MANAGER.value, "expires": _expires()}
    response = logged_in.post("/api/api-keys", json=body)

    assert response.status_code == 201
    assert response.json()["role"] == models.RoleType.MANAGER.value


def test_create_api_key_requires_name(logged_in):
    response = logged_in.post("/api/api-keys", json={"name": "", "expires": _expires()})

    assert response.status_code == 422


def test_rotate_api_key_issues_successor(client, logged_in, api_key):
    response = logged_in.post(
        f"/api/api-keys/{api_key['id']}/rotate", json={"expires": _expires(1)}
    )

    assert response.status_code == 201

    rotated = response.json()

    assert rotated["key"] != api_key["key"]
    assert rotated["id"] != api_key["id"]
    assert rotated["name"] == api_key["name"]
    assert rotated["expires"] == api_key["expires"]

    # Both keys work during the switchover window.
    for key in (api_key["key"], rotated["key"]):
        headers = {"Authorization": f"ApiKey {key}"}
        assert client.get("/api/users", headers=headers).status_code == 200


def test_rotate_api_key_to_now_retires_old_key(client, logged_in, api_key):
    response = logged_in.post(
        f"/api/api-keys/{api_key['id']}/rotate", json={"expires": _expires(0)}
    )

    assert response.status_code == 201

    old = client.get("/api/users", headers={"Authorization": f"ApiKey {api_key['key']}"})

    assert old.status_code == 401


def test_rotate_api_key_cannot_extend_expiry(logged_in, api_key):
    response = logged_in.post(
        f"/api/api-keys/{api_key['id']}/rotate", json={"expires": _expires(60)}
    )

    assert response.status_code == 422


def test_rotate_unknown_api_key_is_404(logged_in):
    response = logged_in.post("/api/api-keys/999999/rotate", json={"expires": _expires(1)})

    assert response.status_code == 404
