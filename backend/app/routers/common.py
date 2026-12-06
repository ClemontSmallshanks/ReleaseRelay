import time
from contextlib import asynccontextmanager

from fastapi import HTTPException, Request
from sqlalchemy import select

from ..models import Platform, Status
from ..schemas import ChannelOut, DeliveryOut, DestinationOut, VideoOut


async def runtime(request: Request):
    rt = request.app.state.runtime
    requested_workspace = request.headers.get("x-releaserelay-workspace")
    if requested_workspace and request.url.path != "/api/settings":
        workspace = "demo" if rt.session is rt.demo else "production"
        if requested_workspace != workspace:
            raise HTTPException(409, "The workspace changed. Reload the dashboard before continuing.")
    return rt


def get(db, model, ident):
    record = db.get(model, ident)
    if record is None or getattr(record, "archived_at", None) is not None:
        raise HTTPException(404, f"{model.__name__} not found.")
    return record


def related(db, model, ids):
    unique = set(ids)
    records = list(db.scalars(select(model).where(model.id.in_(unique), model.archived_at.is_(None)).order_by(model.id)))
    if len(records) != len(unique):
        raise HTTPException(422, "One or more selected records no longer exist.")
    return records


@asynccontextmanager
async def operation(rt):
    if rt.closing or rt.lock.locked():
        raise HTTPException(409, "ReleaseRelay is busy. Try again in a moment.")
    async with rt.lock:
        yield


def rate_limit(rt, key, delay):
    timestamp = time.monotonic()
    if rt.cooldowns.get(key, 0) > timestamp:
        raise HTTPException(429, "Wait a moment before trying again.")
    rt.cooldowns = {name: expiry for name, expiry in rt.cooldowns.items() if expiry > timestamp}
    rt.cooldowns[key] = timestamp + delay


def video_out(video, demo):
    return VideoOut(**{name: getattr(video, name) for name in VideoOut.model_fields if name != "demo"}, demo=demo)


def channel_out(channel, demo):
    return ChannelOut(
        **{name: getattr(channel, name) for name in ChannelOut.model_fields if name not in {"demo", "destination_ids"}},
        destination_ids=sorted(destination.id for destination in channel.destinations), demo=demo,
    )


def destination_out(destination, demo, counts=None):
    counts = counts or {}
    if destination.archived_at is not None:
        mask = "Credential removed"
    elif demo:
        mask = "Simulated bot" if destination.platform == Platform.TELEGRAM else "Simulated webhook"
    elif destination.platform == Platform.TELEGRAM:
        mask = "Bot token ••••••••"
    else:
        mask = "https://discord.com/api/webhooks/••••••••"
    return DestinationOut(
        **{name: getattr(destination, name) for name in DestinationOut.model_fields
           if name not in {"demo", "webhook_mask", "channel_ids", "delivered", "failed"}},
        channel_ids=sorted(channel.id for channel in destination.channels), demo=demo,
        webhook_mask=mask, delivered=counts.get(Status.DELIVERED, 0), failed=counts.get(Status.FAILED, 0),
    )


def delivery_out(delivery, demo):
    return DeliveryOut(
        **{name: getattr(delivery, name) for name in DeliveryOut.model_fields
           if name not in {"demo", "video", "destination_name", "channel_name", "can_retry", "platform", "external_message_id"}},
        video=video_out(delivery.video, demo), destination_name=delivery.destination.name,
        channel_name=delivery.video.channel.channel_name, demo=demo, platform=delivery.destination.platform,
        external_message_id=delivery.external_message_id or delivery.discord_message_id,
        can_retry=(delivery.status in {Status.FAILED, Status.UNCERTAIN}
                   and delivery.video.channel.archived_at is None and delivery.destination.archived_at is None),
    )
