from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import func, select, update

from ..database import now
from ..models import Channel, Delivery, Destination, Platform, Status, Video
from ..schemas import DestinationCreate, DestinationOut, DestinationPatch, Preview, PreviewOut, TelegramPreview, TestOut
from ..services.archive import archive
from ..services.retry import Result
from ..services.telegram import DEFAULT_TELEGRAM_TEMPLATE, announcement, display
from ..services.templates import DEFAULT_TEMPLATE, payload
from ..services.youtube import Upload
from .common import destination_out, get, operation, rate_limit, related, runtime

router = APIRouter(prefix="/destinations", tags=["Destinations"])
CREDENTIAL_FIELDS = {"webhook_url", "telegram_bot_token", "telegram_chat_id"}
TELEGRAM_METADATA = ("telegram_bot_username", "telegram_bot_name", "telegram_chat_name", "telegram_chat_type",
                     "telegram_resolved_chat_id")


def example():
    return Upload("demo-preview", "The Last Signal — Official Short Film",
                  "A short film from the studio. A transmission arrives as the city goes dark.",
                  "https://www.youtube.com/", "/release-preview.jpg", now())


def template_for(platform, template=None):
    return template or (DEFAULT_TELEGRAM_TEMPLATE if platform == Platform.TELEGRAM else DEFAULT_TEMPLATE)


def fingerprint(rt, platform, secret, chat):
    if platform == Platform.TELEGRAM:
        return Destination.telegram_fingerprint, rt.vault.telegram_key(secret, chat)
    return Destination.webhook_fingerprint, rt.vault.fingerprint(secret)


def save_credential(rt, db, destination, secret, chat):
    column, key = fingerprint(rt, destination.platform, secret, chat)
    duplicate = db.scalar(select(Destination.id).where(column == key))
    if duplicate is not None and duplicate != destination.id:
        raise HTTPException(409, "This destination is already configured.")
    previous = getattr(destination, column.key)
    if previous and previous != key:
        db.execute(update(Delivery).where(
            Delivery.destination_id == destination.id, Delivery.status.in_([Status.PENDING, Status.RETRYING]),
        ).values(status=Status.FAILED, next_retry_at=None, error_message="The destination was replaced."))
        if destination.platform == Platform.TELEGRAM:
            destination.cooldown_until = None
    setattr(destination, column.key, key)
    ciphertext = rt.vault.encrypt(secret)
    if destination.platform == Platform.TELEGRAM:
        destination.encrypted_bot_token = ciphertext
        destination.telegram_chat_id = chat
        destination.telegram_bot_key = rt.vault.telegram_key(secret)
        for field in TELEGRAM_METADATA:
            setattr(destination, field, None)
    else:
        destination.encrypted_webhook_url = ciphertext
    destination.blocked_reason = None
    destination.verified_at = None


def delivery_counts(db, ids):
    counts = {}
    rows = db.execute(select(Delivery.destination_id, Delivery.status, func.count()).where(
        Delivery.destination_id.in_(ids), Delivery.status.in_([Status.DELIVERED, Status.FAILED]),
    ).group_by(Delivery.destination_id, Delivery.status))
    for ident, status, count in rows:
        counts.setdefault(ident, {})[status] = count
    return counts


def view(db, destination, demo):
    return destination_out(destination, demo, delivery_counts(db, [destination.id]).get(destination.id))


@router.get("", response_model=list[DestinationOut])
async def list_destinations(include_archived: bool = False, rt=Depends(runtime)):
    session = rt.session
    rows = select(Destination).order_by(Destination.id)
    if not include_archived:
        rows = rows.where(Destination.archived_at.is_(None))
    with session() as db:
        destinations = list(db.scalars(rows))
        counts = delivery_counts(db, [item.id for item in destinations])
        return [destination_out(item, session is rt.demo, counts.get(item.id)) for item in destinations]


@router.post("", response_model=DestinationOut, status_code=201)
async def create_destination(data: DestinationCreate, rt=Depends(runtime)):
    async with operation(rt):
        session = rt.session
        if session is rt.demo:
            raise HTTPException(409, "Switch to production to add a real destination.")
        with session.begin() as db:
            secret = data.telegram_bot_token if data.platform == Platform.TELEGRAM else data.webhook_url
            column, key = fingerprint(rt, data.platform, secret, data.telegram_chat_id)
            destination = db.scalar(select(Destination).where(column == key))
            if destination is None:
                destination = Destination(platform=data.platform)
            elif destination.archived_at is None:
                raise HTTPException(409, "This destination is already configured.")
            for field, value in data.model_dump(exclude=CREDENTIAL_FIELDS | {"channel_ids", "announcement_template"}).items():
                setattr(destination, field, value)
            destination.announcement_template = template_for(data.platform, data.announcement_template)
            destination.archived_at = None
            save_credential(rt, db, destination, secret, data.telegram_chat_id)
            destination.channels = related(db, Channel, data.channel_ids)
            db.add(destination)
            db.flush()
            return view(db, destination, False)


def make_preview(data, db, destination=None):
    platform = destination.platform if destination else data.platform
    template = template_for(platform, data.announcement_template)
    if data.video_id is not None:
        video = get(db, Video, data.video_id)
        name = video.channel.channel_name
    else:
        video, name = example(), "Studio Films"
    if platform == Platform.TELEGRAM:
        draft = announcement(template, video, name, data.include_thumbnail, preview=True)
        bot_name = (destination.telegram_bot_name or destination.telegram_bot_username) if destination else None
        return TelegramPreview(**display(draft, bool(draft["thumbnail"])), bot_name=bot_name or "ReleaseRelay Bot")
    return payload(template, data.embed_colour, video, name)


@router.post("/preview", response_model=PreviewOut | TelegramPreview, response_model_exclude_none=True)
async def preview(data: Preview, rt=Depends(runtime)):
    with rt.session() as db:
        return make_preview(data, db)


@router.get("/{ident}", response_model=DestinationOut)
async def destination_detail(ident: int, rt=Depends(runtime)):
    session = rt.session
    with session() as db:
        return view(db, get(db, Destination, ident), session is rt.demo)


@router.patch("/{ident}", response_model=DestinationOut)
async def edit_destination(ident: int, data: DestinationPatch, rt=Depends(runtime)):
    async with operation(rt):
        session = rt.session
        with session.begin() as db:
            destination = get(db, Destination, ident)
            credentials = data.model_fields_set & CREDENTIAL_FIELDS
            if credentials:
                if session is rt.demo:
                    raise HTTPException(409, "Demo destinations use simulated credentials.")
                if destination.platform == Platform.TELEGRAM and not data.webhook_url:
                    try:
                        token = data.telegram_bot_token or rt.vault.decrypt_bot_token(destination.encrypted_bot_token)
                    except ValueError as error:
                        raise HTTPException(422, str(error)) from None
                    save_credential(rt, db, destination, token, data.telegram_chat_id or destination.telegram_chat_id)
                elif destination.platform == Platform.DISCORD and credentials == {"webhook_url"}:
                    save_credential(rt, db, destination, data.webhook_url, None)
                else:
                    raise HTTPException(422, "Credentials must match the destination platform.")
            if data.channel_ids is not None:
                destination.channels = related(db, Channel, data.channel_ids)
            for key, value in data.model_dump(exclude_unset=True, exclude=CREDENTIAL_FIELDS | {"channel_ids"}).items():
                setattr(destination, key, value)
            destination.updated_at = now()
            return view(db, destination, session is rt.demo)


@router.delete("/{ident}", status_code=204)
async def delete_destination(ident: int, rt=Depends(runtime)):
    async with operation(rt):
        session = rt.session
        if session is rt.demo:
            raise HTTPException(409, "The demo sample destination cannot be removed.")
        with session.begin() as db:
            archive(db, get(db, Destination, ident))
    return Response(status_code=204)


@router.post("/{ident}/preview", response_model=PreviewOut | TelegramPreview, response_model_exclude_none=True)
async def saved_preview(ident: int, data: Preview | None = None, rt=Depends(runtime)):
    with rt.session() as db:
        destination = get(db, Destination, ident)
        return make_preview(data or Preview(announcement_template=destination.announcement_template,
                                            embed_colour=destination.embed_colour,
                                            include_thumbnail=destination.include_thumbnail), db, destination)


async def verify_connection(rt, destination):
    try:
        if destination.platform == Platform.TELEGRAM:
            token = rt.vault.decrypt_bot_token(destination.encrypted_bot_token)
            chat = destination.telegram_resolved_chat_id or destination.telegram_chat_id
            return await rt.telegram.verify(token, chat)
        url = rt.vault.decrypt(destination.encrypted_webhook_url)
        return await rt.discord.request(url), None
    except ValueError as error:
        return Result(Status.FAILED, str(error), block=True), None


async def test_destination(rt, ident, send):
    async with operation(rt):
        session = rt.session
        with session() as db:
            destination = get(db, Destination, ident)
            is_telegram = destination.platform == Platform.TELEGRAM
            if session is rt.demo:
                message = "Simulated test announcement. No message was sent." if send else "Simulated destination is ready."
                return TestOut(message=message)
            until = rt.dispatcher.cooldown(db, destination)
            if until and until > now():
                raise HTTPException(429, "A destination rate limit is active. Try again later.")
            if send and destination.blocked_reason:
                raise HTTPException(409, "Repair and verify this destination before testing delivery.")
        rate_limit(rt, "test-announcement" if send else "test-connection", 15 if send else 5)
        details = None
        if send:
            video = example()
            sample = Upload(video.youtube_video_id, video.title, video.description, video.url, None, video.published_at)
            result = await rt.dispatcher.send_external(destination, rt.dispatcher.prepare(destination, sample, "Studio Films", test=True))
        else:
            result, details = await verify_connection(rt, destination)
        with session.begin() as db:
            saved = get(db, Destination, ident)
            rt.dispatcher.record_limits(db, saved, result, now())
            if result.status == Status.DELIVERED:
                saved.blocked_reason = None
                saved.verified_at = now()
                for field, value in (details or {}).items():
                    setattr(saved, field, value)
            elif result.block:
                saved.verified_at = None
        if result.status != Status.DELIVERED:
            raise HTTPException(429 if result.retry_after else 502, result.error)
        if send:
            message = "Test announcement sent."
        elif is_telegram:
            bot = details["telegram_bot_username"] or details["telegram_bot_name"] or "Bot"
            chat = details["telegram_chat_name"] or destination.telegram_chat_id
            kind = details["telegram_chat_type"]
            message = f"Telegram connection verified for {bot} in {chat} ({kind})."
            if kind == "private":
                message += " The recipient must start the bot and may block it at any time."
        else:
            message = "Discord webhook connection verified."
        return TestOut(message=message, external_message_id=result.message_id,
                       discord_message_id=None if is_telegram else result.message_id,
                       **{field: value for field, value in (details or {}).items() if field != "telegram_resolved_chat_id"})


@router.post("/{ident}/test", response_model=TestOut)
async def test_connection(ident: int, rt=Depends(runtime)):
    return await test_destination(rt, ident, False)


@router.post("/{ident}/test-announcement", response_model=TestOut)
async def test_announcement(ident: int, rt=Depends(runtime)):
    return await test_destination(rt, ident, True)
