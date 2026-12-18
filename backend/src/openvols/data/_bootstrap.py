"""Seeds the first super admin, who can then grant every other role through the API."""

from openvols import models
from openvols.data import _store

__all__ = ("bootstrap_super_admin",)


async def bootstrap_super_admin(store: _store.Store, email: str) -> models.StoredUser:
    """
    Make sure a user with `email` exists and is a super admin.

    Granting a role requires a super admin, so without this nobody could ever
    grant the first one. Runs at every startup and is idempotent: an existing
    user keeps their details, and a role is only granted if it isn't already
    held. A new user gets placeholder names, which they can change on their
    profile after signing in.

    Works against the Store protocol rather than a migration or CLI so it
    serves the in-memory store too, which nothing outside the process can reach.
    """
    try:
        user = await store.users.get_by_email(email)
    except _store.NotFoundError:
        user = await store.users.create(
            models.User(
                first_name="OpenVols",
                last_name="Admin",
                email=email,
                email_reminders=True,
                phone_reminders=False,
            )
        )

    if not (await store.roles.highest(user.id)).includes(models.RoleType.SUPER_ADMIN):
        await store.roles.create(models.Role(user_id=user.id, type=models.RoleType.SUPER_ADMIN))

    return user
