import re
import time

import httpx
from psycopg.types.json import Jsonb

from app.db import get_conn

OVERPASS_URL = "https://overpass-api.de/api/interpreter"

QUERY = """
[out:json][timeout:90];
area["name"="Berlin"]["boundary"="administrative"]["admin_level"="4"]->.a;
nwr["amenity"="charging_station"](area.a);
out center tags;
"""

# OSM tag -> (connector type, current type)
SOCKET_TAGS = {
    "socket:type2": ("Type2", "AC"),
    "socket:type2_combo": ("CCS", "DC"),
    "socket:chademo": ("CHAdeMO", "DC"),
    "socket:type1_combo": ("CCS1", "DC"),
}


def fetch_elements(retries: int = 3) -> list[dict]:
    """Download stations from Overpass, retrying with a growing delay."""
    for attempt in range(1, retries + 1):
        try:
            resp = httpx.post(
                OVERPASS_URL,
                data={"data": QUERY},
                headers={"User-Agent": "ev-charging-eta/0.1 (learning project)"},
                timeout=120,
            )
            resp.raise_for_status()
            data = resp.json()
            if "elements" not in data or data.get("remark"):
                raise ValueError(
                    f"Overpass problem: {data.get('remark', resp.text[:300])}"
                )
            return data["elements"]
        except (httpx.HTTPError, ValueError) as exc:
            if attempt == retries:
                raise
            wait = 5 * 2**attempt
            print(f"Overpass attempt {attempt} failed ({exc}); retrying in {wait}s")
            time.sleep(wait)
    return []


def parse_kw(value: str | None) -> float | None:
    """'22 kW' -> 22.0, '11,5' -> 11.5, None -> None."""
    match = re.search(r"(\d+(?:[.,]\d+)?)", value or "")
    return float(match.group(1).replace(",", ".")) if match else None


def upsert_operator(conn, name: str | None) -> int | None:
    if not name:
        return None
    row = conn.execute(
        """
        INSERT INTO operators (name) VALUES (%s)
        ON CONFLICT (name) DO UPDATE SET name = EXCLUDED.name
        RETURNING id
        """,
        (name,),
    ).fetchone()
    return row[0]


def upsert_station(conn, el: dict) -> int | None:
    lat = el.get("lat") or el.get("center", {}).get("lat")
    lon = el.get("lon") or el.get("center", {}).get("lon")
    if lat is None or lon is None:
        return None

    tags = el.get("tags", {})
    street = " ".join(
        p for p in (tags.get("addr:street"), tags.get("addr:housenumber")) if p
    )
    operator_id = upsert_operator(conn, tags.get("operator"))

    row = conn.execute(
        """
        INSERT INTO stations
            (source, source_id, name, operator_id, address, city,
             country_code, geom, raw)
        VALUES
            ('osm', %s, %s, %s, %s, %s, 'DE',
             ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography, %s)
        ON CONFLICT (source, source_id) DO UPDATE SET
            name        = EXCLUDED.name,
            operator_id = EXCLUDED.operator_id,
            address     = EXCLUDED.address,
            city        = EXCLUDED.city,
            geom        = EXCLUDED.geom,
            raw         = EXCLUDED.raw,
            updated_at  = now()
        RETURNING id
        """,
        (
            f"{el['type']}/{el['id']}",
            tags.get("name") or tags.get("operator"),
            operator_id,
            street or None,
            tags.get("addr:city"),
            lon,
            lat,
            Jsonb(el),
        ),
    ).fetchone()
    return row[0]


def upsert_connectors(conn, station_id: int, tags: dict) -> None:
    for tag, (connector_type, current_type) in SOCKET_TAGS.items():
        value = tags.get(tag)
        if value in (None, "no"):
            continue
        conn.execute(
            """
            INSERT INTO connectors
                (station_id, connector_type, current_type, power_kw, source_id)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (station_id, source_id) DO UPDATE SET
                connector_type = EXCLUDED.connector_type,
                current_type   = EXCLUDED.current_type,
                power_kw       = EXCLUDED.power_kw
            """,
            (
                station_id,
                connector_type,
                current_type,
                parse_kw(tags.get(f"{tag}:output")),
                tag,
            ),
        )


def run() -> None:
    with get_conn() as conn:
        run_id = conn.execute(
            "INSERT INTO ingestion_runs (source) VALUES ('osm') RETURNING id"
        ).fetchone()[0]

    try:
        elements = fetch_elements()
        saved = 0
        with get_conn() as conn:
            for el in elements:
                station_id = upsert_station(conn, el)
                if station_id is None:
                    continue
                upsert_connectors(conn, station_id, el.get("tags", {}))
                saved += 1
            conn.execute(
                """
                UPDATE ingestion_runs
                SET status = 'success', finished_at = now(), records_seen = %s
                WHERE id = %s
                """,
                (saved, run_id),
            )
        print(f"Done: {saved} stations saved.")
    except Exception as exc:
        with get_conn() as conn:
            conn.execute(
                """
                UPDATE ingestion_runs
                SET status = 'failed', finished_at = now(), error = %s
                WHERE id = %s
                """,
                (str(exc), run_id),
            )
        raise