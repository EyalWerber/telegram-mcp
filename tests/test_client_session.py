# tests/test_client_session.py
"""One session file, one client, one process at a time.

The server is installed `--scope user`, so every Claude Code session spawns its
own process against the same `session/telegram.session` -- a SQLite database.
Two handles on it deadlock the file, and Telegram's own answer to a session used
from two places at once is to invalidate it (AuthKeyDuplicatedError). So: an
asyncio lock inside the process, an exclusive lockfile between processes.
"""
from __future__ import annotations

import asyncio
import os
import time

import pytest

from telegram_mcp import client as client_mod
from telegram_mcp.client import SESSION_BUSY, TelegramError, connected
from telegram_mcp.config import Config


class FakeTelegramClient:
    instances = []

    def __init__(self, session, api_id, api_hash):
        self.session = session
        self.connects = 0
        self.disconnects = 0
        FakeTelegramClient.instances.append(self)

    async def connect(self):
        self.connects += 1

    async def is_user_authorized(self):
        return True

    def disconnect(self):
        self.disconnects += 1

        async def _done():
            return None

        return _done()


@pytest.fixture
def session(tmp_path, monkeypatch):
    """A config with a session file that exists, and a clean module state."""
    path = tmp_path / "session" / "telegram.session"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"")
    FakeTelegramClient.instances = []
    monkeypatch.setattr(client_mod, "TelegramClient", FakeTelegramClient)
    monkeypatch.setattr(client_mod, "_client", None)
    return Config(1, "hash", -1001234567890, path, tmp_path / "images")


def _lockfile(config: Config):
    return config.session_path.parent / (config.session_path.name + ".lock")


def test_the_process_keeps_one_client_across_calls(session):
    async def scenario():
        async with connected(session) as first:
            pass
        async with connected(session) as second:
            pass
        return first, second

    first, second = asyncio.run(scenario())
    assert first is second
    assert len(FakeTelegramClient.instances) == 1


def test_a_lock_held_by_another_process_is_a_sentence_not_a_traceback(session):
    _lockfile(session).write_text("99999")

    async def scenario():
        async with connected(session):
            pass

    with pytest.raises(TelegramError) as exc:
        asyncio.run(scenario())
    assert str(exc.value) == SESSION_BUSY
    assert "moment" in SESSION_BUSY


def test_the_lock_is_released_when_the_call_ends(session):
    async def scenario():
        async with connected(session):
            assert _lockfile(session).exists()

    asyncio.run(scenario())
    assert not _lockfile(session).exists()


def test_the_lock_is_released_even_when_the_body_raises(session):
    async def scenario():
        async with connected(session):
            raise ValueError("boom")

    with pytest.raises(ValueError):
        asyncio.run(scenario())
    assert not _lockfile(session).exists()


def test_a_lock_left_behind_by_a_crashed_process_is_reclaimed(session):
    lock = _lockfile(session)
    lock.write_text("99999")
    ancient = time.time() - client_mod.STALE_LOCK_SECONDS - 60
    os.utime(lock, (ancient, ancient))

    async def scenario():
        async with connected(session):
            return True

    assert asyncio.run(scenario()) is True


def test_two_overlapping_calls_in_one_process_never_overlap(session):
    """Nothing stopped one process from building a second client over the same
    session file while the first was still connected."""
    inside = []

    async def call(tag):
        async with connected(session):
            inside.append(("enter", tag))
            await asyncio.sleep(0.05)
            inside.append(("exit", tag))

    async def both():
        await asyncio.wait_for(asyncio.gather(call("a"), call("b")), timeout=5)

    asyncio.run(both())
    assert inside in (
        [("enter", "a"), ("exit", "a"), ("enter", "b"), ("exit", "b")],
        [("enter", "b"), ("exit", "b"), ("enter", "a"), ("exit", "a")],
    )
    assert len(FakeTelegramClient.instances) == 1


def test_the_client_is_disconnected_between_calls_so_the_file_is_free(session):
    async def scenario():
        async with connected(session) as c:
            assert c.disconnects == 0
            return c

    assert asyncio.run(scenario()).disconnects == 1
