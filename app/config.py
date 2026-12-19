"""Settings loading: settings.yaml if present, otherwise the shipped example."""
import os
import secrets
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
DATA_DIR.mkdir(exist_ok=True)


def _load_settings() -> dict:
    for name in ("settings.yaml", "settings.example.yaml"):
        path = ROOT / name
        if path.exists():
            return yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return {}


SETTINGS = _load_settings()
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{DATA_DIR / 'helpdesk.db'}")


def secret_key() -> str:
    """Session signing key: env var if set, else a key generated once and kept in data/."""
    from_env = os.getenv("SECRET_KEY")
    if from_env:
        return from_env
    key_file = DATA_DIR / ".secret_key"
    if not key_file.exists():
        key_file.write_text(secrets.token_hex(32))
    return key_file.read_text().strip()
