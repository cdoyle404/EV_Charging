from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.db import pool
from app.routers import stations


@asynccontextmanager
async def lifespan(app: FastAPI):
    pool.open()
    yield
    pool.close()


app = FastAPI(title="EV Charging ETA", lifespan=lifespan)
app.include_router(stations.router)


@app.get("/health")
def health():
    """Checks the app is up and the database answers."""
    with pool.connection() as conn:
        conn.execute("SELECT 1")
    return {"status": "ok"}

# Serve the website. This MUST stay last: a mount at "/" catches every path
# that nothing above it handled, so the API routes registered earlier win.
STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")