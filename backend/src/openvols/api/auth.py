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
    "AuthSettings",
    "Authenticated",
    "AuthenticatedDependency",
    "SessionDependency",
    "clear_session_cookie",
    "require_authentication",
    "require_session",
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
    """Cookie policy, read from the environment."""

    model_config = pydantic_settings.SettingsConfigDict(env_prefix="OPENVOLS_API_")

    # Secure is the only flag that can be relaxed: local development over
    # plain http can't send a Secure cookie. httponly and samesite are fixed
    # policy -- see the flags on set_session_cookie.
    cookie_secure: bool = True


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


async def require_session(
    store: dependencies.StoreDependency,
    token: typing.Annotated[str | None, fastapi.Security(_session_cookie)] = None,
) -> models.StoredSession:
    """
    A cookie session, and only a cookie session.

    Used directly by routes that must not be reachable with an API key, such
    as minting API keys: a leaked key must not be able to mint its own
    successors and outlive its expiry.
    """
    if token is None:
        raise _unauthorized()

    try:
        return await store.sessions.get(token)
    except data.InvalidSessionError:
        raise _unauthorized() from None


SessionDependency = typing.Annotated[models.StoredSession, fastapi.Depends(require_session)]


@dataclasses.dataclass(frozen=True)
class Authenticated:
    """The user behind a request, and which credential proved it."""

    user_id: int
    method: typing.Literal["session", "api_key"]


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

        return Authenticated(user_id=api_key.user_id, method="api_key")

    session = await require_session(store, token)

    return Authenticated(user_id=session.user_id, method="session")


AuthenticatedDependency = typing.Annotated[Authenticated, fastapi.Depends(require_authentication)]
