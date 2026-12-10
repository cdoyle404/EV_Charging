import psycopg
from psycopg_pool import ConnectionPool

from app.config import settings


def get_conn() -> psycopg.Connection:
    """Open a connection. Use as `with get_conn() as conn:`
    (commits on success, rolls back on error)."""
    return psycopg.connect(settings.database_url)

# Used by the API. Opened/closed by the app's lifespan (see main.py).
pool = ConnectionPool(settings.database_url, min_size=1, max_size=5, open=False)