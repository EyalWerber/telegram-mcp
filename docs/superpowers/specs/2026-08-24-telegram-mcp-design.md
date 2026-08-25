# telegram-mcp — design

Date: 2026-08-24
Status: approved for planning

## Purpose

Let Claude see a screenshot the moment it lands in a Telegram group, without the
user copying and pasting it into the conversation.

The user photographs an iPad screen with a Shortcut that posts to a private
Telegram group. Claude needs to read that image back. This server is the return
path.

## Why a user account, not the bot

The images are posted *by* a bot. `getUpdates` never returns a bot's own
outgoing messages, so no bot token can read them back. The only Telegram API
that can read a group's history is MTProto with a user account — Telethon.

This is the whole reason the server exists rather than a ten-line `requests`
script.

## Scope

In scope: receiving images from one configured group.

Out of scope, deliberately: sending messages, reading text, listing chats,
watching several chats, downloading non-image media. Each is a small addition
later if it is ever wanted; none is built now.

## Placement

`mcp-tools/telegram-mcp/`, its own git repository, following `git-mcp`:

```
telegram-mcp/
  pyproject.toml
  README.md
  .env.example
  .gitignore
  src/telegram_mcp/
    __init__.py
    server.py        # MCP tool definitions, argument validation, error text
    client.py        # Telethon session lifecycle, chat resolution, fetching
    images.py        # download, downscale, encode, persist
    login.py         # interactive one-time login script
  tests/
```

Dependencies: `mcp[cli]>=2.0`, `telethon>=1.36`, `pillow>=10`,
`python-dotenv>=1.0`. Dev: `pytest>=8`.

Console scripts:

- `telegram-mcp = telegram_mcp.server:main`
- `telegram-mcp-login = telegram_mcp.login:main`

## Configuration

Project-local `.env` in the server directory, per the workspace rule that
secrets live in project-local `.env` files and never in docs, prompts, or
tickets. The server is installed once and used from every project, so this file
is in effect the global credential home.

| Key | Meaning |
| --- | --- |
| `TELEGRAM_API_ID` | From my.telegram.org |
| `TELEGRAM_API_HASH` | From my.telegram.org |
| `TELEGRAM_CHAT_ID` | The one group this server reads |
| `TELEGRAM_IMAGE_DIR` | Optional. Where originals are kept. Defaults to `images/` in the server directory |

`.env`, `session/`, and `images/` are all gitignored.

## Authentication

Logging in requires a phone number, a code Telegram sends, and possibly a
two-factor password. None of that should pass through a chat transcript, so the
MCP server never prompts for it.

Instead `telegram-mcp-login` is run once by the user in a terminal. It reads the
api id and hash from `.env`, walks the Telethon login, and writes
`session/telegram.session`.

The server only ever *uses* an existing session. If the session file is missing,
or Telegram rejects it as expired, every tool returns the same actionable
message — "no valid Telegram session; run `telegram-mcp-login` in a terminal" —
rather than hanging on a prompt no one can answer.

## Tools

### `get_latest_image()`

Returns the most recent photo in the configured group.

Searches backwards from the newest message over a bounded window (200 messages)
for one carrying a photo. If none is found in that window it returns a text
result saying so rather than scanning the whole history.

### `wait_for_next_image(timeout_seconds: int = 120)`

Reads the group's newest message id at the moment it is called, holds that in
memory, and returns the first image with a higher id. On timeout it returns text
saying that nothing new arrived and how long it waited — a normal outcome, not
an error.

Nothing is persisted. Two sessions waiting at once both receive the next
screenshot, and a session that is not waiting misses nothing it was owed. See
"No shared state" below.

`timeout_seconds` is clamped to 1–240. The ceiling sits below the MCP client's
default tool timeout (`MCP_TOOL_TIMEOUT`, 300 s) so a long wait returns a clean
"nothing arrived" rather than a client-side timeout error.

Implementation is a Telethon `NewMessage` handler raced against
`asyncio.wait_for`, not polling.

### Return shape (both tools)

Two content blocks:

1. The image, JPEG, long edge scaled down to at most 1568 px. Anything larger is
   downscaled before Claude sees it anyway, so sending more only costs tokens.
   Images already smaller are left alone rather than upscaled.
2. A text block: message id, timestamp, sender, caption if any, and the absolute
   path to the untouched original.

The original is written to the image directory as `<message_id>.<ext>` and never
deleted by the server. It exists so that when the downscale loses fine print,
Claude can crop the full-resolution file and look again.

## No shared state

An earlier draft persisted a `last_seen_id` next to the session file. That is
rejected: one server install serves every project, so the marker would be shared
across unrelated sessions. A session in another project calling the tool would
consume a screenshot and advance the marker, and this session's wait would then
treat that image as already delivered and hang until the next post.

Both tools are therefore stateless. `wait_for_next_image` keeps its baseline id
in memory for the duration of the one call. Nothing is written, nothing is
shared, and no session can eat another's image.

The cost is that two calls in a row can return the same picture. That is the
correct trade: a duplicate is visible and harmless, a swallowed image is silent.

## Error handling

Every failure returns text a reader can act on, never a traceback:

- No session, or session expired → run `telegram-mcp-login`.
- `TELEGRAM_API_ID` / `TELEGRAM_API_HASH` / `TELEGRAM_CHAT_ID` missing → name the
  key and the file it belongs in.
- Chat not found or not accessible to this account → say which id failed.
- No photo in the search window → say how far back it looked.
- Telethon `FloodWaitError` → report the number of seconds Telegram demands.

A token or session string must never appear in an error message.

## Testing

TDD throughout, against a faked Telethon client. The suite makes no network
calls and needs no Telegram account, so it runs in CI and on a fresh clone.

Unit coverage:

- Downscale: oversized images shrink to the cap and keep their aspect ratio;
  small images pass through untouched.
- `wait_for_next_image` returns an image posted after the call began, and
  ignores one that was already the newest when it started.
- Each error path above produces its documented message.
- Tool wiring: both tools return the two expected content blocks given a fake
  message carrying a photo.
- `timeout_seconds` clamping at both ends (1 and 240).

One manual smoke test after the user's login: post a screenshot from the iPad,
call `get_latest_image`, confirm the picture is the screenshot and the original
file exists at the reported path.

## Installation

```
claude mcp add --scope user telegram -- <venv python> -m telegram_mcp.server
```

User scope, so every project gets the server without per-project configuration.

## Risks

The session file is a full login to the user's Telegram account. It is
gitignored and lives only on this machine; anyone with the file has that
account's message access. This is inherent to reading a bot's own posts and was
accepted knowingly when the user-account route was chosen over the alternatives.
