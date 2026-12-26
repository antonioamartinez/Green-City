"""Smoke test for the Flask web app.

application.py loads the census blocks and model GeoJSON when it is imported,
from geojson/ by default, from GREENCITY_DATA_DIR, or over HTTP from
GREENCITY_DATA_URL. The tests write one small block with a few trees in it to
a temporary folder, so they run offline and check the real routes.
"""

import importlib
import json
import os
import sys
from pathlib import Path
from unittest import mock

import pytest
from pyproj import Transformer

# One census block in Pasadena, roughly 110 m on a side.
BLOCK = [[-118.150, 34.150], [-118.149, 34.150], [-118.149, 34.151], [-118.150, 34.151], [-118.150, 34.150]]
INSIDE = [(-118.1497, 34.1503), (-118.1494, 34.1507)]
OUTSIDE = (-118.140, 34.140)


def _point(lon, lat):
    return {"type": "Feature", "properties": {}, "geometry": {"type": "Point", "coordinates": [lon, lat]}}


def _collection(features):
    return {"type": "FeatureCollection", "features": features}


def _fake_geojson():
    # The baseline model is stored in EPSG:2229 (feet), so its point is projected.
    to_2229 = Transformer.from_crs("EPSG:4326", "EPSG:2229", always_xy=True)
    bx, by = to_2229.transform(*INSIDE[0])
    box = [[-118.1498, 34.1502], [-118.1496, 34.1502], [-118.1496, 34.1504], [-118.1498, 34.1504], [-118.1498, 34.1502]]
    return {
        "2010_Census_Blocks.geojson": _collection([
            {"type": "Feature", "properties": {"OBJECTID": "1"},
             "geometry": {"type": "Polygon", "coordinates": [BLOCK]}},
        ]),
        "Street_ROW_Trees.geojson": _collection([_point(*INSIDE[0]), _point(*INSIDE[1]), _point(*OUTSIDE)]),
        "merged_pasadena_2048_0.6m_baseline.geojson": _collection([_point(bx, by)]),
        "predictions_4326_merged.geojson": _collection([
            {"type": "Feature", "properties": {"score": 0.9},
             "geometry": {"type": "Polygon", "coordinates": [box]}},
        ]),
    }


APP_DIR = Path(__file__).resolve().parents[1]


def _import_app(env):
    """Import application.py fresh with the given data settings."""
    sys.modules.pop("application", None)
    clean = {k: v for k, v in os.environ.items() if not k.startswith("GREENCITY_")}
    with mock.patch.dict(os.environ, {**clean, **env}, clear=True):
        return importlib.import_module("application")


@pytest.fixture(scope="module")
def data_dir(tmp_path_factory):
    folder = tmp_path_factory.mktemp("geojson")
    for name, body in _fake_geojson().items():
        (folder / name).write_text(json.dumps(body))
    return folder


@pytest.fixture(scope="module")
def client(data_dir):
    def no_network(*args, **kwargs):
        raise AssertionError("the app should read local files, not the network")

    with mock.patch("requests.get", side_effect=no_network):
        application = _import_app({"GREENCITY_DATA_DIR": str(data_dir)})
    application.app.config["TESTING"] = True
    return application.app.test_client()


def test_home_page_renders(client):
    response = client.get("/")
    assert response.status_code == 200
    assert b"<html" in response.data.lower()


def test_home_page_is_the_map(client):
    # README says to open localhost:5000 for the map, and Render's health check
    # hits /, so / serves the map page that uses this app's API, not a starter page.
    response = client.get("/")
    assert response.status_code == 200
    assert b'id="map"' in response.data
    assert b"greencityServer.js" in response.data
    assert response.data == client.get("/srv").data


def test_density_counts_trees_in_block(client):
    response = client.get("/api/get_density?models=training")
    assert response.status_code == 200
    density = response.get_json()
    assert list(density) == ["1"]
    assert density["1"] > 0


def test_filtered_trees_by_block(client):
    response = client.get("/api/get_filtered_trees?blockID=1&models=training,baseline,deepforest")
    assert response.status_code == 200
    body = response.get_json()
    assert len(body["training"]["features"]) == 2
    assert len(body["baseline"]["features"]) == 1
    assert len(body["deepforest"]["features"]) == 1


def test_filtered_trees_bad_requests(client):
    assert client.get("/api/get_filtered_trees").status_code == 400
    assert client.get("/api/get_filtered_trees?blockID=999&models=training").status_code == 404


def test_filtered_trees_by_posted_polygon(client):
    polygon = {"type": "Polygon", "coordinates": [BLOCK]}
    response = client.post("/api/get_filtered_trees", json={"models": ["training"], "polygon": polygon})
    assert response.status_code == 200
    assert len(response.get_json()["training"]["features"]) == 2


def test_data_url_loads_over_http():
    data = _fake_geojson()
    requested = []

    def fake_get(url, *args, **kwargs):
        requested.append(url)
        response = mock.Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = data[url.rsplit("/", 1)[-1]]
        return response

    with mock.patch("requests.get", side_effect=fake_get):
        application = _import_app({"GREENCITY_DATA_URL": "https://data.example/geojson/"})
    assert sorted(requested) == sorted("https://data.example/geojson/" + name for name in data)
    density = application.app.test_client().get("/api/get_density?models=training").get_json()
    assert density["1"] > 0


def test_lfs_pointer_gives_a_clear_error(tmp_path):
    for name in _fake_geojson():
        (tmp_path / name).write_text(
            "version https://git-lfs.github.com/spec/v1\noid sha256:abc\nsize 1\n"
        )
    with pytest.raises(RuntimeError, match="git lfs pull"):
        _import_app({"GREENCITY_DATA_DIR": str(tmp_path)})


def test_repo_ships_every_data_file():
    # The real files are in geojson/ (as LFS pointers in a checkout without LFS).
    # _fake_geojson() lists every file the app reads, or the fixture would fail.
    for name in _fake_geojson():
        assert (APP_DIR / "geojson" / name).is_file(), name


def test_pages_do_not_load_data_from_other_hosts():
    pages = list((APP_DIR / "templates").glob("*.html")) + list((APP_DIR / "static" / "js").glob("greencity*.js"))
    for page in pages:
        text = page.read_text(encoding="utf-8", errors="ignore")
        assert "carolsun" not in text, page.name


# The app has no accounts and changes nothing: every route is public and
# read-only. A new route fails this test until it is added here on purpose,
# which is the moment to decide whether it needs auth or a rate limit.
PUBLIC_ROUTES = {
    "/": {"GET"},
    "/client": {"GET"},
    "/srv": {"GET"},
    "/static/<path:filename>": {"GET"},
    "/api/get_filtered_trees": {"GET", "POST"},
    "/api/get_density": {"GET", "POST"},
    "/api/download_trees": {"GET", "POST"},
    "/api/report": {"GET"},
}


def test_every_route_is_a_known_public_route(client):
    routes = {
        rule.rule: rule.methods - {"HEAD", "OPTIONS"}
        for rule in client.application.url_map.iter_rules()
    }
    assert routes == PUBLIC_ROUTES


def test_unknown_api_route_is_a_json_404(client):
    response = client.get("/api/nope")
    assert response.status_code == 404
    assert response.is_json
    assert "error" in response.get_json()


def test_wrong_method_is_a_json_405(client):
    response = client.delete("/api/report")
    assert response.status_code == 405
    assert response.get_json()["error"]
    assert "GET" in response.headers["Allow"]


def test_unknown_page_keeps_the_html_404(client):
    response = client.get("/nope")
    assert response.status_code == 404
    assert response.mimetype == "text/html"


def test_crash_in_an_api_route_is_a_logged_json_500(client, caplog):
    def boom():
        raise ValueError("boom")

    with mock.patch.dict(client.application.view_functions, {"get_density": boom}):
        response = client.get("/api/get_density?models=training")
    assert response.status_code == 500
    assert response.get_json() == {"error": "Internal server error"}
    assert "Unhandled error on GET /api/get_density" in caplog.text
    assert "ValueError: boom" in caplog.text


def test_crash_in_a_page_route_keeps_the_html_500(client, caplog):
    def boom():
        raise ValueError("boom")

    with mock.patch.dict(client.application.view_functions, {"client": boom}):
        response = client.get("/client")
    assert response.status_code == 500
    assert response.mimetype == "text/html"
    assert b"Internal Server Error" in response.data
    assert "Unhandled error on GET /client" in caplog.text
