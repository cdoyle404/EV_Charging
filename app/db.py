import psycopg

from app.config import settings


def get_conn() -> psycopg.Connection:
    """Open a connection. Use as `with get_conn() as conn:`
    (commits on success, rolls back on error)."""
    return psycopg.connect(settings.database_url)