import asyncio
import calendar
import html
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import quote, unquote, urlsplit

import feedparser
import httpx

CHANNEL_ID = re.compile(r"UC[A-Za-z0-9_-]{22}")
VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com"}
ORIGIN = "https://www.youtube.com"
MANUAL = "Enter the UC… ID from YouTube Studio → Settings → Channel → Advanced settings, or the /channel/ URL."
META_ID = re.compile(r'<meta\b[^>]*\bitemprop=["\']channelId["\'][^>]*\bcontent=["\'](UC[\w-]{22})["\']', re.I)
EXTERNAL_ID = re.compile(r'"externalId"\s*:\s*"(UC[A-Za-z0-9_-]{22})"')


class YouTubeError(ValueError):
    pass


@dataclass(frozen=True)
class Upload:
    youtube_video_id: str
    title: str
    description: str
    url: str
    thumbnail_url: str | None
    published_at: datetime


@dataclass(frozen=True)
class Feed:
    name: str
    uploads: list[Upload]


def channel_input(value: str) -> tuple[str | None, str | None]:
    value = value.strip()
    if CHANNEL_ID.fullmatch(value):
        return value, None
    try:
        parsed = urlsplit(value)
    except ValueError:
        raise YouTubeError(MANUAL) from None
    if parsed.scheme == "https" and parsed.netloc.lower() in HOSTS:
        parts = unquote(parsed.path).strip("/").split("/")
        if len(parts) >= 2 and parts[0] == "channel" and CHANNEL_ID.fullmatch(parts[1]):
            return parts[1], None
        if parts[0].startswith("@") and 1 < len(parts[0]) <= 101 and re.fullmatch(r"@[\w.\-·]+", parts[0]):
            return None, f"/{quote(parts[0], safe='@')}"
        if len(parts) >= 2 and parts[0] in {"c", "user"} and re.fullmatch(r"[\w.-]{1,100}", parts[1]):
            return None, f"/{parts[0]}/{quote(parts[1])}"
    raise YouTubeError(MANUAL)


def parse_feed(content: bytes, channel_id: str) -> Feed:
    # YouTube RSS has no DTD. Reject it before parsing and never give feedparser a URL.
    if re.search(br"<!\s*(?:DOCTYPE|ENTITY)", content.replace(b"\x00", b""), re.I):
        raise YouTubeError("YouTube returned malformed RSS.")
    result = feedparser.parse(content, sanitize_html=False)
    if result.bozo or not result.feed.get("title"):
        raise YouTubeError("YouTube returned malformed RSS.")
    # The feed header can omit UC. Individual video entries carry the full ID.
    if result.feed.get("yt_channelid") not in (channel_id, channel_id.removeprefix("UC")):
        raise YouTubeError("YouTube returned a feed for a different channel.")
    uploads = {}
    for entry in result.entries:
        video_id = entry.get("yt_videoid", "")
        if entry.get("yt_channelid") != channel_id or not VIDEO_ID.fullmatch(video_id) or not entry.get("published_parsed"):
            raise YouTubeError("YouTube returned an incomplete video entry.")
        try:
            published_at = datetime.fromtimestamp(calendar.timegm(entry.published_parsed), UTC)
        except (ValueError, OverflowError, OSError):
            raise YouTubeError("YouTube returned an invalid publication timestamp.") from None
        thumbnail = next((item.get("url") for item in entry.get("media_thumbnail", [])
                          if isinstance(item.get("url"), str)
                          and re.fullmatch(rf"https://i\.ytimg\.com/vi(?:_webp)?/{video_id}/[\w-]+\.(?:jpg|webp)", item["url"])),
                         f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg")
        uploads[video_id] = Upload(
            video_id, html.unescape(entry.get("title") or "Untitled video")[:500],
            html.unescape(entry.get("media_description") or entry.get("summary") or "")[:10000],
            f"{ORIGIN}/watch?v={video_id}", thumbnail,
            published_at,
        )
    return Feed(html.unescape(result.feed.title)[:200], sorted(uploads.values(), key=lambda v: (v.published_at, v.youtube_video_id)))


class YouTube:
    def __init__(self, client):
        self.client = client

    async def fetch(self, path, limit, params=None):
        try:
            async with asyncio.timeout(15):
                async with self.client.stream("GET", ORIGIN + path, params=params) as response:
                    if response.status_code in {404, 410}:
                        raise YouTubeError("YouTube channel or feed was not found.")
                    if response.status_code != 200:
                        raise YouTubeError(f"YouTube returned HTTP {response.status_code}.")
                    data = bytearray()
                    async for chunk in response.aiter_bytes():
                        data.extend(chunk)
                        if len(data) > limit:
                            raise YouTubeError("YouTube returned a response larger than expected.")
                    return bytes(data)
        except (httpx.TimeoutException, TimeoutError):
            raise YouTubeError("YouTube request timed out.") from None
        except httpx.HTTPError:
            raise YouTubeError("Could not connect to YouTube.") from None

    async def resolve(self, value):
        channel_id, path = channel_input(value)
        if channel_id:
            return channel_id
        try:
            page = (await self.fetch(path, 4_000_000)).decode("utf-8", errors="replace")
        except YouTubeError:
            raise YouTubeError(f"Could not resolve the YouTube URL. {MANUAL}") from None
        match = META_ID.search(page) or EXTERNAL_ID.search(page)
        if not match or not CHANNEL_ID.fullmatch(match[1]):
            raise YouTubeError(f"Could not resolve the YouTube URL. {MANUAL}")
        return match[1]

    async def feed(self, channel_id):
        if not CHANNEL_ID.fullmatch(channel_id):
            raise YouTubeError(MANUAL)
        return parse_feed(await self.fetch("/feeds/videos.xml", 1_000_000, {"channel_id": channel_id}), channel_id)
