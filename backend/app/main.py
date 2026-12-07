from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from .auth import AdminAuth, CSRF_HEADER, router as auth_router
from .config import Config
from .http_security import BrowserSecurity
from .routers import channels, dashboard, deliveries, destinations, settings
from .scheduler import Runtime, instance_lock
from .schemas import HealthOut
from .security import quiet_external_logging


def create_app(config=None, transport=None):
    config = config or Config.from_env()
    quiet_external_logging()

    @asynccontextmanager
    async def lifespan(app):
        with instance_lock(config.data_dir):
            async with httpx.AsyncClient(
                transport=transport, timeout=httpx.Timeout(8, connect=4),
                follow_redirects=False, trust_env=False,
                limits=httpx.Limits(max_connections=6, max_keepalive_connections=4),
            ) as client:
                rt = Runtime(config, client)
                app.state.runtime = rt
                if rt.session is rt.demo:
                    settings.seed(rt)
                rt.start()
                try:
                    yield
                finally:
                    await rt.stop()

    app = FastAPI(title="ReleaseRelay", version="2.0.0", lifespan=lifespan,
                  docs_url=None if config.public else "/docs",
                  redoc_url=None if config.public else "/redoc")
    app.state.admin_auth = AdminAuth(config) if config.public else None
    app.add_middleware(CORSMiddleware, allow_origins=list(config.origins), allow_credentials=config.public,
                       allow_methods=["GET", "POST", "PATCH", "DELETE"],
                       allow_headers=["Content-Type", "X-ReleaseRelay-Workspace", CSRF_HEADER])
    app.add_middleware(BrowserSecurity, config=config, auth=app.state.admin_auth)
    app.include_router(auth_router, prefix="/api")

    @app.exception_handler(RequestValidationError)
    async def validation(_, exc):
        errors = []
        for error in exc.errors():
            # Unknown field names come from the request and could contain a pasted credential.
            location = error["loc"][:1] if error["type"] == "extra_forbidden" else error["loc"]
            errors.append({"field": ".".join(map(str, location)), "message": error["msg"]})
        return JSONResponse({"message": "Check the submitted fields.", "errors": jsonable_encoder(errors)}, status_code=422)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_, exc):
        return JSONResponse({"message": exc.detail}, status_code=exc.status_code, headers=exc.headers)

    @app.get("/api/health", response_model=HealthOut, tags=["System"])
    async def health():
        return {"status": "ok"}

    for router in (dashboard.router, channels.router, destinations.router, deliveries.router, settings.router):
        app.include_router(router, prefix="/api")

    front = config.frontend_dir
    if (front / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=front / "assets"), name="assets")

    @app.get("/", include_in_schema=False)
    async def frontend():
        if (front / "index.html").is_file():
            return FileResponse(front / "index.html", headers={"Cache-Control": "no-cache"})
        raise HTTPException(404, "Build the frontend or start the Vite development server.")

    @app.get("/release-preview.jpg", include_in_schema=False)
    async def preview_image():
        image = front / "release-preview.jpg"
        if image.is_file():
            return FileResponse(image)
        raise HTTPException(404, "Preview image is available with the frontend.")

    return app


app = create_app()
