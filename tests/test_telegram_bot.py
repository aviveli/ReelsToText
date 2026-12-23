import asyncio
import json
import logging
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from reels_to_text import link_extraction, telegram_bot
from reels_to_text.final_reply import render_telegram_reply
from reels_to_text.link_extraction import (
    LinkAcquisitionError,
    LinkExtractionError,
    LinkExtractionSettings,
    extract_social_link,
)
from reels_to_text.media import MediaStageError
from reels_to_text.models import ExtractionResult
from reels_to_text.soclip import PrivateContentError
from reels_to_text.telegram_allowlist import (
    Allowlist,
    AllowlistError,
    load_allowlist,
    read_allowlist,
)
from reels_to_text.telegram_bot import (
    ACCESS_APPROVED_MESSAGE,
    ACCESS_DENIED_MESSAGE,
    ACK_MESSAGE,
    ALREADY_HANDLED_ANSWER,
    APPROVE_LABEL,
    BUSY_MESSAGE,
    DENY_LABEL,
    DONE_MESSAGE,
    DOWNLOAD_FAILED_MESSAGE,
    EXTRACTING_MESSAGE,
    EXTRACTION_FAILED_MESSAGE,
    HELP_MESSAGE,
    NO_LINK_MESSAGE,
    NOT_ADMIN_ANSWER,
    PRIVATE_MESSAGE,
    REQUEST_PENDING_MESSAGE,
    REQUEST_SENT_MESSAGE,
    REQUEST_UNAVAILABLE_MESSAGE,
    UNEXPECTED_FAILURE_MESSAGE,
    UNSUPPORTED_MESSAGE,
    BotService,
    ConfigurationError,
    IncomingCallback,
    IncomingMessage,
    main,
    poll_updates,
    read_token,
    split_message,
)

TOKEN = "123456789:AAH-secret-token-value-for-tests-0123456789"
OWNER, FRIEND, STRANGER = 111, 222, 333
REEL = "https://www.instagram.com/reel/ABC123/"


def write_allowlist(path: Path, ids) -> Path:
    path.write_text(json.dumps(ids), encoding="utf-8")
    return path


@pytest.fixture
def allowlist(tmp_path):
    return write_allowlist(tmp_path / "allowed.json", [OWNER, FRIEND])


class FakeTransport:
    def __init__(self):
        self.events = []
        self.buttons = {}
        self.html_flags = []
        self._next_id = 0

    async def send_message(self, chat_id, text, buttons=None, html=False):
        self._next_id += 1
        self.events.append(("send", chat_id, text))
        self.html_flags.append(html)
        if buttons:
            self.buttons[(chat_id, self._next_id)] = buttons
        return self._next_id

    async def edit_message(self, chat_id, message_id, text):
        self.events.append(("edit", chat_id, text))

    async def answer_callback(self, callback_id, text):
        self.events.append(("answer", callback_id, text))


def result(*descriptions, cautions=(), bilingual=()):
    descriptions = descriptions or ("חוף פטונג",)
    ref = [{"evidence_id": "speech-001", "timestamp_seconds": 1.0}]
    return ExtractionResult.model_validate(
        {
            "schema_version": 3,
            "summary_he": "סיכום",
            "summary_evidence_refs": ref,
            "recommendations": [
                {
                    "name": f"מקום {index}",
                    "category": "beach",
                    "description_he": description,
                    "evidence_refs": ref,
                }
                for index, description in enumerate(descriptions, start=1)
            ],
            "cautions": [{"description_he": text, "evidence_refs": ref} for text in cautions],
            "bilingual_names": [{"hebrew": he, "english": en} for he, en in bilingual],
        }
    )


def reply(extraction=None, source_url=REEL):
    return SimpleNamespace(
        result=extraction or result(),
        source_url=source_url,
        cleanup_errors=[],
        operational_errors=[],
    )


class RecordingExtractor:
    def __init__(self, result=None, error=None):
        self.calls = []
        self.result = result if result is not None else reply()
        self.error = error

    def __call__(self, url, on_stage):
        self.calls.append(url)
        on_stage("downloading")
        if isinstance(self.error, LinkAcquisitionError):
            raise self.error
        on_stage("extracting")
        if self.error is not None:
            raise self.error
        return self.result


class BlockingExtractor:
    def __init__(self):
        self.calls = []
        self.started = threading.Event()
        self.release = threading.Event()

    def __call__(self, url, on_stage):
        self.calls.append(url)
        on_stage("extracting")
        self.started.set()
        assert self.release.wait(5)
        return reply()


def private(user_id, text, chat_type="private"):
    return IncomingMessage(chat_id=user_id, chat_type=chat_type, user_id=user_id, text=text)


def run_messages(service, *messages):
    async def exercise():
        for message in messages:
            await service.handle(message)
        await service.wait_for_active_job()

    asyncio.run(exercise())


# 1.2 Configuration


def test_allowlist_loads_one_or_many_ids(tmp_path):
    assert load_allowlist(write_allowlist(tmp_path / "one.json", [OWNER])).users == (OWNER,)
    loaded = load_allowlist(
        write_allowlist(
            tmp_path / "two.json", {"users": [OWNER, FRIEND], "admins": [OWNER], "denied": [7]}
        )
    )
    assert loaded == Allowlist(users=(OWNER, FRIEND), admins=(OWNER,), denied=(7,))


@pytest.mark.parametrize(
    "content",
    [
        None,
        "",
        "[]",
        '{"users": []}',
        "not json",
        '{"ids": [1]}',
        '["111"]',
        "[0]",
        "[-5]",
        "[true]",
        "[1.5]",
        '{"users": [1], "admins": [2]}',
        '{"users": [1], "denied": [1]}',
    ],
)
def test_missing_empty_or_invalid_allowlist_fails_closed(tmp_path, content):
    path = tmp_path / "allowed.json"
    if content is not None:
        path.write_text(content, encoding="utf-8")
    with pytest.raises(AllowlistError):
        load_allowlist(path)


@pytest.mark.parametrize("value", [None, "", "not-a-token", "123:short"])
def test_missing_or_malformed_token_is_rejected_without_echo(value):
    environ = {} if value is None else {"TELEGRAM_BOT_TOKEN": value}
    with pytest.raises(ConfigurationError) as error:
        read_token(environ)
    if value:
        assert value not in str(error.value)


def test_valid_token_is_read():
    assert read_token({"TELEGRAM_BOT_TOKEN": f" {TOKEN} "}) == TOKEN


@pytest.mark.parametrize("token, ids", [(TOKEN, None), ("bad", [OWNER]), (None, [OWNER])])
def test_run_configuration_errors_prevent_polling(token, ids, tmp_path, monkeypatch, capsys):
    path = tmp_path / "allowed.json"
    if ids is not None:
        write_allowlist(path, ids)
    if token is None:
        monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    else:
        monkeypatch.setenv("TELEGRAM_BOT_TOKEN", token)

    async def must_not_poll(*args):
        raise AssertionError("Polling must not start with invalid configuration.")

    monkeypatch.setattr(telegram_bot, "_serve", must_not_poll)
    assert main(["run"], allowlist_path=path) == 1
    output = capsys.readouterr()
    assert "Configuration error" in output.err
    assert TOKEN not in output.out + output.err


# 1.3 Allowlist commands


def test_allow_commands_add_remove_and_list(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    monkeypatch.setattr(
        telegram_bot, "read_token", lambda *a: pytest.fail("allow must not read the token")
    )
    path = tmp_path / "nested" / "allowed.json"

    assert main(["allow", "add", str(OWNER), "--admin"], allowlist_path=path) == 0
    assert main(["allow", "add", str(FRIEND)], allowlist_path=path) == 0
    assert main(["allow", "add", str(OWNER)], allowlist_path=path) == 0
    assert read_allowlist(path) == Allowlist(users=(OWNER, FRIEND), admins=(OWNER,))
    assert main(["allow", "list"], allowlist_path=path) == 0
    assert main(["allow", "remove", str(OWNER)], allowlist_path=path) == 0
    assert main(["allow", "remove", str(STRANGER)], allowlist_path=path) == 0
    assert read_allowlist(path) == Allowlist(users=(FRIEND,))

    output = capsys.readouterr()
    assert f"Added {OWNER} as admin." in output.out
    assert f"Added {FRIEND} as user." in output.out
    assert f"{OWNER} is already approved." in output.out
    assert f"{OWNER} (admin)\n{FRIEND}\n" in output.out
    assert f"Removed {OWNER}." in output.out
    assert f"{STRANGER} was not on the allowlist." in output.out
    assert TOKEN not in output.out + output.err
    assert sorted(item.name for item in path.parent.iterdir()) == ["allowed.json"]


def test_add_promotes_to_admin_and_clears_denial(tmp_path, capsys):
    path = write_allowlist(tmp_path / "allowed.json", {"users": [FRIEND], "denied": [STRANGER]})
    assert main(["allow", "list"], allowlist_path=path) == 0
    assert main(["allow", "add", str(FRIEND), "--admin"], allowlist_path=path) == 0
    assert main(["allow", "add", str(STRANGER)], allowlist_path=path) == 0
    assert read_allowlist(path) == Allowlist(users=(FRIEND, STRANGER), admins=(FRIEND,))
    output = capsys.readouterr().out
    assert f"{STRANGER} (denied)" in output
    assert f"{FRIEND} is now an admin." in output


@pytest.mark.parametrize("value", ["abc", "-5", "0", "12.5", "99999999999999999999"])
def test_invalid_id_leaves_allowlist_unchanged(value, allowlist, capsys):
    before = allowlist.read_bytes()
    assert main(["allow", "add", value], allowlist_path=allowlist) == 1
    assert main(["allow", "remove", value], allowlist_path=allowlist) == 1
    assert allowlist.read_bytes() == before
    assert "Allowlist unchanged" in capsys.readouterr().err


def test_corrupt_allowlist_is_not_overwritten(tmp_path, capsys):
    path = tmp_path / "allowed.json"
    path.write_text("corrupt", encoding="utf-8")
    assert main(["allow", "add", str(OWNER)], allowlist_path=path) == 1
    assert path.read_text(encoding="utf-8") == "corrupt"


def test_removing_last_user_warns_that_all_messages_are_rejected(tmp_path, capsys):
    path = write_allowlist(tmp_path / "allowed.json", [OWNER])
    assert main(["allow", "remove", str(OWNER)], allowlist_path=path) == 0
    assert "rejects all messages" in capsys.readouterr().err
    with pytest.raises(AllowlistError):
        load_allowlist(path)


# 1.4 Long polling


class FakeBot:
    def __init__(self, batches, stop):
        self.batches = list(batches)
        self.stop = stop
        self.calls = []

    async def get_updates(self, **kwargs):
        self.calls.append(kwargs)
        if not self.batches:
            self.stop.set()
            return []
        batch = self.batches.pop(0)
        if isinstance(batch, Exception):
            raise batch
        return batch


def update(update_id, user_id, text, chat_type="private"):
    return SimpleNamespace(
        update_id=update_id,
        callback_query=None,
        message=SimpleNamespace(
            chat=SimpleNamespace(id=user_id, type=chat_type),
            from_user=SimpleNamespace(id=user_id, first_name="Dana", last_name=None, username=None),
            text=text,
            caption=None,
        ),
    )


def callback_update(update_id, user_id, data):
    return SimpleNamespace(
        update_id=update_id,
        message=None,
        callback_query=SimpleNamespace(id="cb", from_user=SimpleNamespace(id=user_id), data=data),
    )


def test_long_polling_dispatches_updates_and_stops_cleanly(allowlist, monkeypatch):
    error = pytest.importorskip("telegram.error")
    monkeypatch.setattr(telegram_bot, "RETRY_DELAY_SECONDS", 0)
    transport = FakeTransport()
    service = BotService(transport, RecordingExtractor(), allowlist)

    async def exercise():
        stop = asyncio.Event()
        batches = [
            [update(5, OWNER, "/start"), callback_update(6, OWNER, "approve:999")],
            error.NetworkError("down"),
            [],
        ]
        bot = FakeBot(batches, stop)
        await poll_updates(bot, service, stop)
        return bot

    bot = asyncio.run(exercise())
    assert [call["offset"] for call in bot.calls] == [None, 7, 7, 7]
    assert all(call["timeout"] == telegram_bot.POLL_TIMEOUT_SECONDS for call in bot.calls)
    assert bot.calls[0]["allowed_updates"] == ["message", "callback_query"]
    assert transport.events == [("send", OWNER, HELP_MESSAGE), ("answer", "cb", NOT_ADMIN_ANSWER)]


def test_rejected_token_stops_polling(allowlist):
    error = pytest.importorskip("telegram.error")
    service = BotService(FakeTransport(), RecordingExtractor(), allowlist)

    async def exercise():
        stop = asyncio.Event()
        await poll_updates(FakeBot([error.InvalidToken()], stop), service, stop)

    with pytest.raises(ConfigurationError):
        asyncio.run(exercise())


# 2.1 Access control


def test_multiple_approved_users_can_submit_links(allowlist):
    transport, extractor = FakeTransport(), RecordingExtractor()
    service = BotService(transport, extractor, allowlist)
    run_messages(service, private(OWNER, REEL))
    run_messages(service, private(FRIEND, REEL))
    assert extractor.calls == [REEL, REEL]


def test_group_messages_are_ignored(allowlist):
    transport, extractor = FakeTransport(), RecordingExtractor()
    run_messages(BotService(transport, extractor, allowlist), private(OWNER, REEL, "group"))
    assert extractor.calls == []
    assert transport.events == []


def test_unlisted_user_without_admins_is_logged_with_name(allowlist, caplog):
    transport, extractor = FakeTransport(), RecordingExtractor()
    message = IncomingMessage(STRANGER, "private", STRANGER, REEL, "Dana", "Cohen", "dana")
    with caplog.at_level(logging.WARNING):
        run_messages(BotService(transport, extractor, allowlist), message)
    assert extractor.calls == []
    assert transport.events == [("send", STRANGER, REQUEST_UNAVAILABLE_MESSAGE)]
    assert "Dana Cohen" in caplog.text and "@dana" in caplog.text
    assert f"allow add {STRANGER}" in caplog.text


def test_allowlist_changes_apply_without_restart(allowlist):
    transport, extractor = FakeTransport(), RecordingExtractor()
    service = BotService(transport, extractor, allowlist)
    run_messages(service, private(STRANGER, REEL))
    assert main(["allow", "add", str(STRANGER)], allowlist_path=allowlist) == 0
    run_messages(service, private(STRANGER, REEL))
    assert main(["allow", "remove", str(STRANGER)], allowlist_path=allowlist) == 0
    run_messages(service, private(STRANGER, REEL))
    assert extractor.calls == [REEL]


@pytest.mark.parametrize("content", ["corrupt", "[]"])
def test_allowlist_that_becomes_invalid_rejects_everyone(content, allowlist, caplog):
    transport, extractor = FakeTransport(), RecordingExtractor()
    service = BotService(transport, extractor, allowlist)
    allowlist.write_text(content, encoding="utf-8")
    with caplog.at_level(logging.ERROR):
        run_messages(service, private(OWNER, REEL))
    assert extractor.calls == []
    assert transport.events == []
    assert "allowlist is invalid" in caplog.text


# 2.2 Link intake


@pytest.mark.parametrize(
    "text",
    [
        "Look at this https://www.instagram.com/reel/ABC123/?igsh=xyz",
        "https://www.tiktok.com/@traveler/video/7106594312292453675",
        "https://vt.tiktok.com/ZSabc123/",
        "https://www.facebook.com/reel/1234567890",
        "https://fb.watch/abcDEF/",
    ],
)
def test_supported_links_dispatch(text, allowlist):
    extractor = RecordingExtractor()
    run_messages(BotService(FakeTransport(), extractor, allowlist), private(OWNER, text))
    assert len(extractor.calls) == 1
    assert text.endswith(extractor.calls[0])


@pytest.mark.parametrize(
    "text, expected",
    [
        ("https://www.youtube.com/watch?v=abc", UNSUPPORTED_MESSAGE),
        ("http://www.instagram.com/reel/ABC123/", UNSUPPORTED_MESSAGE),
        ("https://www.instagram.com/someone/", UNSUPPORTED_MESSAGE),
        ("hello there", NO_LINK_MESSAGE),
    ],
)
def test_unsupported_input_never_starts_acquisition(text, expected, allowlist):
    transport, extractor = FakeTransport(), RecordingExtractor()
    run_messages(BotService(transport, extractor, allowlist), private(OWNER, text))
    assert extractor.calls == []
    assert transport.events == [("send", OWNER, expected)]


# 2.3 / 3.1 Single job and responsiveness


def test_second_user_gets_busy_and_link_is_not_queued(allowlist):
    transport, extractor = FakeTransport(), BlockingExtractor()
    service = BotService(transport, extractor, allowlist)

    async def exercise():
        await service.handle(private(OWNER, REEL))
        assert await asyncio.to_thread(extractor.started.wait, 5)
        await asyncio.wait_for(service.handle(private(FRIEND, REEL)), 1)
        await asyncio.wait_for(service.handle(private(FRIEND, "/help")), 1)
        assert service.busy
        extractor.release.set()
        await service.wait_for_active_job()

    asyncio.run(exercise())
    assert extractor.calls == [REEL]
    friend_events = [event for event in transport.events if event[1] == FRIEND]
    assert friend_events == [("send", FRIEND, BUSY_MESSAGE), ("send", FRIEND, HELP_MESSAGE)]
    assert not service.busy


# 3.2 Progress, isolation, and replies


def test_progress_and_reply_go_only_to_submitting_chat_in_order(allowlist):
    transport = FakeTransport()
    run_messages(BotService(transport, RecordingExtractor(), allowlist), private(FRIEND, REEL))
    assert transport.events == [
        ("send", FRIEND, ACK_MESSAGE),
        ("edit", FRIEND, EXTRACTING_MESSAGE),
        ("edit", FRIEND, DONE_MESSAGE),
        ("send", FRIEND, render_telegram_reply(result(), source_url=REEL)),
    ]
    assert transport.html_flags == [False, True]


def test_long_reply_is_split_in_order(allowlist):
    extraction = result(*(f"פסקה {index}: " + "א" * 1500 for index in range(6)))
    transport = FakeTransport()
    service = BotService(transport, RecordingExtractor(result=reply(extraction)), allowlist)
    run_messages(service, private(OWNER, REEL))
    chunks = [event[2] for event in transport.events[3:]]
    assert len(chunks) > 1
    assert all(len(chunk) <= telegram_bot.MAX_MESSAGE_CHARS for chunk in chunks)
    assert "\n\n".join(chunks) == render_telegram_reply(extraction, source_url=REEL)
    for chunk in chunks:
        assert chunk.count("<b>") == chunk.count("</b>")
        assert chunk.count("<i>") == chunk.count("</i>")


def test_telegram_reply_uses_reader_layout_without_evidence_ids():
    extraction = result(
        "להזמין <דרך> Agoda & לחסוך",
        cautions=["אסור מצת במזוודה."],
        bilingual=[("אגודה", "Agoda")],
    )
    text = render_telegram_reply(extraction, source_url=REEL)
    assert text.startswith("<b>המלצות</b>\n\n<b>1. ")
    assert "להזמין &lt;דרך&gt; אגודה (Agoda) &amp; לחסוך" in text
    assert "<b>⚠️ אזהרות</b>\n• אסור מצת במזוודה." in text
    assert f'<a href="{REEL}">' in text
    assert "speech-" not in text and "[description-" not in text
    assert "סיכום" not in text


def test_rejected_html_reply_is_resent_as_plain_text(allowlist):
    class RejectsHtml(FakeTransport):
        async def send_message(self, chat_id, text, buttons=None, html=False):
            if html:
                raise RuntimeError("can't parse entities")
            return await super().send_message(chat_id, text, buttons)

    extraction = result("א & ב")
    transport = RejectsHtml()
    run_messages(
        BotService(transport, RecordingExtractor(result=reply(extraction)), allowlist),
        private(OWNER, REEL),
    )
    plain = transport.events[-1][2]
    assert plain.startswith("המלצות\n\n1. ")
    assert "א & ב" in plain and "<" not in plain


def test_split_message_hard_splits_unbroken_text():
    text = "א" * 9000
    chunks = split_message(text)
    assert [len(chunk) for chunk in chunks] == [4096, 4096, 808]
    assert "".join(chunks) == text


# 3.3 Failures


@pytest.mark.parametrize(
    "error, expected",
    [
        (LinkAcquisitionError("download: SoClip API returned HTTP 404."), DOWNLOAD_FAILED_MESSAGE),
        (LinkAcquisitionError("download: login wall", private=True), PRIVATE_MESSAGE),
        (LinkExtractionError("transcription: model crashed"), EXTRACTION_FAILED_MESSAGE),
        (RuntimeError("internal detail"), UNEXPECTED_FAILURE_MESSAGE),
    ],
)
def test_failures_are_distinct_and_never_reported_as_success(error, expected, allowlist):
    transport = FakeTransport()
    run_messages(
        BotService(transport, RecordingExtractor(error=error), allowlist), private(OWNER, REEL)
    )
    assert transport.events[0] == ("send", OWNER, ACK_MESSAGE)
    assert transport.events[-1] == ("edit", OWNER, expected)
    texts = " ".join(event[2] for event in transport.events)
    assert DONE_MESSAGE not in texts
    assert str(error) not in texts
    assert "HTTP" not in texts and "internal detail" not in texts


def test_generic_download_failure_does_not_claim_privacy():
    assert "פרטי" not in DOWNLOAD_FAILED_MESSAGE
    assert "reels-to-text extract" in DOWNLOAD_FAILED_MESSAGE
    assert "reels-to-text extract" in PRIVATE_MESSAGE


def test_link_extraction_maps_acquisition_failures(tmp_path, monkeypatch):
    monkeypatch.setattr(link_extraction, "resolve_social_video_url", lambda url: url)
    collect = []
    monkeypatch.setattr(link_extraction, "collect_evidence", lambda *a, **k: collect.append(a))
    settings = LinkExtractionSettings(output=tmp_path)
    for raised, is_private in (
        (MediaStageError("download", "SoClip did not return a downloadable MP4."), False),
        (PrivateContentError("download", "Login required."), True),
    ):

        def fail(*args, error=raised, **kwargs):
            raise error

        monkeypatch.setattr(link_extraction, "download_social_video", fail)
        stages = []
        with pytest.raises(LinkAcquisitionError) as caught:
            extract_social_link(REEL, settings, stages.append)
        assert caught.value.private is is_private
        assert stages == ["downloading"]
    assert collect == []


def test_link_extraction_uses_extract_defaults_and_maps_extraction_failure(tmp_path, monkeypatch):
    video, title = tmp_path / "video.mp4", tmp_path / "video.description"
    monkeypatch.setattr(link_extraction, "resolve_social_video_url", lambda url: url)
    monkeypatch.setattr(link_extraction, "download_social_video", lambda *a, **k: (video, title))
    captured = {}

    def collect(source, output, **kwargs):
        captured.update(kwargs, source=source)
        return tmp_path / "run"

    async def interpret(run, source, **kwargs):
        captured.update(scope=kwargs["evidence_scope"])
        return reply()

    monkeypatch.setattr(link_extraction, "collect_evidence", collect)
    monkeypatch.setattr(link_extraction, "extract_bundle", interpret)
    stages = []
    settings = LinkExtractionSettings(output=tmp_path)
    assert extract_social_link(REEL, settings, stages.append).result
    assert stages == ["downloading", "extracting"]
    assert captured["frame_mode"] == "none" and captured["scope"] == "targeted"
    assert captured["description_file"] == title
    assert captured["description_origin"] == "soclip"
    assert captured["source_url"] == REEL

    def broken(*args, **kwargs):
        raise MediaStageError("transcription", "failed")

    monkeypatch.setattr(link_extraction, "collect_evidence", broken)
    with pytest.raises(LinkExtractionError):
        extract_social_link(REEL, settings, stages.append)


# 3.4 Disclosure and credentials


def test_startup_help_discloses_remote_processing_without_credentials(allowlist, monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    transport = FakeTransport()
    run_messages(BotService(transport, RecordingExtractor(), allowlist), private(OWNER, "/start"))
    assert transport.events == [("send", OWNER, HELP_MESSAGE)]
    assert "SoClip" in HELP_MESSAGE and "Copilot" in HELP_MESSAGE
    assert TOKEN not in HELP_MESSAGE and TOKEN.split(":")[1] not in HELP_MESSAGE


def test_log_formatter_redacts_token():
    formatter = telegram_bot._RedactingFormatter(TOKEN)
    record = logging.LogRecord(
        "x", logging.ERROR, __file__, 1, "POST https://api.telegram.org/bot%s/send", (TOKEN,), None
    )
    formatted = formatter.format(record)
    assert TOKEN not in formatted and "[redacted]" in formatted


# 5 Access requests approved in Telegram


@pytest.fixture
def admin_allowlist(tmp_path):
    return write_allowlist(
        tmp_path / "allowed.json", {"users": [OWNER, FRIEND], "admins": [OWNER, FRIEND]}
    )


def requester(text="/start"):
    return IncomingMessage(STRANGER, "private", STRANGER, text, "Dana", "Cohen", "dana")


def press(service, user_id, data, callback_id="cb"):
    asyncio.run(service.handle_callback(IncomingCallback(callback_id, user_id, data)))


def sent_to(transport, chat_id):
    return [event[2] for event in transport.events if event[:2] == ("send", chat_id)]


def test_access_request_notifies_every_admin_once(admin_allowlist):
    transport, extractor = FakeTransport(), RecordingExtractor()
    service = BotService(transport, extractor, admin_allowlist)
    run_messages(service, requester(), requester(REEL), requester("hello"))
    for admin in (OWNER, FRIEND):
        notices = sent_to(transport, admin)
        assert len(notices) == 1
        assert "Dana Cohen" in notices[0] and "@dana" in notices[0]
        assert str(STRANGER) in notices[0]
    assert (
        sorted(transport.buttons.values())
        == [[(APPROVE_LABEL, f"approve:{STRANGER}"), (DENY_LABEL, f"deny:{STRANGER}")]] * 2
    )
    assert sent_to(transport, STRANGER) == [
        REQUEST_SENT_MESSAGE,
        REQUEST_PENDING_MESSAGE,
        REQUEST_PENDING_MESSAGE,
    ]
    assert extractor.calls == []


def test_admin_approval_grants_access_and_updates_every_notice(admin_allowlist):
    transport, extractor = FakeTransport(), RecordingExtractor()
    service = BotService(transport, extractor, admin_allowlist)
    run_messages(service, requester())
    press(service, OWNER, f"approve:{STRANGER}", "first")
    press(service, FRIEND, f"deny:{STRANGER}", "second")

    assert read_allowlist(admin_allowlist).users == (OWNER, FRIEND, STRANGER)
    assert sent_to(transport, STRANGER) == [REQUEST_SENT_MESSAGE, ACCESS_APPROVED_MESSAGE]
    edits = [event for event in transport.events if event[0] == "edit"]
    assert [event[1] for event in edits] == [OWNER, FRIEND]
    assert all("אושר" in event[2] and "Dana Cohen" in event[2] for event in edits)
    answers = [event[1:] for event in transport.events if event[0] == "answer"]
    assert answers[1] == ("second", ALREADY_HANDLED_ANSWER)

    run_messages(service, requester(REEL))
    assert extractor.calls == [REEL]


def test_admin_denial_is_saved_and_silences_future_requests(admin_allowlist):
    transport, extractor = FakeTransport(), RecordingExtractor()
    service = BotService(transport, extractor, admin_allowlist)
    run_messages(service, requester())
    press(service, FRIEND, f"deny:{STRANGER}")
    events_after_decision = len(transport.events)

    restarted = BotService(transport, extractor, admin_allowlist)
    run_messages(restarted, requester(), requester(REEL))

    assert read_allowlist(admin_allowlist).denied == (STRANGER,)
    assert sent_to(transport, STRANGER) == [REQUEST_SENT_MESSAGE, ACCESS_DENIED_MESSAGE]
    assert len(transport.events) == events_after_decision
    assert extractor.calls == []


def test_non_admin_cannot_decide(tmp_path):
    path = write_allowlist(tmp_path / "allowed.json", {"users": [OWNER, FRIEND], "admins": [OWNER]})
    transport = FakeTransport()
    service = BotService(transport, RecordingExtractor(), path)
    run_messages(service, requester())
    before = path.read_bytes()
    press(service, FRIEND, f"approve:{STRANGER}", "friend")
    press(service, STRANGER, f"approve:{STRANGER}", "self")
    assert path.read_bytes() == before
    answers = [event[1:] for event in transport.events if event[0] == "answer"]
    assert answers == [("friend", NOT_ADMIN_ANSWER), ("self", NOT_ADMIN_ANSWER)]

    press(service, OWNER, f"approve:{STRANGER}")
    assert STRANGER in read_allowlist(path).users


def test_unreachable_admins_fall_back_to_local_log(admin_allowlist, caplog):
    class AdminsUnreachable(FakeTransport):
        async def send_message(self, chat_id, text, buttons=None):
            if chat_id != STRANGER:
                raise RuntimeError("chat not found")
            return await super().send_message(chat_id, text, buttons)

    transport = AdminsUnreachable()
    service = BotService(transport, RecordingExtractor(), admin_allowlist)
    with caplog.at_level(logging.WARNING):
        run_messages(service, requester(), requester())
    assert sent_to(transport, STRANGER) == [REQUEST_UNAVAILABLE_MESSAGE] * 2
    assert f"allow add {STRANGER}" in caplog.text
