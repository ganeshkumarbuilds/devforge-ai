import logging
import re
import os
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from threading import Lock
from time import monotonic

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from psycopg import OperationalError
from psycopg_pool import PoolTimeout
from starlette.exceptions import HTTPException

from . import ai, auth, db, projects, artifacts, reviews

started = monotonic()
log = logging.getLogger("devforge")


@asynccontextmanager
async def lifespan(app):
    if not os.getenv("JWT_SECRET"):
        raise RuntimeError("JWT_SECRET is required in server/.env")
    db.open_db()
    try:
        with ai.model_client() as client:
            ai.client_pool = client
            yield
    finally:
        ai.client_pool = None
        db.pool.close()


app = FastAPI(title="DevForge API", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[s.strip() for s in os.getenv("CORS_ORIGIN", "*").split(",")],
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Session-Token"],
    expose_headers=["X-Session-Token", "Content-Disposition", "X-Archive-SHA256"],
)
for router in (
    auth.router,
    ai.router,
    projects.router,
    artifacts.router,
    reviews.router,
):
    app.include_router(router)


@app.middleware("http")
async def preview_preflight(request, call_next):
    opaque_preview = request.headers.get("origin") == "null" and re.fullmatch(
        r"/api/projects/[^/]+/preview/.*", request.url.path
    )
    if opaque_preview and request.method == "OPTIONS":
        return Response(status_code=204, headers={
            "Access-Control-Allow-Origin": "null",
            "Access-Control-Allow-Methods": "GET, POST, PUT, PATCH, DELETE, HEAD",
            "Access-Control-Allow-Headers": "Content-Type, Accept, X-Preview-App-Authorization",
        })
    response = await call_next(request)
    if opaque_preview:
        response.headers["Access-Control-Allow-Origin"] = "null"
    return response


@app.exception_handler(HTTPException)
async def http_error(request, exc):
    if isinstance(exc.detail, dict):
        return JSONResponse(exc.detail, status_code=exc.status_code)
    return JSONResponse({"error": str(exc.detail)}, status_code=exc.status_code)


@app.exception_handler(RequestValidationError)
async def invalid(request, exc):
    return JSONResponse(
        {
            "error": "Invalid request",
            "details": [
                {"field": ".".join(map(str, e["loc"])), "message": e["msg"]}
                for e in exc.errors()
            ],
        },
        status_code=422,
    )


@app.exception_handler(PoolTimeout)
@app.exception_handler(OperationalError)
async def unavailable(request, exc):
    return JSONResponse({"error": "Database temporarily unavailable"}, status_code=503)


@app.get("/api/health")
def health():
    return {"ok": True, "uptime": monotonic() - started, "ts": db.now()}


overview_lock = Lock()
cached = None
cached_at = 0


@app.get("/api/public/overview")
def overview():
    global cached, cached_at
    with overview_lock:
        if cached is None or monotonic() - cached_at >= 15:
            counts = None
            try:
                with db.database() as conn:
                    counts = conn.execute(
                        '''SELECT
                            (SELECT count(*) FROM "Project") AS projects,
                            (SELECT count(*) FROM "ProjectFile") AS files,
                            (SELECT count(*) FROM "ProjectVersion") AS versions,
                            (SELECT count(*) FROM "Download") AS downloads,
                            (SELECT count(*) FROM "Project" WHERE status IN ('running','recovering','validating')) AS "activeBuilds",
                            (SELECT count(*) FROM "Project" WHERE validated=true) AS "verifiedProjects",
                            (SELECT count(*) FROM "AgentRun") AS "agentRuns"'''
                    ).fetchone()
            except (PoolTimeout, OperationalError):
                pass
            cached = {
                "counts": counts,
                "updatedAt": db.now() if counts is not None else None,
                "tools": [
                    {k: t[k] for k in ("id", "name", "tagline", "categoryLabel")}
                    for t in ai.public_tools
                ],
            }
            cached_at = monotonic()
        return cached


# Bound login attempts and model-backed operations per client IP.
windows = defaultdict(deque)


@app.middleware("http")
async def limits(request: Request, call_next):
    path = request.url.path
    if request.method == "POST" and (
        path.startswith("/api/auth/")
        or path.endswith(
            (
                "/generate",
                "/run",
                "/messages",
                "/repair",
                "/upload",
                "/enhance-prompt",
                "/iterate",
                "/ai-assist",
            )
        )
        or path.startswith("/api/reviews/project/")
    ):
        t = monotonic()
        bucket = "review-project" if path.startswith("/api/reviews/project/") else path.rsplit("/", 1)[-1]
        key = (request.client.host if request.client else "", bucket)
        if len(windows) > 4096:
            for expired in [k for k, v in windows.items() if not v or v[-1] <= t - 60]:
                del windows[expired]
        times = windows[key]
        while times and times[0] <= t - 60:
            times.popleft()
        if len(times) >= 20:
            return JSONResponse(
                {"error": "Too many requests. Retry in one minute."}, status_code=429
            )
        times.append(t)
    return await call_next(request)
