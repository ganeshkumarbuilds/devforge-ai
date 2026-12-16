"""Private Docker worker. Run separately from the API, without database or AI credentials."""
import os
import secrets

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException

from . import runner


def authorize(authorization: str = Header(default="")):
    token = os.getenv("DEVFORGE_RUNNER_TOKEN", "")
    if len(token) < 32 or not secrets.compare_digest(authorization.encode(), ("Bearer " + token).encode()):
        raise HTTPException(403, "Worker authentication required")
    if os.getenv("DEVFORGE_RUNNER_URL"):
        raise HTTPException(503, "Unset DEVFORGE_RUNNER_URL on the worker")


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, dependencies=[Depends(authorize)])
OPERATIONS = {
    "available": runner.available,
    "build": runner.build,
    "test_command": runner.test_command,
    "inspect": runner.inspect,
    "start": runner.start,
    "restart": runner.restart,
    "stop": runner.stop,
    "logs": runner.logs,
    "preview": runner.preview,
}


@app.post("/execute/{operation}")
def execute(operation: str, payload: dict):
    if operation not in OPERATIONS:
        raise HTTPException(404, "Unknown operation")
    try:
        return {"result": OPERATIONS[operation](**payload)}
    except (RuntimeError, ValueError, httpx.HTTPError) as exc:
        raise HTTPException(409, str(exc)[:3500]) from exc
