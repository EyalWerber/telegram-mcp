# tests/fakes.py
"""Test doubles standing in for Telethon. No network, no account.

These deliberately model Telethon's *awkward* behaviour rather than a
convenient subset of it, because that is where the bugs live:

* `on()` keeps the event builder, and dispatch resolves the builder's `chats=`
  filter before calling the handler -- a `get_input_entity` lookup that fails
  for a supergroup whose access hash was never cached.
* a dispatch that raises vanishes silently, exactly as it does inside Telethon's
  background update task.
* `download_media` may return `None`.
"""
from __future__ import annotations

from datetime import datetime, timezone

CHAT = -1001234567890


class FakeSender:
    def __init__(self, first_name: str = "Send To TG", username: str | None = None):
        self.first_name = first_name
        self.last_name = None
        self.username = username


class FakeMessage:
    def __init__(self, message_id: int, *, photo: bool = True, caption: str = "", sender: str = "Send To TG"):
        self.id = message_id
        self.photo = object() if photo else None
        self.message = caption
        self.date = datetime(2026, 8, 24, 13, 29, tzinfo=timezone.utc)
        self._sender = sender

    async def get_sender(self):
        return FakeSender(self._sender)


class FakeEvent:
    """What Telethon hands a NewMessage handler: the message and a marked chat id."""

    def __init__(self, message, chat_id: int):
        self.message = message
        self.chat_id = chat_id


class FakeClient:
    """Implements only what client.py actually calls -- but implements it honestly."""

    def __init__(
        self,
        messages=(),
        payload: bytes | None = b"jpeg-bytes",
        *,
        cached_entities=(),
        chat_id: int = CHAT,
    ):
        self.messages = list(messages)
        self.payload = payload
        self.handlers = []  # (builder, callback) pairs, as Telethon keeps them
        self.iter_calls = []
        self.chat_id = chat_id
        self.cached_entities = set(cached_entities)
        self.dispatch_errors = []

    def iter_messages(self, chat_id, limit=None):
        self.iter_calls.append((chat_id, limit))
        ordered = sorted(self.messages, key=lambda m: m.id, reverse=True)[: limit or len(self.messages)]

        async def _gen():
            for message in ordered:
                yield message

        return _gen()

    def on(self, builder):
        def register(func):
            self.handlers.append((builder, func))
            return func

        return register

    def remove_event_handler(self, func):
        # Telethon compares with `==`, not `is`, which is what makes removing a
        # bound method work at all -- `obj.method is obj.method` is False.
        self.handlers = [(b, h) for b, h in self.handlers if not (h == func)]

    async def get_input_entity(self, peer):
        """A supergroup id whose access hash is not cached cannot be resolved.

        Telethon answers this from the session cache or from a GetChannelsRequest
        -- and that request needs an access hash it does not have, so on a session
        that never listed its dialogs it raises ValueError.
        """
        if peer not in self.cached_entities:
            raise ValueError(f"Could not find the input entity for {peer!r}")
        return peer

    async def download_media(self, message, file):
        return self.payload

    async def deliver(self, message, chat_id: int | None = None):
        """Push a message through dispatch, as Telethon's update task would."""
        event = FakeEvent(message, self.chat_id if chat_id is None else chat_id)
        for builder, callback in list(self.handlers):
            try:
                await self._dispatch(builder, callback, event)
            except Exception as err:  # Telethon's background task swallows this, unlogged
                self.dispatch_errors.append(err)

    async def _dispatch(self, builder, callback, event):
        chats = getattr(builder, "chats", None)
        if chats is not None:
            wanted = chats if isinstance(chats, (list, tuple, set)) else [chats]
            resolved = [await self.get_input_entity(chat) for chat in wanted]
            if event.chat_id not in resolved:
                return
        await callback(event)
