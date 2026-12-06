import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from cryptography.fernet import Fernet

from app.config import Config
from app.database import now
from app.models import Channel, Delivery, Destination, Status, Video

FIXTURES = Path(__file__).with_name("fixtures")
CHANNEL = "UC" + "a" * 22
WEBHOOK_ID = "123456789012345678"
WEBHOOK = f"https://discord.com/api/webhooks/{WEBHOOK_ID}/" + "fake_test_secret_" * 3
BOT_ID = 987654321
TOKEN = f"{BOT_ID}:mock_token_only_not_a_real_credential"
CHAT = "-1001234567890"


def rss(name, published=None):
    timestamp = published or datetime.now(UTC) + timedelta(minutes=1)
    return (FIXTURES / f"{name}.xml").read_text().replace("2030-01-01T12:00:00Z", timestamp.isoformat())


@pytest.fixture
def config(tmp_path):
    return Config(Fernet.generate_key().decode(), tmp_path, tmp_path / "missing")


@pytest.fixture
def external():
    class External:
        feed = "initial"
        published = None
        calls = None
        outcomes = None

        def __init__(self):
            self.calls = []
            self.outcomes = {}
            self.telegram_outcomes = {}
            self.transport = httpx.MockTransport(self.handle)

        def handle(self, request):
            self.calls.append(request)
            if request.url.host == "www.youtube.com":
                if request.url.path.startswith("/@"):
                    return httpx.Response(200, text=f'<meta itemprop="channelId" content="{CHANNEL}">')
                assert request.url.path == "/feeds/videos.xml"
                return httpx.Response(200, text=rss(self.feed, self.published))
            if request.url.host == "api.telegram.org":
                token, method = request.url.path[4:].split("/")
                assert token == TOKEN
                plan = self.telegram_outcomes.get(method, [])
                if plan:
                    item = plan.pop(0)
                    if isinstance(item, Exception):
                        raise item
                    return item
                body = json.loads(request.content)
                result = {
                    "getMe": {"id": BOT_ID, "is_bot": True, "username": "studio_bot", "first_name": "Studio Bot"},
                    "getChat": {"id": int(CHAT), "username": "studio_demo", "type": "channel", "title": "Studio Telegram"},
                    "getChatMember": {"status": "administrator", "can_post_messages": True},
                    "sendPhoto": {"message_id": 123},
                    "sendMessage": {"message_id": 456},
                }[method]
                if method.startswith("send"):
                    assert str(body["chat_id"]).lower() in {CHAT, "@studio_demo"}
                return httpx.Response(200, json={"ok": True, "result": result})
            assert request.url.host == "discord.com"
            match = re.search(r"/webhooks/(\d+)/", request.url.path)
            assert match
            if request.method == "GET":
                return httpx.Response(200, json={"id": match[1], "type": 1})
            assert request.url.params["wait"] == "true"
            scripted = self.outcomes.get(match[1], [])
            if scripted:
                item = scripted.pop(0)
                if isinstance(item, Exception):
                    raise item
                return item
            return httpx.Response(200, json={"id": "999999999999999999"})

        @property
        def posts(self):
            return [r for r in self.calls if r.url.host == "discord.com" and r.method == "POST"]

        @property
        def telegram_posts(self):
            return [r for r in self.calls if r.url.host == "api.telegram.org" and "/send" in r.url.path]

    return External()


def seed_delivery(session, title):
    timestamp = now()
    with session.begin() as db:
        destination = Destination(name="Studio releases", encrypted_webhook_url="test-ciphertext",
                                  webhook_fingerprint="test-fingerprint", announcement_template="Release", embed_colour=0)
        channel = Channel(youtube_channel_id="test-channel", channel_name="Studio",
                          channel_url="https://www.youtube.com/", baseline_at=timestamp, destinations=[destination])
        video = Video(youtube_video_id="test-video", title=title, description="", url="https://www.youtube.com/",
                      published_at=timestamp, is_baseline=False, channel=channel)
        delivery = Delivery(video=video, destination=destination, status=Status.DELIVERED, attempts=1,
                            delivered_at=timestamp, discord_message_id="999999999999999999")
        db.add(delivery)
