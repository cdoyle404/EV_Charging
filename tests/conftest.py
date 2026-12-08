import os

# Must happen BEFORE the app is imported, so it connects to the test database.
os.environ["DATABASE_URL"] = "postgresql://ev:ev@localhost:5432/ev_test"

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.db import get_conn
from app.main import app

# Safety guard: tests wipe tables, so refuse to run against anything else.
assert "ev_test" in settings.database_url


def add_station(conn, source_id, name, lon, lat, operator_id, connectors):
    station_id = conn.execute(
        """
        INSERT INTO stations (source, source_id, name, operator_id, geom)
        VALUES ('test', %s, %s, %s,
                ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography)
        RETURNING id
        """,
        (source_id, name, operator_id, lon, lat),
    ).fetchone()[0]
    for i, (ctype, current, kw) in enumerate(connectors):
        conn.execute(
            """
            INSERT INTO connectors
                (station_id, connector_type, current_type, power_kw, source_id)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (station_id, ctype, current, kw, f"c{i}"),
        )
    return station_id


@pytest.fixture(scope="session", autouse=True)
def seed_data():
    with get_conn() as conn:
        conn.execute(
            """
            TRUNCATE connectors, status_snapshots, availability_estimates,
                     stations, operators RESTART IDENTITY CASCADE
            """
        )
        op_id = conn.execute(
            "INSERT INTO operators (name) VALUES ('TestOperator') RETURNING id"
        ).fetchone()[0]

        # Two stations in central Berlin, one far away in Potsdam.
        add_station(conn, "1", "Alex Hub", 13.4132, 52.5219, op_id,
                    [("CCS", "DC", 150), ("Type2", "AC", 22)])
        add_station(conn, "2", "Tor Charger", 13.3777, 52.5163, op_id,
                    [("Type2", "AC", 11)])
        add_station(conn, "3", "Potsdam Fast", 13.0645, 52.3906, None,
                    [("CCS", "DC", 50)])


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:
        yield c