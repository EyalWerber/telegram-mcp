# tests/test_client_wait.py
"""Waiting for the next photo, without any state that outlives the call."""
import asyncio

from telegram_mcp.client import baseline_id, next_photo, watch_photos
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


def test_a_photo_arrives_even_though_the_entity_was_never_cached():
    """A `chats=` filter on the event builder needs an access hash the session
    may not have. Telegram turns a basic group into a supergroup the moment a
    bot joins or it grows, and from then on a virgin session cannot resolve it:
    the filter raises inside Telethon's update task, nothing is logged, and the
    wait times out on a photo that did arrive. Filter on `event.chat_id`
    instead -- it is a plain marked id and needs no resolution.
    """
    client = FakeClient([], cached_entities=())  # never listed its dialogs

    async def scenario():
        waiting = asyncio.create_task(next_photo(client, CHAT, after_id=30, timeout_seconds=5))
        await asyncio.sleep(0)
        await client.deliver(FakeMessage(31))
        return await waiting

    assert asyncio.run(scenario()).id == 31
    assert client.dispatch_errors == []


def test_a_photo_posted_in_another_chat_is_ignored():
    client = FakeClient([])

    async def scenario():
        waiting = asyncio.create_task(next_photo(client, CHAT, after_id=30, timeout_seconds=0.2))
        await asyncio.sleep(0)
        await client.deliver(FakeMessage(31), chat_id=-1009999999999)
        return await waiting

    assert asyncio.run(scenario()) is None


def test_a_photo_that_lands_before_the_baseline_is_read_still_counts():
    """Reading the baseline is a round trip. A photo posted during it is in
    neither the response nor the handler's future unless the handler is already
    listening and buffering -- so register first, then read the baseline.
    """
    client = FakeClient([])

    async def scenario():
        async with watch_photos(client, CHAT) as watcher:
            await client.deliver(FakeMessage(31))  # arrives mid-round-trip
            return await watcher.wait(after_id=30, timeout_seconds=0.2)

    assert asyncio.run(scenario()).id == 31


def test_a_buffered_photo_older_than_the_baseline_is_discarded():
    client = FakeClient([])

    async def scenario():
        async with watch_photos(client, CHAT) as watcher:
            await client.deliver(FakeMessage(29))
            return await watcher.wait(after_id=30, timeout_seconds=0.2)

    assert asyncio.run(scenario()) is None


def test_the_oldest_qualifying_buffered_photo_wins():
    client = FakeClient([])

    async def scenario():
        async with watch_photos(client, CHAT) as watcher:
            await client.deliver(FakeMessage(31))
            await client.deliver(FakeMessage(32))
            return await watcher.wait(after_id=30, timeout_seconds=0.2)

    assert asyncio.run(scenario()).id == 31


def test_the_watcher_unregisters_its_handler_on_the_way_out():
    client = FakeClient([])

    async def scenario():
        async with watch_photos(client, CHAT):
            assert client.handlers != []

    asyncio.run(scenario())
    assert client.handlers == []


def test_the_handler_is_removed_after_a_successful_wait_too():
    """Removal was only ever asserted on the timeout path."""
    client = FakeClient([])

    async def scenario():
        waiting = asyncio.create_task(next_photo(client, CHAT, after_id=30, timeout_seconds=5))
        await asyncio.sleep(0)
        await client.deliver(FakeMessage(31))
        return await waiting

    assert asyncio.run(scenario()).id == 31
    assert client.handlers == []
