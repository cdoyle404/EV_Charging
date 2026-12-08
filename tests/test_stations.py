BERLIN = "13.30,52.48,13.50,52.56"

def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_bbox_returns_only_stations_inside(client):
    r = client.get("/stations", params={"bbox": BERLIN})
    assert r.status_code == 200
    body = r.json()
    assert body["type"] == "FeatureCollection"
    names = {f["properties"]["name"] for f in body["features"]}
    assert names == {"Alex Hub", "Tor Charger"}


def test_feature_shape(client):
    r = client.get("/stations", params={"bbox": BERLIN})
    feature = r.json()["features"][0]
    assert feature["geometry"]["type"] == "Point"
    assert len(feature["geometry"]["coordinates"]) == 2
    assert "connectors" in feature["properties"]


def test_filter_by_connector_type(client):
    r = client.get("/stations", params={"bbox": BERLIN, "connector_type": "CCS"})
    names = {f["properties"]["name"] for f in r.json()["features"]}
    assert names == {"Alex Hub"}


def test_filter_by_min_power(client):
    r = client.get("/stations", params={"bbox": BERLIN, "min_power_kw": 100})
    names = {f["properties"]["name"] for f in r.json()["features"]}
    assert names == {"Alex Hub"}


def test_empty_area_returns_empty_collection(client):
    r = client.get("/stations", params={"bbox": "10.0,50.0,10.1,50.1"})
    assert r.status_code == 200
    assert r.json()["features"] == []


def test_invalid_bbox_is_rejected(client):
    assert client.get("/stations", params={"bbox": "nonsense"}).status_code == 422
    assert client.get("/stations", params={"bbox": "13.5,52.5,13.3,52.4"}).status_code == 422


def test_nearest_orders_by_distance(client):
    r = client.get("/stations/nearest",
                   params={"lat": 52.5219, "lon": 13.4132, "limit": 3})
    assert r.status_code == 200
    features = r.json()["features"]
    assert features[0]["properties"]["name"] == "Alex Hub"
    assert features[-1]["properties"]["name"] == "Potsdam Fast"
    distances = [f["properties"]["distance_m"] for f in features]
    assert distances == sorted(distances)


def test_get_station_and_404(client):
    r = client.get("/stations", params={"bbox": BERLIN})
    station_id = r.json()["features"][0]["properties"]["id"]

    ok = client.get(f"/stations/{station_id}")
    assert ok.status_code == 200
    assert ok.json()["properties"]["id"] == station_id

    assert client.get("/stations/999999").status_code == 404