import asyncio
import json
import logging
from html import unescape
from types import SimpleNamespace

import httpx
import pytest

from app.database import now
from app.models import Status
from app.security import Vault, quiet_external_logging, telegram_chat, telegram_token
from app.services.telegram import Telegram, announcement, make_payload

from conftest import BOT_ID, CHAT, TOKEN


def message(thumbnail=True, description="<i>Trailer</i> & " + "🎞" * 2500):
    video = SimpleNamespace(video_id="irrelevant", youtube_video_id="abc12345678", title="<script>Film</script>",
                            url="https://www.youtube.com/watch?v=abc12345678", published_at=now(),
                            description=description, thumbnail_url="https://i.ytimg.com/vi/abc12345678/hqdefault.jpg")
    return announcement("{description}", video, "Studio & Co", thumbnail)


def ok(result):
    return httpx.Response(200, json={"ok": True, "result": result})


def rejected(code, description="", **parameters):
    return httpx.Response(code, json={"ok": False, "error_code": code, "description": description, "parameters": parameters})


async def exercise(responses, action):
    calls = []

    def handler(request):
        assert request.url.host == "api.telegram.org"
        method = request.url.path.split("/")[-1]
        calls.append((method, json.loads(request.content)))
        response = responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await action(Telegram(client))
    assert not responses
    return result, calls


@pytest.mark.parametrize("photo,limit", [(True, 1024), (False, 4096)])
def test_payload_html_limits_and_inline_button(photo, limit):
    outgoing = make_payload(message(photo), CHAT, True, photo=photo)
    markup = outgoing["caption" if photo else "text"]
    assert "<b>🎬 NEW RELEASE</b>" in markup and "&lt;script&gt;Film&lt;/script&gt;" in markup
    assert "&lt;i&gt;Trailer&lt;/i&gt; &amp;" in markup and "Channel: Studio &amp; Co" in markup
    plain = unescape(markup.replace("<b>", "").replace("</b>", ""))
    assert len(plain.encode("utf-16-le")) // 2 <= limit
    assert outgoing["disable_notification"] is True and outgoing["chat_id"] == int(CHAT)
    assert outgoing["reply_markup"]["inline_keyboard"][0][0] == {
        "text": "Watch on YouTube", "url": "https://www.youtube.com/watch?v=abc12345678",
    }
    assert ("photo" in outgoing) is photo


def test_forbids_unrelated_thumbnails_and_links():
    video = SimpleNamespace(youtube_video_id="abc12345678", title="Film", description="",
                            thumbnail_url="https://i.ytimg.com/vi/bbb12345678/hqdefault.jpg",
                            url="https://www.youtube.com.evil/", published_at=now())
    result = announcement("{video_url}", video, "Studio", True)
    assert result["thumbnail"] is None and result["url"] == "https://www.youtube.com/"


@pytest.mark.parametrize("token", ["bogus", "1234:a", "123456:token/with/extra_path", "123456:token?inquery"])
def test_invalid_token_format(token):
    with pytest.raises(ValueError, match="BotFather"):
        telegram_token(token)


@pytest.mark.parametrize("chat", ["0", "-0", "https://t.me/studio", "@../studio", "-9999999999999999"])
def test_invalid_chat_format(chat):
    with pytest.raises(ValueError, match="chat ID"):
        telegram_chat(chat)


def test_vault_encryption(config):
    vault = Vault(config.key)
    sealed = vault.encrypt(TOKEN)
    assert TOKEN not in sealed
    assert vault.decrypt_bot_token(sealed) == TOKEN
    assert vault.telegram_key(TOKEN, CHAT) != vault.telegram_key(TOKEN, "@studio")
    assert vault.telegram_key(TOKEN, CHAT) == vault.telegram_key(f"{BOT_ID}:different_secret", CHAT)


@pytest.mark.parametrize(("responder", "status", "attempted"), [
    (ok({"message_id": 53}), Status.DELIVERED, "sendPhoto"),
    (rejected(401, TOKEN), Status.FAILED, "sendPhoto"),
    (rejected(403, TOKEN), Status.FAILED, "sendPhoto"),
    (rejected(400, TOKEN), Status.FAILED, "sendPhoto"),
    (rejected(429, TOKEN, retry_after=47), Status.RETRYING, "sendPhoto"),
    (ok({"ignored": True}), Status.UNCERTAIN, "sendPhoto"),
    (httpx.Response(200, text="bad response"), Status.UNCERTAIN, "sendPhoto"),
    (rejected(502, TOKEN), Status.UNCERTAIN, "sendPhoto"),
    (httpx.ReadTimeout(TOKEN), Status.UNCERTAIN, "sendPhoto"),
    (httpx.ConnectTimeout(TOKEN), Status.RETRYING, "sendPhoto"),
])
def test_send_classification(responder, status, attempted, caplog):
    with caplog.at_level(logging.DEBUG, logger="httpx"):
        quiet_external_logging()
        result, calls = asyncio.run(exercise([responder], lambda api: api.send(TOKEN, CHAT, message())))
    assert [call[0] for call in calls] == [attempted]
    assert result.status == status and TOKEN not in str(result) and TOKEN not in caplog.text
    if result.retry_after:
        assert result.retry_after == 47 and result.global_limit


def test_definitive_media_error_falls_back_to_text():
    result, calls = asyncio.run(exercise(
        [rejected(400, "Bad Request: failed to get HTTP URL content"), ok({"message_id": 42})],
        lambda api: api.send(TOKEN, CHAT, message(), True),
    ))
    assert result.message_id == "42"
    assert [call[0] for call in calls] == ["sendPhoto", "sendMessage"]
    assert calls[1][1]["disable_notification"] and "text" in calls[1][1]


def test_text_only_and_group_migration():
    result, calls = asyncio.run(exercise(
        [rejected(400, migrate_to_chat_id=-1001234567891)], lambda api: api.send(TOKEN, CHAT, message(False)),
    ))
    assert calls[0][0] == "sendMessage"
    assert result.block and "-1001234567891" in result.error


@pytest.mark.parametrize(("kind", "membership", "status"), [
    ("channel", {"status": "administrator", "can_post_messages": True}, Status.DELIVERED),
    ("channel", {"status": "administrator", "can_post_messages": False}, Status.FAILED),
    ("channel", {"status": "left"}, Status.FAILED),
    ("group", {"status": "member"}, Status.DELIVERED),
    ("supergroup", {"status": "restricted", "is_member": True, "can_send_messages": False}, Status.FAILED),
    ("private", None, Status.DELIVERED),
])
def test_verify_connection_without_sending(kind, membership, status):
    bot = ok({"id": BOT_ID, "is_bot": True, "username": "studio_bot", "first_name": "Studio Bot"})
    chat_id = "12345" if kind == "private" else CHAT
    info = ok({"id": int(chat_id), "type": kind, "title": "Studio"})
    responses = [bot, info] if membership is None else [bot, info, ok(membership)]
    (result, details), calls = asyncio.run(exercise(responses, lambda api: api.verify(TOKEN, chat_id)))
    assert result.status == status
    assert [method for method, _ in calls] == ["getMe", "getChat"] + (["getChatMember"] if membership else [])
    if status == Status.DELIVERED:
        assert details["telegram_bot_name"] == "Studio Bot" and details["telegram_chat_type"] == kind
