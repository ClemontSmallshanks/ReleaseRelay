import asyncio
import json
import sqlite3
from contextlib import asynccontextmanager
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import update

from app.database import now, open_database
from app.main import create_app
from app.migrations import TELEGRAM_COLUMNS
from app.models import Channel, Delivery, Destination, Setting, Status
from conftest import CHANNEL, CHAT, TOKEN, WEBHOOK, WEBHOOK_ID, seed_delivery


pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


@asynccontextmanager
async def client_for(config, external):
    app = create_app(config, external.transport)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as client:
            client.app = app
            yield client


async def add_destination(client, url=WEBHOOK, name="Studio Discord"):
    response = await client.post("/api/destinations", json={"name": name, "webhook_url": url})
    assert response.status_code == 201, response.text
    assert WEBHOOK not in response.text and "encrypted_webhook_url" not in response.text
    return response.json()["id"]


async def add_channel(client, destinations):
    response = await client.post("/api/channels", json={"source": CHANNEL, "destination_ids": destinations})
    assert response.status_code == 201, response.text
    assert response.json()["initialized"]
    return response.json()["id"]


async def release(client, external):
    external.feed = "new"
    response = await client.post("/api/scheduler/check")
    assert response.status_code == 200, response.text
    return response.json()


def clear_in_memory_throttle(client):
    client.app.state.runtime.cooldowns.clear()


async def items(client):
    return (await client.get("/api/deliveries")).json()["items"]


async def test_baseline_detection_duplicates_restart_and_dashboard(config, external):
    async with client_for(config, external) as client:
        dest = await add_destination(client)
        channel = await add_channel(client, [dest])
        assert not external.posts and not await items(client)
        videos = (await client.get(f"/api/channels/{channel}/videos")).json()
        assert len(videos) == 1 and videos[0]["is_baseline"]
        assert (await release(client, external))["queued"] == 1
        assert len(external.posts) == 1
        assert "New & shiny" in json.loads(external.posts[0].content)["embeds"][0]["title"]
        assert (await items(client))[0]["discord_message_id"] == "999999999999999999"
        export = await client.get("/api/deliveries/export?status=delivered")
        assert export.status_code == 200 and "New & shiny" in export.text
        with client.app.state.runtime.production() as db:
            record = db.get(Destination, dest)
            assert record.encrypted_webhook_url.startswith("gAAAA")
            assert WEBHOOK not in record.encrypted_webhook_url

    external.feed = "repeated"
    async with client_for(config, external) as client:
        response = await client.post(f"/api/channels/{channel}/check")
        assert response.json()["queued"] == 0
        assert len(external.posts) == 1
        assert (await client.get("/api/dashboard")).json()["delivered"] == 1
        other = await add_destination(client, WEBHOOK.replace(WEBHOOK_ID, "223456789012345678"), "Second")
        assert (await client.patch(f"/api/channels/{channel}", json={"destination_ids": [dest, other]})).status_code == 200
        clear_in_memory_throttle(client)
        assert (await client.post("/api/scheduler/check")).json()["queued"] == 0
        assert len(await items(client)) == 1


async def test_first_public_upload_after_an_empty_feed_is_delivered(config, external):
    external.feed = "empty"
    async with client_for(config, external) as client:
        channel = await add_channel(client, [await add_destination(client)])
        assert (await client.get(f"/api/channels/{channel}/videos")).json() == []
        assert not external.posts
        assert (await release(client, external))["queued"] == 1
        assert len(external.posts) == 1
        assert (await items(client))[0]["status"] == "delivered"


async def test_partial_delivery_persistent_retry_and_rate_limit(config, external):
    other_id = "223456789012345678"
    external.outcomes[other_id] = [httpx.Response(429, json={"retry_after": 90})]
    async with client_for(config, external) as client:
        await add_channel(client, [await add_destination(client), await add_destination(client, WEBHOOK.replace(WEBHOOK_ID, other_id))])
        assert (await release(client, external))["queued"] == 2
        retry = next(row for row in await items(client) if row["status"] == "retrying")
        assert retry["next_retry_at"] > retry["last_attempt_at"]
        assert len(external.posts) == 2

    async with client_for(config, external) as client:
        await client.post("/api/scheduler/check")
        assert len(external.posts) == 2
        rt = client.app.state.runtime
        with rt.production.begin() as db:
            due = now() - timedelta(seconds=1)
            db.execute(update(Delivery).where(Delivery.id == retry["id"]).values(next_retry_at=due))
            db.execute(update(Destination).where(Destination.id == retry["destination_id"]).values(cooldown_until=due))
        clear_in_memory_throttle(client)
        await client.post("/api/scheduler/check")
        assert len(external.posts) == 3 and other_id in external.posts[-1].url.path
        assert {row["status"] for row in await items(client)} == {"delivered"}


async def test_uncertain_and_interrupted_delivery(config, external):
    external.outcomes[WEBHOOK_ID] = [httpx.ReadTimeout("secret")]
    async with client_for(config, external) as client:
        await add_channel(client, [await add_destination(client)])
        await release(client, external)
        row = (await items(client))[0]
        assert row["status"] == "uncertain" and "secret" not in row["error_message"]
        retry_url = f'/api/deliveries/{row["id"]}/retry'
        assert (await client.post(retry_url, json={})).status_code == 409
        assert len(external.posts) == 1
        with client.app.state.runtime.production.begin() as db:
            db.get(Delivery, row["id"]).status = Status.PROCESSING
    async with client_for(config, external) as client:
        assert (await items(client))[0]["status"] == "uncertain"
        assert (await client.post(retry_url, json={"acknowledge_uncertain": True})).json()["status"] == "delivered"


async def test_demo_isolation_failure_and_repeat(config, external):
    async with client_for(config, external) as client:
        await add_destination(client)
        assert (await client.patch("/api/settings", json={"demo_mode": True})).status_code == 200
        demo_destinations = (await client.get("/api/destinations")).json()
        assert {item["platform"] for item in demo_destinations} == {"discord", "telegram"}
        assert all(item["demo"] for item in demo_destinations)
        assert (await client.post("/api/demo/simulate-upload", json={"outcome": "failed"})).json()["queued"] == 2
        assert (await client.post("/api/demo/simulate-upload", json={"repeat_last": True})).json()["queued"] == 0
        by_platform = {row["platform"]: row for row in await items(client)}
        assert by_platform["telegram"]["status"] == "delivered" and by_platform["telegram"]["attempts"] == 1
        row = by_platform["discord"]
        assert row["status"] == "failed" and row["demo"]
        assert (await client.post(f'/api/deliveries/{row["id"]}/retry', json={})).json()["status"] == "delivered"
        await client.patch("/api/settings", json={"demo_mode": False})
        assert not await items(client)
        assert (await client.get("/api/destinations")).json()[0]["demo"] is False
        assert external.calls == []


async def test_connection_preview_invalid_webhook_and_credential_errors(config, external):
    async with client_for(config, external) as client:
        dest = await add_destination(client)
        assert (await client.post(f"/api/destinations/{dest}/test")).status_code == 200
        assert not external.posts
        assert (await client.post("/api/destinations/preview", json={"announcement_template": "{video_title}"})).status_code == 200
        bad = await client.patch(f"/api/destinations/{dest}", json={"webhook_url": WEBHOOK + "?secret=token"})
        assert bad.status_code == 422 and "secret=token" not in bad.text
        assert (await client.post(f"/api/destinations/{dest}/test-announcement")).status_code == 200
        assert "TEST ANNOUNCEMENT" in json.loads(external.posts[0].content)["content"]
        await add_channel(client, [dest])
        external.outcomes[WEBHOOK_ID] = [httpx.Response(404, json={"message": WEBHOOK})]
        await release(client, external)
        assert (await items(client))[0]["status"] == "failed"
        assert WEBHOOK not in (await items(client))[0]["error_message"]
        assert (await client.get(f"/api/destinations/{dest}")).json()["blocked_reason"]


async def test_local_security_and_scheduler_settings(config, external):
    async with client_for(config, external) as client:
        assert (await client.get("/api/health")).json() == {"status": "ok"}
        assert (await client.get("/api/health", headers={"Host": "evil.example"})).status_code == 400
        assert (await client.patch("/api/settings", headers={"Origin": "https://evil.example"}, json={"demo_mode": True})).status_code == 403
        assert (await client.get("/api/scheduler/status")).json()["next_check_at"]
        assert (await client.patch("/api/settings", json={"poll_interval": 15})).status_code == 422
        await client.patch("/api/settings", json={"automatic": False})
        assert (await client.get("/api/scheduler/status")).json()["next_check_at"] is None


async def test_concurrent_manual_and_background_poll(config, external):
    app = create_app(config, external.transport)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as client:
            rt = app.state.runtime
            started = asyncio.Event()
            finish = asyncio.Event()

            async def poll(*_):
                started.set()
                await finish.wait()
                return {"checked": 0, "discovered": 0, "queued": 0, "errors": 0}

            rt.dispatcher.poll = poll
            first = asyncio.create_task(client.post("/api/scheduler/check"))
            await asyncio.wait_for(started.wait(), timeout=2)
            second = await client.post("/api/scheduler/check")
            assert second.status_code == 409
            scheduled = asyncio.create_task(rt.background_check())
            await asyncio.sleep(0)
            assert not scheduled.done()
            finish.set()
            assert (await first).status_code == 200
            await asyncio.wait_for(scheduled, timeout=2)



async def test_new_association_does_not_receive_an_older_upload(config, external):
    async with client_for(config, external) as client:
        channel_id = await add_channel(client, [])
        dest_id = await add_destination(client)
        response = await client.patch(f"/api/channels/{channel_id}", json={"destination_ids": [dest_id]})
        assert response.status_code == 200
        rt = client.app.state.runtime

        with rt.production.begin() as db:
            db.get(Channel, channel_id).baseline_at = now() - timedelta(days=2)
        # The upload is new to the channel but predates the configured route.
        external.published = now() - timedelta(days=1)
        check = await release(client, external)
        assert check["discovered"] == 1
        assert check["queued"] == 0
        assert not external.posts


async def test_automatic_job_detects_a_release_without_an_api_check(config, external):
    async with client_for(config, external) as client:
        await add_channel(client, [await add_destination(client)])
        external.feed = "new"
        rt = client.app.state.runtime
        rt.scheduler.modify_job("poll", next_run_time=now())
        async with asyncio.timeout(7):
            while not external.posts:
                await asyncio.sleep(0.05)
        assert len(external.posts) == 1
        assert (await items(client))[0]["status"] == "delivered"


async def test_workspace_change_rejects_stale_browser_actions(config, external):
    async with client_for(config, external) as client:
        destination = await add_destination(client)
        response = await client.post(f"/api/destinations/{destination}/test-announcement",
                                     headers={"X-ReleaseRelay-Workspace": "demo"})
        assert response.status_code == 409
        assert not external.posts


async def test_background_worker_sends_due_demo_retry(config, external):
    async with client_for(config, external) as client:
        await client.patch("/api/settings", json={"demo_mode": True})
        await client.post("/api/demo/simulate-upload", json={"outcome": "retry", "failure_platform": "telegram"})
        by_platform = {row["platform"]: row for row in await items(client)}
        assert by_platform["discord"]["status"] == "delivered"
        row = by_platform["telegram"]
        assert row["status"] == "retrying"
        with client.app.state.runtime.demo.begin() as db:
            due = now() - timedelta(seconds=1)
            db.get(Delivery, row["id"]).next_retry_at = due
            db.get(Destination, row["destination_id"]).cooldown_until = due
        target = f'/api/deliveries/{row["id"]}'
        async with asyncio.timeout(7):
            while (await client.get(target)).json()["status"] != "delivered":
                await asyncio.sleep(0.15)
        assert (await client.get(target)).json()["attempts"] == 2
        assert (await client.get(f'/api/deliveries/{by_platform["discord"]["id"]}')).json()["attempts"] == 1
        assert not external.calls


@pytest.mark.parametrize("resource", ["channels", "destinations"])
async def test_removal_preserves_delivery_and_same_id_can_be_reconnected(config, external, resource):
    async with client_for(config, external) as client:
        dest = await add_destination(client)
        channel = await add_channel(client, [dest])
        assert (await release(client, external))["queued"] == 1
        ident = channel if resource == "channels" else dest
        path = f"/api/{resource}/{ident}"
        assert (await client.delete(path)).status_code == 204
        assert (await client.get(path)).status_code == 404
        assert (await client.get(f"/api/{resource}")).json() == []
        archived = (await client.get(f"/api/{resource}?include_archived=true")).json()
        assert archived[0]["id"] == ident and archived[0]["archived_at"]
        row = (await items(client))[0]
        assert row["status"] == "delivered"
        assert row["discord_message_id"] == "999999999999999999"
        assert (await client.get("/api/dashboard")).json()["delivered"] == 1
        export = await client.get("/api/deliveries/export", headers={"X-ReleaseRelay-Workspace": "production"})
        assert export.status_code == 200 and "New & shiny" in export.text

    async with client_for(config, external) as client:
        if resource == "channels":
            assert await add_channel(client, [dest]) == channel
        else:
            assert await add_destination(client) == dest
            assert (await client.patch(f"/api/channels/{channel}", json={"destination_ids": [dest]})).status_code == 200
        assert (await client.post("/api/scheduler/check")).json()["queued"] == 0
        assert len(await items(client)) == len(external.posts) == 1


async def test_validation_does_not_echo_webhook_credentials(config, external):
    async with client_for(config, external) as client:
        body = {"name": "Studio", "webhook_url": WEBHOOK, WEBHOOK: "pasted in the wrong field"}
        rejected = await client.post("/api/destinations", json=body)
        assert rejected.status_code == 422
        assert WEBHOOK.rsplit("/", 1)[-1] not in rejected.text
        assert not external.calls


async def add_telegram(client, chat=CHAT, **options):
    response = await client.post("/api/destinations", json={
        "platform": "telegram", "name": "Studio Telegram", "telegram_bot_token": TOKEN,
        "telegram_chat_id": chat, **options,
    })
    assert response.status_code == 201, response.text
    assert TOKEN not in response.text and "encrypted_bot_token" not in response.text
    return response.json()["id"]


async def test_telegram_connection_preview_and_test_send(config, external):
    async with client_for(config, external) as client:
        dest = await add_telegram(client, "@Studio_Demo", silent_notifications=True)
        test = await client.post(f"/api/destinations/{dest}/test")
        assert test.status_code == 200, test.text
        assert test.json()["telegram_bot_username"] == "studio_bot" and test.json()["telegram_chat_type"] == "channel"
        assert TOKEN not in test.text and external.telegram_posts == []
        detail = (await client.get(f"/api/destinations/{dest}")).json()
        assert detail["verified_at"] and detail["telegram_bot_name"] == "Studio Bot"
        preview = (await client.post(f"/api/destinations/{dest}/preview")).json()
        assert preview["platform"] == "telegram" and preview["bot_name"] == "Studio Bot" and preview["thumbnail"]
        assert external.telegram_posts == []
        send = await client.post(f"/api/destinations/{dest}/test-announcement")
        assert send.status_code == 200 and send.json()["external_message_id"] == "456"
        assert "TEST ANNOUNCEMENT" in json.loads(external.telegram_posts[0].content)["text"]
        assert json.loads(external.telegram_posts[0].content)["disable_notification"] is True
        with client.app.state.runtime.production() as db:
            record = db.get(Destination, dest)
            assert TOKEN not in record.encrypted_bot_token
            assert client.app.state.runtime.vault.decrypt_bot_token(record.encrypted_bot_token) == TOKEN


async def test_telegram_and_discord_release_retry_restart_and_csv(config, external):
    async with client_for(config, external) as client:
        discord = await add_destination(client)
        telegram = await add_telegram(client)
        await add_channel(client, [discord, telegram])
        external.telegram_outcomes["sendPhoto"] = [httpx.Response(429, json={
            "ok": False, "error_code": 429, "parameters": {"retry_after": 120},
        })]
        assert (await release(client, external))["queued"] == 2
        by_platform = {row["platform"]: row for row in await items(client)}
        assert by_platform["discord"]["status"] == "delivered"
        retry = by_platform["telegram"]
        assert retry["status"] == "retrying" and retry["next_retry_at"] > retry["last_attempt_at"]

    async with client_for(config, external) as client:
        await client.post("/api/scheduler/check")
        assert len(external.posts) == len(external.telegram_posts) == 1
        runtime = client.app.state.runtime
        with runtime.production.begin() as db:
            due = now() - timedelta(seconds=1)
            db.get(Delivery, retry["id"]).next_retry_at = due
            destination = db.get(Destination, telegram)
            destination.cooldown_until = due
            db.get(Setting, f"telegram_cooldown:{destination.telegram_bot_key}").value = due.isoformat()
        external.feed = "repeated"
        clear_in_memory_throttle(client)
        assert (await client.post("/api/scheduler/check")).json()["queued"] == 0
        assert len(external.posts) == 1 and len(external.telegram_posts) == 2
        rows = (await client.get("/api/deliveries?platform=telegram")).json()["items"]
        assert len(rows) == 1 and rows[0]["status"] == "delivered" and rows[0]["external_message_id"] == "123"
        assert rows[0]["discord_message_id"] is None and rows[0]["attempts"] == 2
        export = await client.get("/api/deliveries/export?platform=telegram")
        assert "External message ID" in export.text and "telegram,123" in export.text and "Studio Discord" not in export.text
        dashboard = (await client.get("/api/dashboard")).json()
        assert dashboard["delivered"] == 2 and dashboard["discord_destinations"] == dashboard["telegram_destinations"] == 1


async def test_telegram_validation_and_permission_errors_are_redacted(config, external):
    async with client_for(config, external) as client:
        invalid = await client.post("/api/destinations", json={
            "platform": "telegram", "name": "Studio", "telegram_bot_token": TOKEN + "/invalid", "telegram_chat_id": CHAT,
        })
        assert invalid.status_code == 422 and TOKEN not in invalid.text
        dest = await add_telegram(client)
        external.telegram_outcomes["getChatMember"] = [
            httpx.Response(403, json={"ok": False, "error_code": 403, "description": TOKEN}),
        ]
        response = await client.post(f"/api/destinations/{dest}/test")
        assert response.status_code == 502 and TOKEN not in response.text
        assert (await client.get(f"/api/destinations/{dest}")).json()["blocked_reason"]
        assert not external.telegram_posts


def test_v2_upgrade_backs_up_and_preserves_v1_data(config):
    path = config.data_dir / "legacy.sqlite3"
    session = open_database(path)
    seed_delivery(session, "Existing release")
    with session.begin() as db:
        db.add(Setting(key="poll_interval", value="75"))
        db.get(Destination, 1).encrypted_webhook_url = "existing-ciphertext"
    session.kw["bind"].dispose()
    with sqlite3.connect(path) as db:
        db.execute("DROP INDEX ix_destinations_telegram_fingerprint")
        for name in TELEGRAM_COLUMNS:
            db.execute(f"ALTER TABLE destinations DROP COLUMN {name}")
        db.execute("ALTER TABLE deliveries DROP COLUMN external_message_id")
        db.execute("ALTER TABLE videos DROP COLUMN demo_platform")
        db.execute("PRAGMA user_version = 1")
    for _ in range(2):
        upgraded = open_database(path)
        with upgraded() as db:
            destination = db.get(Destination, 1)
            assert destination.platform == "discord"
            assert destination.encrypted_webhook_url == "existing-ciphertext"
            assert destination.channels[0].youtube_channel_id == "test-channel"
            delivery = db.get(Delivery, 1)
            assert delivery.video.title == "Existing release"
            assert delivery.discord_message_id == delivery.external_message_id == "999999999999999999"
            assert db.get(Setting, "poll_interval").value == "75"
        upgraded.kw["bind"].dispose()
    backups = list(path.parent.glob("legacy.sqlite3.before-v2-*.bak"))
    assert len(backups) == 1 and backups[0].stat().st_mode & 0o777 == 0o600
    with sqlite3.connect(backups[0]) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 1
        assert db.execute("SELECT encrypted_webhook_url FROM destinations").fetchone()[0] == "existing-ciphertext"
