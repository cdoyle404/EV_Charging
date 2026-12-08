from fastapi import APIRouter, HTTPException, Query
from psycopg.rows import dict_row

from app.db import pool

router = APIRouter(prefix="/stations", tags=["stations"])

# Shared SELECT: one row per station, connectors collected into a JSON list.
BASE_SELECT = """
SELECT s.id, s.name, o.name AS operator, s.address, s.updated_at,
       ST_X(s.geom::geometry) AS lon,
       ST_Y(s.geom::geometry) AS lat,
       COALESCE(c.connectors, '[]'::json) AS connectors
       {extra_columns}
FROM stations s
LEFT JOIN operators o ON o.id = s.operator_id
LEFT JOIN LATERAL (
    SELECT json_agg(json_build_object(
               'type', k.connector_type,
               'current', k.current_type,
               'power_kw', k.power_kw)) AS connectors
    FROM connectors k
    WHERE k.station_id = s.id
) c ON true
"""

# Optional filters. "%%" is a literal % for psycopg.
FILTERS = """
  AND (%(connector_type)s::text IS NULL OR EXISTS (
        SELECT 1 FROM connectors f
        WHERE f.station_id = s.id AND f.connector_type = %(connector_type)s::text))
  AND (%(min_power_kw)s::numeric IS NULL OR EXISTS (
        SELECT 1 FROM connectors f
        WHERE f.station_id = s.id AND f.power_kw >= %(min_power_kw)s::numeric))
  AND (%(operator)s::text IS NULL
        OR o.name ILIKE '%%' || %(operator)s::text || '%%')
"""


def fetch_all(sql: str, params: dict) -> list[dict]:
    with pool.connection() as conn:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(sql, params)
            return cur.fetchall()


def to_feature(row: dict) -> dict:
    """Turn a database row into a GeoJSON Feature."""
    return {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [row["lon"], row["lat"]]},
        "properties": {k: v for k, v in row.items() if k not in ("lon", "lat")},
    }


def parse_bbox(bbox: str) -> tuple[float, float, float, float]:
    try:
        west, south, east, north = (float(x) for x in bbox.split(","))
    except ValueError:
        raise HTTPException(422, "bbox must be four numbers: west,south,east,north")
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        raise HTTPException(422, "bbox values out of range or in the wrong order")
    if (east - west) * (north - south) > 4:
        raise HTTPException(422, "bbox too large, zoom in")
    return west, south, east, north


@router.get("")
def list_stations(
    bbox: str = Query(..., description="west,south,east,north"),
    connector_type: str | None = None,
    min_power_kw: float | None = Query(None, ge=0),
    operator: str | None = None,
    limit: int = Query(500, ge=1, le=2000),
):
    west, south, east, north = parse_bbox(bbox)
    sql = (
        BASE_SELECT.format(extra_columns="")
        + """
        WHERE s.geom && ST_MakeEnvelope(%(w)s, %(s)s, %(e)s, %(n)s, 4326)::geography
        """
        + FILTERS
        + " LIMIT %(limit)s"
    )
    rows = fetch_all(
        sql,
        {
            "w": west, "s": south, "e": east, "n": north,
            "connector_type": connector_type,
            "min_power_kw": min_power_kw,
            "operator": operator,
            "limit": limit,
        },
    )
    return {"type": "FeatureCollection", "features": [to_feature(r) for r in rows]}


# NOTE: this route must come BEFORE "/{station_id}", or "nearest" would be
# treated as an id.
@router.get("/nearest")
def nearest_stations(
    lat: float = Query(..., ge=-90, le=90),
    lon: float = Query(..., ge=-180, le=180),
    limit: int = Query(10, ge=1, le=50),
    connector_type: str | None = None,
    min_power_kw: float | None = Query(None, ge=0),
    operator: str | None = None,
):
    point = "ST_MakePoint(%(lon)s, %(lat)s)::geography"
    sql = (
        BASE_SELECT.format(
            extra_columns=f", ST_Distance(s.geom, {point}) AS distance_m"
        )
        + " WHERE true "
        + FILTERS
        + f" ORDER BY s.geom <-> {point} LIMIT %(limit)s"
    )
    rows = fetch_all(
        sql,
        {
            "lat": lat, "lon": lon, "limit": limit,
            "connector_type": connector_type,
            "min_power_kw": min_power_kw,
            "operator": operator,
        },
    )
    return {"type": "FeatureCollection", "features": [to_feature(r) for r in rows]}


@router.get("/{station_id}")
def get_station(station_id: int):
    rows = fetch_all(
        BASE_SELECT.format(extra_columns="") + " WHERE s.id = %(id)s",
        {"id": station_id},
    )
    if not rows:
        raise HTTPException(404, "Station not found")
    return to_feature(rows[0])