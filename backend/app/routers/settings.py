import platform
import sqlite3
from datetime import timedelta
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select

from ..database import now
from ..models import Channel, Destination, Platform, Video
from ..schemas import CheckOut, SchedulerOut, SettingsOut, SettingsPatch, Simulation, SimulationOut
from ..services.dispatcher import ingest, store_setting
from ..services.telegram import DEFAULT_TELEGRAM_TEMPLATE
from ..services.templates import DEFAULT_COLOUR, DEFAULT_TEMPLATE
from ..services.youtube import Feed, Upload
from .common import operation, rate_limit, runtime, video_out

router = APIRouter(tags=["System"])
DEMO_CHANNEL = "Studio Films (Demo)"


def demo_upload(ident, title, timestamp):
    return Upload(ident, title, "A simulated studio release for previewing announcements.",
                  "https://www.youtube.com/", "/release-preview.jpg", timestamp)


def seed(rt):
    with rt.demo.begin() as db:
        channel = db.get(Channel, 1)
        telegram = db.scalar(select(Destination).where(Destination.platform == Platform.TELEGRAM))
        if telegram is None:
            telegram = Destination(name="Studio Telegram (Demo)", platform=Platform.TELEGRAM,
                                   announcement_template=DEFAULT_TELEGRAM_TEMPLATE, embed_colour=DEFAULT_COLOUR,
                                   telegram_chat_id="@studio_demo", telegram_chat_name="Studio Telegram",
                                   telegram_bot_name="ReleaseRelay Demo Bot", telegram_chat_type="channel")
            if channel:
                channel.destinations.append(telegram)
        if channel:
            return
        timestamp = now()
        discord = db.scalar(select(Destination).where(Destination.platform == Platform.DISCORD).order_by(Destination.id).limit(1))
        if discord is None:
            discord = Destination(name="Studio releases (Demo)", platform=Platform.DISCORD,
                                  announcement_template=DEFAULT_TEMPLATE, embed_colour=DEFAULT_COLOUR)
        channel = Channel(id=1, youtube_channel_id="DEMO-STUDIO", channel_url="https://www.youtube.com/",
                          channel_name=DEMO_CHANNEL, baseline_at=timestamp, destinations=[discord, telegram])
        db.add(channel)
        baseline = demo_upload("demo-baseline", "Studio Showreel — Archive", timestamp - timedelta(days=1))
        ingest(db, channel, Feed(DEMO_CHANNEL, [baseline]), timestamp)


def system(rt):
    return SettingsOut(**rt.settings(), version="2.0.0", python=platform.python_version(), database=f"SQLite {sqlite3.sqlite_version}")


@router.get("/settings", response_model=SettingsOut)
async def settings(rt=Depends(runtime)):
    return system(rt)


@router.patch("/settings", response_model=SettingsOut)
async def update_settings(data: SettingsPatch, rt=Depends(runtime)):
    async with operation(rt):
        if data.demo_mode:
            seed(rt)
        with rt.production.begin() as db:
            for name, value in data.model_dump(exclude_unset=True).items():
                store_setting(db, name, value)
        if data.model_fields_set.intersection({"poll_interval", "automatic", "demo_mode"}):
            rt.configure_poll()
        return system(rt)


@router.get("/scheduler/status", response_model=SchedulerOut)
async def status(rt=Depends(runtime)):
    return rt.status()


@router.post("/scheduler/check", response_model=CheckOut)
async def check(rt=Depends(runtime)):
    async with operation(rt):
        rate_limit(rt, "manual-check", 5)
        return await rt.check()


@router.post("/demo/simulate-upload", response_model=SimulationOut)
async def simulate(data: Simulation, rt=Depends(runtime)):
    async with operation(rt):
        session = rt.session
        if session is not rt.demo:
            raise HTTPException(409, "Enable demo mode in Settings first.")
        seed(rt)
        timestamp = now()
        with session.begin() as db:
            channel = db.get(Channel, 1)
            if not channel.enabled:
                raise HTTPException(409, "Resume the demo channel before simulating an upload.")
            if data.repeat_last:
                last = db.scalar(select(Video).where(Video.channel_id == channel.id, ~Video.is_baseline)
                                 .order_by(Video.id.desc()).limit(1))
                if last is None:
                    raise HTTPException(409, "Simulate a new upload first.")
                upload = Upload(last.youtube_video_id, last.title, last.description,
                                last.url, last.thumbnail_url, last.published_at)
            else:
                upload = demo_upload(f"demo-{uuid4().hex}", data.title, timestamp)
            discovered, queued = ingest(db, channel, Feed(DEMO_CHANNEL, [upload]), timestamp)
            video = db.scalar(select(Video).where(Video.youtube_video_id == upload.youtube_video_id))
            if discovered:
                video.demo_outcome = data.outcome
                video.demo_platform = data.failure_platform
            result = SimulationOut(video=video_out(video, True), discovered=discovered, queued=queued)
        await rt.dispatcher.dispatch(session)
        return result
