# src/telegram_mcp/server.py
"""telegram-mcp — two tools for reading images out of one Telegram group.

Everything that can go wrong here is something a person has to fix: a missing
key, an expired session, an empty group. So failures come back as a sentence
saying what to do, never as an exception the caller has to interpret.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from mcp.server.mcpserver import MCPServer, Image
from telethon.errors import (
    AuthKeyDuplicatedError,
    AuthKeyError,
    AuthKeyNotFound,
    FloodWaitError,
    InvalidBufferError,
    RPCError,
    SecurityError,
    TypeNotFoundError,
)

from telegram_mcp.client import (
    NO_SESSION,
    SEARCH_WINDOW,
    SESSION_BUSY,
    TelegramError,
    baseline_id,
    connected,
    download,
    latest_photo,
    watch_photos,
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


class DeliveryError(RuntimeError):
    """The image was fetched, but writing or converting it failed."""


def explain(err: Exception, chat_id) -> str:
    """Turn an exception into the sentence the spec promises for it.

    Ordering is by specificity, not by class hierarchy: AuthKeyDuplicatedError
    is an RPCError, and InvalidBufferError is a BufferError rather than the
    OSError one might expect.
    """
    if isinstance(err, FloodWaitError):
        return f"Telegram is rate-limiting this account. Wait {err.seconds} seconds and try again."
    if isinstance(err, AuthKeyDuplicatedError):
        return (
            "Telegram invalidated this session because it was used from two "
            f"places at once. {NO_SESSION}"
        )
    if isinstance(err, (AuthKeyNotFound, AuthKeyError, InvalidBufferError)):
        # AuthKeyNotFound and InvalidBufferError are the two ways a revoked
        # session actually surfaces; AuthKeyError covers the rest of the family.
        return NO_SESSION
    if isinstance(err, sqlite3.Error):
        locked = isinstance(err, sqlite3.OperationalError) and (
            "locked" in str(err).lower() or "busy" in str(err).lower()
        )
        if locked:
            return SESSION_BUSY
        return (
            "The Telegram session file could not be read; it looks damaged. "
            "Delete it and run `telegram-mcp-login` in a terminal to sign in again."
        )
    if isinstance(err, (TypeNotFoundError, SecurityError)):
        return (
            f"Telegram's reply could not be read ({type(err).__name__}). This usually "
            "clears on a retry; if it does not, run `telegram-mcp-login` again."
        )
    if isinstance(err, ValueError):
        return (
            f"Could not reach chat {chat_id}. Check TELEGRAM_CHAT_ID, and that the "
            "signed-in account is still a member of that group."
        )
    if isinstance(err, OSError):
        return f"Could not reach Telegram: {err}. Check the network and try again."
    if isinstance(err, RPCError):
        return f"Telegram refused the request: {err}"
    return f"telegram-mcp could not complete the request ({type(err).__name__}: {err})."


async def _run_tool(work) -> list:
    """Run one tool body and turn anything it raises into a single text block.

    Both tools promise the same thing -- always one image plus one text block,
    or one text block saying what to fix -- so a bare `except Exception` is
    exactly right: an escaping traceback would break that contract, and the
    hand-listed tuples this replaces let six realistic failure classes through.

    `config` is initialised before the try because load_config() itself can
    raise something other than ConfigError, and the recovery path reads it.
    """
    config = None
    try:
        config = load_config()
        async with connected(config) as client:
            return await work(client, config)
    except (ConfigError, TelegramError, DeliveryError) as err:
        return [str(err)]
    except Exception as err:
        return [explain(err, config.chat_id if config else "<unknown>")]


UNKNOWN_SENDER = "unknown sender"


def sender_name(sender) -> str:
    """A human label for whoever posted, without assuming which kind of peer it is."""
    if sender is None:
        return UNKNOWN_SENDER
    parts = [getattr(sender, "first_name", None), getattr(sender, "last_name", None)]
    name = " ".join(part for part in parts if part).strip()
    if name:
        return name
    username = getattr(sender, "username", None)
    if username:
        return f"@{username}"
    title = getattr(sender, "title", None)  # a channel or group posting as itself
    return title or UNKNOWN_SENDER


async def fetch_sender(message) -> str:
    """The sender's name, or `unknown sender` -- never a reason to lose the image."""
    try:
        return sender_name(await message.get_sender())
    except Exception:
        return UNKNOWN_SENDER


def describe(message, original: Path, sender: str = UNKNOWN_SENDER) -> str:
    """The text block that travels with every image.

    The path we wrote comes first; the two attacker-controlled fields, the
    sender's display name and the caption, are quoted. Both are arbitrary text
    from a Telegram group -- any member picks their own name -- and they arrive
    beside an instruction telling Claude to open the path this line names, so
    neither may add a second `original:` field or break the line in two.
    repr() takes care of both, newline included.
    """
    caption = (getattr(message, "message", "") or "").strip()
    stamp = getattr(message, "date", None)
    parts = [
        f"original: {original}",
        f"message {message.id}",
        stamp.strftime("%Y-%m-%d %H:%M:%S %Z").strip() if stamp else "unknown time",
        f"sender: {sender!r}",
        f"caption: {caption!r}" if caption else "no caption",
    ]
    return " · ".join(parts)


async def _deliver(client, message, config) -> list:
    raw = await download(client, message)
    if raw is None:
        # download_media is Optional[bytes]; None here used to reach
        # save_original and raise TypeError out of the tool.
        raise DeliveryError(
            f"Telegram returned no data for message {message.id}. "
            "It may no longer be downloadable -- try posting the screenshot again."
        )
    sender = await fetch_sender(message)
    try:
        original = save_original(raw, config.image_dir, message.id)
        return [Image(data=downscale(raw), format="jpeg"), describe(message, original, sender)]
    except Exception as err:
        # Disk and Pillow raise OSError and ValueError too, and explain() would
        # blame the network or the chat id for a full disk or a truncated file.
        raise DeliveryError(f"Got the image but could not write or convert it: {err}") from err


# The `-> list` return annotation on both tools is bare on purpose. mcp's
# _try_create_model_and_schema finds no element type on a bare `list`, so
# output_schema stays None and the mixed [Image, str] result is converted as
# content blocks. Narrowing it to `list[Image | str]` sets wrap_output=True,
# and every *successful* call then fails pydantic validation.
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

    async def work(client, config):
        message = await latest_photo(client, config.chat_id)
        if message is None:
            return [f"No photo in the last {SEARCH_WINDOW} messages of the group."]
        return await _deliver(client, message, config)

    return await _run_tool(work)


@mcp.tool()  # `-> list` stays bare; see the note above get_latest_image
async def wait_for_next_image(timeout_seconds: int = DEFAULT_TIMEOUT) -> list:
    """Blocks until a new image is posted to the group, then returns it.

    Use this when the user is about to send a screenshot. It notes the group's
    newest message when the call starts and returns the first photo after that,
    so it never hands back something you have already seen in this call.

    Args:
        timeout_seconds: how long to wait, clamped to 1-240 seconds.

    Waiting costs no tokens -- the process idles on a socket. If nothing arrives
    it returns a sentence saying so; call it again to keep waiting.
    """
    seconds = clamp(timeout_seconds)

    async def work(client, config):
        # Listen first, read the baseline second. The baseline read is a round
        # trip, and a photo posted during it would otherwise fall into the gap:
        # too late for the response, too early for a handler registered
        # afterwards. The watcher buffers from registration and filters against
        # the baseline once it has one.
        async with watch_photos(client, config.chat_id) as watcher:
            after_id = await baseline_id(client, config.chat_id)
            message = await watcher.wait(after_id, seconds)
        if message is None:
            return [f"No new image arrived in {seconds} seconds."]
        return await _deliver(client, message, config)

    return await _run_tool(work)


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
