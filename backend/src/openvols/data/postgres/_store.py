"""
Postgres Store implementation, via asyncpg.

* Schema lives in openvols.data.postgres.migrations (applied with yoyo, see yoyo.ini).
* Concurrency control for the registration engine relies on a single row lock per operation
  * See register()/cancel()/ _OpportunityRepository.update() for the transaction boundaries
  * This is used rather than an application-level advisory lock, since the opportunity row we need
    to lock is already the row we have to read for its capacity.
"""

import asyncio
import builtins
import typing
from datetime import UTC, datetime, timedelta

import asyncpg
import pydantic

from openvols import data, models
from openvols.data import _store, _tokens


class _BasicRepository[StoredT: models.StoredModel, InputT: pydantic.BaseModel]:
    """
    Shared CRUD for tables whose columns match the Pydantic model's field names 1:1
    This includes users, locations, and agreements.

    Roles, opportunities, and participants each need more than a straight column
    mapping (an enum conversion, joins/validation, or registration-engine
    logic), so they're written out directly instead of forced through this.
    """

    def __init__(
        self,
        store: PostgresStore,
        table: str,
        columns: tuple[str, ...],
        stored_cls: type[StoredT],
        empty_to_null: frozenset[str] = frozenset(),
    ):
        self._store = store
        self._table = table
        self._columns = columns
        self._stored_cls = stored_cls
        self._empty_to_null = empty_to_null

    def _row_values(self, item: InputT) -> dict[str, object]:
        """model_dump(), with `""` mapped to `None` for columns that store it as NULL"""
        values = item.model_dump()

        for column in self._empty_to_null:
            if values[column] == "":
                values[column] = None

        return values

    def _model_from_row(self, row: asyncpg.Record) -> StoredT:
        """Build the stored model from a row, mapping NULL back to `""` where it means empty"""
        values = dict(row)

        for column in self._empty_to_null:
            if values[column] is None:
                values[column] = ""

        return self._stored_cls(**values)

    async def create(self, item: InputT) -> StoredT:
        """Insert an object and return its stored variant, which includes its id"""
        values = self._row_values(item)
        placeholders = ", ".join(f"${i}" for i in range(1, len(self._columns) + 1))

        query = f"""
            INSERT INTO {self._table} ({", ".join(self._columns)})
            VALUES ({placeholders})
            RETURNING *;
            """

        row = await self._store.pool.fetchrow(query, *(values[column] for column in self._columns))

        assert row is not None

        return self._model_from_row(row)

    async def get(self, id: int) -> StoredT:
        """Given an id, return the stored object if it exists"""
        row = await self._store.pool.fetchrow(f"SELECT * FROM {self._table} WHERE id = $1;", id)

        if row is None:
            raise data.NotFoundError(self._stored_cls.__name__, id)

        return self._model_from_row(row)

    # `builtins.list`: see the comment on Repository.list in data/_store.py --
    # a bare `list` here would resolve to this method itself once Python 3.14
    # lazily evaluates the annotation.
    async def list(self) -> builtins.list[StoredT]:
        rows = await self._store.pool.fetch(f"SELECT * FROM {self._table} ORDER BY created")

        return [self._model_from_row(row) for row in rows]

    async def update(self, id: int, item: InputT) -> StoredT:
        values = self._row_values(item)
        assignments = ", ".join(f"{column} = ${i + 1}" for i, column in enumerate(self._columns))

        query = f"""
            UPDATE {self._table} SET {assignments}
            WHERE id = ${len(self._columns) + 1}
            RETURNING *;
            """

        row = await self._store.pool.fetchrow(
            query, *(values[column] for column in self._columns), id
        )

        if row is None:
            raise data.NotFoundError(self._stored_cls.__name__, id)

        return self._model_from_row(row)

    async def delete(self, id: int) -> None:
        result = await self._store.pool.execute(f"DELETE FROM {self._table} WHERE id = $1;", id)

        if result == "DELETE 0":
            raise data.NotFoundError(self._stored_cls.__name__, id)


class _UserRepository:
    """Plain CRUD, plus resolving a user by email for /api/auth/validate."""

    def __init__(self, store: PostgresStore):
        self._store = store
        self._repository = _BasicRepository(
            store,
            "users",
            ("first_name", "last_name", "email", "email_reminders", "phone", "phone_reminders"),
            models.StoredUser,
        )

    async def create(self, item: models.User) -> models.StoredUser:
        try:
            return await self._repository.create(item)
        except asyncpg.UniqueViolationError as exc:
            raise data.ConflictError(f"a user with email {item.email!r} already exists") from exc

    async def get(self, id: int) -> models.StoredUser:
        return await self._repository.get(id)

    async def list(self) -> builtins.list[models.StoredUser]:
        return await self._repository.list()

    async def update(self, id: int, item: models.User) -> models.StoredUser:
        try:
            return await self._repository.update(id, item)
        except asyncpg.UniqueViolationError as exc:
            raise data.ConflictError(f"a user with email {item.email!r} already exists") from exc

    async def delete(self, id: int) -> None:
        await self._repository.delete(id)

    async def get_by_email(self, email: str) -> models.StoredUser:
        """Resolve a user by email address, case-insensitively, as users_email_lower_key is"""
        # lower(email) must match the index expression exactly for Postgres to use it.
        row = await self._store.pool.fetchrow(
            "SELECT * FROM users WHERE lower(email) = lower($1);", email
        )

        if row is None:
            raise data.NotFoundError("StoredUser", email)

        return models.StoredUser(**dict(row))


class _RoleRepository:
    """
    Plain CRUD for roles, plus validating that user_id
    reference real records (the DB's own foreign keys are a backstop, not
    the primary mechanism -- see the module docstring's sibling note in
    openvols.data.memory for why: matching, precise NotFoundErrors across
    backends beats parsing a driver-specific constraint violation).
    """

    _COLUMNS = ("user_id", "type")

    def __init__(self, store: PostgresStore):
        self._store = store

    async def _validate(self, item: models.Role) -> None:
        # NOTE: The tasks are implicitly awaited at the exit of the context manager
        # and do not need to be assigned/awaited later since we don't need results.
        async with asyncio.TaskGroup() as group:
            group.create_task(self._store.users.get(item.user_id))

    async def create(self, item: models.Role) -> models.StoredRole:
        """Create a Role and return the StoredRole variant"""
        await self._validate(item)

        row = await self._store.pool.fetchrow(
            """INSERT INTO roles (user_id, type)
               VALUES ($1, $2)
               RETURNING *;
            """,
            item.user_id,
            item.type.value,
        )

        assert row is not None

        return models.StoredRole(**dict(row))

    async def get(self, id: int) -> models.StoredRole:
        """Get a StoredRole from its id"""
        row = await self._store.pool.fetchrow("SELECT * FROM roles WHERE id = $1;", id)

        if row is None:
            raise data.NotFoundError("StoredRole", id)

        return models.StoredRole(**dict(row))

    async def list(self) -> builtins.list[models.StoredRole]:
        """Return the roles available"""
        # TODO: This should probably be filtered in all cases by user_id
        rows = await self._store.pool.fetch("SELECT * FROM roles ORDER BY created")
        return [models.StoredRole(**dict(row)) for row in rows]

    async def update(self, id: int, item: models.Role) -> models.StoredRole:
        await self._validate(item)

        row = await self._store.pool.fetchrow(
            """UPDATE roles
               SET user_id = $1, type = $2
               WHERE id = $3
               RETURNING *;
            """,
            item.user_id,
            item.type.value,
            id,
        )

        if row is None:
            raise data.NotFoundError("StoredRole", id)

        return models.StoredRole(**dict(row))

    async def delete(self, id: int) -> None:
        """Delete a Role based on its id"""
        result = await self._store.pool.execute("DELETE FROM roles WHERE id = $1;", id)

        if result == "DELETE 0":
            raise data.NotFoundError("StoredRole", id)

    async def highest(self, user_id: int) -> models.RoleType:
        # MAX over no rows is NULL, which is a user with no granted role.
        highest = await self._store.pool.fetchval(
            "SELECT COALESCE(MAX(type), $2) FROM roles WHERE user_id = $1;",
            user_id,
            models.RoleType.USER.value,
        )

        return models.RoleType(highest)


class _LocationRepository:
    """Plain CRUD"""

    def __init__(self, store: PostgresStore):
        self._store = store
        self._repository = _BasicRepository(
            store,
            "locations",
            ("name", "address", "city", "state", "postal_code", "country"),
            models.StoredLocation,
        )

    async def create(self, item: models.Location) -> models.StoredLocation:
        """Create a Location"""
        return await self._repository.create(item)

    async def get(self, id: int) -> models.StoredLocation:
        """Get a Location by id"""
        return await self._repository.get(id)

    async def list(self) -> builtins.list[models.StoredLocation]:
        """List Locations"""
        # It make sense to eventually filter by geo above this
        return await self._repository.list()

    async def update(self, id: int, item: models.Location) -> models.StoredLocation:
        """Update a Location"""
        return await self._repository.update(id, item)

    async def delete(self, id: int) -> None:
        """Delete a Location by id"""
        await self._repository.delete(id)


class _AgreementRepository:
    """Plain CRUD"""

    def __init__(self, store: PostgresStore):
        self._store = store
        self._repository = _BasicRepository(
            store,
            "agreements",
            ("title", "description", "content", "valid", "invalid", "cadence"),
            models.StoredAgreement,
        )

    async def create(self, item: models.Agreement) -> models.StoredAgreement:
        """Create an Agreement"""
        return await self._repository.create(item)

    async def get(self, id: int) -> models.StoredAgreement:
        """Get an Agreement by id"""
        return await self._repository.get(id)

    async def list(self) -> builtins.list[models.StoredAgreement]:
        """List Agreements"""
        return await self._repository.list()

    async def update(self, id: int, item: models.Agreement) -> models.StoredAgreement:
        """Update an Agreement"""
        return await self._repository.update(id, item)

    async def delete(self, id: int) -> None:
        """Delete an Agreement by id"""
        await self._repository.delete(id)


_OPPORTUNITY_COLUMNS = (
    "title",
    "description",
    "location_id",
    "starts_at",
    "ends_at",
    "public",
    "open",
    "cancelled",
    "completed",
    "contact_id",
    "capacity",
    "notes",
    "auto_approve_registrants",
    "auto_approve_waiters",
)


def _opportunity_row_values(item: models.Opportunity) -> dict[str, object]:
    """Map Opportunity's start/end fields onto the starts_at/ends_at columns."""
    values = item.model_dump()
    values["starts_at"] = values.pop("start")
    values["ends_at"] = values.pop("end")

    del values["agreement_ids"]

    if values["notes"] == "":
        values["notes"] = None

    return values


def _opportunity_from_row(
    row: asyncpg.Record, agreement_ids: list[int]
) -> models.StoredOpportunity:
    """Convert a Postgres record into a StoredOpportunity"""
    values = dict(row)
    values["start"] = values.pop("starts_at")
    values["end"] = values.pop("ends_at")

    if values["notes"] is None:
        values["notes"] = ""

    return models.StoredOpportunity(agreement_ids=agreement_ids, **values)


class _OpportunityRepository:
    """
    CRUD, plus validation of location_id/contact_id/agreement_ids

    This implementation triggers waitlist promotion on update().
    See _ParticipantRepository.register/cancel for another promotion.
    """

    def __init__(self, store: PostgresStore, participants: _ParticipantRepository):
        self._store = store
        # Held as the concrete type (not reached via self._store.participants,
        # which is typed as the public data.ParticipantRepository protocol)
        # because update() below needs _promote_waitlist(), deliberately left
        # off that protocol -- see _ParticipantRepository's docstring.
        self._participants = participants

    async def _validate(self, item: models.Opportunity) -> None:
        """Validate that any nested/referenced objects within an Opportunity exist"""

        # NOTE: The tasks are implicitly awaited at the exit of the context manager
        # and do not need to be assigned/awaited later since we don't need results.
        async with asyncio.TaskGroup() as group:
            group.create_task(self._store.locations.get(item.location_id))
            group.create_task(self._store.users.get(item.contact_id))

            for agreement_id in item.agreement_ids:
                group.create_task(self._store.agreements.get(agreement_id))

    async def _agreement_ids(
        self, conn: asyncpg.pool.PoolConnectionProxy, id: int
    ) -> builtins.list[int]:
        """Get the agreements for a single opportunity"""
        rows = await conn.fetch(
            """SELECT agreement_id
               FROM opportunity_agreements WHERE opportunity_id = $1
               ORDER BY agreement_id
            """,
            id,
        )

        return [row["agreement_id"] for row in rows]

    async def create(self, item: models.Opportunity) -> models.StoredOpportunity:
        """Create an Opportunity and returned its stored variant

        Requires valid location_id, contact_id, and agreement_ids
        """
        await self._validate(item)

        values = _opportunity_row_values(item)
        placeholders = ", ".join(f"${i}" for i in range(1, len(_OPPORTUNITY_COLUMNS) + 1))

        async with self._store.pool.acquire() as conn, conn.transaction():
            row = await conn.fetchrow(
                f"""INSERT INTO opportunities ({", ".join(_OPPORTUNITY_COLUMNS)})
                    VALUES ({placeholders})
                    RETURNING *;""",
                *(values[column] for column in _OPPORTUNITY_COLUMNS),
            )

            for agreement_id in item.agreement_ids:
                await conn.execute(
                    """INSERT INTO opportunity_agreements (opportunity_id, agreement_id)
                       VALUES ($1, $2);
                    """,
                    row["id"],
                    agreement_id,
                )

        assert row is not None

        return _opportunity_from_row(row, list(item.agreement_ids))

    async def get(self, id: int) -> models.StoredOpportunity:
        """Get an Opportunity by id"""
        async with self._store.pool.acquire() as conn:
            row = await conn.fetchrow("SELECT * FROM opportunities WHERE id = $1;", id)

            if row is None:
                raise data.NotFoundError("StoredOpportunity", id)

            agreement_ids = await self._agreement_ids(conn, id)

        return _opportunity_from_row(row, agreement_ids)

    async def list(self) -> builtins.list[models.StoredOpportunity]:
        """List Opportunities"""
        async with self._store.pool.acquire() as conn:
            # TODO: This should probably sort by start, not created...
            rows = await conn.fetch("SELECT * FROM opportunities ORDER BY created;")

            # TODO
            # 1. I don't like how this gets formatted. List comprehensions are great one-liners.
            # 2. This will read and probably work better if we support getting agreements
            #    from multiple opportunities instead of looping here. Push this into a single query.
            return [
                _opportunity_from_row(row, await self._agreement_ids(conn, row["id"]))
                for row in rows
            ]

    async def update(self, id: int, item: models.Opportunity) -> models.StoredOpportunity:
        """Update an Opportunity

        Requires valid location_id, contact_id, and agreement_ids
        """
        await self._validate(item)

        values = _opportunity_row_values(item)
        assignments = ", ".join(
            f"{column} = ${i + 1}" for i, column in enumerate(_OPPORTUNITY_COLUMNS)
        )
        async with self._store.pool.acquire() as conn, conn.transaction():
            # Locks the opportunity row for the rest of this transaction --
            # see the module docstring. UPDATE itself already takes this
            # lock, so a separate SELECT ... FOR UPDATE isn't needed here.
            row = await conn.fetchrow(
                f"""UPDATE opportunities
                    SET {assignments}
                    WHERE id = ${len(_OPPORTUNITY_COLUMNS) + 1}
                    RETURNING *;
                """,
                *(values[column] for column in _OPPORTUNITY_COLUMNS),
                id,
            )

            if row is None:
                raise data.NotFoundError("StoredOpportunity", id)

            # The following could be short-circuited by checking if there was any change
            # to agreements, but I expect it's not an often used action and should have
            # limited overhead. This is perfectly functional without the added special case
            # so let's prefer it until we can't.
            # If this becomes costly, technically we could use something based
            # on `RETURNING OLD` or `OLD IS DISTINCT FROM NEW` and skip the delete
            # and only need to insert new agreements while leaving old ones alone.
            #
            # TODO: Do we need ON DELETE CASCADE anywhere to ensure there aren't orphans here?
            await conn.execute("DELETE FROM opportunity_agreements WHERE opportunity_id = $1;", id)

            for agreement_id in item.agreement_ids:
                await conn.execute(
                    """INSERT INTO opportunity_agreements (opportunity_id, agreement_id)
                       VALUES ($1, $2);
                    """,
                    id,
                    agreement_id,
                )

            await self._participants._promote_waitlist(conn, id)

        return _opportunity_from_row(row, list(item.agreement_ids))

    async def delete(self, id: int) -> None:
        """Delete an Opportunity"""
        # TODO: Do we ever want this to be a "soft" delete instead?
        result = await self._store.pool.execute("DELETE FROM opportunities WHERE id = $1;", id)

        if result == "DELETE 0":
            raise data.NotFoundError("StoredOpportunity", id)


class _ParticipantRepository:
    """
    The registration engine

    Every mutating method here, plus _OpportunityRepository.update(),
    locks the opportunity row via `SELECT ... FOR UPDATE` before reading
    or writing any of its participants. Because that's the *only* lock ever taken,
    and it's always the same single row per transaction, there's no lock-ordering
    deadlock to worry about; holding it is what makes the capacity reads and FIFO
    promotion below safe under concurrent registrations.
    """

    def __init__(self, store: PostgresStore):
        self._store = store

    @staticmethod
    def _from_row(row: asyncpg.Record) -> models.StoredParticipant:
        return models.StoredParticipant(**dict(row))

    async def get(self, id: int) -> models.StoredParticipant:
        """Get a Participant"""
        row = await self._store.pool.fetchrow("""SELECT * FROM participants WHERE id = $1;""", id)

        if row is None:
            raise data.NotFoundError("StoredParticipant", id)

        return self._from_row(row)

    async def list(self) -> builtins.list[models.StoredParticipant]:
        """List Particpants"""
        # TODO: This needs to be filtered by opportunity_id. It doesn't make sense otherwise.
        rows = await self._store.pool.fetch("SELECT * FROM participants ORDER BY created")

        return [self._from_row(row) for row in rows]

    async def list_for_user(self, user_id: int) -> builtins.list[models.StoredParticipant]:
        """List a User's Participants, cancelled ones included"""
        rows = await self._store.pool.fetch(
            "SELECT * FROM participants WHERE user_id = $1 ORDER BY created", user_id
        )

        return [self._from_row(row) for row in rows]

    async def counts(self) -> builtins.list[models.ParticipantCount]:
        """Approved and waitlisted counts per Opportunity, leaving out cancellations"""
        rows = await self._store.pool.fetch(
            """SELECT opportunity_id,
                      COUNT(*) FILTER (WHERE approved) AS approved,
                      COUNT(*) FILTER (WHERE NOT approved) AS waitlisted
               FROM participants
               WHERE NOT cancelled
               GROUP BY opportunity_id
               ORDER BY opportunity_id;
            """
        )

        return [models.ParticipantCount(**dict(row)) for row in rows]

    async def update(self, id: int, item: models.Participant) -> models.StoredParticipant:
        """Update a Participant"""
        # TODO: Can we loosen updates from the schema? We can't just pass `approved=true`
        # here, which need the fully formed object. From the API layer it would be nicer to
        # only need to pass through updates since we're using PATCH up there.
        row = await self._store.pool.fetchrow(
            """UPDATE participants
               SET user_id = $1, opportunity_id = $2, approved = $3,
                   cancelled = $4, attended = $5
               WHERE id = $6
               RETURNING *;
            """,
            item.user_id,
            item.opportunity_id,
            item.approved,
            item.cancelled,
            item.attended,
            id,
        )

        if row is None:
            raise data.NotFoundError("StoredParticipant", id)

        return self._from_row(row)

    async def delete(self, id: int) -> None:
        """Delete a Participant by id"""
        result = await self._store.pool.execute("DELETE FROM participants WHERE id = $1", id)

        if result == "DELETE 0":
            raise data.NotFoundError("StoredParticipant", id)

    async def register(self, user_id: int, opportunity_id: int) -> models.StoredParticipant:
        """Register a User as a Participant on an Opportunity"""
        await self._store.users.get(user_id)

        async with self._store.pool.acquire() as conn, conn.transaction():
            # Lock the opportunity via FOR UPDATE while we have
            # the current capacity in order to decide whether or not this
            # participant is going to be waitlisted or registered straight away.
            # Access to this row will be blocked by the lock, so anything below
            # this can be considered locked by it as well.
            # TODO: Investigate if there are any other manipulations
            # of the participants row that could happen through some other path
            # that could affect the latter portions of this transaction.
            opportunity = await conn.fetchrow(
                """SELECT capacity
                   FROM opportunities
                   WHERE id = $1
                    FOR UPDATE;
                """,
                opportunity_id,
            )
            if opportunity is None:
                raise data.NotFoundError("StoredOpportunity", opportunity_id)

            active = await conn.fetchval(
                """SELECT count(*)
                   FROM participants
                   WHERE user_id = $1
                         AND opportunity_id = $2
                         AND NOT cancelled;
                """,
                user_id,
                opportunity_id,
            )

            if active:
                raise data.ConflictError(
                    f"user {user_id!r} is already registered for opportunity {opportunity_id!r}"
                )

            approved_count = await conn.fetchval(
                """SELECT count(*)
                   FROM participants
                   WHERE opportunity_id = $1
                         AND approved
                         AND NOT cancelled;
                """,
                opportunity_id,
            )

            row = await conn.fetchrow(
                """INSERT INTO participants
                          (user_id, opportunity_id, approved, cancelled, attended)
                   VALUES ($1, $2, $3, FALSE, FALSE)
                   RETURNING *;""",
                user_id,
                opportunity_id,
                approved_count < opportunity["capacity"],
            )

        assert row is not None

        return self._from_row(row)

    async def cancel(self, participant_id: int) -> None:
        # opportunity_id is immutable once a participant is created, so
        # reading it doesn't need to happen inside the locked section below.
        opportunity_id = await self._store.pool.fetchval(
            """SELECT opportunity_id
               FROM participants
               WHERE id = $1;
            """,
            participant_id,
        )

        if opportunity_id is None:
            raise data.NotFoundError("StoredParticipant", participant_id)

        async with self._store.pool.acquire() as conn, conn.transaction():
            await conn.execute(
                """SELECT id
                   FROM opportunities
                   WHERE id = $1
                    FOR UPDATE;""",
                opportunity_id,
            )

            participant = await conn.fetchrow(
                """SELECT approved, cancelled
                   FROM participants
                   WHERE id = $1;
                """,
                participant_id,
            )

            if participant is None or participant["cancelled"]:
                return

            await conn.execute(
                """UPDATE participants
                   SET cancelled = TRUE, approved = FALSE
                   WHERE id = $1;
                """,
                participant_id,
            )

            if participant["approved"]:
                await self._promote_waitlist(conn, opportunity_id)

    async def _promote_waitlist(
        self, conn: asyncpg.pool.PoolConnectionProxy, opportunity_id: int
    ) -> None:
        """
        Approve waitlisted participants FIFO until capacity is filled.
        Assumes the caller already holds the opportunity's row lock for the
        current transaction -- see the class docstring.
        """
        capacity = await conn.fetchval(
            """SELECT capacity
               FROM opportunities
               WHERE id = $1;
            """,
            opportunity_id,
        )
        approved_count = await conn.fetchval(
            """SELECT count(*)
               FROM participants
               WHERE opportunity_id = $1
                     AND approved
                     AND NOT cancelled;
            """,
            opportunity_id,
        )

        open_slots = capacity - approved_count
        if open_slots <= 0:
            return

        await conn.execute(
            """UPDATE participants
               SET approved = TRUE
               WHERE id IN (
                    SELECT id FROM participants
                    WHERE opportunity_id = $1 AND NOT
                          approved AND NOT
                          cancelled
                    ORDER BY created ASC LIMIT $2
               );
            """,
            opportunity_id,
            open_slots,
        )


class _SessionRepository:
    """Sessions keyed by token hash; expiry is enforced in the WHERE clause."""

    def __init__(self, store: PostgresStore):
        self._store = store

    async def create(
        self, user_id: int, lifetime: timedelta = _store.SESSION_LIFETIME
    ) -> models.IssuedSession:
        await self._store.users.get(user_id)

        token = _tokens.generate()
        row = await self._store.pool.fetchrow(
            """INSERT INTO sessions (user_id, token_hash, expires)
               VALUES ($1, $2, $3)
               RETURNING id, created, updated, user_id, expires;
            """,
            user_id,
            _tokens.hashed(token),
            datetime.now(UTC) + lifetime,
        )

        assert row is not None

        return models.IssuedSession(token=token, **dict(row))

    async def get(self, token: str) -> models.StoredSession:
        row = await self._store.pool.fetchrow(
            """SELECT id, created, updated, user_id, expires
               FROM sessions
               WHERE token_hash = $1 AND expires > NOW();
            """,
            _tokens.hashed(token),
        )

        if row is None:
            raise data.InvalidSessionError

        return models.StoredSession(**dict(row))

    async def delete(self, token: str) -> None:
        await self._store.pool.execute(
            "DELETE FROM sessions WHERE token_hash = $1;", _tokens.hashed(token)
        )


class _ApiKeyRepository:
    """API keys keyed by key hash; expiry is enforced in the WHERE clause."""

    _COLUMNS = "id, created, updated, user_id, name, role, prefix, expires"

    def __init__(self, store: PostgresStore):
        self._store = store

    async def create(
        self, user_id: int, name: str, role: models.RoleType, expires: datetime
    ) -> models.IssuedApiKey:
        _store._check_api_key_expiry(expires)

        # The user lookup is only for its NotFoundError; highest() on an
        # unknown user would just say USER. gather rather than a TaskGroup so
        # that NotFoundError reaches the caller bare, not in an ExceptionGroup.
        _, highest = await asyncio.gather(
            self._store.users.get(user_id), self._store.roles.highest(user_id)
        )
        _store._check_api_key_role(role, highest)

        key = _tokens.generate_api_key()
        row = await self._store.pool.fetchrow(
            f"""INSERT INTO api_keys (user_id, name, role, prefix, key_hash, expires)
               VALUES ($1, $2, $3, $4, $5, $6)
               RETURNING {self._COLUMNS};
            """,
            user_id,
            name,
            role.value,
            key[: _tokens.API_KEY_PREFIX_LENGTH],
            _tokens.hashed(key),
            expires,
        )

        assert row is not None

        return models.IssuedApiKey(key=key, **dict(row))

    async def get(self, key: str) -> models.StoredApiKey:
        # The role is capped by the user's current roles in the same query,
        # rather than a second round trip on every API key request.
        row = await self._store.pool.fetchrow(
            """SELECT k.id, k.created, k.updated, k.user_id, k.name, k.prefix, k.expires,
                      LEAST(
                          k.role,
                          COALESCE(
                              (SELECT MAX(r.type) FROM roles r WHERE r.user_id = k.user_id), $2
                          )
                      ) AS role
               FROM api_keys k
               WHERE k.key_hash = $1 AND k.expires > NOW();
            """,
            _tokens.hashed(key),
            models.RoleType.USER.value,
        )

        if row is None:
            raise data.InvalidApiKeyError

        return models.StoredApiKey(**dict(row))

    async def rotate(self, id: int, expires: datetime) -> models.IssuedApiKey:
        key = _tokens.generate_api_key()

        async with self._store.pool.acquire() as conn, conn.transaction():
            # Locks the old key so two concurrent rotations can't both read its
            # original expiry and each issue a successor.
            old = await conn.fetchrow(
                """SELECT user_id, name, role, expires
                   FROM api_keys
                   WHERE id = $1 AND expires > NOW()
                   FOR UPDATE;
                """,
                id,
            )

            if old is None:
                raise data.NotFoundError("StoredApiKey", id)

            _store._check_rotation_expiry(expires, old["expires"])

            # Sequential, not gathered: one connection runs one query at a time.
            await conn.execute("UPDATE api_keys SET expires = $1 WHERE id = $2;", expires, id)
            row = await conn.fetchrow(
                f"""INSERT INTO api_keys (user_id, name, role, prefix, key_hash, expires)
                   VALUES ($1, $2, $3, $4, $5, $6)
                   RETURNING {self._COLUMNS};
                """,
                old["user_id"],
                old["name"],
                old["role"],
                key[: _tokens.API_KEY_PREFIX_LENGTH],
                _tokens.hashed(key),
                old["expires"],
            )

        assert row is not None

        return models.IssuedApiKey(key=key, **dict(row))

    async def list(self) -> builtins.list[models.StoredApiKey]:
        rows = await self._store.pool.fetch(f"SELECT {self._COLUMNS} FROM api_keys ORDER BY id;")

        return [models.StoredApiKey(**dict(row)) for row in rows]

    async def delete(self, id: int) -> None:
        deleted = await self._store.pool.fetchval(
            "DELETE FROM api_keys WHERE id = $1 RETURNING id;", id
        )

        if deleted is None:
            raise data.NotFoundError("StoredApiKey", id)


class _HealthRepository:
    """Implements a health check on Postgres connectivity"""

    def __init__(self, store: PostgresStore):
        self._store = store

    async def get(self) -> bool:
        """Check if Postgres can connect and execute a query"""
        try:
            await self._store.pool.fetchrow("SELECT 1;")
            return True
        except Exception:  # noqa: BLE001
            return False


class PostgresStore:
    """Postgres Store: every repository shares one asyncpg connection pool."""

    def __init__(self, dsn: str):
        self._dsn = dsn
        self._pool: asyncpg.Pool | None = None
        self.health: data.HealthRepository = _HealthRepository(self)
        self.users: data.UserRepository = _UserRepository(self)
        self.roles: data.RoleRepository = _RoleRepository(self)
        self.locations: data.LocationRepository = _LocationRepository(self)
        self.agreements: data.AgreementRepository = _AgreementRepository(self)
        self.participants: data.ParticipantRepository = _ParticipantRepository(self)
        self.opportunities: data.OpportunityRepository = _OpportunityRepository(
            self, self.participants
        )
        self.sessions: data.SessionRepository = _SessionRepository(self)
        self.api_keys: data.ApiKeyRepository = _ApiKeyRepository(self)

    @property
    def pool(self) -> asyncpg.Pool:
        if self._pool is None:
            raise RuntimeError("PostgresStore used before entering its async context")
        return self._pool

    async def __aenter__(self) -> typing.Self:
        self._pool = await asyncpg.create_pool(self._dsn)
        return self

    async def __aexit__(self, *exc: object) -> None:
        if self._pool is not None:
            await self._pool.close()
            self._pool = None
