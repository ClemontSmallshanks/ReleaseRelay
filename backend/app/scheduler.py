import asyncio
import fcntl
from contextlib import contextmanager
from datetime import UTC

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from .database import open_database
from .models import Setting
from .security import Vault
from .services.discord import Discord
from .services.dispatcher import Dispatcher
from .services.retry import recover
from .services.telegram import Telegram
from .services.youtube import YouTube

DEFAULTS = {"poll_interval": 120, "automatic": True, "retry_limit": 5, "demo_mode": False}
EMPTY_CHECK = {"checked": 0, "discovered": 0, "queued": 0, "errors": 0}


@contextmanager
def instance_lock(directory):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (directory / ".instance.lock").open("a") as file:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("This data directory already has a ReleaseRelay process. Use one worker.") from None
        yield


class Runtime:
    def __init__(self, config, client):
        self.vault = Vault(config.key)
        self.production = open_database(config.data_dir / "releaserelay.sqlite3")
        self.demo = open_database(config.data_dir / "demo.sqlite3")
        recover(self.production)
        recover(self.demo)
        self.youtube = YouTube(client)
        self.discord = Discord(client)
        self.telegram = Telegram(client)
        self.dispatcher = Dispatcher(self)
        self.lock = asyncio.Lock()
        self.scheduler = AsyncIOScheduler(timezone=UTC)
        self.closing = False
        self.cooldowns = {}

    def settings(self):
        with self.production() as db:
            data = {}
            for key, default in DEFAULTS.items():
                value = db.get(Setting, key)
                if value is None:
                    data[key] = default
                elif isinstance(default, bool):
                    data[key] = value.value == "True"
                else:
                    data[key] = int(value.value)
            return data

    @property
    def session(self):
        return self.demo if self.settings()["demo_mode"] else self.production

    def start(self):
        self.scheduler.add_job(self.background_retry, "interval", seconds=3, id="retry", coalesce=True, max_instances=1)
        self.scheduler.start()
        self.configure_poll()

    def configure_poll(self):
        options = self.settings()
        job = self.scheduler.get_job("poll")
        if job:
            self.scheduler.remove_job("poll")
        if options["automatic"] and not options["demo_mode"]:
            self.scheduler.add_job(self.background_check, "interval", seconds=options["poll_interval"],
                                   id="poll", coalesce=True, max_instances=1)

    async def stop(self):
        self.closing = True
        self.scheduler.pause()
        async with self.lock:
            self.scheduler.shutdown(wait=False)
            await asyncio.sleep(0)
        self.production.kw["bind"].dispose()
        self.demo.kw["bind"].dispose()

    def status(self):
        job = self.scheduler.get_job("poll")
        options = self.settings()
        return {
            "automatic": options["automatic"], "demo_mode": options["demo_mode"],
            "running": self.lock.locked(), "next_check_at": job.next_run_time if job else None,
        }

    async def check(self, channel_id=None):
        session = self.session
        result = EMPTY_CHECK.copy()
        if session is self.production:
            result = await self.dispatcher.poll(session, channel_id)
        await self.dispatcher.dispatch(session)
        return result

    async def background_check(self):
        if self.closing:
            return
        # APScheduler keeps one poll job outstanding. Let it wait behind a delivery
        # batch so a busy retry queue cannot starve the next feed check.
        async with self.lock:
            options = self.settings()
            if not self.closing and options["automatic"] and not options["demo_mode"]:
                await self.check()

    async def background_retry(self):
        if self.closing or self.lock.locked():
            return
        async with self.lock:
            await self.dispatcher.dispatch(self.session)
