import csv
import io
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import func, or_, select
from sqlalchemy.orm import joinedload

from ..models import Channel, Delivery, Destination, Platform, Status, Video
from ..schemas import DeliveryOut, HistoryOut, Retry
from .common import delivery_out, get, operation, rate_limit, runtime

router = APIRouter(prefix="/deliveries", tags=["Activity"])


async def query(channel_id: int | None = None, destination_id: int | None = None, status: Status | None = None,
          search: Annotated[str, Query(max_length=150)] = "", platform: Platform | None = None):
    rows = select(Delivery).join(Delivery.video).join(Video.channel).join(Delivery.destination)
    if channel_id is not None:
        rows = rows.where(Channel.id == channel_id)
    if destination_id is not None:
        rows = rows.where(Destination.id == destination_id)
    if status is not None:
        rows = rows.where(Delivery.status == status)
    if platform is not None:
        rows = rows.where(Destination.platform == platform)
    if search.strip():
        rows = rows.where(or_(*(column.icontains(search.strip(), autoescape=True)
                                for column in (Video.title, Channel.channel_name, Destination.name, Delivery.error_message))))
    return rows


def ordered(rows):
    return rows.options(joinedload(Delivery.video).joinedload(Video.channel), joinedload(Delivery.destination)) \
        .order_by(Delivery.created_at.desc(), Delivery.id.desc())


@router.get("", response_model=HistoryOut)
async def deliveries(rows=Depends(query), limit: Annotated[int, Query(ge=1, le=100)] = 30,
                     offset: Annotated[int, Query(ge=0)] = 0, rt=Depends(runtime)):
    session = rt.session
    with session() as db:
        total = db.scalar(select(func.count()).select_from(rows.subquery()))
        items = db.scalars(ordered(rows).offset(offset).limit(limit))
        return HistoryOut(items=[delivery_out(item, session is rt.demo) for item in items], total=total)


def cell(value):
    if isinstance(value, str) and (value[:1] in {"\t", "\r", "\n"} or value.lstrip()[:1] in {"=", "+", "-", "@"}):
        return "'" + value
    return value


@router.get("/export")
async def export(rows=Depends(query), rt=Depends(runtime)):
    session = rt.session
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["Video", "Channel", "Destination", "Status", "Attempts", "Created at (UTC)", "Delivered at (UTC)",
                     "Discord message ID", "Error", "Demo", "Platform", "External message ID"])
    with session() as db:
        for item in db.scalars(ordered(rows).execution_options(yield_per=100)):
            writer.writerow(map(cell, [
                item.video.title, item.video.channel.channel_name, item.destination.name, item.status.value,
                item.attempts, item.created_at.isoformat(), item.delivered_at.isoformat() if item.delivered_at else "",
                item.discord_message_id, item.error_message, session is rt.demo, item.destination.platform,
                item.external_message_id or item.discord_message_id,
            ]))
    return Response(buffer.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="releaserelay-activity.csv"'})


@router.get("/{ident}", response_model=DeliveryOut)
async def delivery_detail(ident: int, rt=Depends(runtime)):
    session = rt.session
    with session() as db:
        return delivery_out(get(db, Delivery, ident), session is rt.demo)


@router.post("/{ident}/retry", response_model=DeliveryOut)
async def retry(ident: int, data: Retry, rt=Depends(runtime)):
    async with operation(rt):
        session = rt.session
        with session.begin() as db:
            delivery = get(db, Delivery, ident)
            if delivery.status not in {Status.FAILED, Status.UNCERTAIN}:
                raise HTTPException(409, "Only failed or uncertain deliveries can be manually retried.")
            if delivery.video.channel.archived_at is not None or delivery.destination.archived_at is not None:
                raise HTTPException(409, "The channel or destination was removed.")
            if delivery.status == Status.UNCERTAIN and not data.acknowledge_uncertain:
                raise HTTPException(409, "The destination may already have received this announcement. Acknowledge the duplicate risk.")
            if not delivery.destination.enabled or delivery.destination.blocked_reason:
                raise HTTPException(409, "Enable or repair this destination before retrying.")
            rate_limit(rt, f"retry-{ident}", 3)
            delivery.status = Status.PENDING
            delivery.retry_count = 0
            delivery.next_retry_at = None
            delivery.error_message = None
        await rt.dispatcher.dispatch(session, only_id=ident)
        with session() as db:
            return delivery_out(get(db, Delivery, ident), session is rt.demo)
