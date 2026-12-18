import asyncio
import typing

import fastapi
import pydantic

import openvols.models
from openvols import data
from openvols.api import app, auth, dependencies


class HealthResponse(pydantic.BaseModel):
    """A health verdict, plus the per-dependency results behind it

    checks is empty for liveness, which depends on nothing.
    """

    status: str
    checks: dict[str, bool] = {}


@app.get("/api/_health/live", response_model=HealthResponse)
async def liveness(response: fastapi.Response):
    """Liveness check"""
    # Prevent callers from caching stale liveness responses
    response.headers["Cache-Control"] = "no-store"
    response.status_code = 200

    return HealthResponse(status="live")


@app.get("/api/_health/ready", response_model=HealthResponse)
async def readiness(
    response: fastapi.Response,
    store: dependencies.StoreDependency,
    email: dependencies.EmailSenderDependency,
):
    """Readiness check"""
    # Prevent callers from caching stale liveness responses
    response.headers["Cache-Control"] = "no-store"

    async with asyncio.TaskGroup() as tg:
        db_task = tg.create_task(store.health.get())
        email_task = tg.create_task(email.check())

    checks = {"db": db_task.result(), "email": email_task.result()}

    if all(checks.values()):
        response.status_code = 200
        status = "ready"
    else:
        response.status_code = 503
        status = "not_ready"

    return HealthResponse(status=status, checks=checks)


class LoginEmail(pydantic.BaseModel):
    email: str


@app.post("/api/auth/login")
async def login(email: LoginEmail):
    return 200


class TokenParams(pydantic.BaseModel):
    token: str


@app.get("/api/auth/validate")
async def validate_token(
    params: typing.Annotated[TokenParams, fastapi.Query()],
    response: fastapi.Response,
    store: dependencies.StoreDependency,
):
    # INTERIM: magic-link tokens don't exist yet, so the token is the user's
    # email address. When https://github.com/briancurtin/openvols/issues/57
    # lands, this line becomes a token lookup; everything below it stays.
    user = await store.users.get_by_email(params.token)

    session = await store.sessions.create(user.id)
    auth.set_session_cookie(response, session)

    return 200


@app.post("/api/auth/logout", status_code=204)
async def logout(
    response: fastapi.Response,
    store: dependencies.StoreDependency,
    token: typing.Annotated[str, fastapi.Cookie(alias=auth.COOKIE_NAME)] = "",
):
    """
    Any caller can call this endpoint to clear their cookie irresspective of token validity
    """
    await store.sessions.delete(token)

    auth.clear_session_cookie(response)


@app.get("/api/auth/me", response_model=openvols.models.CurrentUser)
async def current_user(
    authenticated: auth.AuthenticatedDependency, store: dependencies.StoreDependency
):
    """
    The authenticated user, and the role this request acts with: their highest
    granted role for a session, or the key's role, capped at that, for an API key.
    """
    user = await store.users.get(authenticated.user_id)

    return openvols.models.CurrentUser(**user.model_dump(), role=authenticated.role)


# ---- Users ----
#
# Gates follow the route list in docs/design/technical_design.md.


@app.post("/api/users", response_model=openvols.models.StoredUser)
async def create_user(user: openvols.models.User, store: dependencies.StoreDependency):
    # Unauthenticated: this is how a new volunteer signs up.
    return await store.users.create(user)


class ListStoredUsers(pydantic.BaseModel):
    users: list[openvols.models.StoredUser] = []


@app.get("/api/users", response_model=ListStoredUsers)
async def list_users(_: auth.ManagerDependency, store: dependencies.StoreDependency):
    return ListStoredUsers(users=await store.users.list())


@app.get("/api/users/{user_id}", response_model=openvols.models.StoredUser)
async def get_user(user_id: int, _: auth.ManagerDependency, store: dependencies.StoreDependency):
    return await store.users.get(user_id)


@app.patch("/api/users/{user_id}", response_model=openvols.models.StoredUser)
async def update_user(
    user_id: int,
    user: openvols.models.User,
    authenticated: auth.AuthenticatedDependency,
    store: dependencies.StoreDependency,
):
    authenticated.require_self_or(user_id, openvols.models.RoleType.ADMIN)

    return await store.users.update(user_id, user)


@app.delete("/api/users/{user_id}")
async def delete_user(
    user_id: int,
    authenticated: auth.AuthenticatedDependency,
    store: dependencies.StoreDependency,
):
    authenticated.require_self_or(user_id, openvols.models.RoleType.ADMIN)
    await store.users.delete(user_id)

    return 200


# ---- Roles ----


@app.post("/api/roles", response_model=openvols.models.StoredRole)
async def create_role(
    role: openvols.models.Role, _: auth.SuperAdminDependency, store: dependencies.StoreDependency
):
    return await store.roles.create(role)


class ListStoredRoles(pydantic.BaseModel):
    roles: list[openvols.models.StoredRole] = []


@app.get("/api/roles", response_model=ListStoredRoles)
async def list_roles(
    authenticated: auth.AuthenticatedDependency, store: dependencies.StoreDependency
):
    """Every role for an admin; otherwise only the caller's own, so users can't list admins."""
    roles = await store.roles.list()

    if not authenticated.role.includes(openvols.models.RoleType.ADMIN):
        roles = [role for role in roles if role.user_id == authenticated.user_id]

    return ListStoredRoles(roles=roles)


@app.get("/api/roles/{role_id}", response_model=openvols.models.StoredRole)
async def get_role(
    role_id: int,
    authenticated: auth.AuthenticatedDependency,
    store: dependencies.StoreDependency,
):
    role = await store.roles.get(role_id)

    # 404 rather than 403 for someone else's role, as list_roles wouldn't show
    # it either: a 403 would confirm that the id exists.
    if role.user_id != authenticated.user_id and not authenticated.role.includes(
        openvols.models.RoleType.ADMIN
    ):
        raise data.NotFoundError("StoredRole", role_id)

    return role


@app.patch("/api/roles/{role_id}", response_model=openvols.models.StoredRole)
async def update_role(
    role_id: int,
    role: openvols.models.Role,
    _: auth.SuperAdminDependency,
    store: dependencies.StoreDependency,
):
    return await store.roles.update(role_id, role)


@app.delete("/api/roles/{role_id}", status_code=204)
async def delete_role(
    role_id: int, _: auth.SuperAdminDependency, store: dependencies.StoreDependency
):
    """Revoke a role. Takes effect on the user's sessions and API keys at their next request."""
    await store.roles.delete(role_id)


# ---- Locations ----


@app.post("/api/locations", response_model=openvols.models.StoredLocation)
async def create_location(
    location: openvols.models.Location,
    _: auth.AdminDependency,
    store: dependencies.StoreDependency,
):
    return await store.locations.create(location)


class ListStoredLocations(pydantic.BaseModel):
    locations: list[openvols.models.StoredLocation] = []


@app.get("/api/locations", response_model=ListStoredLocations)
async def list_locations(store: dependencies.StoreDependency):
    return ListStoredLocations(locations=await store.locations.list())


@app.get("/api/locations/{location_id}", response_model=openvols.models.StoredLocation)
async def get_location(location_id: int, store: dependencies.StoreDependency):
    return await store.locations.get(location_id)


@app.patch("/api/locations/{location_id}", response_model=openvols.models.StoredLocation)
async def update_location(
    location_id: int,
    location: openvols.models.Location,
    _: auth.AdminDependency,
    store: dependencies.StoreDependency,
):
    return await store.locations.update(location_id, location)


# ---- Agreements ----


@app.post("/api/agreements", response_model=openvols.models.StoredAgreement)
async def create_agreement(
    agreement: openvols.models.Agreement,
    _: auth.AdminDependency,
    store: dependencies.StoreDependency,
):
    return await store.agreements.create(agreement)


class ListStoredAgreements(pydantic.BaseModel):
    agreements: list[openvols.models.StoredAgreement] = []


@app.get("/api/agreements", response_model=ListStoredAgreements)
async def list_agreements(_: auth.ManagerDependency, store: dependencies.StoreDependency):
    return ListStoredAgreements(agreements=await store.agreements.list())


@app.get("/api/agreements/{agreement_id}", response_model=openvols.models.StoredAgreement)
async def get_agreement(
    agreement_id: int, _: auth.AuthenticatedDependency, store: dependencies.StoreDependency
):
    return await store.agreements.get(agreement_id)


@app.patch("/api/agreements/{agreement_id}", response_model=openvols.models.StoredAgreement)
async def update_agreement(
    agreement_id: int,
    agreement: openvols.models.Agreement,
    _: auth.AdminDependency,
    store: dependencies.StoreDependency,
):
    return await store.agreements.update(agreement_id, agreement)


# ---- Opportunities ----


@app.post("/api/opportunities", response_model=openvols.models.StoredOpportunity)
async def create_opportunity(
    opportunity: openvols.models.Opportunity,
    _: auth.ManagerDependency,
    store: dependencies.StoreDependency,
):
    return await store.opportunities.create(opportunity)


class ListStoredOpportunities(pydantic.BaseModel):
    opportunities: list[openvols.models.StoredOpportunity] = []


@app.get("/api/opportunities", response_model=ListStoredOpportunities)
async def list_opportunities(store: dependencies.StoreDependency):
    return ListStoredOpportunities(opportunities=await store.opportunities.list())


@app.get(
    "/api/opportunities/{opportunity_id}",
    response_model=openvols.models.StoredOpportunity,
)
async def get_opportunity(opportunity_id: int, store: dependencies.StoreDependency):
    return await store.opportunities.get(opportunity_id)


@app.patch(
    "/api/opportunities/{opportunity_id}",
    response_model=openvols.models.StoredOpportunity,
)
async def update_opportunity(
    opportunity_id: int,
    opportunity: openvols.models.Opportunity,
    _: auth.ManagerDependency,
    store: dependencies.StoreDependency,
):
    # A capacity increase here can open up approved slots -- the Store is
    # responsible for promoting waitlisted participants to fill them.
    return await store.opportunities.update(opportunity_id, opportunity)


# ---- Participants ----


class RegisterParticipant(pydantic.BaseModel):
    """Request body to register a user's participation in an opportunity."""

    user_id: int
    opportunity_id: int


@app.post("/api/participants", response_model=openvols.models.StoredParticipant)
async def create_participant(
    participant: RegisterParticipant,
    authenticated: auth.AuthenticatedDependency,
    store: dependencies.StoreDependency,
):
    # Users register themselves; a manager may register someone else, such as
    # a volunteer who signed up in person.
    authenticated.require_self_or(participant.user_id, openvols.models.RoleType.MANAGER)

    # Registration decides approved vs. waitlisted based on capacity, so it
    # goes through register() rather than a plain create().
    return await store.participants.register(participant.user_id, participant.opportunity_id)


class ListStoredParticipants(pydantic.BaseModel):
    """
    Participation as the caller may see it. Everyone gets `counts`, enough to
    show spots left; `participants` is empty for anonymous callers, a user's
    own rows for a user, and every row for a manager.

    One shape for every caller, rather than one per role, keeps the OpenAPI
    spec and the generated client free of a union to narrow.
    """

    counts: list[openvols.models.ParticipantCount] = []
    participants: list[openvols.models.StoredParticipant] = []


async def _visible_participants(
    authenticated: auth.Authenticated | None, store: data.Store
) -> list[openvols.models.StoredParticipant]:
    if authenticated is None:
        return []

    if authenticated.role.includes(openvols.models.RoleType.MANAGER):
        return await store.participants.list()

    return await store.participants.list_for_user(authenticated.user_id)


@app.get("/api/participants", response_model=ListStoredParticipants)
async def list_participants(
    authenticated: auth.OptionalAuthenticatedDependency, store: dependencies.StoreDependency
):
    async with asyncio.TaskGroup() as tg:
        counts = tg.create_task(store.participants.counts())
        participants = tg.create_task(_visible_participants(authenticated, store))

    return ListStoredParticipants(counts=counts.result(), participants=participants.result())


@app.get("/api/participants/{participant_id}", response_model=openvols.models.StoredParticipant)
async def get_participant(
    participant_id: int, _: auth.ManagerDependency, store: dependencies.StoreDependency
):
    return await store.participants.get(participant_id)


@app.patch("/api/participants/{participant_id}", response_model=openvols.models.StoredParticipant)
async def update_participant(
    participant_id: int,
    participant: openvols.models.Participant,
    _: auth.ManagerDependency,
    store: dependencies.StoreDependency,
):
    # Managers only, though the TDD once said users: the body carries
    # `approved`, and a user setting it on their own row would skip the
    # waitlist. Users change their participation through /cancel.
    return await store.participants.update(participant_id, participant)


@app.post(
    "/api/participants/{participant_id}/cancel",
    response_model=openvols.models.StoredParticipant,
)
async def cancel_participant(
    participant_id: int,
    authenticated: auth.AuthenticatedDependency,
    store: dependencies.StoreDependency,
):
    participant = await store.participants.get(participant_id)
    authenticated.require_self_or(participant.user_id, openvols.models.RoleType.MANAGER)

    # Cancelling an approved participant can free a slot -- the Store is
    # responsible for promoting the next waitlisted participant, FIFO.
    await store.participants.cancel(participant_id)

    return await store.participants.get(participant_id)


# ---- API keys ----
#
# Admins only, and cookie sessions only (auth.AdminSessionDependency): a key
# must not be able to mint or manage keys, or a leaked one could mint
# successors that outlive its own expiry.


@app.post("/api/api-keys", response_model=openvols.models.IssuedApiKey, status_code=201)
async def create_api_key(
    api_key: openvols.models.CreateApiKey,
    authenticated: auth.AdminSessionDependency,
    store: dependencies.StoreDependency,
):
    """
    Mint an API key. The response carries the plaintext `key`; it is never
    shown again, as only its hash is stored.
    """
    return await store.api_keys.create(
        authenticated.user_id, api_key.name, api_key.role, api_key.expires
    )


@app.get("/api/api-keys", response_model=openvols.models.ListStoredApiKeys)
async def list_api_keys(_: auth.AdminSessionDependency, store: dependencies.StoreDependency):
    return openvols.models.ListStoredApiKeys(api_keys=await store.api_keys.list())


@app.post(
    "/api/api-keys/{api_key_id}/rotate",
    response_model=openvols.models.IssuedApiKey,
    status_code=201,
)
async def rotate_api_key(
    api_key_id: int,
    rotation: openvols.models.RotateApiKey,
    _: auth.AdminSessionDependency,
    store: dependencies.StoreDependency,
):
    """
    Replace an API key. The old key now expires at `expires`; the response is
    a new key with the old one's name and original expiry, carrying the
    plaintext `key` this one time only.
    """
    return await store.api_keys.rotate(api_key_id, rotation.expires)


@app.delete("/api/api-keys/{api_key_id}", status_code=204)
async def delete_api_key(
    api_key_id: int, _: auth.AdminSessionDependency, store: dependencies.StoreDependency
):
    """Revoke an API key; it stops authenticating immediately."""
    await store.api_keys.delete(api_key_id)
