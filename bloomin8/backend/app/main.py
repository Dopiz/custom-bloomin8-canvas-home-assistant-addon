"""FastAPI application entry point for the Bloomin8 HA add-on backend.

Wires together:
- the `/api` router (`api.py`),
- ingress guard middleware (only allow HA's ingress proxy IP when
  `INGRESS_GUARD=1`),
- optional SPA static serving (`STATIC_DIR`) with `window.__BASE__` injected
  from the `X-Ingress-Path` header so the frontend's relative API calls resolve
  under the ingress path,
- the APScheduler-backed `SchedulerManager` (started/stopped with the app).

Run::

    DATA_DIR=./data uv run uvicorn app.main:app --host 0.0.0.0 --port 8099
"""
from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from .api import router as api_router
from .device import DeviceError
from .scheduler import SchedulerManager

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("bloomin8")

INGRESS_IP = "172.30.32.2"


@asynccontextmanager
async def lifespan(app: FastAPI):
    scheduler = SchedulerManager()
    app.state.scheduler = scheduler
    scheduler.start()
    log.info("scheduler started")
    try:
        yield
    finally:
        scheduler.shutdown()


app = FastAPI(title="Bloomin8 Add-on Backend", lifespan=lifespan)


# --- ingress guard ---------------------------------------------------------


@app.middleware("http")
async def ingress_guard(request: Request, call_next):
    if os.environ.get("INGRESS_GUARD", "0") == "1":
        client = request.client.host if request.client else None
        if client != INGRESS_IP:
            return JSONResponse({"detail": "forbidden"}, status_code=403)
    return await call_next(request)


# --- error handling: everything surfaces as {"detail": "<message>"} --------


def _detail(status: int, message: str) -> JSONResponse:
    return JSONResponse({"detail": message}, status_code=status)


@app.exception_handler(DeviceError)
async def _device_error(_request: Request, exc: DeviceError):
    return _detail(502, str(exc))


@app.exception_handler(ValueError)
async def _value_error(_request: Request, exc: ValueError):
    return _detail(400, str(exc))


@app.exception_handler(RuntimeError)
async def _runtime_error(_request: Request, exc: RuntimeError):
    # Widget data-fetch / geo failures raise RuntimeError with a clear message.
    return _detail(502, str(exc))


app.include_router(api_router)


@app.get("/health")
async def health() -> dict:
    return {"ok": True}


# --- SPA static serving (optional) -----------------------------------------

_STATIC_DIR = os.environ.get("STATIC_DIR")


def _index_with_base(index_path: Path, ingress_path: str) -> str:
    html = index_path.read_text()
    inject = f'<script>window.__BASE__="{ingress_path}"</script>'
    if "</head>" in html:
        return html.replace("</head>", inject + "</head>", 1)
    return inject + html


if _STATIC_DIR:
    static_dir = Path(_STATIC_DIR)

    @app.get("/", response_class=HTMLResponse)
    async def spa_index(request: Request) -> Response:
        ingress_path = request.headers.get("X-Ingress-Path", "")
        index_path = static_dir / "index.html"
        if not index_path.exists():
            return _detail(404, "SPA index.html not found")
        return HTMLResponse(_index_with_base(index_path, ingress_path))

    # Serve built assets (JS/CSS/etc.) under the app root.
    app.mount("/", StaticFiles(directory=str(static_dir), html=False), name="static")
