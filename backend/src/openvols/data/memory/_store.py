"""
In-memory Store implementation.

Backs unit tests and local development where a real database isn't
warranted. Every repository lives entirely in process memory -- nothing here
persists across restarts -- and there is no concurrency control beyond
Python's single-threaded event loop, which is sufficient for tests but not a
substitute for a real backend's locking.

NOTE: Postgres uses generated int ids and triggers for created/updated,
whereas this implements them here in the store module

TODO: This probably needs something like a Named Lock to serialize access
to register and waitlist promotion. In the Postgres implementation it uses
row-level locking, so this should probably have a similar id-based concept.
"""

import builtins
from datetime import UTC, datetime, timedelta
from functools import partial
from random import randint
from typing import Self

import pydantic

from openvols import data, models
from openvols.data import _store, _tokens

NEW_ID = partial(randint, 1000, 10000)


class _InMemoryRepository[StoredT: models.StoredModel, InputT: pydantic.BaseModel]:
    """Shared CRUD for the aggregates that don't need extra validation or engine logic."""

    def __init__(self, stored_cls: type[StoredT]):
        self._stored_cls = stored_cls
        self._items: dict[int, StoredT] = {}

    async def create(self, item: InputT) -> StoredT:
        now = datetime.now(UTC)
        stored = self._stored_cls(id=NEW_ID(), created=now, updated=now, **item.model_dump())
        self._items[stored.id] = stored
        return stored

    async def get(self, id: int) -> StoredT:
        try:
            return self._items[id]
        except KeyError:
            raise data.NotFoundError(self._stored_cls.__name__, id) from None

    # `builtins.list`: see the comment on Repository.list in data/_store.py --
    # a bare `list` here would resolve to this method itself once Python 3.14
    # lazily evaluates the annotation.
    async def list(self) -> builtins.list[StoredT]:
        return list(self._items.values())

    async def update(self, id: int, item: InputT) -> StoredT:
        existing = await self.get(id)
        stored = self._stored_cls(
            id=id,
            created=existing.created,
            updated=datetime.now(UTC),
            **item.model_dump(),
        )
        self._items[id] = stored
        return stored

    async def delete(self, id: int) -> None:
        await self.get(id)
        del self._items[id]


class _UserRepository:
    """Plain CRUD, plus resolving a user by email for /api/auth/validate."""

    def __init__(self):
        self._repository = _InMemoryRepository(models.StoredUser)

    async def create(self, item: models.User) -> models.StoredUser:
        await self._ensure_email_available(item.email)

        return await self._repository.create(item)

    async def get(self, id: int) -> models.StoredUser:
        return await self._repository.get(id)

    async def list(self) -> builtins.list[models.StoredUser]:
        return await self._repository.list()

    async def update(self, id: int, item: models.User) -> models.StoredUser:
        await self._repository.get(id)
        await self._ensure_email_available(item.email, exclude_id=id)

        return await self._repository.update(id, item)

    async def delete(self, id: int) -> None:
        await self._repository.delete(id)

    async def get_by_email(self, email: str) -> models.StoredUser:
        """Resolve a user by email address, case-insensitively, as create/update keep it unique"""
        for user in await self._repository.list():
            if user.email.lower() == email.lower():
                return user

        raise data.NotFoundError("StoredUser", email)

    async def _ensure_email_available(self, email: str, exclude_id: int = -1) -> None:
        """Mirror Postgres' users_email_lower_key index, so both backends conflict alike"""
        for user in await self._repository.list():
            if user.email.lower() == email.lower() and user.id != exclude_id:
                raise data.ConflictError(f"a user with email {email!r} already exists")


class _RoleRepository:
    """Plain CRUD, plus validating that user_id references a real record."""

    def __init__(
        self,
        users: data.UserRepository,
    ):
        self._repository = _InMemoryRepository(models.StoredRole)
        self._users = users

    async def _validate(self, item: models.Role) -> None:
        await self._users.get(item.user_id)

    async def create(self, item: models.Role) -> models.StoredRole:
        await self._validate(item)
        return await self._repository.create(item)

    async def get(self, id: int) -> models.StoredRole:
        return await self._repository.get(id)

    async def list(self) -> builtins.list[models.StoredRole]:
        return await self._repository.list()

    async def update(self, id: int, item: models.Role) -> models.StoredRole:
        await self._validate(item)
        return await self._repository.update(id, item)

    async def delete(self, id: int) -> None:
        await self._repository.delete(id)

    async def highest(self, user_id: int) -> models.RoleType:
        granted = [role.type for role in await self._repository.list() if role.user_id == user_id]

        return max(granted, key=lambda role: role.value, default=models.RoleType.USER)


class _LocationRepository:
    """Plain CRUD"""

    def __init__(self):
        self._repository = _InMemoryRepository(models.StoredLocation)

    async def create(self, item: models.Location) -> models.StoredLocation:
        return await self._repository.create(item)

    async def get(self, id: int) -> models.StoredLocation:
        return await self._repository.get(id)

    async def list(self) -> builtins.list[models.StoredLocation]:
        return await self._repository.list()

    async def update(self, id: int, item: models.Location) -> models.StoredLocation:
        return await self._repository.update(id, item)

    async def delete(self, id: int) -> None:
        await self._repository.delete(id)


class _AgreementRepository:
    """Plain CRUD"""

    def __init__(self):
        self._repository = _InMemoryRepository(models.StoredAgreement)

    async def create(self, item: models.Agreement) -> models.StoredAgreement:
        return await self._repository.create(item)

    async def get(self, id: int) -> models.StoredAgreement:
        return await self._repository.get(id)

    async def list(self) -> builtins.list[models.StoredAgreement]:
        return await self._repository.list()

    async def update(self, id: int, item: models.Agreement) -> models.StoredAgreement:
        return await self._repository.update(id, item)

    async def delete(self, id: int) -> None:
        await self._repository.delete(id)


class _ParticipantRepository:
    """
    Owns the registration engine: deciding approved vs. waitlisted on
    register(), and promoting waitlisted participants FIFO when capacity
    opens up via cancel() or an opportunity update.
    """

    def __init__(
        self,
        opportunities: _InMemoryRepository[models.StoredOpportunity, models.Opportunity],
        users: data.UserRepository,
    ):
        self._opportunities = opportunities
        self._users = users
        self._items: dict[int, models.StoredParticipant] = {}

    async def get(self, id: int) -> models.StoredParticipant:
        try:
            return self._items[id]
        except KeyError:
            raise data.NotFoundError("StoredParticipant", id) from None

    async def list(self) -> builtins.list[models.StoredParticipant]:
        return list(self._items.values())

    async def list_for_user(self, user_id: int) -> builtins.list[models.StoredParticipant]:
        return [p for p in self._items.values() if p.user_id == user_id]

    async def counts(self) -> builtins.list[models.ParticipantCount]:
        counts: dict[int, models.ParticipantCount] = {}

        for p in self._items.values():
            if p.cancelled:
                continue

            count = counts.setdefault(
                p.opportunity_id,
                models.ParticipantCount(opportunity_id=p.opportunity_id, approved=0, waitlisted=0),
            )

            if p.approved:
                count.approved += 1
            else:
                count.waitlisted += 1

        return [counts[id] for id in sorted(counts)]

    async def update(self, id: int, item: models.Participant) -> models.StoredParticipant:
        existing = await self.get(id)
        updated = models.StoredParticipant(
            id=id,
            created=existing.created,
            updated=datetime.now(UTC),
            **item.model_dump(),
        )
        self._items[id] = updated
        return updated

    async def delete(self, id: int) -> None:
        await self.get(id)
        del self._items[id]

    async def register(self, user_id: int, opportunity_id: int) -> models.StoredParticipant:
        await self._users.get(user_id)
        opportunity = await self._opportunities.get(opportunity_id)

        # A user can re-register after cancelling, so only an active
        # (non-cancelled) registration for this pair counts as a duplicate.
        for participant in self._items.values():
            if (
                participant.user_id == user_id
                and participant.opportunity_id == opportunity_id
                and not participant.cancelled
            ):
                raise data.ConflictError(
                    f"user {user_id!r} is already registered for opportunity {opportunity_id!r}"
                )

        now = datetime.now(UTC)
        participant = models.StoredParticipant(
            id=NEW_ID(),
            created=now,
            updated=now,
            user_id=user_id,
            opportunity_id=opportunity_id,
            approved=self._approved_count(opportunity_id) < opportunity.capacity,
            cancelled=False,
            attended=False,
        )
        self._items[participant.id] = participant
        return participant

    async def cancel(self, participant_id: int) -> None:
        participant = await self.get(participant_id)
        if participant.cancelled:
            return

        was_approved = participant.approved
        self._items[participant_id] = participant.model_copy(
            update={
                "cancelled": True,
                "approved": False,
                "updated": datetime.now(UTC),
            }
        )
        if was_approved:
            await self.promote_waitlist(participant.opportunity_id)

    async def promote_waitlist(self, opportunity_id: int) -> None:
        """
        Approve waitlisted participants FIFO until capacity is filled.
        Called after a cancellation frees a slot, or after an opportunity's
        capacity changes -- the two triggers from technical_design.md.
        """
        opportunity = await self._opportunities.get(opportunity_id)
        open_slots = opportunity.capacity - self._approved_count(opportunity_id)
        if open_slots <= 0:
            return

        now = datetime.now(UTC)
        # dict preserves insertion order, so this walk is already FIFO.
        for participant_id, participant in self._items.items():
            if open_slots <= 0:
                break
            if participant.opportunity_id != opportunity_id:
                continue
            if participant.cancelled or participant.approved:
                continue
            self._items[participant_id] = participant.model_copy(
                update={"approved": True, "updated": now}
            )
            open_slots -= 1

    def _approved_count(self, opportunity_id: int) -> int:
        return sum(
            1
            for participant in self._items.values()
            if participant.opportunity_id == opportunity_id
            and not participant.cancelled
            and participant.approved
        )


class _OpportunityRepository:
    """
    Plain CRUD, validating that location_id/contact_id/agreement_ids reference
    real records, plus triggering waitlist promotion on update().
    """

    def __init__(
        self,
        repository: _InMemoryRepository[models.StoredOpportunity, models.Opportunity],
        locations: data.LocationRepository,
        users: data.UserRepository,
        agreements: data.AgreementRepository,
        participants: _ParticipantRepository,
    ):
        self._repository = repository
        self._locations = locations
        self._users = users
        self._agreements = agreements
        self._participants = participants

    async def _validate(self, item: models.Opportunity) -> None:
        await self._locations.get(item.location_id)
        await self._users.get(item.contact_id)
        for agreement_id in item.agreement_ids:
            await self._agreements.get(agreement_id)

    async def create(self, item: models.Opportunity) -> models.StoredOpportunity:
        await self._validate(item)
        return await self._repository.create(item)

    async def get(self, id: int) -> models.StoredOpportunity:
        return await self._repository.get(id)

    async def list(self) -> builtins.list[models.StoredOpportunity]:
        return await self._repository.list()

    async def update(self, id: int, item: models.Opportunity) -> models.StoredOpportunity:
        await self._validate(item)
        updated = await self._repository.update(id, item)
        await self._participants.promote_waitlist(id)
        return updated

    async def delete(self, id: int) -> None:
        await self._repository.delete(id)


class _SessionRepository:
    """Sessions keyed by token hash; expiry is checked at read time."""

    def __init__(self, users: data.UserRepository):
        self._users = users
        self._items: dict[str, models.StoredSession] = {}

    async def create(
        self, user_id: int, lifetime: timedelta = _store.SESSION_LIFETIME
    ) -> models.IssuedSession:
        await self._users.get(user_id)

        now = datetime.now(UTC)
        token = _tokens.generate()
        stored = models.StoredSession(
            id=NEW_ID(),
            created=now,
            updated=now,
            user_id=user_id,
            expires=now + lifetime,
        )
        self._items[_tokens.hashed(token)] = stored

        return models.IssuedSession(token=token, **stored.model_dump())

    async def get(self, token: str) -> models.StoredSession:
        stored = self._items.get(_tokens.hashed(token))
        if stored is None or stored.expires <= datetime.now(UTC):
            raise data.InvalidSessionError

        return stored

    async def delete(self, token: str) -> None:
        self._items.pop(_tokens.hashed(token), None)


class _ApiKeyRepository:
    """API keys keyed by key hash; expiry is checked at read time."""

    def __init__(self, users: data.UserRepository, roles: data.RoleRepository):
        self._users = users
        self._roles = roles
        self._items: dict[str, models.StoredApiKey] = {}

    async def create(
        self, user_id: int, name: str, role: models.RoleType, expires: datetime
    ) -> models.IssuedApiKey:
        _store._check_api_key_expiry(expires)
        await self._users.get(user_id)
        _store._check_api_key_role(role, await self._roles.highest(user_id))

        return self._issue(user_id, name, role, expires)

    def _issue(
        self, user_id: int, name: str, role: models.RoleType, expires: datetime
    ) -> models.IssuedApiKey:
        now = datetime.now(UTC)
        key = _tokens.generate_api_key()
        stored = models.StoredApiKey(
            id=NEW_ID(),
            created=now,
            updated=now,
            user_id=user_id,
            name=name,
            role=role,
            prefix=key[: _tokens.API_KEY_PREFIX_LENGTH],
            expires=expires,
        )
        self._items[_tokens.hashed(key)] = stored

        return models.IssuedApiKey(key=key, **stored.model_dump())

    async def get(self, key: str) -> models.StoredApiKey:
        stored = self._items.get(_tokens.hashed(key))
        if stored is None or stored.expires <= datetime.now(UTC):
            raise data.InvalidApiKeyError

        highest = await self._roles.highest(stored.user_id)
        role = min(stored.role, highest, key=lambda role: role.value)

        return stored.model_copy(update={"role": role})

    async def rotate(self, id: int, expires: datetime) -> models.IssuedApiKey:
        now = datetime.now(UTC)
        live = (
            (key_hash, stored)
            for key_hash, stored in self._items.items()
            if stored.id == id and stored.expires > now
        )
        found = next(live, None)

        if found is None:
            raise data.NotFoundError("StoredApiKey", id)

        key_hash, old = found
        _store._check_rotation_expiry(expires, old.expires)
        self._items[key_hash] = old.model_copy(update={"expires": expires, "updated": now})

        return self._issue(old.user_id, old.name, old.role, old.expires)

    async def list(self) -> builtins.list[models.StoredApiKey]:
        return list(self._items.values())

    async def delete(self, id: int) -> None:
        for key_hash, stored in self._items.items():
            if stored.id == id:
                del self._items[key_hash]

                return

        raise data.NotFoundError("StoredApiKey", id)


class _HealthRepository:
    """Implements a health check for the in-memory store

    This is not really 'necessary' in the same sense as it is for
    a real database, but we fulfill the protocol.
    """

    async def get(self) -> bool:
        return True


class MemoryStore:
    """
    In-memory Store: every repository is backed by a plain dict, and
    nothing persists across process restarts.
    """

    def __init__(self) -> None:
        self.health: data.HealthRepository = _HealthRepository()
        self.users: data.UserRepository = _UserRepository()
        self.roles: data.RoleRepository = _RoleRepository(self.users)
        self.locations: data.LocationRepository = _LocationRepository()
        self.agreements: data.AgreementRepository = _AgreementRepository()

        # Shared by both repositories below so a capacity change made through
        # opportunities.update() is immediately visible to the registration
        # engine's capacity lookups in participants.register()/promote_waitlist().
        opportunities = _InMemoryRepository(models.StoredOpportunity)
        self.participants: data.ParticipantRepository = _ParticipantRepository(
            opportunities, self.users
        )
        self.opportunities: data.OpportunityRepository = _OpportunityRepository(
            opportunities, self.locations, self.users, self.agreements, self.participants
        )
        self.sessions: data.SessionRepository = _SessionRepository(self.users)
        self.api_keys: data.ApiKeyRepository = _ApiKeyRepository(self.users, self.roles)

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None
