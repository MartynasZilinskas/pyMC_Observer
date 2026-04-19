"""LetsMesh MQTT password JWT."""

from __future__ import annotations

from pymc_core.protocol import LocalIdentity

from pymc_observer.letsmesh_jwt import build_mqtt_password_jwt


def test_jwt_three_parts_and_verifiable_payload():
    identity = LocalIdentity()
    token = build_mqtt_password_jwt(identity, "mqtt-us-v1.letsmesh.net", ttl_sec=120.0)
    parts = token.split(".")
    assert len(parts) == 3
    # MeshCore auth tokens use hex-encoded Ed25519 signature (64 bytes), not base64url
    assert len(parts[2]) == 128
    import base64
    import json

    pad = "=" * (-len(parts[1]) % 4)
    payload = json.loads(base64.urlsafe_b64decode(parts[1] + pad).decode())
    assert payload["publicKey"] == identity.get_public_key().hex().upper()
    assert payload["aud"] == "mqtt-us-v1.letsmesh.net"


def test_jwt_optional_owner_and_email_claims():
    identity = LocalIdentity()
    owner_pk = ("ab" * 32).upper()
    token = build_mqtt_password_jwt(
        identity,
        "mqtt-eu-v1.letsmesh.net",
        ttl_sec=120.0,
        owner=owner_pk.lower(),
        email="Observer <ops@example.com>",
    )
    import base64
    import json

    parts = token.split(".")
    pad = "=" * (-len(parts[1]) % 4)
    payload = json.loads(base64.urlsafe_b64decode(parts[1] + pad).decode())
    assert payload["owner"] == owner_pk
    assert payload["email"] == "Observer <ops@example.com>"
