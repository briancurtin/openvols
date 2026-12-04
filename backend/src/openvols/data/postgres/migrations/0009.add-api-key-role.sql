-- Every API key carries a role: the most it can do, chosen when it's minted
-- and never above its user's own role. Values are models.RoleType, stored as
-- in roles.type.
--
-- Existing keys get USER (0), the least privilege, rather than whatever
-- their user holds: nobody asked for them to be elevated. The default only
-- exists to backfill them and is dropped right after, so every new key has
-- to state its role.

ALTER TABLE api_keys ADD COLUMN role SMALLINT NOT NULL DEFAULT 0;
ALTER TABLE api_keys ALTER COLUMN role DROP DEFAULT;
