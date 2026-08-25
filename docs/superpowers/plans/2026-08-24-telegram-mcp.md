# telegram-mcp Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An MCP server that hands Claude the newest image from one Telegram group, either on demand or by waiting for the next one.

**Architecture:** A Telethon user-account client (a bot cannot read its own posts) wrapped in an MCPServer (mcp 2.x) exposing two async tools. Configuration and credentials come from a server-local `.env`; the login that creates the session is a separate terminal script the server never invokes. Both tools are stateless — nothing is persisted between calls.

**Tech Stack:** Python ≥3.10, `mcp[cli]>=2.0` (MCPServer), `telethon>=1.36`, `pillow>=10`, `python-dotenv>=1.0`, `pytest>=8`.

**Spec:** `docs/superpowers/specs/2026-08-24-telegram-mcp-design.md`

## Global Constraints

- Package lives at `mcp-tools/telegram-mcp/`, `src/` layout, package name `telegram_mcp`.
- Follow `mcp-tools/git-mcp` conventions: `setuptools>=70` build backend, `[tool.setuptools.packages.find] where = ["src"]`, `pythonpath = ["src"]` and `testpaths = ["tests"]` under `[tool.pytest.ini_options]`.
- Console scripts: `telegram-mcp = telegram_mcp.server:main`, `telegram-mcp-login = telegram_mcp.login:main`.
- Secrets live only in the server-local `.env`. No token, api hash, phone number, or session string may appear in source, docs, tests, log lines, or error messages.
- The test suite makes no network calls and requires no Telegram account. Telethon is imported, never dialled.
- Image cap: long edge ≤ **1568** px, JPEG.
- `timeout_seconds` clamped to **1–240** (the ceiling stays under `MCP_TOOL_TIMEOUT`'s 300 s default).
- Photo search window: **200** messages.
- Every user-visible failure is returned as plain actionable text, never a raised traceback.
- The spec's file list gains one module not named there: `config.py`. Configuration parsing is its own responsibility and belongs neither in the tool layer nor in the Telegram client.

---

### Task 1: Project skeleton and configuration

**Files:**
- Create: `pyproject.toml`
- Create: `.gitignore`
- Create: `.env.example`
- Create: `src/telegram_mcp/__init__.py`
- Create: `src/telegram_mcp/config.py`
- Test: `tests/test_config.py`

**Interfaces:**
- Consumes: nothing.
- Produces:
  - `telegram_mcp.config.Config` — frozen dataclass with fields `api_id: int`, `api_hash: str`, `chat_id: int`, `session_path: pathlib.Path`, `image_dir: pathlib.Path`.
  - `telegram_mcp.config.ConfigError(RuntimeError)`.
  - `telegram_mcp.config.load_config(env: Mapping[str, str] | None = None, root: Path | None = None) -> Config` — reads from the mapping if given, otherwise from `os.environ` after loading the server-local `.env`.
  - `telegram_mcp.config.SERVER_ROOT: Path` — the `telegram-mcp/` directory.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_config.py
"""Configuration parsing: every failure names the key and the file."""
from pathlib import Path

import pytest

from telegram_mcp.config import Config, ConfigError, load_config

GOOD = {
    "TELEGRAM_API_ID": "1234567",
    "TELEGRAM_API_HASH": "0123456789abcdef0123456789abcdef",
    "TELEGRAM_CHAT_ID": "-1001234567890",
}


def test_reads_all_three_required_values(tmp_path):
    cfg = load_config(GOOD, root=tmp_path)
    assert isinstance(cfg, Config)
    assert cfg.api_id == 1234567
    assert cfg.api_hash == "0123456789abcdef0123456789abcdef"
    assert cfg.chat_id == -1001234567890


def test_session_and_image_paths_default_under_the_server_root(tmp_path):
    cfg = load_config(GOOD, root=tmp_path)
    assert cfg.session_path == tmp_path / "session" / "telegram.session"
    assert cfg.image_dir == tmp_path / "images"


def test_image_dir_can_be_overridden(tmp_path):
    env = {**GOOD, "TELEGRAM_IMAGE_DIR": str(tmp_path / "elsewhere")}
    assert load_config(env, root=tmp_path).image_dir == tmp_path / "elsewhere"


@pytest.mark.parametrize("missing", sorted(GOOD))
def test_a_missing_key_is_named_along_with_the_file(tmp_path, missing):
    env = {k: v for k, v in GOOD.items() if k != missing}
    with pytest.raises(ConfigError) as exc:
        load_config(env, root=tmp_path)
    assert missing in str(exc.value)
    assert ".env" in str(exc.value)


@pytest.mark.parametrize("key", ["TELEGRAM_API_ID", "TELEGRAM_CHAT_ID"])
def test_a_non_numeric_id_is_named(tmp_path, key):
    with pytest.raises(ConfigError) as exc:
        load_config({**GOOD, key: "not-a-number"}, root=tmp_path)
    assert key in str(exc.value)
    assert "whole number" in str(exc.value)


def test_the_error_never_leaks_the_hash(tmp_path):
    env = {k: v for k, v in GOOD.items() if k != "TELEGRAM_CHAT_ID"}
    with pytest.raises(ConfigError) as exc:
        load_config(env, root=tmp_path)
    assert GOOD["TELEGRAM_API_HASH"] not in str(exc.value)


def test_server_root_is_the_package_grandparent():
    from telegram_mcp import config

    assert config.SERVER_ROOT.name == "telegram-mcp"
    assert (config.SERVER_ROOT / "src" / "telegram_mcp" / "config.py").exists()
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python -m pytest tests/test_config.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'telegram_mcp'`

- [ ] **Step 3: Write the packaging files**

```toml
# pyproject.toml
[build-system]
requires = ["setuptools>=70"]
build-backend = "setuptools.build_meta"

[project]
name = "telegram-mcp"
version = "0.1.0"
description = "Read images out of one Telegram group, as an MCP server."
requires-python = ">=3.10"
dependencies = [
    "mcp[cli]>=2.0",
    "telethon>=1.36",
    "pillow>=10",
    "python-dotenv>=1.0",
]

[project.optional-dependencies]
dev = ["pytest>=8.0"]

[project.scripts]
telegram-mcp = "telegram_mcp.server:main"
telegram-mcp-login = "telegram_mcp.login:main"

[tool.setuptools.packages.find]
where = ["src"]

[tool.pytest.ini_options]
pythonpath = ["src", "."]
testpaths = ["tests"]
```

```gitignore
# .gitignore
.env
session/
images/
.venv/
__pycache__/
*.egg-info/
```

```bash
# .env.example
TELEGRAM_API_ID=
TELEGRAM_API_HASH=
TELEGRAM_CHAT_ID=
# Optional. Defaults to images/ beside this file.
TELEGRAM_IMAGE_DIR=
```

- [ ] **Step 4: Write the config module**

```python
# src/telegram_mcp/__init__.py
"""telegram-mcp — hand Claude the newest image from one Telegram group."""
```

```python
# src/telegram_mcp/config.py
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
        image_dir=Path(image_dir) if image_dir else base / "images",
    )
```

- [ ] **Step 5: Run the tests to verify they pass**

Run: `python -m pytest tests/test_config.py -v`
Expected: PASS, 10 tests (the two parametrized cases expand to 3 and 2).

- [ ] **Step 6: Commit**

```bash
git init
git add pyproject.toml .gitignore .env.example src/telegram_mcp/__init__.py src/telegram_mcp/config.py tests/test_config.py
git commit -m "feat: project skeleton and configuration loading"
```

---

### Task 2: Image handling

**Files:**
- Create: `src/telegram_mcp/images.py`
- Test: `tests/test_images.py`

**Interfaces:**
- Consumes: nothing from earlier tasks.
- Produces:
  - `telegram_mcp.images.MAX_EDGE: int` — 1568.
  - `telegram_mcp.images.downscale(data: bytes, max_edge: int = MAX_EDGE) -> bytes` — returns JPEG bytes.
  - `telegram_mcp.images.save_original(data: bytes, image_dir: Path, message_id: int, suffix: str = ".jpg") -> Path` — writes `<message_id><suffix>`, creating the directory, and returns the absolute path.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_images.py
"""Downscaling and keeping the original."""
import io

from PIL import Image

from telegram_mcp.images import MAX_EDGE, downscale, save_original


def _png(width: int, height: int) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), "navy").save(buf, format="PNG")
    return buf.getvalue()


def _size(data: bytes) -> tuple[int, int]:
    return Image.open(io.BytesIO(data)).size


def test_an_oversized_image_is_capped_on_its_long_edge():
    assert _size(downscale(_png(2360, 1640))) == (MAX_EDGE, 1090)


def test_a_tall_image_is_capped_on_its_height():
    assert _size(downscale(_png(1000, 3000))) == (522, MAX_EDGE)


def test_a_small_image_is_left_at_its_own_size():
    assert _size(downscale(_png(800, 600))) == (800, 600)


def test_the_result_is_always_jpeg():
    assert Image.open(io.BytesIO(downscale(_png(800, 600)))).format == "JPEG"


def test_an_image_with_alpha_survives_the_jpeg_conversion():
    buf = io.BytesIO()
    Image.new("RGBA", (900, 700), (10, 20, 30, 128)).save(buf, format="PNG")
    assert _size(downscale(buf.getvalue())) == (900, 700)


def test_the_original_is_written_untouched(tmp_path):
    raw = _png(2360, 1640)
    path = save_original(raw, tmp_path / "images", 4321)
    assert path == (tmp_path / "images" / "4321.jpg").resolve()
    assert path.read_bytes() == raw


def test_the_image_directory_is_created_on_demand(tmp_path):
    save_original(_png(10, 10), tmp_path / "deep" / "nested", 1)
    assert (tmp_path / "deep" / "nested").is_dir()
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python -m pytest tests/test_images.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'telegram_mcp.images'`

- [ ] **Step 3: Write the module**

```python
# src/telegram_mcp/images.py
"""Turning a downloaded photo into something worth sending to a model.

Anything longer than MAX_EDGE on its long side is scaled down before Claude
sees it anyway, so sending more pixels only costs tokens. The untouched bytes
are kept on disk for the times the fine print matters.
"""

from __future__ import annotations

import io
from pathlib import Path

from PIL import Image

MAX_EDGE = 1568
JPEG_QUALITY = 85


def downscale(data: bytes, max_edge: int = MAX_EDGE) -> bytes:
    """Return `data` as JPEG, with its long edge no greater than `max_edge`."""
    image = Image.open(io.BytesIO(data))
    if image.mode != "RGB":
        image = image.convert("RGB")
    if max(image.size) > max_edge:
        image.thumbnail((max_edge, max_edge), Image.LANCZOS)
    out = io.BytesIO()
    image.save(out, format="JPEG", quality=JPEG_QUALITY)
    return out.getvalue()


def save_original(data: bytes, image_dir: Path, message_id: int, suffix: str = ".jpg") -> Path:
    """Write the untouched bytes to `<image_dir>/<message_id><suffix>`."""
    image_dir = Path(image_dir)
    image_dir.mkdir(parents=True, exist_ok=True)
    path = (image_dir / f"{message_id}{suffix}").resolve()
    path.write_bytes(data)
    return path
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `python -m pytest tests/test_images.py -v`
Expected: PASS, 7 tests.

Note on the expected sizes: the two short-edge numbers above (1090 and 522) are hand-computed and may not match what Pillow actually produces — `Image.thumbnail`'s rounding is its own. Run the tests, read the real numbers, and correct **either or both** short-edge assertions to what Pillow returns. The behaviour under test is "long edge is capped at MAX_EDGE, aspect ratio preserved"; that is what must not be weakened. Never relax an assertion to make a test pass, and never change the cap.

- [ ] **Step 5: Commit**

```bash
git add src/telegram_mcp/images.py tests/test_images.py
git commit -m "feat: downscale images to the model's cap and keep the original"
```

---

### Task 3: Fetching the latest photo

**Files:**
- Create: `src/telegram_mcp/client.py`
- Create: `tests/fakes.py`
- Test: `tests/test_client_latest.py`

**Interfaces:**
- Consumes: `telegram_mcp.config.Config`.
- Produces:
  - `telegram_mcp.client.TelegramError(RuntimeError)`.
  - `telegram_mcp.client.SEARCH_WINDOW: int` — 200.
  - `telegram_mcp.client.NO_SESSION: str` — the exact sentence shown when the session is missing or dead.
  - `telegram_mcp.client.ensure_session(session_path: Path) -> None` — raises `TelegramError(NO_SESSION)` if the file is absent.
  - `telegram_mcp.client.latest_photo(client, chat_id: int, window: int = SEARCH_WINDOW) -> object | None` — async; newest message carrying a photo, or `None`.
  - `telegram_mcp.client.download(client, message) -> bytes` — async.
  - `tests.fakes.FakeMessage`, `tests.fakes.FakeClient` — the shared test doubles used by Tasks 3–5.

- [ ] **Step 1: Write the fakes and the failing tests**

```python
# tests/fakes.py
"""Test doubles standing in for Telethon. No network, no account."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone


class FakeMessage:
    def __init__(self, message_id: int, *, photo: bool = True, caption: str = "", sender: str = "Send To TG"):
        self.id = message_id
        self.photo = object() if photo else None
        self.message = caption
        self.date = datetime(2026, 8, 24, 13, 29, tzinfo=timezone.utc)
        self._sender = sender

    async def get_sender(self):
        return type("Sender", (), {"first_name": self._sender, "username": None})()


class FakeClient:
    """Implements only what client.py actually calls."""

    def __init__(self, messages=(), payload: bytes = b"jpeg-bytes"):
        self.messages = list(messages)
        self.payload = payload
        self.handlers = []
        self.iter_calls = []

    def iter_messages(self, chat_id, limit=None):
        self.iter_calls.append((chat_id, limit))
        ordered = sorted(self.messages, key=lambda m: m.id, reverse=True)[: limit or len(self.messages)]

        async def _gen():
            for message in ordered:
                yield message

        return _gen()

    def on(self, _event):
        def register(func):
            self.handlers.append(func)
            return func

        return register

    def remove_event_handler(self, func):
        self.handlers = [h for h in self.handlers if h is not func]

    async def download_media(self, message, file):
        return self.payload

    async def deliver(self, message):
        """Push a message to every registered handler, as Telethon would."""
        event = type("Event", (), {"message": message})()
        await asyncio.gather(*(h(event) for h in list(self.handlers)))
```

```python
# tests/test_client_latest.py
"""Finding the newest photo, and failing readably when there isn't one."""
import asyncio

import pytest

from telegram_mcp.client import NO_SESSION, SEARCH_WINDOW, TelegramError, download, ensure_session, latest_photo
from tests.fakes import FakeClient, FakeMessage

CHAT = -1001234567890


def test_a_missing_session_names_the_login_command(tmp_path):
    with pytest.raises(TelegramError) as exc:
        ensure_session(tmp_path / "session" / "telegram.session")
    assert "telegram-mcp-login" in str(exc.value)
    assert str(exc.value) == NO_SESSION


def test_an_existing_session_passes(tmp_path):
    path = tmp_path / "telegram.session"
    path.write_bytes(b"")
    ensure_session(path)  # must not raise


def test_the_newest_photo_wins():
    client = FakeClient([FakeMessage(10), FakeMessage(12), FakeMessage(11)])
    assert asyncio.run(latest_photo(client, CHAT)).id == 12


def test_text_messages_are_skipped():
    client = FakeClient([FakeMessage(20, photo=False), FakeMessage(19)])
    assert asyncio.run(latest_photo(client, CHAT)).id == 19


def test_no_photo_in_the_window_returns_none():
    client = FakeClient([FakeMessage(5, photo=False)])
    assert asyncio.run(latest_photo(client, CHAT)) is None


def test_the_search_is_bounded_to_the_window():
    client = FakeClient([FakeMessage(1)])
    asyncio.run(latest_photo(client, CHAT))
    assert client.iter_calls == [(CHAT, SEARCH_WINDOW)]


def test_download_returns_the_raw_bytes():
    client = FakeClient([FakeMessage(1)], payload=b"png-bytes")
    assert asyncio.run(download(client, FakeMessage(1))) == b"png-bytes"
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python -m pytest tests/test_client_latest.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'telegram_mcp.client'`

- [ ] **Step 3: Write the module**

```python
# src/telegram_mcp/client.py
"""Talking to Telegram as a user account.

A bot cannot read messages it sent itself, and every image here was posted by
a bot, so this is MTProto with the user's own session — nothing else can see
those photos.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from telethon import TelegramClient

from telegram_mcp.config import Config

SEARCH_WINDOW = 200

NO_SESSION = (
    "No valid Telegram session. Run `telegram-mcp-login` in a terminal on this "
    "machine to sign in; the MCP server cannot ask for a phone code itself."
)


class TelegramError(RuntimeError):
    """Something Telegram-shaped went wrong, phrased for a human."""


def ensure_session(session_path: Path) -> None:
    """Refuse to start a client that would sit at a login prompt no one can answer."""
    if not Path(session_path).exists():
        raise TelegramError(NO_SESSION)


async def latest_photo(client, chat_id: int, window: int = SEARCH_WINDOW):
    """Newest message in `chat_id` carrying a photo, or None within `window`."""
    async for message in client.iter_messages(chat_id, limit=window):
        if getattr(message, "photo", None) is not None:
            return message
    return None


async def download(client, message) -> bytes:
    """The photo's bytes, straight from Telegram, unmodified."""
    return await client.download_media(message, bytes)


@asynccontextmanager
async def connected(config: Config):
    """Yield a signed-in client, or raise TelegramError with something actionable."""
    ensure_session(config.session_path)
    client = TelegramClient(str(config.session_path), config.api_id, config.api_hash)
    await client.connect()
    try:
        if not await client.is_user_authorized():
            raise TelegramError(NO_SESSION)
        yield client
    finally:
        await client.disconnect()
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `python -m pytest tests/test_client_latest.py -v`
Expected: PASS, 7 tests.

- [ ] **Step 5: Commit**

```bash
git add src/telegram_mcp/client.py tests/fakes.py tests/test_client_latest.py
git commit -m "feat: fetch the newest photo from the configured group"
```

---

### Task 4: Waiting for the next photo

**Files:**
- Modify: `src/telegram_mcp/client.py`
- Test: `tests/test_client_wait.py`

**Interfaces:**
- Consumes: `FakeClient.deliver`, `latest_photo`, `SEARCH_WINDOW` from Task 3.
- Produces:
  - `telegram_mcp.client.baseline_id(client, chat_id: int) -> int` — async; the newest message id right now, or `0` for an empty chat.
  - `telegram_mcp.client.next_photo(client, chat_id: int, after_id: int, timeout_seconds: float) -> object | None` — async; the first photo with `id > after_id`, or `None` on timeout.

No state is written anywhere. `after_id` is captured by the caller at the start of the one call and lives only in that call's frame — see the spec's "No shared state".

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_client_wait.py
"""Waiting for the next photo, without any state that outlives the call."""
import asyncio

from telegram_mcp.client import baseline_id, next_photo
from tests.fakes import FakeClient, FakeMessage

CHAT = -1001234567890


def test_baseline_is_the_newest_message_id():
    client = FakeClient([FakeMessage(7), FakeMessage(9, photo=False)])
    assert asyncio.run(baseline_id(client, CHAT)) == 9


def test_baseline_of_an_empty_chat_is_zero():
    assert asyncio.run(baseline_id(FakeClient([]), CHAT)) == 0


def test_a_photo_posted_after_the_call_began_is_returned():
    client = FakeClient([FakeMessage(30)])

    async def scenario():
        waiting = asyncio.create_task(next_photo(client, CHAT, after_id=30, timeout_seconds=5))
        await asyncio.sleep(0)
        await client.deliver(FakeMessage(31))
        return await waiting

    assert asyncio.run(scenario()).id == 31


def test_an_older_message_does_not_satisfy_the_wait():
    client = FakeClient([FakeMessage(30)])

    async def scenario():
        waiting = asyncio.create_task(next_photo(client, CHAT, after_id=30, timeout_seconds=0.2))
        await asyncio.sleep(0)
        await client.deliver(FakeMessage(29))
        return await waiting

    assert asyncio.run(scenario()) is None


def test_a_text_message_does_not_satisfy_the_wait():
    client = FakeClient([FakeMessage(30)])

    async def scenario():
        waiting = asyncio.create_task(next_photo(client, CHAT, after_id=30, timeout_seconds=0.2))
        await asyncio.sleep(0)
        await client.deliver(FakeMessage(31, photo=False))
        return await waiting

    assert asyncio.run(scenario()) is None


def test_a_timeout_returns_none_rather_than_raising():
    assert asyncio.run(next_photo(FakeClient([]), CHAT, after_id=0, timeout_seconds=0.1)) is None


def test_the_handler_is_removed_afterwards():
    client = FakeClient([])
    asyncio.run(next_photo(client, CHAT, after_id=0, timeout_seconds=0.1))
    assert client.handlers == []
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python -m pytest tests/test_client_wait.py -v`
Expected: FAIL — `ImportError: cannot import name 'baseline_id' from 'telegram_mcp.client'`

- [ ] **Step 3: Add the two functions to `client.py`**

Append to `src/telegram_mcp/client.py`, and add `import asyncio` and `from telethon import events` to its imports:

```python
async def baseline_id(client, chat_id: int) -> int:
    """The newest message id in the chat right now — the line a wait starts from."""
    async for message in client.iter_messages(chat_id, limit=1):
        return message.id
    return 0


async def next_photo(client, chat_id: int, after_id: int, timeout_seconds: float):
    """First photo newer than `after_id`, or None if `timeout_seconds` elapses.

    The baseline is an argument, not a stored value: two sessions waiting at the
    same time both get the next screenshot, and neither can consume the other's.
    """
    loop = asyncio.get_running_loop()
    arrived: asyncio.Future = loop.create_future()

    @client.on(events.NewMessage(chats=chat_id))
    async def _on_message(event):  # pragma: no cover - exercised through deliver()
        message = event.message
        if arrived.done():
            return
        if message.id > after_id and getattr(message, "photo", None) is not None:
            arrived.set_result(message)

    try:
        return await asyncio.wait_for(arrived, timeout=timeout_seconds)
    except asyncio.TimeoutError:
        return None
    finally:
        client.remove_event_handler(_on_message)
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `python -m pytest tests/test_client_wait.py -v`
Expected: PASS, 7 tests.

If `test_the_handler_is_removed_afterwards` fails, the `finally` block is missing — a leaked handler would fire into a dead future on the next call.

- [ ] **Step 5: Run the whole suite**

Run: `python -m pytest -v`
Expected: PASS, 31 tests.

- [ ] **Step 6: Commit**

```bash
git add src/telegram_mcp/client.py tests/test_client_wait.py
git commit -m "feat: wait for the next photo without persisting a marker"
```

---

### Task 5: The MCP tool layer

**Files:**
- Create: `src/telegram_mcp/server.py`
- Test: `tests/test_server.py`

**Interfaces:**
- Consumes: `config.load_config`, `config.ConfigError`, `client.connected`, `client.latest_photo`, `client.baseline_id`, `client.next_photo`, `client.download`, `client.TelegramError`, `images.downscale`, `images.save_original`.
- Produces:
  - `telegram_mcp.server.mcp` — the `MCPServer("telegram")` instance.
  - `telegram_mcp.server.MIN_TIMEOUT = 1`, `MAX_TIMEOUT = 240`, `DEFAULT_TIMEOUT = 120`.
  - `telegram_mcp.server.clamp(seconds: int) -> int`.
  - `telegram_mcp.server.describe(message, original: Path) -> str` — the text block.
  - `telegram_mcp.server.explain(err: Exception, chat_id: int) -> str` — the sentence for a rate limit or an unreachable chat.
  - `telegram_mcp.server.get_latest_image() -> list` and `wait_for_next_image(timeout_seconds: int = DEFAULT_TIMEOUT) -> list` — async tools.
  - `telegram_mcp.server.main() -> None`.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_server.py
"""The tool layer: registration, clamping, and readable failures."""
import asyncio
from pathlib import Path

import pytest
from mcp.server.mcpserver import Image

from telegram_mcp import server
from telegram_mcp.client import NO_SESSION, TelegramError
from telegram_mcp.config import Config, ConfigError
from tests.fakes import FakeClient, FakeMessage


def _tools():
    return {t.name: t for t in asyncio.run(server.mcp.list_tools())}


def _config(tmp_path) -> Config:
    return Config(
        api_id=1,
        api_hash="hash",
        chat_id=-1001234567890,
        session_path=tmp_path / "telegram.session",
        image_dir=tmp_path / "images",
    )


def _png() -> bytes:
    import io

    from PIL import Image as PILImage

    buf = io.BytesIO()
    PILImage.new("RGB", (2360, 1640), "navy").save(buf, format="PNG")
    return buf.getvalue()


@pytest.fixture
def wired(monkeypatch, tmp_path):
    """Point the server at a fake client and a temp image dir."""
    client = FakeClient([FakeMessage(42, caption="wall")], payload=_png())
    monkeypatch.setattr(server, "load_config", lambda: _config(tmp_path))

    class _Ctx:
        async def __aenter__(self):
            return client

        async def __aexit__(self, *exc):
            return False

    monkeypatch.setattr(server, "connected", lambda config: _Ctx())
    return client


def test_both_tools_are_registered():
    assert set(_tools()) == {"get_latest_image", "wait_for_next_image"}


def test_the_wait_tool_documents_that_it_blocks():
    assert "blocks" in _tools()["wait_for_next_image"].description.lower()


@pytest.mark.parametrize("given,expected", [(0, 1), (-5, 1), (120, 120), (241, 240), (99999, 240)])
def test_timeout_is_clamped_to_the_client_safe_range(given, expected):
    assert server.clamp(given) == expected


def test_get_latest_returns_an_image_block_and_a_text_block(wired, tmp_path):
    result = asyncio.run(server.get_latest_image())
    assert isinstance(result[0], Image)
    assert "42" in result[1]
    assert str(tmp_path / "images" / "42.jpg") in result[1]


def test_the_original_is_written_where_the_text_says_it_is(wired, tmp_path):
    asyncio.run(server.get_latest_image())
    assert (tmp_path / "images" / "42.jpg").read_bytes() == wired.payload


def test_the_delivered_image_is_smaller_than_the_original(wired):
    result = asyncio.run(server.get_latest_image())
    assert len(result[0].data) < len(wired.payload)


def test_an_empty_group_says_how_far_back_it_looked(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "load_config", lambda: _config(tmp_path))

    class _Ctx:
        async def __aenter__(self):
            return FakeClient([])

        async def __aexit__(self, *exc):
            return False

    monkeypatch.setattr(server, "connected", lambda config: _Ctx())
    (message,) = asyncio.run(server.get_latest_image())
    assert "200" in message


def test_a_missing_session_is_reported_as_text_not_a_traceback(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "load_config", lambda: _config(tmp_path))

    def _boom(config):
        raise TelegramError(NO_SESSION)

    monkeypatch.setattr(server, "connected", _boom)
    (message,) = asyncio.run(server.get_latest_image())
    assert "telegram-mcp-login" in message


def test_a_flood_wait_reports_the_seconds_telegram_demands(monkeypatch, tmp_path):
    from telethon.errors import FloodWaitError

    monkeypatch.setattr(server, "load_config", lambda: _config(tmp_path))

    def _boom(config):
        raise FloodWaitError(request=None, capture=37)

    monkeypatch.setattr(server, "connected", _boom)
    (message,) = asyncio.run(server.get_latest_image())
    assert "37" in message
    assert "wait" in message.lower()


def test_an_unreachable_chat_names_the_id(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "load_config", lambda: _config(tmp_path))

    def _boom(config):
        raise ValueError("Cannot find any entity corresponding to -1001234567890")

    monkeypatch.setattr(server, "connected", _boom)
    (message,) = asyncio.run(server.get_latest_image())
    assert "-1001234567890" in message


def test_a_config_error_is_reported_as_text(monkeypatch):
    def _boom():
        raise ConfigError("TELEGRAM_CHAT_ID is missing from .env")

    monkeypatch.setattr(server, "load_config", _boom)
    (message,) = asyncio.run(server.get_latest_image())
    assert "TELEGRAM_CHAT_ID" in message


def test_a_timed_out_wait_says_so_plainly(wired, monkeypatch):
    async def _nothing(client, chat_id, after_id, timeout_seconds):
        return None

    monkeypatch.setattr(server, "next_photo", _nothing)
    (message,) = asyncio.run(server.wait_for_next_image(timeout_seconds=3))
    assert "3" in message
    assert "no" in message.lower()


def test_describe_never_includes_a_path_it_did_not_write(tmp_path):
    text = server.describe(FakeMessage(7, caption="hi"), Path(tmp_path / "images" / "7.jpg"))
    assert "7" in text and "hi" in text
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python -m pytest tests/test_server.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'telegram_mcp.server'`

- [ ] **Step 3: Write the module**

```python
# src/telegram_mcp/server.py
"""telegram-mcp — two tools for reading images out of one Telegram group.

Everything that can go wrong here is something a person has to fix: a missing
key, an expired session, an empty group. So failures come back as a sentence
saying what to do, never as an exception the caller has to interpret.
"""

from __future__ import annotations

from pathlib import Path

from mcp.server.mcpserver import MCPServer, Image
from telethon.errors import FloodWaitError

from telegram_mcp.client import (
    SEARCH_WINDOW,
    TelegramError,
    baseline_id,
    connected,
    download,
    latest_photo,
    next_photo,
)
from telegram_mcp.config import ConfigError, load_config
from telegram_mcp.images import downscale, save_original

mcp = MCPServer("telegram")

MIN_TIMEOUT = 1
MAX_TIMEOUT = 240
DEFAULT_TIMEOUT = 120


def clamp(seconds: int) -> int:
    """Keep the wait inside the MCP client's own tool timeout."""
    return max(MIN_TIMEOUT, min(MAX_TIMEOUT, int(seconds)))


def explain(err: Exception, chat_id: int) -> str:
    """Turn an exception into the sentence the spec promises for it."""
    if isinstance(err, FloodWaitError):
        return f"Telegram is rate-limiting this account. Wait {err.seconds} seconds and try again."
    if isinstance(err, ValueError):
        return (
            f"Could not reach chat {chat_id}. Check TELEGRAM_CHAT_ID, and that the "
            "signed-in account is still a member of that group."
        )
    return str(err)


def describe(message, original: Path) -> str:
    """The text block that travels with every image."""
    caption = (getattr(message, "message", "") or "").strip()
    stamp = getattr(message, "date", None)
    parts = [
        f"message {message.id}",
        stamp.strftime("%Y-%m-%d %H:%M:%S %Z").strip() if stamp else "unknown time",
        f"caption: {caption}" if caption else "no caption",
        f"original: {original}",
    ]
    return " · ".join(parts)


async def _deliver(client, message, config) -> list:
    raw = await download(client, message)
    original = save_original(raw, config.image_dir, message.id)
    return [Image(data=downscale(raw), format="jpeg"), describe(message, original)]


@mcp.tool()
async def get_latest_image() -> list:
    """Return the most recent image posted in the configured Telegram group.

    Use this when the user says they have just sent a screenshot. It looks back
    over the last 200 messages for one carrying a photo and returns it together
    with the path to the full-resolution original — crop that file if you need
    to read fine print the downscaled copy blurred.

    Returns a sentence explaining what to fix if the group is unreachable, the
    session has expired, or no photo is in range.
    """
    try:
        config = load_config()
        async with connected(config) as client:
            message = await latest_photo(client, config.chat_id)
            if message is None:
                return [f"No photo in the last {SEARCH_WINDOW} messages of the group."]
            return await _deliver(client, message, config)
    except (ConfigError, TelegramError) as err:
        return [str(err)]
    except (FloodWaitError, ValueError) as err:
        return [explain(err, load_config().chat_id)]


@mcp.tool()
async def wait_for_next_image(timeout_seconds: int = DEFAULT_TIMEOUT) -> list:
    """Block until a new image is posted to the group, then return it.

    Use this when the user is about to send a screenshot. It notes the group's
    newest message when the call starts and returns the first photo after that,
    so it never hands back something you have already seen in this call.

    Args:
        timeout_seconds: how long to wait, clamped to 1-240 seconds.

    Waiting costs no tokens — the process idles on a socket. If nothing arrives
    it returns a sentence saying so; call it again to keep waiting.
    """
    seconds = clamp(timeout_seconds)
    try:
        config = load_config()
        async with connected(config) as client:
            after_id = await baseline_id(client, config.chat_id)
            message = await next_photo(client, config.chat_id, after_id, seconds)
            if message is None:
                return [f"No new image arrived in {seconds} seconds."]
            return await _deliver(client, message, config)
    except (ConfigError, TelegramError) as err:
        return [str(err)]
    except (FloodWaitError, ValueError) as err:
        return [explain(err, load_config().chat_id)]


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `python -m pytest tests/test_server.py -v`
Expected: PASS, 15 tests (the clamp case expands to 5).

- [ ] **Step 5: Run the whole suite**

Run: `python -m pytest -v`
Expected: PASS, 46 tests.

- [ ] **Step 6: Commit**

```bash
git add src/telegram_mcp/server.py tests/test_server.py
git commit -m "feat: expose get_latest_image and wait_for_next_image as MCP tools"
```

---

### Task 6: The login script and the README

**Files:**
- Create: `src/telegram_mcp/login.py`
- Create: `README.md`
- Test: `tests/test_login.py`

**Interfaces:**
- Consumes: `config.load_config`, `config.ConfigError`.
- Produces: `telegram_mcp.login.main() -> int` — exit code 0 on success, 1 on a configuration problem.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_login.py
"""The one-time login: it must never run inside the MCP server."""
import telegram_mcp.login as login
from telegram_mcp.config import Config, ConfigError


def test_a_config_problem_exits_nonzero_with_an_explanation(monkeypatch, capsys):
    def _boom():
        raise ConfigError("TELEGRAM_API_ID is missing from .env")

    monkeypatch.setattr(login, "load_config", _boom)
    assert login.main() == 1
    assert "TELEGRAM_API_ID" in capsys.readouterr().out


def test_it_creates_the_session_directory_and_starts_a_client(monkeypatch, tmp_path, capsys):
    config = Config(1, "hash", -1, tmp_path / "session" / "telegram.session", tmp_path / "images")
    monkeypatch.setattr(login, "load_config", lambda: config)
    started = {}

    class _Client:
        def __init__(self, session, api_id, api_hash):
            started["session"] = session

        def start(self):
            started["started"] = True

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def disconnect(self):
            started["disconnected"] = True

    monkeypatch.setattr(login, "TelegramClient", _Client)
    assert login.main() == 0
    assert (tmp_path / "session").is_dir()
    assert started["started"] is True
    assert "telegram-mcp" in capsys.readouterr().out


def test_the_api_hash_is_never_printed(monkeypatch, tmp_path, capsys):
    config = Config(1, "secret-hash-value", -1, tmp_path / "s" / "t.session", tmp_path / "i")
    monkeypatch.setattr(login, "load_config", lambda: config)
    monkeypatch.setattr(login, "TelegramClient", lambda *a, **k: type("C", (), {"start": lambda self: None, "disconnect": lambda self: None})())
    login.main()
    assert "secret-hash-value" not in capsys.readouterr().out
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python -m pytest tests/test_login.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'telegram_mcp.login'`

- [ ] **Step 3: Write the module**

```python
# src/telegram_mcp/login.py
"""Sign in once, from a terminal.

A phone number, an SMS code, and possibly a two-factor password are not things
to type into a chat transcript, so this deliberately lives outside the MCP
server. Telethon's `start()` does the prompting; all this adds is a readable
failure when the .env is not filled in yet.
"""

from __future__ import annotations

from telethon import TelegramClient

from telegram_mcp.config import ConfigError, load_config


def main() -> int:
    try:
        config = load_config()
    except ConfigError as err:
        print(str(err))
        return 1

    config.session_path.parent.mkdir(parents=True, exist_ok=True)
    client = TelegramClient(str(config.session_path), config.api_id, config.api_hash)
    client.start()
    client.disconnect()
    print(f"Signed in. Session written to {config.session_path}")
    print("You can now use the telegram-mcp server; it will not ask again.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `python -m pytest tests/test_login.py -v`
Expected: PASS, 3 tests.

- [ ] **Step 5: Write the README**

```markdown
# telegram-mcp

Hands Claude the newest image from one Telegram group.

The screenshots are posted by a bot, and the Telegram Bot API never returns a
bot's own messages — so this reads the group with a *user* account over
MTProto (Telethon). That is the only way to see those photos.

## Setup (once)

1. Get an api id and hash from https://my.telegram.org → API development tools.
2. `cp .env.example .env` and fill in `TELEGRAM_API_ID`, `TELEGRAM_API_HASH`,
   and `TELEGRAM_CHAT_ID` (the group's numeric id, negative).
3. Create the environment:

   ```
   python -m venv .venv
   .venv\Scripts\pip install -e .[dev]
   ```

4. Sign in — in a terminal, not through Claude:

   ```
   .venv\Scripts\telegram-mcp-login
   ```

   It asks for your phone number, the code Telegram sends, and your two-factor
   password if you have one, then writes `session/telegram.session`.

## Install into Claude

```
claude mcp add --scope user telegram -- <abs path>\.venv\Scripts\python -m telegram_mcp.server
```

User scope, so every project gets it.

## Tools

- `get_latest_image()` — the most recent photo in the group, looking back 200
  messages.
- `wait_for_next_image(timeout_seconds=120)` — blocks until a photo newer than
  the moment of the call arrives. Waiting costs no tokens; the process idles on
  a socket. Clamped to 1–240 s to stay inside the MCP client's tool timeout.

Both return the image (JPEG, long edge ≤1568 px) plus a line of text with the
message id, timestamp, caption, and the path to the untouched original. Crop
that original when the downscale loses fine print.

## Tests

```
.venv\Scripts\python -m pytest
```

No network, no Telegram account needed — Telethon is faked throughout.

## Security

`session/telegram.session` is a full login to your Telegram account. It is
gitignored and never leaves this machine. Anyone holding that file can read
your messages; delete it and re-run the login if you suspect it has been
copied. Credentials live only in `.env` — never in docs, prompts, or tickets.
```

- [ ] **Step 6: Run the whole suite**

Run: `python -m pytest -v`
Expected: PASS, 49 tests.

- [ ] **Step 7: Commit**

```bash
git add src/telegram_mcp/login.py tests/test_login.py README.md
git commit -m "feat: one-time terminal login and README"
```

---

### Task 7: Manual smoke test and installation

**Files:**
- Modify: `README.md` (only if a step below turns out to be wrong)

**Interfaces:**
- Consumes: everything above.
- Produces: a working installed server. No new code.

This task is verification, not construction. It is the only place the real
Telegram is touched, and it is the only proof the server works — the unit suite
deliberately never dials out.

- [ ] **Step 1: Install the package**

```bash
python -m venv .venv
.venv/Scripts/pip install -e ".[dev]"
```

- [ ] **Step 2: Fill in `.env`**

Ask the user for `TELEGRAM_API_ID` and `TELEGRAM_API_HASH` from
https://my.telegram.org, and set `TELEGRAM_CHAT_ID=-1001234567890`. Do not print
the values back.

- [ ] **Step 3: Have the user run the login**

```
.venv/Scripts/telegram-mcp-login
```

This must be run by the user in their own terminal. Do not attempt to drive the
phone-code prompt.

Expected: `Signed in. Session written to ...` and `session/telegram.session` exists.

- [ ] **Step 4: Prove `get_latest_image` works**

```bash
.venv/Scripts/python -c "import asyncio; from telegram_mcp.server import get_latest_image; print(asyncio.run(get_latest_image())[1])"
```

Expected: a line naming a message id and an original path. Confirm that file
exists and opens as the screenshot the user sent from the iPad.

- [ ] **Step 5: Prove `wait_for_next_image` works**

Start the wait, then ask the user to send a screenshot from the iPad:

```bash
.venv/Scripts/python -c "import asyncio; from telegram_mcp.server import wait_for_next_image; print(asyncio.run(wait_for_next_image(timeout_seconds=120))[1])"
```

Expected: it blocks, then prints a line naming the new message id — not the one
from Step 4.

- [ ] **Step 6: Register the server**

```bash
claude mcp add --scope user telegram -- "<abs path>/.venv/Scripts/python" -m telegram_mcp.server
```

Then in a new session confirm both tools appear and `get_latest_image` returns a
picture Claude can actually see.

- [ ] **Step 7: Commit any README corrections**

```bash
git add README.md
git commit -m "docs: correct install steps against a real run"
```

---

## Open question for the user

`mcp-tools` tracks each server as a git submodule. Task 1 runs `git init` inside
`telegram-mcp/`, which makes it its own repository like `git-mcp` — but wiring it
into the parent as a submodule is a change to the parent repo's `.gitmodules`
and is not done by this plan. Ask before touching the parent.
