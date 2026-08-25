# tests/test_end_to_end.py
"""One pass through the whole stack with nothing but TelegramClient faked.

Every other server test replaces `connected()`, so nothing exercised the
session guard, the real context manager, and the tool bodies together.
"""
import asyncio
import io

import pytest
from mcp.server.mcpserver import Image
from PIL import Image as PILImage

from telegram_mcp import client as client_mod
from telegram_mcp import server
from telegram_mcp.client import SESSION_BUSY
from telegram_mcp.config import Config
from tests.fakes import CHAT, FakeClient, FakeMessage


def _png() -> bytes:
    buf = io.BytesIO()
    PILImage.effect_noise((2360, 1640), 40).convert("RGB").save(buf, format="PNG")
    return buf.getvalue()


class _Connectable(FakeClient):
    """A FakeClient that also answers the three calls `connected()` makes."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.connected_times = 0

    async def connect(self):
        self.connected_times += 1

    async def is_user_authorized(self):
        return True

    def disconnect(self):
        async def _done():
            return None

        return _done()


@pytest.fixture
def installed(monkeypatch, tmp_path):
    """A filled-in .env's worth of config, and a session file that exists."""
    session = tmp_path / "session" / "telegram.session"
    session.parent.mkdir(parents=True)
    session.write_bytes(b"")
    config = Config(1, "hash", CHAT, session, tmp_path / "images")
    monkeypatch.setattr(server, "load_config", lambda: config)
    monkeypatch.setattr(client_mod, "_client", None)
    client = _Connectable([FakeMessage(42, caption="the wall")], payload=_png())
    monkeypatch.setattr(client_mod, "TelegramClient", lambda *a, **k: client)
    return client, config


def test_the_whole_path_returns_an_image_and_a_line_of_text(installed, tmp_path):
    client, config = installed
    result = asyncio.run(server.get_latest_image())
    assert isinstance(result[0], Image)
    text = result[1]
    assert text.startswith(f"original: {tmp_path / 'images' / '42.jpg'}")
    assert "message 42" in text and "sender: 'Send To TG'" in text and "'the wall'" in text
    assert (tmp_path / "images" / "42.jpg").read_bytes() == client.payload
    assert client.connected_times == 1


def test_the_session_lock_is_gone_once_the_call_is_over(installed):
    _, config = installed
    asyncio.run(server.get_latest_image())
    assert not (config.session_path.parent / (config.session_path.name + ".lock")).exists()


def test_a_second_instance_is_told_to_try_again(installed):
    _, config = installed
    (config.session_path.parent / (config.session_path.name + ".lock")).write_text("99999")
    (message,) = asyncio.run(server.get_latest_image())
    assert message == SESSION_BUSY


def test_a_missing_session_file_asks_for_the_login(installed):
    _, config = installed
    config.session_path.unlink()
    (message,) = asyncio.run(server.get_latest_image())
    assert "telegram-mcp-login" in message


def test_the_wait_path_returns_a_photo_posted_after_the_call_began(installed):
    client, _ = installed

    async def scenario():
        waiting = asyncio.create_task(server.wait_for_next_image(timeout_seconds=5))
        await asyncio.sleep(0.05)
        await client.deliver(FakeMessage(43, caption="new one"))
        return await waiting

    result = asyncio.run(scenario())
    assert isinstance(result[0], Image), result
    assert "message 43" in result[1]
