-- EV charging availability app: PostGIS schema
-- Mounted into the postgis container so it runs on first start.

CREATE EXTENSION IF NOT EXISTS postgis;

-- Who runs the stations (Ionity, Allego, EnBW, ...)
CREATE TABLE operators (
    id          SERIAL PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE
);

-- One row per physical charging location
CREATE TABLE stations (
    id            BIGSERIAL PRIMARY KEY,
    source        TEXT NOT NULL,              -- 'osm' | 'ocm' | 'bnetza'
    source_id     TEXT NOT NULL,              -- id in the upstream system
    name          TEXT,
    operator_id   INT REFERENCES operators(id),
    address       TEXT,
    city          TEXT,
    country_code  CHAR(2),
    geom          GEOGRAPHY(Point, 4326) NOT NULL,
    raw           JSONB,                      -- original upstream record, for debugging
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (source, source_id)
);
CREATE INDEX stations_geom_gix ON stations USING GIST (geom);

-- Individual chargers / connectors at a station
CREATE TABLE connectors (
    id             BIGSERIAL PRIMARY KEY,
    station_id     BIGINT NOT NULL REFERENCES stations(id) ON DELETE CASCADE,
    connector_type TEXT NOT NULL,             -- 'CCS' | 'Type2' | 'CHAdeMO' | ...
    current_type   TEXT,                      -- 'AC' | 'DC'
    power_kw       NUMERIC(6,1),
    source_id      TEXT,
    UNIQUE (station_id, source_id)
);
CREATE INDEX connectors_station_idx ON connectors (station_id);

-- Time series of observed status. Real feeds write 'observed',
-- the simulator (if used) writes 'simulated'. Never mix them silently.
CREATE TABLE status_snapshots (
    id            BIGSERIAL PRIMARY KEY,
    connector_id  BIGINT NOT NULL REFERENCES connectors(id) ON DELETE CASCADE,
    observed_at   TIMESTAMPTZ NOT NULL,
    status        TEXT NOT NULL CHECK (status IN ('available','occupied','offline','unknown')),
    data_origin   TEXT NOT NULL CHECK (data_origin IN ('observed','simulated')),
    UNIQUE (connector_id, observed_at)
);
CREATE INDEX status_connector_time_idx
    ON status_snapshots (connector_id, observed_at DESC);

-- Stored predictions, so you can later compare predicted vs actual
CREATE TABLE availability_estimates (
    id             BIGSERIAL PRIMARY KEY,
    connector_id   BIGINT NOT NULL REFERENCES connectors(id) ON DELETE CASCADE,
    generated_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    target_time    TIMESTAMPTZ NOT NULL,
    p_available    REAL NOT NULL CHECK (p_available BETWEEN 0 AND 1),
    model_version  TEXT NOT NULL
);
CREATE INDEX est_connector_target_idx
    ON availability_estimates (connector_id, target_time);

-- Operational log for the ingestion jobs
CREATE TABLE ingestion_runs (
    id            BIGSERIAL PRIMARY KEY,
    source        TEXT NOT NULL,
    started_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at   TIMESTAMPTZ,
    status        TEXT NOT NULL DEFAULT 'running'
                  CHECK (status IN ('running','success','failed')),
    records_seen  INT,
    error         TEXT
);

-- ---------------------------------------------------------------
-- Example queries you will build the API around
-- ---------------------------------------------------------------

-- 1) Stations in a map viewport (bbox: west, south, east, north)
--    SELECT id, name, ST_AsGeoJSON(geom::geometry)
--    FROM stations
--    WHERE geom && ST_MakeEnvelope(:west, :south, :east, :north, 4326)::geography;

-- 2) Nearest 10 stations to a point
--    SELECT id, name, ST_Distance(geom, ST_MakePoint(:lon, :lat)::geography) AS metres
--    FROM stations
--    ORDER BY geom <-> ST_MakePoint(:lon, :lat)::geography
--    LIMIT 10;

-- 3) Stations within 2 km of a route (route passed in as GeoJSON LineString)
--    SELECT s.id, s.name,
--           ST_LineLocatePoint(r.line, s.geom::geometry) AS fraction_along_route
--    FROM stations s,
--         (SELECT ST_SetSRID(ST_GeomFromGeoJSON(:route_geojson), 4326) AS line) r
--    WHERE ST_DWithin(s.geom, r.line::geography, 2000)
--    ORDER BY fraction_along_route;
--    -- fraction_along_route x total route duration = estimated arrival offset
