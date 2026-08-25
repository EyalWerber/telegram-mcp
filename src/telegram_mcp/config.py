"""Where the server's settings come from, and what happens when they don't.

Every failure here names the key that is wrong and the file it belongs in,
because the person reading the message is looking at a chat transcript, not a
stack trace. No secret value is ever quoted back.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

SERVER_ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = SERVER_ROOT / ".env"


class ConfigError(RuntimeError):
    """A setting is missing or unusable."""


@dataclass(frozen=True)
class Config:
    api_id: int
    api_hash: str
    chat_id: int
    session_path: Path
    image_dir: Path


def _required(env: Mapping[str, str], key: str) -> str:
    value = (env.get(key) or "").strip()
    if not value:
        raise ConfigError(f"{key} is missing from {ENV_FILE}. Copy .env.example and fill it in.")
    return value


def _whole_number(env: Mapping[str, str], key: str) -> int:
    raw = _required(env, key)
    try:
        return int(raw)
    except ValueError:
        raise ConfigError(f"{key} in {ENV_FILE} must be a whole number.") from None


def load_config(env: Mapping[str, str] | None = None, root: Path | None = None) -> Config:
    """Build a Config from a mapping, or from the process environment plus .env."""
    if env is None:
        from dotenv import load_dotenv

        load_dotenv(ENV_FILE)
        env = os.environ
    base = root or SERVER_ROOT
    image_dir = (env.get("TELEGRAM_IMAGE_DIR") or "").strip()
    return Config(
        api_id=_whole_number(env, "TELEGRAM_API_ID"),
        api_hash=_required(env, "TELEGRAM_API_HASH"),
        chat_id=_whole_number(env, "TELEGRAM_CHAT_ID"),
        session_path=base / "session" / "telegram.session",
        # Anchored to the server directory, never to the process working
        # directory: one user-scope server runs from whichever project Claude
        # Code launched in. `/` leaves an absolute operand untouched, so an
        # absolute TELEGRAM_IMAGE_DIR still means exactly what it says.
        image_dir=(base / image_dir) if image_dir else base / "images",
    )
