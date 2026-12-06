import asyncio
from types import SimpleNamespace

import httpx
import pytest

from app.database import now
from app.models import Status
from app.security import Vault, quiet_external_logging, webhook_url
from app.services.discord import Discord
from app.services.templates import DEFAULT_TEMPLATE, payload, validate_template
from conftest import WEBHOOK


@pytest.mark.parametrize("template", ["{video_title.__class__}", "{video_title[0]}", "{bad}", "{description!r}", "{"])
def test_bad_templates(template):
    with pytest.raises(ValueError):
        validate_template(template)


def test_payload_and_lengths():
    video = SimpleNamespace(title="🎬" * 500, description="Hello @everyone " * 200,
                            url="https://www.youtube.com/watch?v=abcdefghijk",
                            thumbnail_url="https://i.ytimg.com/vi/abcdefghijk/hqdefault.jpg", published_at=now())
    body = payload(DEFAULT_TEMPLATE, 0xCC33FF, video, "Studio", test=True)
    embed = body["embeds"][0]
    assert body["content"].startswith("**TEST ANNOUNCEMENT**")
    assert body["allowed_mentions"] == {"parse": [], "replied_user": False}
    assert len(body["content"].encode("utf-16-le")) <= 4000
    assert len(embed["title"].encode("utf-16-le")) <= 512
    assert embed["image"]["url"] == video.thumbnail_url
    assert embed["url"] == video.url
    assert embed["color"] == 0xCC33FF


def test_vault_and_validation(config):
    with pytest.raises(ValueError):
        webhook_url(WEBHOOK.replace("discord.com", "discord.com.localhost"))
    with pytest.raises(ValueError):
        webhook_url(WEBHOOK + "?wait=true")
    vault = Vault(config.key)
    normalized = webhook_url(WEBHOOK)
    encrypted = vault.encrypt(normalized)
    assert normalized not in encrypted
    assert vault.decrypt(encrypted) == normalized
    assert vault.fingerprint(normalized) == vault.fingerprint(normalized.rsplit("/", 1)[0] + "/new_token")


@pytest.mark.parametrize(("response", "status"), [
    (httpx.Response(404, json={"token": "sensitive"}), Status.FAILED),
    (httpx.Response(502), Status.UNCERTAIN),
    (httpx.Response(204), Status.UNCERTAIN),
    (httpx.Response(429, json={"retry_after": 82.2}), Status.RETRYING),
    (httpx.ReadTimeout("sensitive"), Status.UNCERTAIN),
    (httpx.ConnectTimeout("sensitive"), Status.RETRYING),
])
def test_network_outcomes(response, status):
    def handler(request):
        assert request.url.params["wait"] == "true"
        if isinstance(response, Exception):
            raise response
        return response

    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            result = await Discord(client).request(WEBHOOK, {"content": "test"})
            assert result.status == status
            assert "sensitive" not in str(result)
            if not isinstance(response, Exception) and response.status_code == 429:
                assert result.retry_after == 82.2
    asyncio.run(exercise())


def test_outbound_http_logs_omit_webhook_credentials(caplog):
    async def exercise():
        transport = httpx.MockTransport(lambda _: httpx.Response(404, json={"token": WEBHOOK}))
        async with httpx.AsyncClient(transport=transport) as client:
            result = await Discord(client).request(webhook_url(WEBHOOK), {"content": "Mock announcement"})
        assert result.status == Status.FAILED
        assert WEBHOOK.rsplit("/", 1)[-1] not in result.error

    with caplog.at_level("DEBUG", logger="httpx"), caplog.at_level("DEBUG", logger="httpcore"):
        quiet_external_logging()
        asyncio.run(exercise())
    assert WEBHOOK.rsplit("/", 1)[-1] not in caplog.text
