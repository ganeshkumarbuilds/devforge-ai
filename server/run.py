"""Launch the DevForge API using server/.env and its configured port."""

import os

import uvicorn

from app.db import ROOT


if __name__ == "__main__":
    uvicorn.run(
        "app.main:app",
        host=os.getenv("HOST", "127.0.0.1"),
        port=int(os.getenv("PORT", "5000")),
        app_dir=str(ROOT),
    )
