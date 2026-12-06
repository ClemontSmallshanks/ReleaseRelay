import asyncio
import re
from html import escape

import httpx

from ..models import Status
from ..security import telegram_token
from .retry import Result, seconds
from .templates import clip

DEFAULT_TELEGRAM_TEMPLATE = "{description}"
YT_LINK = re.compile(r"https://www\.youtube\.com/(?:watch\?v=[A-Za-z0-9_-]{11}|shorts/[A-Za-z0-9_-]{11})?")


def announcement(template, video, channel_name, include_thumbnail, *, test=False, preview=False):
    url = video.url if YT_LINK.fullmatch(video.url) else "https://www.youtube.com/"
    image = video.thumbnail_url or ""
    youtube_image = re.fullmatch(r"https://i\.ytimg\.com/vi(?:_webp)?/([A-Za-z0-9_-]{11})/[A-Za-z0-9_-]+\.(?:jpg|webp)", image)
    valid_image = youtube_image and youtube_image[1] == video.youtube_video_id
    photo = image if include_thumbnail and (valid_image or (preview and image == "/release-preview.jpg")) else None
    title = clip(video.title, 240)
    heading = "🧪 TEST ANNOUNCEMENT" if test else "🎬 NEW RELEASE"
    channel = clip(channel_name, 160)
    timestamp = video.published_at.strftime("%Y-%m-%d %H:%M UTC")
    body = template.format_map({
        "video_title": video.title, "video_url": url, "channel_name": channel_name,
        "published_at": video.published_at.isoformat(), "description": video.description,
    }).strip()
    return dict(heading=heading, title=title, channel=channel, timestamp=timestamp,
                body=body, thumbnail=photo, url=url)


def display(announcement, photo):
    result = announcement.copy()
    fixed = "{heading}\n\n{title}\n\nChannel: {channel}\nPublished: {timestamp}\n\n".format_map(result)
    budget = (1024 if photo else 4096) - len(fixed.encode("utf-16-le")) // 2
    result["body"] = clip(result["body"], budget)
    return result


def make_payload(message, chat, silent, photo=False):
    preview = display(message, photo)
    text = ("<b>{heading}</b>\n\n<b>{title}</b>\n\nChannel: {channel}\nPublished: {timestamp}"
            .format_map({key: escape(preview[key]) for key in ("heading", "title", "channel", "timestamp")}))
    if preview["body"]:
        text += "\n\n" + escape(preview["body"])
    body = {
        "chat_id": int(chat) if chat[0] != "@" else chat,
        "parse_mode": "HTML",
        "disable_notification": silent,
        "reply_markup": {"inline_keyboard": [[{"text": "Watch on YouTube", "url": message["url"]}]]},
    }
    if photo:
        return {**body, "photo": message["thumbnail"], "caption": text}
    return {**body, "text": text, "link_preview_options": {"is_disabled": True}}


PERMANENT_ERRORS = {
    401: "Telegram rejected the bot token. Replace it with the token from BotFather.",
    403: "Telegram denied access. Check bot membership, posting permissions or whether the bot is blocked.",
    404: "Telegram could not find the bot or chat. Check the saved token and chat ID.",
}
MEDIA_ERRORS = ("wrong type of the web page content", "failed to get http url content",
                "wrong file identifier/http url specified", "photo_invalid_dimensions",
                "image_process_failed", "photo is too big", "photo_invalid", "photo can not be saved",
                "not enough rights to send photos")


class Telegram:
    def __init__(self, client):
        self.client = client

    async def call(self, token, method, body=None):
        sending = method in {"sendMessage", "sendPhoto"}
        try:
            token = telegram_token(token)
        except ValueError:
            return Result(Status.FAILED, PERMANENT_ERRORS[401], block=True), None
        try:
            async with asyncio.timeout(15):
                response = await self.client.post(f"https://api.telegram.org/bot{token}/{method}", json=body or {})
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
            return Result(Status.RETRYING, "Could not connect to Telegram."), None
        except (httpx.HTTPError, TimeoutError):
            if sending:
                return Result(Status.UNCERTAIN, "Telegram may have received the message before the connection failed."), None
            return Result(Status.FAILED, "Telegram connection could not be verified."), None

        try:
            data = response.json()
        except (ValueError, UnicodeError):
            data = {}
        if not isinstance(data, dict):
            data = {}
        code = response.status_code
        result = data.get("result")
        if 200 <= code < 300 and data.get("ok") is True and isinstance(result, dict):
            if not sending:
                return Result(Status.DELIVERED), result
            message_id = result.get("message_id")
            if type(message_id) is int and message_id > 0:
                return Result(Status.DELIVERED, message_id=str(message_id)), None
            return Result(Status.UNCERTAIN, "Telegram returned success without a usable message ID."), None

        # A gateway failure can occur after the send. Treat this as uncertain even
        # if a proxy included a JSON error document.
        if code >= 500 or code in {408, 425}:
            status = Status.UNCERTAIN if sending else Status.FAILED
            return Result(status, f"Telegram returned HTTP {code}. Check the chat before retrying." if sending
                          else f"Telegram returned HTTP {code} while verifying the connection."), None

        api_code = data.get("error_code") if data.get("ok") is False else None
        if type(api_code) is int and (200 <= code < 300 or api_code == code):
            code = api_code
        parameters = data.get("parameters") if isinstance(data.get("parameters"), dict) else {}
        if code == 429:
            delay = max(seconds(parameters.get("retry_after")), seconds(response.headers.get("Retry-After"))) or 1
            return Result(Status.RETRYING, "Telegram rate limited the bot.", retry_after=delay, global_limit=True), None
        if code in PERMANENT_ERRORS:
            return Result(Status.FAILED, PERMANENT_ERRORS[code], block=True), None
        if code == 400:
            migrated = parameters.get("migrate_to_chat_id")
            if type(migrated) is int and -(2 ** 52) < migrated < 0:
                return Result(Status.FAILED, f"Telegram moved this group. Update its chat ID to {migrated}.", block=True), None
            description = data.get("description")
            # Require an explicit Bot API rejection identifying a photo-only failure.
            if (method == "sendPhoto" and api_code == 400 and isinstance(description, str)
                    and any(error in description.lower() for error in MEDIA_ERRORS)):
                return Result(Status.FAILED, "Telegram rejected the thumbnail.", media_rejected=True), None
            return Result(Status.FAILED, "Telegram rejected the request. Check the chat ID, access and posting permissions.",
                          block=True), None
        status = Status.UNCERTAIN if sending else Status.FAILED
        return Result(status, "Telegram returned an unexpected API response."), None

    async def send(self, token, chat, message, silent=False):
        if message["thumbnail"]:
            result, _ = await self.call(token, "sendPhoto", make_payload(message, chat, silent, photo=True))
            if not result.media_rejected:
                return result
        result, _ = await self.call(token, "sendMessage", make_payload(message, chat, silent))
        return result

    async def verify(self, token, chat):
        result, bot = await self.call(token, "getMe")
        if bot is None:
            return result, None
        if bot.get("is_bot") is not True or str(bot.get("id")) != token.split(":", 1)[0]:
            return Result(Status.FAILED, "Telegram did not return information for the configured bot."), None
        result, info = await self.call(token, "getChat", {"chat_id": int(chat) if chat[0] != "@" else chat})
        if info is None:
            return result, None
        chat_type = info.get("type")
        if chat_type not in {"private", "channel", "group", "supergroup"} or type(info.get("id")) is not int:
            return Result(Status.FAILED, "Telegram returned an unsupported chat."), None
        canonical_id = str(info["id"])
        usernames = [info.get("username")]
        if isinstance(info.get("active_usernames"), list):
            usernames.extend(info["active_usernames"])
        aliases = {"@" + name.lower() for name in usernames if isinstance(name, str)}
        if (chat[0] != "@" and canonical_id != chat) or (chat[0] == "@" and chat not in aliases):
            return Result(Status.FAILED, "Telegram returned a different chat. Check the configured identifier."), None
        if chat_type != "private":
            result, member = await self.call(token, "getChatMember", {"chat_id": info["id"], "user_id": bot["id"]})
            if member is None:
                return result, None
            if not can_post(chat_type, member, info.get("permissions")):
                return Result(Status.FAILED, "Telegram bot cannot post in this chat. Check its membership and posting permissions.",
                              block=True), None

        def clean(value):
            return clip(value.replace(token, "[redacted]"), 150) if isinstance(value, str) else ""

        def display_name(value):
            return " ".join(filter(None, (clean(value.get("first_name")), clean(value.get("last_name")))))

        return Result(Status.DELIVERED), {
            "telegram_bot_username": clean(bot.get("username")) or None,
            "telegram_bot_name": display_name(bot) or None,
            "telegram_chat_name": clean(info.get("title")) or display_name(info) or None,
            "telegram_chat_type": chat_type,
            "telegram_resolved_chat_id": canonical_id,
        }


def can_post(chat_type, member, permissions):
    status = member.get("status")
    if status == "creator":
        return True
    if chat_type == "channel":
        return status == "administrator" and member.get("can_post_messages") is True
    if status == "administrator":
        return True
    if status == "restricted":
        return member.get("is_member") is True and member.get("can_send_messages") is True
    return status == "member" and (not isinstance(permissions, dict) or permissions.get("can_send_messages") is True)
