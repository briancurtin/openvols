-- API keys, an alternative to cookie sessions for non-browser clients such
-- as migrations from other platforms and opportunity mirroring.
--
-- As with sessions, only the SHA-256 hash of a key is stored, so a dump of
-- this table hands out no working keys. `prefix` keeps the first few
-- characters of the plaintext so a UI can tell keys apart without the
-- secret; it gives away a handful of the 256 random bits, which doesn't
-- meaningfully weaken the key. The FK cascades for the same reason the
-- sessions FK does: a key has no meaning without its user.

CREATE TABLE IF NOT EXISTS api_keys (
    id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    created TIMESTAMPTZ,
    updated TIMESTAMPTZ,
    user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    prefix TEXT NOT NULL,
    key_hash TEXT NOT NULL UNIQUE,
    expires TIMESTAMPTZ NOT NULL
);

CREATE OR REPLACE TRIGGER _api_keys_created_at
    BEFORE INSERT ON api_keys
    FOR EACH ROW
EXECUTE PROCEDURE set_created_at_timestamp();

CREATE OR REPLACE TRIGGER _api_keys_updated_at
    BEFORE UPDATE ON api_keys
    FOR EACH ROW
EXECUTE PROCEDURE update_updated_at_timestamp();

CREATE INDEX api_keys_user_id_idx ON api_keys (user_id);
