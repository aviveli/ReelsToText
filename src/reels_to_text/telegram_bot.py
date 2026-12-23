"""Private Telegram bot that runs on the operator's PC with long polling."""

import argparse
import asyncio
import logging
import os
import re
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass
from html import unescape
from io import TextIOWrapper
from pathlib import Path
from typing import Any, Protocol

from reels_to_text.final_reply import render_telegram_reply
from reels_to_text.link_extraction import (
    LinkAcquisitionError,
    LinkExtractionError,
    LinkExtractionSettings,
    LinkStage,
    extract_social_link,
)
from reels_to_text.models import ExtractionResult
from reels_to_text.soclip import parse_social_video_url
from reels_to_text.telegram_allowlist import (
    DEFAULT_ALLOWLIST_PATH,
    Allowlist,
    AllowlistError,
    add_user,
    deny_user,
    load_allowlist,
    parse_user_id,
    read_allowlist,
    remove_user,
)

TOKEN_ENV = "TELEGRAM_BOT_TOKEN"
MAX_MESSAGE_CHARS = 4096
POLL_TIMEOUT_SECONDS = 50
RETRY_DELAY_SECONDS = 5.0
_TOKEN_PATTERN = re.compile(r"[0-9]{5,20}:[A-Za-z0-9_-]{30,}")
_URL_PATTERN = re.compile(r"https?://\S+", re.IGNORECASE)
_TAG_PATTERN = re.compile(r"<[^>]+>")
_CLI_FALLBACK = (
    "אם יש לכם גישה לסרטון, שמרו אותו במחשב שמריץ את הבוט והריצו עליו את reels-to-text extract."
)

HELP_MESSAGE = (
    "שלום! שלחו לי קישור ציבורי לסרטון מ-Instagram, TikTok או Facebook, "
    "ואחזיר המלצות בעברית.\n\n"
    "הבוט רץ על המחשב של המפעיל. הקישור נשלח לשירות SoClip לצורך הורדת הסרטון, "
    "וחלקים נבחרים מהדיבור, מהכתוביות, מתיאור הפוסט ומתמונות מהסרטון עשויים להישלח "
    "ל-Copilot לצורך ניתוח.\n\n"
    "פוסטים פרטיים או כאלה שדורשים התחברות אינם נתמכים, ומעבדים בקשה אחת בכל פעם."
)
ACK_MESSAGE = "קיבלתי את הקישור. מוריד את הסרטון…"
EXTRACTING_MESSAGE = "הסרטון הורד. מחלץ המלצות, זה יכול לקחת כמה דקות…"
DONE_MESSAGE = "סיימתי ✅ ההמלצות בהודעה הבאה."
BUSY_MESSAGE = "אני מעבד כרגע בקשה אחרת. נסו לשלוח את הקישור שוב בעוד כמה דקות."
UNSUPPORTED_MESSAGE = "הקישור לא נתמך. שלחו קישור ציבורי לסרטון מ-Instagram, TikTok או Facebook."
NO_LINK_MESSAGE = "לא מצאתי קישור בהודעה. שלחו קישור ציבורי לסרטון מ-Instagram, TikTok או Facebook."
DOWNLOAD_FAILED_MESSAGE = (
    "לא הצלחתי להוריד את הסרטון, ולכן העיבוד לא התחיל. ייתכן שהסרטון הוסר, "
    "אינו זמין או מוגבל. " + _CLI_FALLBACK
)
PRIVATE_MESSAGE = "הפוסט פרטי או דורש התחברות, ולכן אין לי גישה אליו. " + _CLI_FALLBACK
EXTRACTION_FAILED_MESSAGE = (
    "הסרטון הורד, אבל חילוץ ההמלצות נכשל. זו תקלה ולא תוצאה ריקה. נסו שוב מאוחר יותר."
)
UNEXPECTED_FAILURE_MESSAGE = "משהו השתבש ולא נוצרה תוצאה. נסו שוב מאוחר יותר."
REQUEST_SENT_MESSAGE = (
    "אין לך עדיין גישה לבוט. שלחתי את בקשת הגישה שלך למנהלי הבוט, ואעדכן כשתאושר."
)
REQUEST_PENDING_MESSAGE = "בקשת הגישה שלך עדיין ממתינה לאישור."
REQUEST_UNAVAILABLE_MESSAGE = "אין לך גישה לבוט, וכרגע אי אפשר לשלוח בקשת גישה. פנו לבעל הבוט."
ACCESS_APPROVED_MESSAGE = "הגישה שלך לבוט אושרה ✅\n\n" + HELP_MESSAGE
ACCESS_DENIED_MESSAGE = "בקשת הגישה שלך לבוט לא אושרה."
APPROVE_LABEL = "✅ אישור"
DENY_LABEL = "❌ דחייה"
NOT_ADMIN_ANSWER = "רק מנהלי הבוט יכולים לאשר בקשות."
ALREADY_HANDLED_ANSWER = "הבקשה כבר טופלה."
DECISION_FAILED_ANSWER = "שמירת ההחלטה נכשלה. פרטים במסוף של הבוט."
_CALLBACK_PATTERN = re.compile(r"(approve|deny):([0-9]{1,19})")

log = logging.getLogger("reels_to_text.telegram_bot")


class ConfigurationError(RuntimeError):
    """Local bot configuration prevents polling."""


def read_token(environ: dict[str, str] | None = None) -> str:
    token = (os.environ if environ is None else environ).get(TOKEN_ENV, "").strip()
    if not token:
        raise ConfigurationError(f"Set the {TOKEN_ENV} user environment variable first.")
    if not _TOKEN_PATTERN.fullmatch(token):
        raise ConfigurationError(f"{TOKEN_ENV} does not look like a Telegram bot token.")
    return token


@dataclass(frozen=True)
class IncomingMessage:
    chat_id: int
    chat_type: str
    user_id: int
    text: str
    first_name: str = ""
    last_name: str = ""
    username: str = ""

    @property
    def display_name(self) -> str:
        return " ".join(part for part in (self.first_name, self.last_name) if part) or "(no name)"


@dataclass(frozen=True)
class IncomingCallback:
    callback_id: str
    user_id: int
    data: str


Buttons = list[tuple[str, str]]


class Transport(Protocol):
    async def send_message(
        self, chat_id: int, text: str, buttons: Buttons | None = None, html: bool = False
    ) -> int: ...

    async def edit_message(self, chat_id: int, message_id: int, text: str) -> None: ...

    async def answer_callback(self, callback_id: str, text: str) -> None: ...


@dataclass
class _AccessRequest:
    requester: IncomingMessage
    notices: list[tuple[int, int]]


class ReplyOutput(Protocol):
    result: ExtractionResult
    source_url: str | None
    cleanup_errors: list[str]
    operational_errors: list[str]


Extractor = Callable[[str, Callable[[LinkStage], None]], ReplyOutput]


def split_message(text: str, limit: int = MAX_MESSAGE_CHARS) -> list[str]:
    """Split at paragraph, then line, then hard boundaries; preserve order and content."""
    chunks: list[str] = []
    remaining = text.strip()
    while len(remaining) > limit:
        window = remaining[:limit]
        cut = window.rfind("\n\n")
        if cut <= 0:
            cut = window.rfind("\n")
        if cut <= 0:
            cut = limit
        chunks.append(remaining[:cut].rstrip())
        remaining = remaining[cut:].lstrip("\n")
    if remaining:
        chunks.append(remaining)
    return chunks


async def _run_in_daemon_thread(function: Callable[[], Any]) -> Any:
    """Run blocking work without delaying polling or blocking a forced process exit."""
    loop = asyncio.get_running_loop()
    future: asyncio.Future[Any] = loop.create_future()

    def settle(result: Any, error: BaseException | None) -> None:
        if future.done():
            return
        if error is not None:
            future.set_exception(error)
        else:
            future.set_result(result)

    def target() -> None:
        try:
            result, error = function(), None
        except BaseException as caught:  # noqa: BLE001 - forwarded to the awaiting task
            result, error = None, caught
        try:
            loop.call_soon_threadsafe(settle, result, error)
        except RuntimeError:
            pass

    threading.Thread(target=target, name="reels-to-text-extraction", daemon=True).start()
    return await future


class BotService:
    """Authorize private messages, run one extraction at a time, and report to its chat."""

    def __init__(
        self,
        transport: Transport,
        extractor: Extractor,
        allowlist_path: Path = DEFAULT_ALLOWLIST_PATH,
    ) -> None:
        self._transport = transport
        self._extractor = extractor
        self._allowlist_path = allowlist_path
        self._job: asyncio.Task[None] | None = None
        self._requests: dict[int, _AccessRequest] = {}

    @property
    def busy(self) -> bool:
        return self._job is not None and not self._job.done()

    async def wait_for_active_job(self) -> None:
        if self._job is not None:
            await asyncio.shield(self._job)

    async def handle(self, message: IncomingMessage) -> None:
        if message.chat_type != "private":
            log.info("Ignored a message outside a private chat.")
            return
        try:
            allowed = load_allowlist(self._allowlist_path)
        except AllowlistError as error:
            log.error("Rejected a message because the allowlist is invalid: %s", error)
            return
        if message.user_id not in allowed.users:
            await self._request_access(message, allowed.admins, allowed.denied)
            return
        # The user may have been approved locally while a Telegram request was pending.
        self._requests.pop(message.user_id, None)
        text = message.text.strip()
        if text.split(maxsplit=1)[:1] in (["/start"], ["/help"]):
            await self._send(message.chat_id, HELP_MESSAGE)
            return
        match = _URL_PATTERN.search(text)
        if match is None:
            await self._send(message.chat_id, NO_LINK_MESSAGE)
            return
        url = match.group(0)
        try:
            parse_social_video_url(url)
        except ValueError:
            await self._send(message.chat_id, UNSUPPORTED_MESSAGE)
            return
        if self.busy:
            await self._send(message.chat_id, BUSY_MESSAGE)
            return
        # Reserve the single job slot before any await so no other update can start work.
        self._job = asyncio.create_task(self._run_job(message.chat_id, url))

    async def _request_access(
        self, message: IncomingMessage, admins: tuple[int, ...], denied: tuple[int, ...]
    ) -> None:
        user_id = message.user_id
        if user_id in denied:
            log.info("Ignored a message from denied Telegram user %s.", user_id)
            return
        if user_id in self._requests:
            await self._send(message.chat_id, REQUEST_PENDING_MESSAGE)
            return
        username = f"@{message.username}" if message.username else "(no username)"
        # Reserve before any await so repeated messages cannot notify admins twice.
        request = self._requests[user_id] = _AccessRequest(message, [])
        notice = (
            f"בקשת גישה חדשה לבוט\nשם: {message.display_name}\nמשתמש: {username}\nמזהה: {user_id}"
        )
        buttons = [(APPROVE_LABEL, f"approve:{user_id}"), (DENY_LABEL, f"deny:{user_id}")]
        for admin in admins:
            message_id = await self._send(admin, notice, buttons)
            if message_id is not None:
                request.notices.append((admin, message_id))
        if not request.notices:
            del self._requests[user_id]
            log.warning(
                "Access request from %s (%s, ID %s) could not reach an admin. "
                "To approve them, run: reels-to-text-bot allow add %s",
                message.display_name,
                username,
                user_id,
                user_id,
            )
            await self._send(message.chat_id, REQUEST_UNAVAILABLE_MESSAGE)
            return
        log.info("Sent an access request from %s (ID %s) to admins.", username, user_id)
        await self._send(message.chat_id, REQUEST_SENT_MESSAGE)

    async def handle_callback(self, callback: IncomingCallback) -> None:
        match = _CALLBACK_PATTERN.fullmatch(callback.data)
        if match is None:
            await self._answer(callback.callback_id, ALREADY_HANDLED_ANSWER)
            return
        action, requester_id = match[1], int(match[2])
        try:
            admins = read_allowlist(self._allowlist_path).admins
        except AllowlistError as error:
            log.error("Ignored a decision because the allowlist is invalid: %s", error)
            await self._answer(callback.callback_id, DECISION_FAILED_ANSWER)
            return
        if callback.user_id not in admins:
            log.warning("Ignored a decision from non-admin Telegram user %s.", callback.user_id)
            await self._answer(callback.callback_id, NOT_ADMIN_ANSWER)
            return
        request = self._requests.get(requester_id)
        if request is None:
            await self._answer(callback.callback_id, ALREADY_HANDLED_ANSWER)
            return
        try:
            if action == "approve":
                add_user(self._allowlist_path, requester_id)
            else:
                deny_user(self._allowlist_path, requester_id)
        except (AllowlistError, OSError) as error:
            log.error("Could not save the access decision: %s", error)
            await self._answer(callback.callback_id, DECISION_FAILED_ANSWER)
            return
        del self._requests[requester_id]
        approved = action == "approve"
        requester = request.requester
        log.info(
            "Admin %s %s access for %s (ID %s).",
            callback.user_id,
            "approved" if approved else "denied",
            requester.display_name,
            requester_id,
        )
        verdict = "✅ אושר" if approved else "❌ נדחה"
        outcome = f"{verdict}: {requester.display_name} (מזהה {requester_id})"
        await self._answer(callback.callback_id, outcome)
        for admin_chat, message_id in request.notices:
            try:
                await self._transport.edit_message(admin_chat, message_id, outcome)
            except Exception as error:  # noqa: BLE001 - stale notices are cosmetic
                log.warning("Could not update an admin notice: %s", type(error).__name__)
        await self._send(
            requester.chat_id, ACCESS_APPROVED_MESSAGE if approved else ACCESS_DENIED_MESSAGE
        )

    async def _answer(self, callback_id: str, text: str) -> None:
        try:
            await self._transport.answer_callback(callback_id, text)
        except Exception as error:  # noqa: BLE001 - delivery failures are logged locally
            log.warning("Could not answer a button press: %s", type(error).__name__)

    async def _send(self, chat_id: int, text: str, buttons: Buttons | None = None) -> int | None:
        try:
            return await self._transport.send_message(chat_id, text, buttons)
        except Exception as error:  # noqa: BLE001 - delivery failures are logged locally
            log.error("Could not send a Telegram message: %s", type(error).__name__)
            return None

    async def _status(self, chat_id: int, message_id: int | None, text: str) -> None:
        if message_id is None:
            await self._send(chat_id, text)
            return
        try:
            await self._transport.edit_message(chat_id, message_id, text)
        except Exception as error:  # noqa: BLE001 - fall back to a new message
            log.warning("Could not edit the status message: %s", type(error).__name__)
            await self._send(chat_id, text)

    async def _run_job(self, chat_id: int, url: str) -> None:
        loop = asyncio.get_running_loop()
        status_id = await self._send(chat_id, ACK_MESSAGE)
        progress: list[asyncio.Future[None]] = []

        def on_stage(stage: LinkStage) -> None:
            if stage == "extracting":
                progress.append(
                    asyncio.wrap_future(
                        asyncio.run_coroutine_threadsafe(
                            self._status(chat_id, status_id, EXTRACTING_MESSAGE), loop
                        ),
                        loop=loop,
                    )
                )

        failure: str | None = None
        output: ReplyOutput | None = None
        try:
            output = await _run_in_daemon_thread(lambda: self._extractor(url, on_stage))
        except LinkAcquisitionError as error:
            log.warning("Video acquisition failed: %s", error)
            failure = PRIVATE_MESSAGE if error.private else DOWNLOAD_FAILED_MESSAGE
        except LinkExtractionError as error:
            log.error("Extraction failed after acquisition: %s", error)
            failure = EXTRACTION_FAILED_MESSAGE
        except Exception:
            log.exception("Unexpected failure while processing a link.")
            failure = UNEXPECTED_FAILURE_MESSAGE
        if progress:
            await asyncio.gather(*progress, return_exceptions=True)
        if output is None:
            await self._status(chat_id, status_id, failure or UNEXPECTED_FAILURE_MESSAGE)
            return
        for issue in [*output.cleanup_errors, *output.operational_errors]:
            log.warning("Extraction succeeded with a local issue: %s", issue)
        await self._status(chat_id, status_id, DONE_MESSAGE)
        reply = render_telegram_reply(output.result, source_url=output.source_url)
        for chunk in split_message(reply):
            await self._send_formatted(chat_id, chunk)

    async def _send_formatted(self, chat_id: int, chunk: str) -> None:
        try:
            await self._transport.send_message(chat_id, chunk, html=True)
        except Exception as error:  # noqa: BLE001 - retry without formatting
            log.warning(
                "Telegram rejected a formatted reply (%s); resending as plain text.",
                type(error).__name__,
            )
            await self._send(chat_id, unescape(_TAG_PATTERN.sub("", chunk)))


def incoming_from_update(update: Any) -> IncomingMessage | IncomingCallback | None:
    callback = getattr(update, "callback_query", None)
    if callback is not None:
        return IncomingCallback(
            callback_id=callback.id, user_id=callback.from_user.id, data=callback.data or ""
        )
    message = getattr(update, "message", None)
    if message is None or message.from_user is None:
        return None
    sender = message.from_user
    return IncomingMessage(
        chat_id=message.chat.id,
        chat_type=message.chat.type,
        user_id=sender.id,
        text=message.text or message.caption or "",
        first_name=sender.first_name or "",
        last_name=sender.last_name or "",
        username=sender.username or "",
    )


class TelegramTransport:
    def __init__(self, bot: Any) -> None:
        self._bot = bot

    async def send_message(
        self, chat_id: int, text: str, buttons: Buttons | None = None, html: bool = False
    ) -> int:
        markup = None
        if buttons:
            from telegram import InlineKeyboardButton, InlineKeyboardMarkup

            markup = InlineKeyboardMarkup(
                [[InlineKeyboardButton(label, callback_data=data) for label, data in buttons]]
            )
        sent = await self._bot.send_message(
            chat_id=chat_id, text=text, reply_markup=markup, parse_mode="HTML" if html else None
        )
        return sent.message_id

    async def edit_message(self, chat_id: int, message_id: int, text: str) -> None:
        # Omitting reply_markup also removes any inline buttons.
        await self._bot.edit_message_text(text=text, chat_id=chat_id, message_id=message_id)

    async def answer_callback(self, callback_id: str, text: str) -> None:
        await self._bot.answer_callback_query(callback_query_id=callback_id, text=text)


async def poll_updates(bot: Any, service: BotService, stop: asyncio.Event) -> None:
    """Fetch updates with Telegram long polling; no webhook or inbound endpoint is used."""
    from telegram.error import Conflict, Forbidden, InvalidToken, NetworkError

    offset: int | None = None
    while not stop.is_set():
        try:
            updates = await bot.get_updates(
                offset=offset,
                timeout=POLL_TIMEOUT_SECONDS,
                allowed_updates=["message", "callback_query"],
            )
        except (InvalidToken, Forbidden):
            raise ConfigurationError("Telegram rejected the bot token.") from None
        except Conflict:
            raise ConfigurationError(
                "Another process is already receiving updates for this bot."
            ) from None
        except NetworkError as error:
            log.warning("Telegram polling failed (%s); retrying.", type(error).__name__)
            await asyncio.sleep(RETRY_DELAY_SECONDS)
            continue
        for update in updates:
            offset = update.update_id + 1
            incoming = incoming_from_update(update)
            if isinstance(incoming, IncomingCallback):
                await service.handle_callback(incoming)
            elif incoming is not None:
                await service.handle(incoming)


class _RedactingFormatter(logging.Formatter):
    def __init__(self, secret: str) -> None:
        super().__init__("%(asctime)s %(levelname)s %(message)s", "%H:%M:%S")
        self._secret = secret

    def format(self, record: logging.LogRecord) -> str:
        return super().format(record).replace(self._secret, "[redacted]")


def _configure_logging(token: str) -> None:
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(_RedactingFormatter(token))
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
    # HTTP client request logs contain the bot token in their URLs.
    for name in ("httpx", "httpcore", "telegram"):
        logging.getLogger(name).setLevel(logging.WARNING)


async def _serve(token: str, allowlist_path: Path) -> None:
    from telegram import Bot
    from telegram.error import InvalidToken, NetworkError

    try:
        async with Bot(token) as bot:
            service = BotService(
                TelegramTransport(bot),
                lambda url, on_stage: extract_social_link(url, LinkExtractionSettings(), on_stage),
                allowlist_path,
            )
            log.info("Bot @%s is polling Telegram. Press Ctrl+C to stop.", bot.username)
            try:
                await poll_updates(bot, service, asyncio.Event())
            except asyncio.CancelledError:
                if service.busy:
                    log.info(
                        "Waiting for the active extraction to finish. "
                        "Press Ctrl+C again to stop immediately without a reply."
                    )
                    await service.wait_for_active_job()
                raise
    except InvalidToken:
        raise ConfigurationError("Telegram rejected the bot token.") from None
    except NetworkError as error:
        raise ConfigurationError(
            f"Could not reach Telegram at startup ({type(error).__name__})."
        ) from None


def _run(allowlist_path: Path) -> int:
    try:
        token = read_token()
        approved = load_allowlist(allowlist_path)
    except ConfigurationError as error:
        print(f"Configuration error: {error}", file=sys.stderr)
        return 1
    except AllowlistError as error:
        print(
            f"Configuration error: {error} Add yourself with: "
            "reels-to-text-bot allow add <id> --admin",
            file=sys.stderr,
        )
        return 1
    try:
        import telegram  # noqa: F401
    except ImportError:
        print(
            "The Telegram extra is not installed. Run: python -m pip install -e '.[telegram]'",
            file=sys.stderr,
        )
        return 1
    _configure_logging(token)
    log.info(
        "Approved users: %d; admins: %d. Allowlist changes apply without a restart.",
        len(approved.users),
        len(approved.admins),
    )
    if not approved.admins:
        log.warning(
            "No admins: access requests are only logged here. "
            "Make yourself admin with: reels-to-text-bot allow add <id> --admin"
        )
    try:
        asyncio.run(_serve(token, allowlist_path))
    except ConfigurationError as error:
        log.error("Configuration error: %s", error)
        return 1
    except KeyboardInterrupt:
        log.info("Bot stopped.")
    return 0


def _allow(action: str, user_id: str | None, admin: bool, allowlist_path: Path) -> int:
    try:
        if action == "list":
            current = read_allowlist(allowlist_path) if allowlist_path.exists() else Allowlist()
            for item in current.users:
                print(f"{item} (admin)" if item in current.admins else item)
            for item in current.denied:
                print(f"{item} (denied)")
            if not current.users:
                print(f"No approved users in {allowlist_path}.", file=sys.stderr)
            return 0
        assert user_id is not None
        parsed = parse_user_id(user_id)
        if action == "add":
            outcome = add_user(allowlist_path, parsed, admin=admin)
            role = "admin" if admin else "user"
            print(
                {
                    "added": f"Added {parsed} as {role}.",
                    "updated": f"{parsed} is now an admin.",
                    "unchanged": f"{parsed} is already approved.",
                }[outcome]
            )
            return 0
        changed = remove_user(allowlist_path, parsed)
        print(f"Removed {parsed}." if changed else f"{parsed} was not on the allowlist.")
        if changed and not read_allowlist(allowlist_path).users:
            print("The allowlist is now empty; the bot rejects all messages.", file=sys.stderr)
        return 0
    except (ValueError, AllowlistError, OSError) as error:
        print(f"Allowlist unchanged: {error}", file=sys.stderr)
        return 1


def main(argv: list[str] | None = None, *, allowlist_path: Path = DEFAULT_ALLOWLIST_PATH) -> int:
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, TextIOWrapper):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(
        prog="reels-to-text-bot",
        description="Run the private local Telegram bot or manage its approved users.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("run", help="Poll Telegram and process links from approved users.")
    allow = commands.add_parser("allow", help="Manage approved numeric Telegram user IDs.")
    actions = allow.add_subparsers(dest="action", required=True)
    add = actions.add_parser("add", help="Approve a user and clear any denial.")
    add.add_argument("user_id", help="Numeric Telegram user ID.")
    add.add_argument(
        "--admin", action="store_true", help="Also let this user approve access requests."
    )
    actions.add_parser("remove", help="Revoke a user and any admin status.").add_argument(
        "user_id", help="Numeric Telegram user ID."
    )
    actions.add_parser("list", help="Print approved, admin, and denied user IDs.")
    args = parser.parse_args(argv)
    if args.command == "allow":
        return _allow(
            args.action,
            getattr(args, "user_id", None),
            getattr(args, "admin", False),
            allowlist_path,
        )
    return _run(allowlist_path)
