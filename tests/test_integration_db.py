import os

import psycopg
import pytest

DATABASE_URL = os.environ.get("TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not DATABASE_URL, reason="set TEST_DATABASE_URL to run database tests"
)


@pytest.fixture(autouse=True)
def seed(seed_data):
    with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
        conn.execute("TRUNCATE stations RESTART IDENTITY CASCADE")
        conn.execute(
            """
            INSERT INTO stations (source, source_id, name, geom, raw)
            VALUES ('osm', 'node/1', 'Test Station',
                    ST_SetSRID(ST_MakePoint(13.405, 52.52), 4326)::geography,
                    '{"tags": {"capacity": "4"}}'::jsonb)
            """
        )
    yield


def test_bbox_finds_station(client):
    r = client.get("/stations", params={"bbox": "13.3,52.4,13.5,52.6"})
    assert r.status_code == 200
    assert len(r.json()["features"]) == 1


def test_bbox_excludes_far_station(client):
    r = client.get("/stations", params={"bbox": "2.2,48.8,2.4,48.9"})
    assert r.json()["features"] == []


def test_nearest(client):
    r = client.get("/stations/nearest", params={"lat": 52.52, "lon": 13.405})
    assert r.status_code == 200
    assert r.json()["features"][0]["properties"]["name"] == "Test Station"


def test_get_station(client):
    r = client.get("/stations/1")
    assert r.status_code == 200
    assert r.json()["properties"]["name"] == "Test Station"