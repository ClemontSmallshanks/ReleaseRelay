import sqlite3
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.database import now, open_database
from app.models import Channel, Delivery, Destination, Status, Video
from app.services.archive import archive
from conftest import seed_delivery


@pytest.mark.parametrize("model", [Channel, Destination])
def test_archive_keeps_history_and_cancels_pending_deliveries(tmp_path, model):
    session = open_database(tmp_path / "relay.sqlite3")
    seed_delivery(session, "Delivered release")
    with session.begin() as db:
        channel = db.get(Channel, 1)
        video = Video(youtube_video_id="test-new", title="Another release", description="",
                      url="https://www.youtube.com/", published_at=now(), is_baseline=False, channel=channel)
        db.add(Delivery(video=video, destination_id=1, status=Status.RETRYING, attempts=1,
                        next_retry_at=now() + timedelta(minutes=1)))

    with session.begin() as db:
        archive(db, db.get(model, 1))

    with session() as db:
        record = db.get(model, 1)
        assert record.archived_at and not record.enabled
        assert not db.get(Channel, 1).destinations and not db.get(Destination, 1).channels
        assert db.scalars(select(Video.title).order_by(Video.id)).all() == ["Delivered release", "Another release"]
        delivered, stopped = db.scalars(select(Delivery).order_by(Delivery.id)).all()
        assert delivered.status == Status.DELIVERED
        assert delivered.discord_message_id == "999999999999999999"
        assert stopped.status == Status.FAILED and stopped.attempts == 1 and stopped.next_retry_at is None
        assert "removed" in stopped.error_message
        if model is Destination:
            assert record.encrypted_webhook_url is None
            assert record.webhook_fingerprint == "test-fingerprint"


def test_legacy_database_gets_archive_columns_without_losing_deliveries(tmp_path):
    path = tmp_path / "old.sqlite3"
    session = open_database(path)
    seed_delivery(session, "Existing release")
    session.kw["bind"].dispose()
    with sqlite3.connect(path) as db:
        db.execute("ALTER TABLE channels DROP COLUMN archived_at")
        db.execute("ALTER TABLE destinations DROP COLUMN archived_at")
        db.execute("PRAGMA user_version = 0")

    for _ in range(2):
        upgraded = open_database(path)
        with upgraded() as db:
            item = db.get(Delivery, 1)
            assert item.video.title == "Existing release"
            assert item.video.channel.archived_at is None
            assert item.destination.archived_at is None
            assert item.status == Status.DELIVERED
        upgraded.kw["bind"].dispose()
