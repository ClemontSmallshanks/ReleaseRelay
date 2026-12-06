import asyncio
import csv
from io import StringIO
from types import SimpleNamespace

import httpx
from fastapi import FastAPI

from app.database import open_database
from app.routers.deliveries import router
from conftest import seed_delivery


def test_export_uses_active_workspace_and_rejects_stale_selection(tmp_path):
    async def exercise():
        production = open_database(tmp_path / "production.sqlite3")
        demo = open_database(tmp_path / "demo.sqlite3")
        seed_delivery(production, "Production release")
        seed_delivery(demo, "=Demo release")
        app = FastAPI()
        app.include_router(router, prefix="/api")
        runtime = app.state.runtime = SimpleNamespace(demo=demo, session=production)
        path = "/api/deliveries/export?destination_id=1&status=delivered"
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://localhost") as client:
            headers = {"X-ReleaseRelay-Workspace": "production"}
            active = await client.get(path, headers=headers)
            assert active.status_code == 200
            assert list(csv.DictReader(StringIO(active.text)))[0]["Video"] == "Production release"
            runtime.session = demo
            stale = await client.get(path, headers=headers)
            assert stale.status_code == 409 and "Demo release" not in stale.text
            active = await client.get(path, headers={"X-ReleaseRelay-Workspace": "demo"})
            assert active.status_code == 200
            rows = list(csv.DictReader(StringIO(active.text)))
            assert len(rows) == 1 and rows[0]["Video"] == "'=Demo release" and rows[0]["Demo"] == "True"
            assert "Production release" not in active.text
            filtered = await client.get(path + "&search=does-not-exist", headers={"X-ReleaseRelay-Workspace": "demo"})
            assert list(csv.DictReader(StringIO(filtered.text))) == []
            runtime.session = production
            assert (await client.get(path, headers={"X-ReleaseRelay-Workspace": "demo"})).status_code == 409

    asyncio.run(exercise())
