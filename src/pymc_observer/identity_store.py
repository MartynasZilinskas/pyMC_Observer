"""Persist and load the observer :class:`pymc_core.protocol.LocalIdentity` signing material."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from pymc_core.protocol import LocalIdentity

from pymc_observer.config import AppConfig, ConfigError


def default_identity_path() -> Path:
    """Default identity file path (XDG state on Unix; ``LOCALAPPDATA`` on Windows)."""
    if sys.platform == "win32":
        local = os.environ.get("LOCALAPPDATA", "").strip()
        if local:
            return Path(local) / "pymc-observer" / "identity"
        return Path.home() / "AppData" / "Local" / "pymc-observer" / "identity"
    xdg = os.environ.get("XDG_STATE_HOME", "").strip()
    root = Path(xdg).expanduser() if xdg else Path.home() / ".local" / "state"
    return root / "pymc-observer" / "identity"


def resolve_identity_path(app: AppConfig) -> Path:
    """Resolve identity file path: ``MC_OBSERVER_IDENTITY``, then ``node.identityPath``, then default."""
    env = os.environ.get("MC_OBSERVER_IDENTITY", "").strip()
    if env:
        return Path(env).expanduser()
    if app.node.identity_path:
        p = Path(app.node.identity_path).expanduser()
        if not p.is_absolute():
            p = Path.cwd() / p
        return p
    return default_identity_path()


def load_or_create_local_identity(path: Path) -> LocalIdentity:
    """Load signing material from ``path`` or create a new key and write it (mode ``0o600`` on POSIX)."""
    path = path.expanduser()
    if path.exists():
        data = path.read_bytes()
        if len(data) not in (32, 64):
            raise ConfigError(
                f"identity file {path} must contain 32 or 64 bytes "
                f"(Ed25519 seed or MeshCore firmware expanded key), got {len(data)}"
            )
        return LocalIdentity(seed=data)

    identity = LocalIdentity()
    seed = identity.get_signing_key_bytes()
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    path.write_bytes(seed)
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return identity
