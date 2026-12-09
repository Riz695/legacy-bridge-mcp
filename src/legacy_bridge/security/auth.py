"""Bearer API-key authentication for the HTTP transport.

Only SHA-256 hashes of keys are stored in configuration, so a leaked config
file does not leak working credentials. Lookup compares hashes in constant
time. Each key maps to a ``Principal`` (a name plus a role).
"""

from __future__ import annotations

import hashlib
import hmac
import secrets

from legacy_bridge.protocol.session import Principal


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def generate_key(prefix: str = "lb") -> str:
    return f"{prefix}_{secrets.token_urlsafe(32)}"


class ApiKeyAuthenticator:
    def __init__(self, hashed_keys: dict[str, Principal]) -> None:
        self._keys = dict(hashed_keys)

    def authenticate(self, authorization: str | None) -> Principal | None:
        if not authorization:
            return None
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            return None
        candidate = hash_key(token.strip())
        found: Principal | None = None
        for stored, principal in self._keys.items():
            # Check every key so timing does not reveal which prefix matched.
            if hmac.compare_digest(stored, candidate):
                found = principal
        return found
