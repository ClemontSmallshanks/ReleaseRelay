import math
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import update

from ..models import Delivery, Platform, Status


@dataclass(frozen=True)
class Result:
    status: Status
    error: str | None = None
    message_id: str | None = None
    retry_after: float = 0
    block: bool = False
    global_limit: bool = False
    media_rejected: bool = False


def seconds(value):
    try:
        delay = float(value)
    except (TypeError, ValueError, OverflowError):
        return 0
    return max(0, delay) if math.isfinite(delay) and delay < 100_000_000 else 0


def recover(session_factory):
    with session_factory.begin() as db:
        db.execute(update(Delivery).where(Delivery.status == Status.PROCESSING).values(
            status=Status.UNCERTAIN, next_retry_at=None,
            error_message="ReleaseRelay stopped before the platform confirmed the result.",
        ))


def apply_result(delivery, result, retry_limit, timestamp):
    delivery.status = result.status
    delivery.error_message = result.error
    if result.status == Status.DELIVERED:
        delivery.delivered_at = timestamp
        delivery.external_message_id = result.message_id
        if delivery.destination.platform == Platform.DISCORD:
            delivery.discord_message_id = result.message_id
    if result.status == Status.RETRYING:
        if delivery.retry_count >= retry_limit:
            delivery.status = Status.FAILED
        else:
            delay = max(5 * 2 ** delivery.retry_count, result.retry_after)
            delivery.retry_count += 1
            delivery.next_retry_at = timestamp + timedelta(seconds=delay)
