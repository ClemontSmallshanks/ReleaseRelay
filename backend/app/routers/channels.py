from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select

from ..database import now
from ..models import Channel, Destination, Video
from ..schemas import ChannelCreate, ChannelOut, ChannelPatch, CheckOut, VideoOut
from ..services.archive import archive
from ..services.dispatcher import ingest
from ..services.youtube import ORIGIN, YouTubeError, channel_input
from .common import channel_out, get, operation, rate_limit, related, runtime, video_out

router = APIRouter(prefix="/channels", tags=["Channels"])


@router.get("", response_model=list[ChannelOut])
async def list_channels(include_archived: bool = False, rt=Depends(runtime)):
    session = rt.session
    rows = select(Channel).order_by(Channel.id)
    if not include_archived:
        rows = rows.where(Channel.archived_at.is_(None))
    with session() as db:
        return [channel_out(channel, session is rt.demo) for channel in db.scalars(rows)]


@router.post("", response_model=ChannelOut, status_code=201)
async def create_channel(data: ChannelCreate, rt=Depends(runtime)):
    async with operation(rt):
        session = rt.session
        if session is rt.demo:
            raise HTTPException(409, "Demo mode provides a sample channel. Switch to production to add a YouTube channel.")
        try:
            channel_input(data.source)
        except YouTubeError as error:
            raise HTTPException(422, str(error)) from None
        rate_limit(rt, "add-channel", 2)
        baseline_at = now().replace(microsecond=0)
        try:
            youtube_id = await rt.youtube.resolve(data.source)
            with session() as db:
                existing = db.scalar(select(Channel).where(Channel.youtube_channel_id == youtube_id))
                if existing is not None and existing.archived_at is None:
                    raise HTTPException(409, "This YouTube channel already exists.")
                related(db, Destination, data.destination_ids)
            feed = await rt.youtube.feed(youtube_id)
        except YouTubeError as error:
            raise HTTPException(422, str(error)) from None
        with session.begin() as db:
            channel = db.scalar(select(Channel).where(Channel.youtube_channel_id == youtube_id))
            if channel is None:
                channel = Channel(youtube_channel_id=youtube_id, channel_url=f"{ORIGIN}/channel/{youtube_id}")
            channel.archived_at = None
            channel.enabled = data.enabled
            channel.initialized = False
            channel.baseline_at = baseline_at
            channel.destinations = related(db, Destination, data.destination_ids)
            channel.channel_name = feed.name
            db.add(channel)
            ingest(db, channel, feed, now())
            db.flush()
            return channel_out(channel, False)


@router.get("/{ident}", response_model=ChannelOut)
async def channel_detail(ident: int, rt=Depends(runtime)):
    session = rt.session
    with session() as db:
        return channel_out(get(db, Channel, ident), session is rt.demo)


@router.patch("/{ident}", response_model=ChannelOut)
async def edit_channel(ident: int, data: ChannelPatch, rt=Depends(runtime)):
    async with operation(rt):
        session = rt.session
        with session.begin() as db:
            channel = get(db, Channel, ident)
            if data.enabled is not None:
                channel.enabled = data.enabled
            if data.destination_ids is not None:
                channel.destinations = related(db, Destination, data.destination_ids)
            return channel_out(channel, session is rt.demo)


@router.delete("/{ident}", status_code=204)
async def delete_channel(ident: int, rt=Depends(runtime)):
    async with operation(rt):
        session = rt.session
        if session is rt.demo:
            raise HTTPException(409, "The demo sample channel cannot be removed.")
        with session.begin() as db:
            archive(db, get(db, Channel, ident))
    return Response(status_code=204)


@router.post("/{ident}/check", response_model=CheckOut)
async def check_channel(ident: int, rt=Depends(runtime)):
    async with operation(rt):
        with rt.session() as db:
            if not get(db, Channel, ident).enabled:
                raise HTTPException(409, "Resume this channel before checking for uploads.")
        rate_limit(rt, "manual-check", 5)
        return await rt.check(ident)


@router.get("/{ident}/videos", response_model=list[VideoOut])
async def recent_videos(ident: int, rt=Depends(runtime)):
    session = rt.session
    with session() as db:
        get(db, Channel, ident)
        videos = db.scalars(select(Video).where(Video.channel_id == ident)
                            .order_by(Video.published_at.desc(), Video.id.desc()).limit(30))
        return [video_out(video, session is rt.demo) for video in videos]
