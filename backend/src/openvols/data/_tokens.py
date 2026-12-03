"""Opaque session token generation and hashing, shared by every Store backend."""

import hashlib
import secrets

__all__ = ("API_KEY_PREFIX_LENGTH", "generate", "generate_api_key", "hashed")

# How much of an API key is kept in plaintext so people can tell keys apart:
# "ov_" plus five random characters.
API_KEY_PREFIX_LENGTH = 8


def generate() -> str:
    """A 256-bit URL-safe token, suitable for a cookie value."""

    return secrets.token_urlsafe(32)


def generate_api_key() -> str:
    """
    A 256-bit URL-safe token with an "ov_" marker.

    The marker lets secret scanners and people recognize a leaked key as an
    OpenVols credential.
    """

    return "ov_" + generate()


def hashed(token: str) -> str:
    """
    The stored form of a token.

    Plain SHA-256 rather than a password KDF: the input is 256 bits of CSPRNG
    output, so there's no low-entropy guess space for a slow hash to protect.
    """

    return hashlib.sha256(token.encode()).hexdigest()
