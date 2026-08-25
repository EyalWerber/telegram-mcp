# Known issues

Findings that survived review with a decision to leave them, so the next person
does not rediscover them. Each says what breaks and when.

## Deferred deliberately

**`SERVER_ROOT` assumes an editable install.** `config.py` derives the server
directory from `Path(__file__).resolve().parents[2]`, which is correct for
`src/telegram_mcp/config.py` in this repo. Under a plain `pip install .` the
package lands in `site-packages` and `.env`, `session/` and `images/` all move
under `<venv>/Lib`, where nobody looks — the failure presents as
`TELEGRAM_API_ID is missing from <venv>\Lib\.env`. The README documents only
`pip install -e .`, which is how it is installed here. Fix when this is ever
packaged for someone else: a `TELEGRAM_MCP_HOME` override, or fall back to the
directory holding the `.env` that `dotenv.find_dotenv()` finds.

**In-process contention blocks silently.** Two tool calls in the same server
process queue on `_process_lock` with no timeout and never see `SESSION_BUSY`.
A second call arriving behind a 240 s `wait_for_next_image` waits the full time
with no message and can blow the MCP client's own tool timeout — the thing
`clamp()` exists to respect. Cross-process contention gets an honest immediate
sentence; in-process gets silence.

**A discarded client is never disconnected.** `SQLiteSession.__init__` opens the
file. If `connect()` raises, the old client is dropped without `_shutdown`, and
if the rebuilt client's `connect()` also raises, its handle outlives the
lockfile release — defeating the "the file is free between calls" property the
per-call locking rests on, until the process makes one successful call.

**A SIGKILLed process locks everyone out for ten minutes** while telling them
"try again in a moment". The PID is written into the lockfile and never read
back; a liveness check on it would close the window.

**An `OSError` out of `load_config()` reads as a network failure.** An
unreadable `.env` returns `Could not reach Telegram: [Errno 13] Permission
denied: .env. Check the network and try again.` The `UnboundLocalError` this
replaced is genuinely gone, but the sentence misclassifies in the same way the
`explain()` finding objected to.

**Every `InvalidBufferError` maps to `NO_SESSION`.** Only code 404 is a dead
auth key; code 429 is a transport-level flood. A user hitting 429 is sent to
re-run the login for no reason.

**The login opens the session file without taking `session_guard`** — the one
remaining way two handles on it can coexist, and logging in from two places is
exactly what produces `AuthKeyDuplicatedError`.

**`login.py`'s `client.start()` sits outside its `try`**, so an
`ApiIdInvalidError` gives a raw traceback and skips the disconnect.

**`save_original` hardcodes `.jpg`** regardless of the real format, where the
spec says `<message_id>.<ext>`. A PNG original is written under a `.jpg` name.

**A bare `NewMessage()` receives updates for every chat the account is in** for
the length of a wait, discarding all but one. Correct — resolving a `chats=`
filter is what failed silently before — but noisier than necessary.

## Untested, argued from Telethon's source

No Telegram account was available while this was built, so three properties are
reasoned rather than observed. The first has no test at all because nothing in
the fakes makes `connect()` raise:

- Reconnect-after-disconnect on a reused client, and the rebuild fallback.
- `get_dialogs()` caching a supergroup's access hash so its id resolves later.
- sqlite error strings never carrying the session path.

## Never verified against real Telegram

The whole live path: a real `get_latest_image` against the group, a real wait,
and `claude mcp add --scope user`. The suite runs entirely against fakes by
design. See the plan's Task 7 for the steps and what each should print.
