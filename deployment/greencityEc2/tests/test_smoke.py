"""Smoke test for the Flask web app.

application.py downloads census blocks and model GeoJSON over HTTP when it is
imported. The test swaps requests.get for a stub that serves one small block
with a few trees in it, so it runs offline and checks the real routes.
"""

import importlib
import sys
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


@pytest.fixture(scope="module")
def client():
    data = _fake_geojson()

    def fake_get(url, *args, **kwargs):
        name = url.rsplit("/", 1)[-1]
        response = mock.Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = data[name]
        return response

    sys.modules.pop("application", None)
    with mock.patch("requests.get", side_effect=fake_get):
        application = importlib.import_module("application")
    application.app.config["TESTING"] = True
    return application.app.test_client()


def test_home_page_renders(client):
    response = client.get("/")
    assert response.status_code == 200
    assert b"<html" in response.data.lower()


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
