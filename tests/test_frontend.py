def test_homepage_is_served(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "EV Charging Berlin" in r.text


def test_static_assets_are_served(client):
    assert client.get("/app.js").status_code == 200
    assert client.get("/style.css").status_code == 200


def test_api_routes_still_win_over_static(client):
    # If the static mount were registered before the API routers,
    # these would return the website or a 404 instead of JSON.
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/stations", params={"bbox": "13.30,52.48,13.50,52.56"}).status_code == 200