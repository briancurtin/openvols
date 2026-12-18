"""
Authentication for the REST layer: cookie sessions and API keys.

The cookie holds an opaque session token (see openvols.data.SessionRepository),
and an API key arrives as `Authorization: ApiKey <key>` (see
openvols.data.ApiKeyRepository). This module owns the HTTP-side concerns only
-- the flags on the cookie, and turning a request's credentials into an
authenticated user or a 401.
"""

import dataclasses
import functools
import typing
from datetime import UTC, datetime

import fastapi
import fastapi.security
import fastapi.security.http
import pydantic_settings

from openvols import data, models
from openvols.api import dependencies

__all__ = (
    "API_KEY_SCHEME",
    "COOKIE_NAME",
    "AdminDependency",
    "AdminSessionDependency",
    "AuthSettings",
    "Authenticated",
    "AuthenticatedDependency",
    "ManagerDependency",
    "OptionalAuthenticatedDependency",
    "SuperAdminDependency",
    "clear_session_cookie",
    "optional_authentication",
    "require_authentication",
    "require_role",
    "require_session_authentication",
    "set_session_cookie",
    "settings",
)

COOKIE_NAME = "openvols_session"
API_KEY_SCHEME = "ApiKey"

# Declared as security schemes rather than plain Cookie/Header parameters so
# the OpenAPI spec documents both ways to authenticate. auto_error is off on
# both: which credential is required, and what a 401 says, is decided below.
_session_cookie = fastapi.security.APIKeyCookie(
    name=COOKIE_NAME, scheme_name="Session", auto_error=False
)
_api_key_header = fastapi.security.http.HTTPBase(
    scheme=API_KEY_SCHEME, scheme_name=API_KEY_SCHEME, auto_error=False
)


class AuthSettings(pydantic_settings.BaseSettings):
    """Cookie policy and the bootstrap super admin, read from the environment."""

    model_config = pydantic_settings.SettingsConfigDict(env_prefix="OPENVOLS_API_")

    # Secure is the only flag that can be relaxed: local development over
    # plain http can't send a Secure cookie. httponly and samesite are fixed
    # policy -- see the flags on set_session_cookie.
    cookie_secure: bool = True

    # Granting a role takes a super admin, so the first one has to come from
    # outside the API. At startup this user is created if needed and made a
    # super admin; empty skips it. See data.bootstrap_super_admin.
    bootstrap_admin_email: str = ""


@functools.lru_cache
def settings() -> AuthSettings:
    return AuthSettings()


def set_session_cookie(response: fastapi.Response, session: models.IssuedSession) -> None:
    """
    Attach a newly issued session to the response.

    * httponly: the token is never readable from JS, which pushes credential
      handling onto the browser and out of the frontend's hands.
    * samesite=lax: a magic-link click is a top-level GET navigation from an
      email client, and the session has to survive it. Strict would not.
    * secure: on by default; OPENVOLS_API_COOKIE_SECURE=false for http dev.
    * max_age derives from the session's own expiry, so the cookie and the row
      can't disagree about when the session ends.
    """
    max_age = int((session.expires - datetime.now(UTC)).total_seconds())

    response.set_cookie(
        key=COOKIE_NAME,
        value=session.token,
        max_age=max_age,
        httponly=True,
        samesite="lax",
        secure=settings().cookie_secure,
        path="/",
    )


def clear_session_cookie(response: fastapi.Response) -> None:
    """Expire the cookie. Attributes must match set_session_cookie or browsers keep it."""

    response.delete_cookie(
        key=COOKIE_NAME,
        httponly=True,
        samesite="lax",
        secure=settings().cookie_secure,
        path="/",
    )


def _unauthorized() -> fastapi.HTTPException:
    # Same answer for absent, expired, revoked, and forged credentials:
    # nothing about what was sent is echoed back.
    return fastapi.HTTPException(
        status_code=401,
        detail="authentication required",
        headers={"WWW-Authenticate": API_KEY_SCHEME},
    )


@dataclasses.dataclass(frozen=True)
class Authenticated:
    """
    The user behind a request, which credential proved it, and what they can do.

    `role` is the effective role for this request: a session acts with its
    user's highest role, and an API key with the lesser of its own role and
    its user's (see data.ApiKeyRepository.get), so it's checked on every use.
    """

    user_id: int
    method: typing.Literal["session", "api_key"]
    role: models.RoleType

    def require(self, minimum: models.RoleType) -> None:
        """Raise data.InsufficientRoleError (a 403) unless the role includes `minimum`."""
        if not self.role.includes(minimum):
            raise data.InsufficientRoleError(f"requires the {minimum.name.lower()} role")

    def require_self_or(self, user_id: int, minimum: models.RoleType) -> None:
        """
        For resources a user owns, such as their profile or registration:
        the owner may act on it, and so may anyone holding `minimum`.
        """
        if user_id != self.user_id:
            self.require(minimum)


async def require_session_authentication(
    store: dependencies.StoreDependency,
    token: typing.Annotated[str | None, fastapi.Security(_session_cookie)] = None,
) -> Authenticated:
    """
    A cookie session, and only a cookie session, with its user's role.

    Behind routes that must not be reachable with an API key, such as minting
    API keys: a leaked key must not be able to mint its own successors and
    outlive its expiry.
    """
    if token is None:
        raise _unauthorized()

    try:
        session = await store.sessions.get(token)
    except data.InvalidSessionError:
        raise _unauthorized() from None

    return Authenticated(
        user_id=session.user_id,
        method="session",
        role=await store.roles.highest(session.user_id),
    )


async def require_authentication(
    request: fastapi.Request,
    store: dependencies.StoreDependency,
    credentials: typing.Annotated[
        fastapi.security.HTTPAuthorizationCredentials | None,
        fastapi.Security(_api_key_header),
    ] = None,
    token: typing.Annotated[str | None, fastapi.Security(_session_cookie)] = None,
) -> Authenticated:
    """
    Either an API key or a cookie session.

    An Authorization header, when present, is the credential: a malformed,
    wrong-scheme, or invalid one is a 401 even if a valid cookie came along
    too. Falling back to the cookie would hide a broken key from a client
    that happens to also hold a session.
    """
    if "authorization" in request.headers:
        if credentials is None or credentials.scheme.lower() != API_KEY_SCHEME.lower():
            raise _unauthorized()

        try:
            api_key = await store.api_keys.get(credentials.credentials)
        except data.InvalidApiKeyError:
            raise _unauthorized() from None

        return Authenticated(user_id=api_key.user_id, method="api_key", role=api_key.role)

    return await require_session_authentication(store, token)


AuthenticatedDependency = typing.Annotated[Authenticated, fastapi.Depends(require_authentication)]


async def optional_authentication(
    request: fastapi.Request,
    store: dependencies.StoreDependency,
    credentials: typing.Annotated[
        fastapi.security.HTTPAuthorizationCredentials | None,
        fastapi.Security(_api_key_header),
    ] = None,
    token: typing.Annotated[str | None, fastapi.Security(_session_cookie)] = None,
) -> Authenticated | None:
    """
    For public routes that show more to whoever is signed in: None when the
    request is anonymous.

    An Authorization header is still held to require_authentication's rule
    -- a broken key is a 401, not silently anonymous -- but a cookie whose
    session has expired or been revoked is treated as no cookie. A browser
    can hold a stale cookie through no fault of its own, and a public page
    shouldn't fail for it.
    """
    if "authorization" in request.headers:
        return await require_authentication(request, store, credentials, token)

    if token is None:
        return None

    try:
        return await require_session_authentication(store, token)
    except fastapi.HTTPException:
        return None


OptionalAuthenticatedDependency = typing.Annotated[
    Authenticated | None, fastapi.Depends(optional_authentication)
]


def require_role(
    minimum: models.RoleType, *, session_only: bool = False
) -> typing.Callable[..., typing.Awaitable[Authenticated]]:
    """
    A dependency that authenticates the request and then requires `minimum`.

    No credentials is a 401; credentials without the role is a 403, so a
    client can tell "sign in" apart from "you can't do that".
    session_only refuses API keys, for routes a key must never reach.
    """
    authenticate = require_session_authentication if session_only else require_authentication

    async def dependency(
        authenticated: typing.Annotated[Authenticated, fastapi.Depends(authenticate)],
    ) -> Authenticated:
        authenticated.require(minimum)

        return authenticated

    return dependency


ManagerDependency = typing.Annotated[
    Authenticated, fastapi.Depends(require_role(models.RoleType.MANAGER))
]
AdminDependency = typing.Annotated[
    Authenticated, fastapi.Depends(require_role(models.RoleType.ADMIN))
]
SuperAdminDependency = typing.Annotated[
    Authenticated, fastapi.Depends(require_role(models.RoleType.SUPER_ADMIN))
]
AdminSessionDependency = typing.Annotated[
    Authenticated, fastapi.Depends(require_role(models.RoleType.ADMIN, session_only=True))
]
