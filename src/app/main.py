from contextlib import asynccontextmanager
import os
from pathlib import Path
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from app.api.routes import (
    agents,
    analytics,
    clients,
    compliance,
    dashboard,
    files,
    health,
    market,
    portfolios,
    settings,
    simulation,
    trades,
)
from app.config import STATIC_DIR
from app.database.models import Base, engine
from app.middleware.request_id import RequestIdMiddleware


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Ensure database schema exists when starting directly via uvicorn without prior alembic run.
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(title="Yubi Portfolio Manager", version="0.1.0", lifespan=lifespan)

cors_origins = [
    origin.strip()
    for origin in os.getenv("CORS_ORIGINS", "http://localhost:8000,http://127.0.0.1:8000").split(",")
    if origin.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["Content-Type", "Authorization"],
)
# Echoes or mints an x-request-id on every response so SPA calls, simulator
# callbacks and curl invocations can be correlated. Added last, therefore
# outermost, so the header is present even on responses CORS never touches.
app.add_middleware(RequestIdMiddleware)


@app.middleware("http")
async def static_assets_no_store(request: Request, call_next):
    """Never cache the SPA shell.

    StaticFiles answers with an ETag only, which lets browsers heuristically
    reuse a stale ``js``/``css`` bundle after a source edit. That is fatal for
    a dependency-free ES-module SPA: the module graph keeps the old exports and
    the app silently fails to boot. Serving the shell as ``no-store`` makes
    every reload pick up the files on disk.
    """
    response = await call_next(request)
    if not request.url.path.startswith("/api"):
        response.headers["Cache-Control"] = "no-store, must-revalidate"
    return response


@app.exception_handler(Exception)
async def safe_internal_exception_handler(_request: Request, _exc: Exception):
    return JSONResponse(status_code=500, content={"detail": "internal server error"})


for route_mod in (
    health,
    dashboard,
    clients,
    portfolios,
    agents,
    simulation,
    market,
    trades,
    compliance,
    analytics,
    files,
    settings,
):
    app.include_router(route_mod.router)

static = Path(STATIC_DIR)
if static.exists():
    app.mount("/", StaticFiles(directory=static, html=True), name="frontend")
