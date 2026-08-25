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
