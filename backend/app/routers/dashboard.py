from fastapi import APIRouter, Depends
from sqlalchemy import func, select

from ..models import Channel, Delivery, Destination, Platform, Status
from ..schemas import DashboardOut
from .common import channel_out, delivery_out, runtime

router = APIRouter(tags=["Dashboard"])


@router.get("/dashboard", response_model=DashboardOut)
async def dashboard(rt=Depends(runtime)):
    session = rt.session
    demo = session is rt.demo
    with session() as db:
        counts = dict(db.execute(select(Delivery.status, func.count()).group_by(Delivery.status)).all())
        recent = select(Delivery).order_by(Delivery.created_at.desc(), Delivery.id.desc()).limit(5)
        announcements = db.scalars(recent.where(Delivery.status == Status.DELIVERED)
                                  .order_by(None).order_by(Delivery.delivered_at.desc(), Delivery.id.desc()))
        errors = db.scalars(recent.where(Delivery.status.in_([Status.FAILED, Status.RETRYING, Status.UNCERTAIN]))
                          .order_by(None).order_by(Delivery.last_attempt_at.desc(), Delivery.id.desc()))
        active_channels = Channel.archived_at.is_(None)
        channels_with_errors = db.scalars(select(Channel).where(active_channels, Channel.last_error.is_not(None))
                                         .order_by(Channel.last_checked_at.desc()).limit(5))
        destinations = dict(db.execute(select(Destination.platform, func.count())
                                      .where(Destination.archived_at.is_(None)).group_by(Destination.platform)).all())
        return DashboardOut(
            channels=db.scalar(select(func.count()).select_from(Channel).where(active_channels, Channel.enabled)),
            destinations=sum(destinations.values()),
            discord_destinations=destinations.get(Platform.DISCORD, 0),
            telegram_destinations=destinations.get(Platform.TELEGRAM, 0),
            delivered=counts.get(Status.DELIVERED, 0),
            failed=counts.get(Status.FAILED, 0),
            pending=sum(counts.get(s, 0) for s in (Status.PENDING, Status.PROCESSING, Status.RETRYING)),
            scheduler=rt.status(),
            last_successful_check=db.scalar(select(func.max(Channel.last_successful_check)).where(active_channels)),
            recent_announcements=[delivery_out(item, demo) for item in announcements],
            recent_errors=[delivery_out(item, demo) for item in errors],
            channel_errors=[channel_out(item, demo) for item in channels_with_errors],
        )
