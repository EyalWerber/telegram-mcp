"""Sign in once, from a terminal.

A phone number, an SMS code, and possibly a two-factor password are not things
to type into a chat transcript, so this deliberately lives outside the MCP
server. Telethon's `start()` does the prompting; all this adds is a readable
failure when the .env is not filled in yet.
"""

from __future__ import annotations

from telethon import TelegramClient

from telegram_mcp.config import ConfigError, load_config


async def confirm_chat(client, chat_id: int) -> str:
    """Cache the group's access hash, and read its name back.

    A supergroup (`-100...`) cannot be resolved by an account whose session has
    never listed its dialogs: `get_input_entity` falls back to a
    `GetChannelsRequest` with `access_hash=0`, which a user account may not
    make, and it raises ValueError. Telegram converts a basic group into a
    supergroup as soon as a bot joins it or it grows, so without this every
    tool call from a fresh session fails -- and the server can only guess that
    the chat id is wrong, while the chat id is perfectly correct.

    Listing the dialogs once here fills that cache, and it is the only moment
    someone is sitting at a terminal to read the answer.
    """
    await client.get_dialogs()
    entity = await client.get_entity(chat_id)
    return (
        getattr(entity, "title", None)
        or getattr(entity, "username", None)
        or str(chat_id)
    )


def main() -> int:
    try:
        config = load_config()
    except ConfigError as err:
        print(str(err))
        return 1

    config.session_path.parent.mkdir(parents=True, exist_ok=True)
    client = TelegramClient(str(config.session_path), config.api_id, config.api_hash)
    client.start()
    try:
        title = client.loop.run_until_complete(confirm_chat(client, config.chat_id))
    except Exception as err:
        print(f"Signed in, and the session was written to {config.session_path}.")
        print(f"But TELEGRAM_CHAT_ID {config.chat_id} could not be found: {err}")
        print(
            "Check TELEGRAM_CHAT_ID in .env, and that this account is a member "
            "of that group. The server cannot read a group it cannot resolve."
        )
        return 1
    finally:
        client.disconnect()

    print(f"Signed in. Session written to {config.session_path}")
    print(f"Reading images from: {title} ({config.chat_id})")
    print("You can now use the telegram-mcp server; it will not ask again.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
