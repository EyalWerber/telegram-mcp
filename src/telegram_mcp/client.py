# src/telegram_mcp/client.py
"""Talking to Telegram as a user account.

A bot cannot read messages it sent itself, and every image here was posted by
a bot, so this is MTProto with the user's own session — nothing else can see
those photos.
"""

from __future__ import annotations

import asyncio
import os
import time
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path

from telethon import TelegramClient, events

from telegram_mcp.config import Config

SEARCH_WINDOW = 200

NO_SESSION = (
    "No valid Telegram session. Run `telegram-mcp-login` in a terminal on this "
    "machine to sign in; the MCP server cannot ask for a phone code itself."
)

SESSION_BUSY = (
    "Another telegram-mcp instance is using the Telegram session right now. "
    "Try again in a moment."
)

# Longer than any legal hold: the longest a call can keep the lock is a
# wait_for_next_image at its 240 s ceiling, plus connect and download. Anything
# older than this belongs to a process that died without cleaning up.
STALE_LOCK_SECONDS = 600

# One client per process, one caller at a time. The server is installed
# --scope user, so the session file is shared by every Claude Code session on
# this machine; nothing here can stop another *process* from opening it, which
# is what the lockfile below is for.
_lock: asyncio.Lock | None = None
_lock_loop = None
_client = None


def _process_lock() -> asyncio.Lock:
    """One lock per event loop -- an asyncio.Lock cannot be shared between loops."""
    global _lock, _lock_loop
    loop = asyncio.get_running_loop()
    if _lock is None or _lock_loop is not loop:
        _lock, _lock_loop = asyncio.Lock(), loop
    return _lock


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


def _lock_path(session_path: Path) -> Path:
    return Path(str(session_path) + ".lock")


def _reclaim_if_stale(lock_path: Path) -> bool:
    """True if the lock was a dead process's leftover and is now gone."""
    try:
        age = time.time() - lock_path.stat().st_mtime
    except FileNotFoundError:
        return True  # released while we were looking; try again
    except OSError:
        return False
    if age <= STALE_LOCK_SECONDS:
        return False
    try:
        lock_path.unlink()
    except FileNotFoundError:
        pass
    except OSError:
        return False
    return True


@contextmanager
def session_guard(session_path: Path):
    """Hold an exclusive lockfile beside the session for the length of a call.

    Two processes with SQLiteSession handles on one file produce
    `sqlite3.OperationalError: database is locked`, and Telegram's own answer to
    a session used from two places at once is to invalidate it. O_EXCL is the
    one create-or-fail primitive both Windows and POSIX agree on.
    """
    lock_path = _lock_path(session_path)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    reclaimed = False
    while True:
        try:
            fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except FileExistsError:
            if reclaimed or not _reclaim_if_stale(lock_path):
                raise TelegramError(SESSION_BUSY) from None
            reclaimed = True
        except OSError as err:
            # strerror, not str(err): an OSError carries the filename, and the
            # session path never belongs in text the caller will read.
            raise TelegramError(
                "The Telegram session lock could not be created "
                f"({err.strerror or type(err).__name__})."
            ) from None
    try:
        try:
            os.write(fd, str(os.getpid()).encode())
        finally:
            os.close(fd)
        yield
    finally:
        try:
            lock_path.unlink()
        except OSError:
            pass


async def _shutdown(client) -> None:
    """Disconnect and wait for it, so the session file is flushed and closed."""
    result = client.disconnect()
    if result is not None:
        await result


@asynccontextmanager
async def connected(config: Config):
    """Yield the process's one signed-in client, or raise something actionable.

    The client object outlives the call so a process never has two of them on
    one session file; the connection and the lockfile do not, so another
    project's server is locked out for the length of a call rather than
    for the lifetime of whichever process called first.
    """
    global _client
    ensure_session(config.session_path)
    async with _process_lock():
        with session_guard(config.session_path):
            if _client is None:
                _client = TelegramClient(
                    str(config.session_path), config.api_id, config.api_hash
                )
            client = _client
            try:
                await client.connect()
            except Exception:
                # A cached client that will not reconnect is worse than none.
                _client = client = TelegramClient(
                    str(config.session_path), config.api_id, config.api_hash
                )
                await client.connect()
            try:
                if not await client.is_user_authorized():
                    raise TelegramError(NO_SESSION)
                yield client
            finally:
                await _shutdown(client)


async def baseline_id(client, chat_id: int) -> int:
    """The newest message id in the chat right now — the line a wait starts from."""
    async for message in client.iter_messages(chat_id, limit=1):
        return message.id
    return 0


class PhotoWatcher:
    """Collects photos from one chat from the moment it is registered.

    It exists so the handler can be listening *before* the baseline id is read.
    That read is a round trip; a photo posted during it appears in neither the
    response nor a handler registered afterwards, and is lost. Buffering from
    registration and only then filtering by the baseline closes that window.
    """

    def __init__(self, chat_id: int):
        self._chat_id = chat_id
        self._buffered: list = []
        self._after_id: int | None = None
        self._arrived: asyncio.Future | None = None

    async def handle(self, event) -> None:
        # No `chats=` filter on the builder: resolving one costs a
        # get_input_entity lookup, which fails for a supergroup whose access
        # hash this session never cached -- inside a background task whose
        # exceptions Telethon never logs. The photo would arrive, the handler
        # would never run, and the wait would report "nothing arrived".
        # `event.chat_id` is the marked id already, so this is exact and free.
        if event.chat_id != self._chat_id:
            return
        message = event.message
        if getattr(message, "photo", None) is None:
            return
        self._buffered.append(message)
        self._settle()

    def _settle(self) -> None:
        """Hand over the oldest buffered photo newer than the baseline, if any."""
        if self._after_id is None or self._arrived is None or self._arrived.done():
            return
        for message in self._buffered:
            if message.id > self._after_id:
                self._arrived.set_result(message)
                return

    async def wait(self, after_id: int, timeout_seconds: float):
        """First photo newer than `after_id`, or None if `timeout_seconds` elapses.

        The baseline is an argument, not a stored value: two sessions waiting at
        the same time both get the next screenshot, and neither can consume the
        other's.
        """
        self._after_id = after_id
        self._arrived = asyncio.get_running_loop().create_future()
        self._settle()  # anything that landed while the baseline was being read
        try:
            return await asyncio.wait_for(self._arrived, timeout=timeout_seconds)
        except asyncio.TimeoutError:
            return None


@asynccontextmanager
async def watch_photos(client, chat_id: int):
    """Listen for photos in `chat_id` for the duration of the block."""
    watcher = PhotoWatcher(chat_id)
    client.on(events.NewMessage())(watcher.handle)
    try:
        yield watcher
    finally:
        client.remove_event_handler(watcher.handle)


async def next_photo(client, chat_id: int, after_id: int, timeout_seconds: float):
    """Register, then wait -- for callers that have their baseline already."""
    async with watch_photos(client, chat_id) as watcher:
        return await watcher.wait(after_id, timeout_seconds)
