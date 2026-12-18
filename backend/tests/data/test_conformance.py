"""
Behavior tests run against every Store backend via the `store` fixture
(see conftest.py). The point isn't "does it not crash" -- it's catching any
place a backend's actual behavior diverges from what Store promises, since
openvols.api is written against the abstraction, not a specific backend.
"""

from datetime import UTC, datetime, timedelta

import pytest

from openvols import models
from openvols.data import (
    ConflictError,
    InsufficientRoleError,
    InvalidApiKeyError,
    InvalidExpirationError,
    InvalidSessionError,
    NotFoundError,
    _store,
)
from openvols.data.postgres import PostgresStore


def _agreement() -> models.Agreement:
    return models.Agreement(
        title="Volunteer Waiver",
        description="Standard liability waiver",
        content="By participating in this opportunity you agree to the terms outlined here.",
        valid=datetime(2026, 1, 1, tzinfo=UTC),
        invalid=datetime(2027, 1, 1, tzinfo=UTC),
        cadence=models.AgreementCadence.PER_OPPORTUNITY,
    )


def _user(email: str) -> models.User:
    return models.User(
        first_name="Jane",
        last_name="Doe",
        email=email,
        email_reminders=True,
        phone="+12025550182",
        phone_reminders=True,
    )


def _location() -> models.Location:
    return models.Location(
        name="Community Center",
        address="123 Main St",
        city="Springfield",
        state="IL",
        postal_code="62701",
        country="US",
    )


def _opportunity(location_id: int, contact_id: int, capacity: int) -> models.Opportunity:
    return models.Opportunity(
        title="Park Cleanup",
        description=(
            "Join volunteers for a community cleanup at the park: picking up litter, "
            "weeding garden beds, repainting benches, and clearing walking trails."
        ),
        location_id=location_id,
        start=datetime(2026, 6, 1, 9, tzinfo=UTC),
        end=datetime(2026, 6, 1, 12, tzinfo=UTC),
        public=True,
        open=True,
        cancelled=False,
        completed=False,
        contact_id=contact_id,
        capacity=capacity,
        notes="",
        auto_approve_registrants=True,
        auto_approve_waiters=True,
    )


async def _make_opportunity(store, capacity: int) -> models.StoredOpportunity:
    """Set up the location/contact an opportunity needs, and create it."""
    location = await store.locations.create(_location())
    contact = await store.users.create(_user("contact@example.org"))

    return await store.opportunities.create(_opportunity(location.id, contact.id, capacity))


# ---- Registration engine ------------------------------------------------------


async def test_counts_separate_approved_and_waitlisted(store):
    opportunity = await _make_opportunity(store, capacity=1)
    first = await store.users.create(_user("first@example.org"))
    second = await store.users.create(_user("second@example.org"))
    third = await store.users.create(_user("third@example.org"))

    await store.participants.register(first.id, opportunity.id)
    await store.participants.register(second.id, opportunity.id)
    cancelled = await store.participants.register(third.id, opportunity.id)
    await store.participants.cancel(cancelled.id)

    assert await store.participants.counts() == [
        models.ParticipantCount(opportunity_id=opportunity.id, approved=1, waitlisted=1)
    ]


async def test_counts_leave_out_opportunities_without_active_participants(store):
    opportunity = await _make_opportunity(store, capacity=1)
    user = await store.users.create(_user("only@example.org"))
    participant = await store.participants.register(user.id, opportunity.id)

    await store.participants.cancel(participant.id)

    assert await store.participants.counts() == []


async def test_counts_are_per_opportunity(store):
    first = await _make_opportunity(store, capacity=5)
    second = await store.opportunities.create(
        _opportunity(first.location_id, first.contact_id, capacity=5)
    )
    user = await store.users.create(_user("both@example.org"))

    await store.participants.register(user.id, first.id)
    await store.participants.register(user.id, second.id)

    counts = await store.participants.counts()

    assert [c.opportunity_id for c in counts] == sorted([first.id, second.id])
    assert all(c.approved == 1 and c.waitlisted == 0 for c in counts)


async def test_list_for_user_returns_only_their_participants(store):
    opportunity = await _make_opportunity(store, capacity=5)
    mine = await store.users.create(_user("mine@example.org"))
    theirs = await store.users.create(_user("theirs@example.org"))

    registered = await store.participants.register(mine.id, opportunity.id)
    await store.participants.register(theirs.id, opportunity.id)

    assert [p.id for p in await store.participants.list_for_user(mine.id)] == [registered.id]


async def test_registration_respects_capacity_and_waitlists(store):
    opportunity = await _make_opportunity(store, capacity=1)
    first = await store.users.create(_user("first@example.org"))
    second = await store.users.create(_user("second@example.org"))

    approved = await store.participants.register(first.id, opportunity.id)
    waitlisted = await store.participants.register(second.id, opportunity.id)

    assert approved.approved is True
    assert waitlisted.approved is False


async def test_cancel_promotes_next_waitlisted_participant(store):
    opportunity = await _make_opportunity(store, capacity=1)
    first = await store.users.create(_user("first@example.org"))
    second = await store.users.create(_user("second@example.org"))

    approved = await store.participants.register(first.id, opportunity.id)
    waitlisted = await store.participants.register(second.id, opportunity.id)

    await store.participants.cancel(approved.id)

    promoted = await store.participants.get(waitlisted.id)
    assert promoted.approved is True


async def test_cancel_clears_approved_flag(store):
    opportunity = await _make_opportunity(store, capacity=5)
    user = await store.users.create(_user("cancel-approved@example.org"))
    participant = await store.participants.register(user.id, opportunity.id)
    assert participant.approved is True

    await store.participants.cancel(participant.id)

    cancelled = await store.participants.get(participant.id)
    assert cancelled.cancelled is True
    assert cancelled.approved is False


async def test_capacity_increase_promotes_waitlisted_participant(store):
    opportunity = await _make_opportunity(store, capacity=1)
    first = await store.users.create(_user("first@example.org"))
    second = await store.users.create(_user("second@example.org"))

    await store.participants.register(first.id, opportunity.id)
    waitlisted = await store.participants.register(second.id, opportunity.id)

    expanded = _opportunity(opportunity.location_id, opportunity.contact_id, capacity=2)
    await store.opportunities.update(opportunity.id, expanded)

    promoted = await store.participants.get(waitlisted.id)
    assert promoted.approved is True


async def test_duplicate_active_registration_conflicts(store):
    opportunity = await _make_opportunity(store, capacity=5)
    user = await store.users.create(_user("duplicate@example.org"))

    await store.participants.register(user.id, opportunity.id)
    with pytest.raises(ConflictError):
        await store.participants.register(user.id, opportunity.id)


async def test_reregistration_allowed_after_cancel(store):
    opportunity = await _make_opportunity(store, capacity=5)
    user = await store.users.create(_user("again@example.org"))

    first = await store.participants.register(user.id, opportunity.id)
    await store.participants.cancel(first.id)

    second = await store.participants.register(user.id, opportunity.id)
    assert second.id != first.id
    assert second.cancelled is False


async def test_cancel_is_idempotent(store):
    opportunity = await _make_opportunity(store, capacity=5)
    user = await store.users.create(_user("idempotent@example.org"))
    participant = await store.participants.register(user.id, opportunity.id)

    await store.participants.cancel(participant.id)
    await store.participants.cancel(participant.id)  # must not raise

    cancelled = await store.participants.get(participant.id)
    assert cancelled.cancelled is True


# ---- Empty string / NULL round-tripping (issue #15) --------------------------


async def test_opportunity_empty_notes_stored_as_null(store):
    opportunity = await _make_opportunity(store, capacity=1)
    assert opportunity.notes == ""

    fetched = await store.opportunities.get(opportunity.id)
    assert fetched.notes == ""

    if not isinstance(store, PostgresStore):
        return

    raw_notes = await store.pool.fetchval(
        "SELECT notes FROM opportunities WHERE id = $1;", opportunity.id
    )
    assert raw_notes is None


# ---- Sessions (#72) -----------------------------------------------------------


async def test_session_create_and_get_round_trip(store):
    user = await store.users.create(_user("session-round-trip@example.org"))

    issued = await store.sessions.create(user.id)
    assert issued.token
    assert issued.expires > datetime.now(UTC)

    fetched = await store.sessions.get(issued.token)
    assert fetched.user_id == user.id


async def test_session_create_twice_yields_independent_tokens(store):
    user = await store.users.create(_user("multi-device@example.org"))

    first = await store.sessions.create(user.id)
    second = await store.sessions.create(user.id)

    assert first.token != second.token
    assert (await store.sessions.get(first.token)).user_id == user.id
    assert (await store.sessions.get(second.token)).user_id == user.id


async def test_session_get_unknown_token_raises_invalid(store):
    with pytest.raises(InvalidSessionError):
        await store.sessions.get("not-a-real-token")


async def test_session_get_expired_raises_invalid(store):
    user = await store.users.create(_user("expired-session@example.org"))
    issued = await store.sessions.create(user.id, lifetime=timedelta(seconds=-1))

    with pytest.raises(InvalidSessionError):
        await store.sessions.get(issued.token)


async def test_session_delete_invalidates_and_is_idempotent(store):
    user = await store.users.create(_user("logout@example.org"))
    issued = await store.sessions.create(user.id)

    await store.sessions.delete(issued.token)
    with pytest.raises(InvalidSessionError):
        await store.sessions.get(issued.token)

    await store.sessions.delete(issued.token)  # must not raise


async def test_session_create_for_missing_user_raises_not_found(store):
    with pytest.raises(NotFoundError):
        await store.sessions.create(-999)


# ---- API keys -----------------------------------------------------------------


def _in_days(days: int) -> datetime:
    return datetime.now(UTC) + timedelta(days=days)


async def test_api_key_create_and_get_round_trip(store):
    user = await store.users.create(_user("api-key-round-trip@example.org"))
    expires = _in_days(30)

    issued = await store.api_keys.create(user.id, "migration", models.RoleType.USER, expires)
    assert issued.key.startswith("ov_")
    assert issued.prefix == issued.key[:8]
    assert issued.name == "migration"
    assert issued.role == models.RoleType.USER
    assert issued.expires == expires

    fetched = await store.api_keys.get(issued.key)
    assert fetched.id == issued.id
    assert fetched.user_id == user.id
    assert fetched.prefix == issued.prefix
    assert not hasattr(fetched, "key")


async def test_api_key_create_twice_yields_independent_keys(store):
    user = await store.users.create(_user("api-key-multi@example.org"))

    first = await store.api_keys.create(user.id, "one", models.RoleType.USER, _in_days(30))
    second = await store.api_keys.create(user.id, "two", models.RoleType.USER, _in_days(30))

    assert first.key != second.key
    assert (await store.api_keys.get(first.key)).id == first.id
    assert (await store.api_keys.get(second.key)).id == second.id


async def test_api_key_get_unknown_raises_invalid(store):
    with pytest.raises(InvalidApiKeyError):
        await store.api_keys.get("ov_not-a-real-key")


async def test_api_key_get_expired_raises_invalid(store, monkeypatch):
    # create() refuses a past expiry, so lift that check to build an expired key.
    monkeypatch.setattr(_store, "_check_api_key_expiry", lambda expires: None)
    user = await store.users.create(_user("api-key-expired@example.org"))
    issued = await store.api_keys.create(user.id, "stale", models.RoleType.USER, _in_days(-1))

    with pytest.raises(InvalidApiKeyError):
        await store.api_keys.get(issued.key)


@pytest.mark.parametrize("days", [-1, 0, 366])
async def test_api_key_create_rejects_expiry_out_of_range(store, days):
    user = await store.users.create(_user("api-key-range@example.org"))

    with pytest.raises(InvalidExpirationError):
        await store.api_keys.create(user.id, "bad", models.RoleType.USER, _in_days(days))


async def test_api_key_create_accepts_max_lifetime(store):
    user = await store.users.create(_user("api-key-max@example.org"))

    # A second of slack for the clock moving between here and the check.
    expires = datetime.now(UTC) + _store.API_KEY_MAX_LIFETIME - timedelta(seconds=1)
    issued = await store.api_keys.create(user.id, "max", models.RoleType.USER, expires)

    assert (await store.api_keys.get(issued.key)).id == issued.id


async def test_api_key_create_for_missing_user_raises_not_found(store):
    with pytest.raises(NotFoundError):
        await store.api_keys.create(-999, "orphan", models.RoleType.USER, _in_days(30))


async def test_api_key_list_includes_every_users_keys(store):
    jane = await store.users.create(_user("api-key-jane@example.org"))
    john = await store.users.create(_user("api-key-john@example.org"))

    first = await store.api_keys.create(jane.id, "jane", models.RoleType.USER, _in_days(30))
    second = await store.api_keys.create(john.id, "john", models.RoleType.USER, _in_days(30))

    listed = await store.api_keys.list()
    assert {key.id for key in listed} == {first.id, second.id}
    assert all(not hasattr(key, "key") for key in listed)


async def test_api_key_delete_revokes(store):
    user = await store.users.create(_user("api-key-revoke@example.org"))
    issued = await store.api_keys.create(user.id, "revoke", models.RoleType.USER, _in_days(30))

    await store.api_keys.delete(issued.id)

    with pytest.raises(InvalidApiKeyError):
        await store.api_keys.get(issued.key)

    assert await store.api_keys.list() == []


async def test_api_key_delete_missing_raises_not_found(store):
    with pytest.raises(NotFoundError):
        await store.api_keys.delete(-999)


async def test_user_get_by_email_round_trips(store):
    user = await store.users.create(_user("lookup@example.org"))

    fetched = await store.users.get_by_email("lookup@example.org")
    assert fetched.id == user.id


async def test_user_get_by_email_unknown_raises_not_found(store):
    with pytest.raises(NotFoundError):
        await store.users.get_by_email("nobody@example.org")


async def test_user_create_duplicate_email_conflicts(store):
    await store.users.create(_user("taken@example.org"))

    with pytest.raises(ConflictError):
        await store.users.create(_user("taken@example.org"))


async def test_user_update_to_taken_email_conflicts(store):
    await store.users.create(_user("taken@example.org"))
    other = await store.users.create(_user("other@example.org"))

    with pytest.raises(ConflictError):
        await store.users.update(other.id, _user("taken@example.org"))

    unchanged = await store.users.get(other.id)
    assert unchanged.email == "other@example.org"


async def test_user_update_keeping_own_email_succeeds(store):
    user = await store.users.create(_user("mine@example.org"))

    renamed = _user("mine@example.org").model_copy(update={"first_name": "Janet"})
    updated = await store.users.update(user.id, renamed)

    assert updated.first_name == "Janet"
    assert updated.email == "mine@example.org"


async def test_user_email_is_reusable_after_delete(store):
    user = await store.users.create(_user("reused@example.org"))
    await store.users.delete(user.id)

    recreated = await store.users.create(_user("reused@example.org"))

    fetched = await store.users.get_by_email("reused@example.org")
    assert fetched.id == recreated.id


async def test_user_create_duplicate_email_differing_case_conflicts(store):
    await store.users.create(_user("taken@example.org"))

    with pytest.raises(ConflictError):
        await store.users.create(_user("Taken@example.org"))


async def test_user_update_changing_own_email_case_succeeds(store):
    user = await store.users.create(_user("mine@example.org"))

    updated = await store.users.update(user.id, _user("Mine@example.org"))

    assert updated.email == "Mine@example.org"


async def test_user_get_by_email_ignores_case(store):
    user = await store.users.create(_user("Lookup@example.org"))

    fetched = await store.users.get_by_email("lookup@EXAMPLE.org")

    assert fetched.id == user.id
    assert fetched.email == "Lookup@example.org"


async def test_api_key_rotate_issues_successor(store):
    user = await store.users.create(_user("api-key-rotate@example.org"))
    expires = _in_days(30)
    original = await store.api_keys.create(user.id, "rotating", models.RoleType.USER, expires)
    grace = _in_days(1)

    rotated = await store.api_keys.rotate(original.id, grace)

    assert rotated.key != original.key
    assert rotated.id != original.id
    assert rotated.user_id == user.id
    assert rotated.name == "rotating"
    assert rotated.role == original.role
    assert rotated.expires == expires
    assert (await store.api_keys.get(rotated.key)).id == rotated.id
    assert (await store.api_keys.get(original.key)).expires == grace


async def test_api_key_rotate_to_now_retires_old_key(store):
    user = await store.users.create(_user("api-key-rotate-now@example.org"))
    original = await store.api_keys.create(user.id, "leaked", models.RoleType.USER, _in_days(30))

    rotated = await store.api_keys.rotate(original.id, datetime.now(UTC))

    with pytest.raises(InvalidApiKeyError):
        await store.api_keys.get(original.key)

    assert (await store.api_keys.get(rotated.key)).id == rotated.id


async def test_api_key_rotate_rejects_extending_expiry(store):
    user = await store.users.create(_user("api-key-rotate-extend@example.org"))
    original = await store.api_keys.create(user.id, "extend", models.RoleType.USER, _in_days(30))

    with pytest.raises(InvalidExpirationError):
        await store.api_keys.rotate(original.id, _in_days(31))


async def test_api_key_rotate_expired_raises_not_found(store, monkeypatch):
    monkeypatch.setattr(_store, "_check_api_key_expiry", lambda expires: None)
    user = await store.users.create(_user("api-key-rotate-expired@example.org"))
    stale = await store.api_keys.create(user.id, "stale", models.RoleType.USER, _in_days(-1))

    with pytest.raises(NotFoundError):
        await store.api_keys.rotate(stale.id, _in_days(-2))


async def test_api_key_rotate_unknown_raises_not_found(store):
    with pytest.raises(NotFoundError):
        await store.api_keys.rotate(-999, _in_days(1))


async def test_role_highest_defaults_to_user(store):
    user = await store.users.create(_user("role-highest-default@example.org"))

    assert await store.roles.highest(user.id) == models.RoleType.USER


async def test_role_highest_is_greatest_granted(store):
    user = await store.users.create(_user("role-highest@example.org"))
    await store.roles.create(models.Role(user_id=user.id, type=models.RoleType.MANAGER))
    await store.roles.create(models.Role(user_id=user.id, type=models.RoleType.ADMIN))

    assert await store.roles.highest(user.id) == models.RoleType.ADMIN


async def test_api_key_create_with_held_role(store):
    user = await store.users.create(_user("api-key-role@example.org"))
    await store.roles.create(models.Role(user_id=user.id, type=models.RoleType.ADMIN))

    issued = await store.api_keys.create(user.id, "admin", models.RoleType.ADMIN, _in_days(30))

    assert issued.role == models.RoleType.ADMIN
    assert (await store.api_keys.get(issued.key)).role == models.RoleType.ADMIN


async def test_api_key_create_scoped_below_held_role(store):
    user = await store.users.create(_user("api-key-role-below@example.org"))
    await store.roles.create(models.Role(user_id=user.id, type=models.RoleType.ADMIN))

    issued = await store.api_keys.create(user.id, "mgr", models.RoleType.MANAGER, _in_days(30))

    assert (await store.api_keys.get(issued.key)).role == models.RoleType.MANAGER


async def test_api_key_create_rejects_role_above_users(store):
    user = await store.users.create(_user("api-key-role-above@example.org"))
    await store.roles.create(models.Role(user_id=user.id, type=models.RoleType.MANAGER))

    with pytest.raises(InsufficientRoleError):
        await store.api_keys.create(user.id, "escalate", models.RoleType.ADMIN, _in_days(30))


async def test_api_key_role_is_capped_when_user_loses_role(store):
    user = await store.users.create(_user("api-key-role-revoked@example.org"))
    role = await store.roles.create(models.Role(user_id=user.id, type=models.RoleType.ADMIN))
    issued = await store.api_keys.create(user.id, "admin", models.RoleType.ADMIN, _in_days(30))

    await store.roles.delete(role.id)

    assert (await store.api_keys.get(issued.key)).role == models.RoleType.USER


async def test_api_key_rotate_keeps_role(store):
    user = await store.users.create(_user("api-key-rotate-role@example.org"))
    await store.roles.create(models.Role(user_id=user.id, type=models.RoleType.MANAGER))
    original = await store.api_keys.create(
        user.id, "rotating", models.RoleType.MANAGER, _in_days(30)
    )

    rotated = await store.api_keys.rotate(original.id, _in_days(1))

    assert rotated.role == models.RoleType.MANAGER
