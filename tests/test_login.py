"""The one-time login: it must never run inside the MCP server.

It is also the only chance to fill the session's entity cache. A supergroup
(-100...) cannot be resolved by an account that has never listed its dialogs --
get_input_entity falls back to GetChannelsRequest with access_hash=0, which a
user account may not do -- and Telegram converts a basic group to a supergroup
as soon as a bot joins it. So the login lists dialogs and resolves the chat id
while someone is sitting at a terminal to read the answer.
"""
import asyncio

import pytest

import telegram_mcp.login as login
from telegram_mcp.config import Config, ConfigError


class _Loop:
    """Telethon runs coroutines on the client's own loop when nothing else is running."""

    def run_until_complete(self, coro):
        return asyncio.run(coro)


class _Client:
    """Enough of TelegramClient for the login script, and honest about order."""

    entity = type("Chat", (), {"title": "iPad Screenshots"})()
    resolvable = True

    def __init__(self, session, api_id, api_hash):
        self.session = session
        self.loop = _Loop()
        self.calls = []

    def start(self):
        self.calls.append("start")
        return self

    def disconnect(self):
        self.calls.append("disconnect")

    async def get_dialogs(self):
        self.calls.append("get_dialogs")
        return []

    async def get_entity(self, chat_id):
        self.calls.append(("get_entity", chat_id))
        if not type(self).resolvable:
            raise ValueError(f"Could not find the input entity for {chat_id}")
        return type(self).entity


@pytest.fixture
def wired(monkeypatch, tmp_path):
    made = []

    def _factory(session, api_id, api_hash):
        client = _Client(session, api_id, api_hash)
        made.append(client)
        return client

    config = Config(1, "secret-hash-value", -1001234567890, tmp_path / "session" / "telegram.session", tmp_path / "images")
    monkeypatch.setattr(login, "load_config", lambda: config)
    monkeypatch.setattr(login, "TelegramClient", _factory)
    _Client.resolvable = True
    return made, config


def test_a_config_problem_exits_nonzero_with_an_explanation(monkeypatch, capsys):
    def _boom():
        raise ConfigError("TELEGRAM_API_ID is missing from .env")

    monkeypatch.setattr(login, "load_config", _boom)
    assert login.main() == 1
    assert "TELEGRAM_API_ID" in capsys.readouterr().out


def test_it_creates_the_session_directory_and_starts_a_client(wired, tmp_path, capsys):
    made, _ = wired
    assert login.main() == 0
    assert (tmp_path / "session").is_dir()
    assert "start" in made[0].calls
    assert "telegram-mcp" in capsys.readouterr().out


def test_it_lists_the_dialogs_before_resolving_the_chat(wired):
    made, config = wired
    assert login.main() == 0
    calls = made[0].calls
    assert calls.index("get_dialogs") < calls.index(("get_entity", config.chat_id))


def test_it_prints_the_group_name_as_confirmation_the_id_is_right(wired, capsys):
    assert login.main() == 0
    assert "iPad Screenshots" in capsys.readouterr().out


def test_a_chat_id_that_cannot_be_resolved_is_named_and_fails(wired, capsys):
    _Client.resolvable = False
    made, config = wired
    assert login.main() == 1
    out = capsys.readouterr().out
    assert str(config.chat_id) in out
    assert "TELEGRAM_CHAT_ID" in out
    assert "disconnect" in made[0].calls


def test_the_api_hash_is_never_printed(wired, capsys):
    login.main()
    assert "secret-hash-value" not in capsys.readouterr().out
