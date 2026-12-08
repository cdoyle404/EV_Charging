from contextlib import asynccontextmanager

from fastapi import FastAPI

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