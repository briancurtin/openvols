"""
Data layer abstraction, using a generic Protocol

Includes the contract every storage backend must satisfy, the errors it signals,
and the settings that select one.

openvols.api depends only on openvols.data (this module's contents, re-exported
via data/__init__.py) -- never on a specific backend package. Repository
protocols are structural using typing.Protocol, so a backend such as
openvols.data.postgres.PostgresStore or openvols.data.memory.MemoryStore
satisfies Store without inheriting from anything defined here.
"""

import builtins
import typing
from datetime import UTC, datetime, timedelta

import pydantic_settings

from openvols import models

__all__ = (
    "API_KEY_MAX_LIFETIME",
    "SESSION_LIFETIME",
    "AgreementRepository",
    "ApiKeyRepository",
    "ConflictError",
    "DataError",
    "DataSettings",
    "HealthRepository",
    "InsufficientRoleError",
    "InvalidApiKeyError",
    "InvalidExpirationError",
    "InvalidSessionError",
    "LocationRepository",
    "NotFoundError",
    "OpportunityRepository",
    "ParticipantRepository",
    "Repository",
    "RoleRepository",
    "SessionRepository",
    "Store",
    "UserRepository",
)


# ---- Exceptions --------------------------------------------------------------


class DataError(Exception):
    """Base for every error a Store raises, regardless of backend."""


class NotFoundError(DataError):
    """No record exists for the given id, or other lookup key such as an email."""

    def __init__(self, resource: str, id: int | str):
        self.resource = resource
        self.id = id
        super().__init__(f"{resource} {id!r} not found")


class ConflictError(DataError):
    """The requested change conflicts with existing state (e.g. a duplicate)."""


class InvalidSessionError(DataError):
    """
    The token doesn't identify a live session -- unknown, expired, or deleted.

    Distinct from NotFoundError so the API layer can answer 401 rather than
    404, and deliberately carries no token in its message so a bad token never
    reaches a log line.
    """


class InvalidApiKeyError(DataError):
    """
    The key doesn't identify a live API key -- unknown, expired, or revoked.

    Like InvalidSessionError: the API layer answers 401, and the message never
    carries the key.
    """


class InvalidExpirationError(DataError):
    """A requested expiration is in the past, or further out than allowed."""


class InsufficientRoleError(DataError):
    """A user asked for a role above the one they hold, e.g. on an API key."""


# ---- Configuration -------------------------------------------------------------


class DataSettings(pydantic_settings.BaseSettings):
    """Selects and configures the Store backend, read from the environment."""

    model_config = pydantic_settings.SettingsConfigDict(env_prefix="OPENVOLS_DATA_")

    backend: typing.Literal["memory", "postgres"] = "memory"
    postgres_dsn: str = ""


# ---- Repository protocols ----------------------------------------------------


class Repository[StoredT, InputT](typing.Protocol):
    """CRUD contract shared by every aggregate's repository."""

    async def create(self, item: InputT) -> StoredT: ...
    async def get(self, id: int) -> StoredT: ...
    # Return type is qualified as `builtins.list` because this method is
    # itself named `list`: Python 3.14's deferred annotation evaluation
    # (PEP 649) resolves a bare `list` here against the class's own
    # namespace once it's fully built, which binds `list` to this method
    # and breaks `typing.get_type_hints()` at runtime, not just type checking.
    async def list(self) -> builtins.list[StoredT]: ...
    async def update(self, id: int, item: InputT) -> StoredT: ...
    async def delete(self, id: int) -> None: ...


class UserRepository(Repository[models.StoredUser, models.User], typing.Protocol):
    """
    Email addresses are unique across users, case-insensitively: create() and
    update() raise ConflictError when the email already belongs to another
    user, and get_by_email() matches regardless of case. The stored email
    keeps the case it was given.
    """

    async def get_by_email(self, email: str) -> models.StoredUser: ...


class RoleRepository(Repository[models.StoredRole, models.Role], typing.Protocol):
    """
    highest() is the most a user can do: the greatest of their granted roles,
    or USER when they've been granted none, since every user gets the lowest
    access by default.
    """

    async def highest(self, user_id: int) -> models.RoleType: ...


class LocationRepository(Repository[models.StoredLocation, models.Location], typing.Protocol):
    pass


class AgreementRepository(Repository[models.StoredAgreement, models.Agreement], typing.Protocol):
    pass


class OpportunityRepository(
    Repository[models.StoredOpportunity, models.Opportunity], typing.Protocol
):
    """
    update() must trigger waitlist promotion when a change (e.g. a capacity
    increase) opens up approved slots. See ParticipantRepository for the
    register/cancel side of the same registration engine.
    """


class ParticipantRepository(typing.Protocol):
    """
    Does not inherit Repository's create(): the initial state (approved vs.
    waitlisted) is a registration engine decision, not a plain insert, so
    creation only happens through register(). get/list/update/delete remain
    plain CRUD -- update() covers things like a manager approving a
    waitlisted participant by hand or marking attendance.

    register() and cancel() are the registration engine described in
    Registration.tla / Waitlist.tla: deciding approved vs. waitlisted on
    registration by id, and promoting waitlisted participants FIFO when a
    cancellation frees a slot.

    list() and list_for_user() return participants in registration order.
    counts() has one entry per opportunity with any active (not cancelled)
    participant, ordered by opportunity id; an opportunity with none is absent.
    """

    async def get(self, id: int) -> models.StoredParticipant: ...
    async def list(self) -> builtins.list[models.StoredParticipant]: ...
    async def list_for_user(self, user_id: int) -> builtins.list[models.StoredParticipant]: ...
    async def counts(self) -> builtins.list[models.ParticipantCount]: ...
    async def update(self, id: int, item: models.Participant) -> models.StoredParticipant: ...
    async def delete(self, id: int) -> None: ...

    async def register(self, user_id: int, opportunity_id: int) -> models.StoredParticipant: ...
    async def cancel(self, participant_id: int) -> None: ...


SESSION_LIFETIME = timedelta(days=14)


class SessionRepository(typing.Protocol):
    """
    Sessions are addressed by their opaque token, not by id, so this doesn't
    inherit Repository. The store owns token generation and hashing: no caller
    ever holds the material needed to forge one, and both backends agree on the
    stored form.
    """

    async def create(
        self, user_id: int, lifetime: timedelta = SESSION_LIFETIME
    ) -> models.IssuedSession: ...

    async def get(self, token: str) -> models.StoredSession: ...

    async def delete(self, token: str) -> None: ...


API_KEY_MAX_LIFETIME = timedelta(days=365)


def _check_api_key_expiry(expires: datetime) -> None:
    """
    Every key must expire, and within API_KEY_MAX_LIFETIME, so a forgotten
    key can't stay live indefinitely. Shared by every backend's create().
    """
    now = datetime.now(UTC)

    if expires <= now:
        raise InvalidExpirationError("expires must be in the future")

    if expires > now + API_KEY_MAX_LIFETIME:
        raise InvalidExpirationError(f"expires must be within {API_KEY_MAX_LIFETIME.days} days")


def _check_rotation_expiry(expires: datetime, current: datetime) -> None:
    """
    Rotation can only shorten the old key's life, never extend it: otherwise
    repeated rotation would keep a key live past API_KEY_MAX_LIFETIME. A time
    at or before now is allowed and retires the old key immediately, which is
    what's wanted when the old key leaked. Shared by every backend's rotate().
    """
    if expires > current:
        raise InvalidExpirationError("expires can't be later than the key's current expiry")


def _check_api_key_role(requested: models.RoleType, highest: models.RoleType) -> None:
    """
    A key can be scoped down from its user's role but never up, or minting a
    key would be a way to escalate. Shared by every backend's create().
    """
    if not highest.includes(requested):
        raise InsufficientRoleError(f"a key can't have a role above {highest.name}")


class ApiKeyRepository(typing.Protocol):
    """
    API keys are looked up by their plaintext key when authenticating, and by
    id when managing them. As with sessions, the store owns generation and
    hashing, and only the hash is ever stored.

    create() raises InvalidExpirationError for an expiry outside
    (now, now + API_KEY_MAX_LIFETIME], NotFoundError for an unknown user, and
    InsufficientRoleError for a role above the user's highest.

    get() raises InvalidApiKeyError for anything but a live key. Its `role`
    is what the key can do right now: the lesser of the role it was minted
    with and its user's current highest role. A user who loses a role loses
    it on their keys too, without anyone having to find and revoke them.

    rotate() replaces a live key: the old key's expiry moves to `expires`,
    giving clients a window to switch over, and a new key is issued with the
    same user, name, role, and original expiry -- rotation changes the
    secret, not the lifetime or the access. It raises NotFoundError for an
    unknown or already-expired id, and InvalidExpirationError if `expires`
    is after the current expiry.
    """

    async def create(
        self, user_id: int, name: str, role: models.RoleType, expires: datetime
    ) -> models.IssuedApiKey: ...

    async def get(self, key: str) -> models.StoredApiKey: ...

    async def rotate(self, id: int, expires: datetime) -> models.IssuedApiKey: ...

    async def list(self) -> builtins.list[models.StoredApiKey]: ...

    async def delete(self, id: int) -> None: ...


class HealthRepository(typing.Protocol):
    """Allow a Store to report its health, e.g. database connectivity."""

    async def get(self) -> bool: ...


class Store(typing.Protocol):
    """
    The single abstraction openvols.api depends on. A concrete backend
    (openvols.data.postgres.PostgresStore, openvols.data.memory.MemoryStore, ...)
    satisfies this structurally -- no inheritance required.
    """

    health: HealthRepository
    users: UserRepository
    roles: RoleRepository
    locations: LocationRepository
    agreements: AgreementRepository
    opportunities: OpportunityRepository
    participants: ParticipantRepository
    sessions: SessionRepository
    api_keys: ApiKeyRepository

    async def __aenter__(self) -> typing.Self: ...
    async def __aexit__(self, *exc: object) -> None: ...
