import asyncio
from datetime import datetime, timedelta

from sqlalchemy import or_, select, update

from ..database import now
from ..models import Channel, Delivery, Destination, Platform, Setting, Status, Video, channel_destinations
from .retry import Result, apply_result
from .telegram import announcement
from .templates import payload
from .youtube import YouTubeError


def ingest(db, channel, feed, timestamp):
    known = set(db.scalars(select(Video.youtube_video_id).where(
        Video.youtube_video_id.in_([upload.youtube_video_id for upload in feed.uploads])
    )))
    associations = {}
    if channel.initialized:
        associations = dict(db.execute(select(
            channel_destinations.c.destination_id, channel_destinations.c.eligible_since
        ).where(channel_destinations.c.channel_id == channel.id)).all())
    discovered = queued = 0
    for upload in feed.uploads:
        if upload.youtube_video_id in known:
            continue
        discovered += 1
        baseline = not channel.initialized or upload.published_at < channel.baseline_at
        video = Video(**vars(upload), channel=channel, is_baseline=baseline)
        db.add(video)
        if not baseline:
            for destination in channel.destinations:
                if destination.enabled and upload.published_at >= associations[destination.id]:
                    initial = {}
                    if destination.blocked_reason:
                        initial = {"status": Status.FAILED, "error_message": destination.blocked_reason}
                    db.add(Delivery(video=video, destination=destination, **initial))
                    queued += 1
    channel.channel_name = feed.name
    channel.initialized = True
    channel.last_checked_at = channel.last_successful_check = timestamp
    channel.last_error = None
    return discovered, queued


def setting(db, key, default):
    record = db.get(Setting, key)
    return record.value if record else default


def store_setting(db, key, value):
    db.merge(Setting(key=key, value=str(value)))


class Dispatcher:
    def __init__(self, runtime):
        self.runtime = runtime
        self.poll_slots = asyncio.Semaphore(4)

    async def fetch(self, channel_id, youtube_id):
        async with self.poll_slots:
            try:
                feed = await self.runtime.youtube.feed(youtube_id)
            except YouTubeError as error:
                return channel_id, None, str(error)
            return channel_id, feed, None

    async def poll(self, session, channel_id=None):
        with session() as db:
            get_channels = select(Channel.id, Channel.youtube_channel_id).where(Channel.enabled)
            if channel_id is not None:
                get_channels = get_channels.where(Channel.id == channel_id)
            channels = db.execute(get_channels.order_by(Channel.id)).all()

        checked = discovered = queued = errors = 0
        for offset in range(0, len(channels), 16):
            batch = channels[offset : offset + 16]
            results = await asyncio.gather(*(self.fetch(*channel) for channel in batch))
            with session.begin() as db:
                for ident, feed, error in results:
                    channel = db.get(Channel, ident)
                    if channel is None or not channel.enabled:
                        continue
                    checked += 1
                    timestamp = now()
                    if error:
                        errors += 1
                        channel.last_checked_at = timestamp
                        channel.last_error = error
                    else:
                        new, pending = ingest(db, channel, feed, timestamp)
                        discovered += new
                        queued += pending
        return {"checked": checked, "discovered": discovered, "queued": queued, "errors": errors}

    def cooldown_key(self, destination):
        if destination.platform == Platform.TELEGRAM:
            return f"telegram_cooldown:{destination.telegram_bot_key}" if destination.telegram_bot_key else None
        return "discord_cooldown_until"

    def cooldown(self, db, destination):
        key = self.cooldown_key(destination)
        global_limit = setting(db, key, "") if key else ""
        time = datetime.fromisoformat(global_limit) if global_limit else None
        return max(filter(None, (time, destination.cooldown_until)), default=None)

    def record_limits(self, db, destination, result, timestamp):
        if result.retry_after and (result.status == Status.DELIVERED or result.status == Status.RETRYING):
            until = timestamp + timedelta(seconds=result.retry_after)
            key = self.cooldown_key(destination)
            if result.global_limit and key:
                previous = self.cooldown(db, destination)
                store_setting(db, key, max(until, previous or until).isoformat())
                if destination.platform == Platform.TELEGRAM:
                    db.execute(update(Destination).where(
                        Destination.telegram_bot_key == destination.telegram_bot_key,
                        or_(Destination.cooldown_until.is_(None), Destination.cooldown_until < until),
                    ).values(cooldown_until=until))
            else:
                destination.cooldown_until = until
        if result.block:
            destination.blocked_reason = result.error
            db.execute(update(Delivery).where(
                Delivery.destination_id == destination.id, Delivery.status.in_([Status.PENDING, Status.RETRYING])
            ).values(status=Status.FAILED, error_message=result.error, next_retry_at=None))

    def claim(self, session, delivery_id):
        with session.begin() as db:
            delivery = db.get(Delivery, delivery_id)
            timestamp = now()
            if delivery.status not in {Status.PENDING, Status.RETRYING} or not delivery.destination.enabled:
                return None
            cooldown = self.cooldown(db, delivery.destination)
            if cooldown and cooldown > timestamp:
                return None
            if delivery.destination.blocked_reason:
                delivery.status = Status.FAILED
                delivery.error_message = delivery.destination.blocked_reason
                delivery.next_retry_at = None
                return None
            delivery.status = Status.PROCESSING
            delivery.attempts += 1
            delivery.last_attempt_at = timestamp
            delivery.next_retry_at = None
            destination = delivery.destination
            video = delivery.video
            body = self.prepare(destination, video, video.channel.channel_name)
            demo = video.demo_outcome if not video.demo_platform or video.demo_platform == destination.platform else None
            return destination, body, demo, delivery.attempts

    def prepare(self, destination, video, name, *, test=False):
        if destination.platform == Platform.TELEGRAM:
            return announcement(destination.announcement_template, video, name, destination.include_thumbnail, test=test)
        return payload(destination.announcement_template, destination.embed_colour, video, name, test=test)

    async def send_external(self, destination, body):
        if destination.platform == Platform.TELEGRAM:
            try:
                token = self.runtime.vault.decrypt_bot_token(destination.encrypted_bot_token)
            except ValueError as error:
                return Result(Status.FAILED, str(error), block=True)
            chat = destination.telegram_resolved_chat_id or destination.telegram_chat_id
            return await self.runtime.telegram.send(token, chat, body, destination.silent_notifications)

        try:
            url = self.runtime.vault.decrypt(destination.encrypted_webhook_url)
        except ValueError as error:
            return Result(Status.FAILED, str(error), block=True)
        return await self.runtime.discord.request(url, body)

    async def send(self, session, delivery_id, data):
        destination, body, demo, attempts = data
        if session is self.runtime.demo:
            if demo == "retry" and attempts == 1:
                return Result(Status.RETRYING, "Demo: simulated rate limit.", retry_after=5)
            if demo == "failed" and attempts == 1:
                return Result(Status.FAILED, "Demo: simulated delivery rejection.")
            return Result(Status.DELIVERED, message_id=f"demo-{delivery_id}")
        return await self.send_external(destination, body)

    async def dispatch(self, session, only_id=None):
        with session() as db:
            timestamp = now()
            due = select(Delivery.id).join(Delivery.video).join(Delivery.destination).where(
                Destination.enabled,
                or_(Destination.cooldown_until.is_(None), Destination.cooldown_until <= timestamp),
                or_(Delivery.status == Status.PENDING,
                    (Delivery.status == Status.RETRYING) & (Delivery.next_retry_at <= timestamp)),
            )
            discord_limit = setting(db, "discord_cooldown_until", "")
            if discord_limit and datetime.fromisoformat(discord_limit) > timestamp:
                due = due.where(Destination.platform != Platform.DISCORD)
            if only_id is not None:
                due = due.where(Delivery.id == only_id)
            ids = list(db.scalars(due.order_by(Video.published_at, Delivery.id).limit(50)))

        deadline = asyncio.get_running_loop().time() + 25
        for ident in ids:
            if asyncio.get_running_loop().time() > deadline:
                break
            claimed = self.claim(session, ident)
            if claimed is None:
                continue
            result = await self.send(session, ident, claimed)
            with session.begin() as db:
                delivery = db.get(Delivery, ident)
                timestamp = now()
                apply_result(delivery, result, self.runtime.settings()["retry_limit"], timestamp)
                self.record_limits(db, delivery.destination, result, timestamp)
