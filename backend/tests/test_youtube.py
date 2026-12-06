import asyncio

import httpx
import pytest

from app.services.youtube import YouTube, YouTubeError, channel_input, parse_feed
from conftest import CHANNEL, rss


def test_rss_parses_and_orders_entries():
    result = parse_feed(rss("new").encode(), CHANNEL)
    assert result.name == "Studio Films"
    assert [video.youtube_video_id for video in result.uploads] == ["previous001", "newvideo001"]
    newest = result.uploads[-1]
    assert newest.title == "New & shiny"
    assert newest.description == "Studio release description"
    assert newest.url.endswith("watch?v=newvideo001")
    assert newest.thumbnail_url.startswith("https://i.ytimg.com/")
    assert newest.published_at.utcoffset().total_seconds() == 0


@pytest.mark.parametrize("name", ["malformed"])
def test_invalid_rss(name):
    with pytest.raises(YouTubeError):
        parse_feed(rss(name).encode(), CHANNEL)


def test_valid_empty_and_wrong_channel_feeds():
    assert parse_feed(rss("empty").encode(), CHANNEL).uploads == []
    with pytest.raises(YouTubeError, match="different channel"):
        parse_feed(rss("empty").encode(), "UC" + "b" * 22)


def test_accepts_a_full_channel_id_in_the_feed_header():
    feed = rss("empty").replace(
        f"<yt:channelId>{CHANNEL[2:]}</yt:channelId>",
        f"<yt:channelId>{CHANNEL}</yt:channelId>",
    )
    assert parse_feed(feed.encode(), CHANNEL).name == "Studio Films"


def test_rejects_a_video_from_a_different_channel():
    feed = rss("initial").replace(f"<yt:channelId>{CHANNEL}</yt:channelId>",
                                  f"<yt:channelId>UC{'b' * 22}</yt:channelId>")
    with pytest.raises(YouTubeError, match="incomplete video entry"):
        parse_feed(feed.encode(), CHANNEL)


@pytest.mark.parametrize("source", ["UCshort", "https://youtube.com.evil/@studio", "https://youtube.com:8080/@studio",
                                    "https://user@youtube.com/@studio", "http://youtube.com/@studio"])
def test_bad_channel_inputs(source):
    with pytest.raises(YouTubeError, match="Enter the UC"):
        channel_input(source)


def test_handle_resolution(external):
    async def exercise():
        async with httpx.AsyncClient(transport=external.transport) as client:
            source = YouTube(client)
            assert await source.resolve(f"https://www.youtube.com/channel/{CHANNEL}/videos") == CHANNEL
            assert await source.resolve("https://youtube.com/@Studio") == CHANNEL
    asyncio.run(exercise())


def test_declines_redirect():
    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(
            lambda _: httpx.Response(302, headers={"Location": "http://127.0.0.1/private"})
        )) as client:
            with pytest.raises(YouTubeError, match="302"):
                await YouTube(client).feed(CHANNEL)
    asyncio.run(exercise())
