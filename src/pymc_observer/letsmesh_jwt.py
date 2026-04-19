"""MeshCore-compatible MQTT auth token (matches meshcore-decoder ``createAuthToken`` layout)."""

from __future__ import annotations

import base64
import json
import time

from pymc_core.protocol import LocalIdentity


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def build_meshcore_mqtt_auth_token(
    identity: LocalIdentity,
    audience: str,
    *,
    ttl_sec: float = 3600.0,
) -> str:
    """Return a JWT-shaped token LetsMesh brokers accept.

    Format matches `meshcore-decoder` / `src/utils/auth-token.ts`:

    - Header ``alg``: ``Ed25519`` (not ``EdDSA``).
    - Payload uses ``publicKey`` (uppercase hex), ``iat``, ``exp``, optional ``aud``.
    - Third segment is the Ed25519 signature as **hex** (128 chars), not base64url.

    The signed bytes are UTF-8 ``f\"{header_b64url}.{payload_b64url}\"`` (same as MeshCore tools).
    """
    pub_hex = identity.get_public_key().hex().upper()
    now = int(time.time())
    exp = now + max(1, int(ttl_sec))
    header = {"alg": "Ed25519", "typ": "JWT"}
    payload = {
        "publicKey": pub_hex,
        "iat": now,
        "exp": exp,
        "aud": audience,
    }
    h = _b64url(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    p = _b64url(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{h}.{p}".encode("utf-8")
    sig = identity.sign(signing_input)
    sig_hex = sig.hex()
    return f"{h}.{p}.{sig_hex}"


# Backwards-compatible name used by tests / imports
def build_mqtt_password_jwt(
    identity: LocalIdentity,
    audience: str,
    *,
    ttl_sec: float = 3600.0,
) -> str:
    return build_meshcore_mqtt_auth_token(identity, audience, ttl_sec=ttl_sec)
