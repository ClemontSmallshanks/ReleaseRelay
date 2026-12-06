from sqlalchemy import select, update

from ..database import now
from ..models import Channel, Delivery, Status, Video


def archive(db, record):
    record.archived_at = now()
    record.enabled = False
    if isinstance(record, Channel):
        record.destinations.clear()
        affected = Delivery.video_id.in_(select(Video.id).where(Video.channel_id == record.id))
        error = "The YouTube channel was removed. Delivery stopped."
    else:
        record.channels.clear()
        record.encrypted_webhook_url = None
        record.encrypted_bot_token = None
        record.verified_at = None
        record.blocked_reason = None
        affected = Delivery.destination_id == record.id
        error = "The destination was removed. Delivery stopped."
    db.execute(update(Delivery).where(
        affected, Delivery.status.in_([Status.PENDING, Status.RETRYING]),
    ).values(status=Status.FAILED, error_message=error, next_retry_at=None))
