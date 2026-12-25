"""Fail closed on an unsafe disposable A1 service candidate configuration."""
from __future__ import annotations

import os
from pathlib import Path
import stat
import sys

KEYS = frozenset({"AURA_API_BEARER_TOKEN", "AURA_EVENT_STREAM_TOKEN"})
CORE_ENV = {
    "AURA_CORE_HOST": "127.0.0.1",
    "AURA_CORE_PORT": "18080",
    "AURA_STORAGE_MODE": "local",
    "AURA_RUNTIME": "ollama",
    "AURA_OLLAMA_BASE_URL": "http://127.0.0.1:11435",
    "AURA_OLLAMA_URL": "http://127.0.0.1:11435",
    "AURA_BACKEND_ENDPOINT": "http://127.0.0.1:11435",
    "AURA_BACKEND_TIMEOUT": "58",
    "AURA_CHAT_BUDGET_PROFILE": "a1-candidate",
    "AURA_BACKGROUND_THINKING_ENABLED": "0",
    "AURA_EVOLUTION_AUTO_ACTIVATE": "0",
    "AURA_EVOLUTION_SELF_PATCH_ENABLED": "0",
}
OLLAMA_ENV = {"OLLAMA_HOST": "127.0.0.1:11435", "OLLAMA_NO_CLOUD": "1",
              "OLLAMA_NUM_PARALLEL": "1", "OLLAMA_MAX_LOADED_MODELS": "1"}


def private(path: Path, *, directory: bool, mode: int) -> None:
    info = path.lstat()
    matches_type = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)
    if not matches_type or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != mode:
        raise ValueError(f"{path.name}: expected an owner-only candidate {'directory' if directory else 'file'}")
    if not directory and info.st_nlink != 1:
        raise ValueError(f"{path.name}: must not be a linked file")
    if path.resolve(strict=True) != path:
        raise ValueError(f"{path.name}: candidate path must not use a symbolic link")


def check(home: Path, kind: str, env: dict[str, str]) -> None:
    home = home.resolve(strict=True)
    root = home / ".local/share/aura-a1-candidate"
    private(root, directory=True, mode=0o700)
    if kind == "ollama":
        private(root / "models", directory=True, mode=0o700)
        required = {**OLLAMA_ENV, "OLLAMA_MODELS": str(root / "models")}
    elif kind == "core":
        private(root / "state", directory=True, mode=0o700)
        secret_dir = home / ".config/aura-a1-candidate"
        secrets = secret_dir / "core.env"
        private(secret_dir, directory=True, mode=0o700)
        private(secrets, directory=False, mode=0o600)
        fields = {}
        for line in secrets.read_text(encoding="ascii").splitlines():
            if not line or line.startswith("#"):
                continue
            key, equals, value = line.partition("=")
            if not equals or key not in KEYS or key in fields:
                raise ValueError("unexpected or repeated credential field")
            if not 32 <= len(value) <= 256 or not value.isalnum():
                raise ValueError("invalid candidate credential format")
            fields[key] = value
        if fields.keys() != KEYS or any(env.get(k) != v for k, v in fields.items()):
            raise ValueError("credential configuration incomplete")
        if len(set(fields.values())) != len(KEYS):
            raise ValueError("Core and event credentials must be distinct")
        db = root / "state/episodic-memory.sqlite3"
        if db.exists() or db.is_symlink():
            private(db, directory=False, mode=0o600)
        required = {**CORE_ENV, "AURA_DATA_DIR": str(root / "state"), "AURA_MEMORY_DB": str(db)}
    else:
        raise ValueError("unknown candidate role")
    if any(env.get(key) != value for key, value in required.items()):
        raise ValueError("candidate runtime must stay isolated on its configured loopback and state paths")


if __name__ == "__main__":
    try:
        if len(sys.argv) != 2:
            raise ValueError("expected one candidate role")
        check(Path.home(), sys.argv[1], dict(os.environ))
    except (OSError, UnicodeError, ValueError) as exc:
        # Filesystem details and credential values stay out of service logs.
        print("AURA A1 candidate preflight refused unsafe or incomplete configuration.", file=sys.stderr)
        raise SystemExit(78) from None
