"""Tests for the tree download and block report endpoints.

The app loads its data when it is imported. These tests serve the same small
block and trees as test_smoke.py, both as files in GREENCITY_DATA_DIR and as a
stub for requests.get, so they work however the app is set up to load data.
"""

import csv
import importlib
import io
import json
import os
import sys
from unittest import mock

import pytest
from pyproj import Transformer

BLOCK = [[-118.150, 34.150], [-118.149, 34.150], [-118.149, 34.151], [-118.150, 34.151], [-118.150, 34.150]]
OTHER_BLOCK = [[-118.140, 34.140], [-118.139, 34.140], [-118.139, 34.141], [-118.140, 34.141], [-118.140, 34.140]]
INSIDE = [(-118.1497, 34.1503), (-118.1494, 34.1507)]
OUTSIDE = (-118.1395, 34.1405)  # inside OTHER_BLOCK
BOX = [[-118.1498, 34.1502], [-118.1496, 34.1502], [-118.1496, 34.1504], [-118.1498, 34.1504], [-118.1498, 34.1502]]


def _point(lon, lat, **props):
    return {"type": "Feature", "properties": props, "geometry": {"type": "Point", "coordinates": [lon, lat]}}


def _collection(features):
    return {"type": "FeatureCollection", "features": features}


def _data():
    to_2229 = Transformer.from_crs("EPSG:4326", "EPSG:2229", always_xy=True)
    bx, by = to_2229.transform(*INSIDE[0])
    return {
        "2010_Census_Blocks.geojson": _collection([
            {"type": "Feature", "properties": {"OBJECTID": "1", "GEOID10": "060374630001000"},
             "geometry": {"type": "Polygon", "coordinates": [BLOCK]}},
            {"type": "Feature", "properties": {"OBJECTID": "2", "GEOID10": "060374630001001"},
             "geometry": {"type": "Polygon", "coordinates": [OTHER_BLOCK]}},
        ]),
        "Street_ROW_Trees.geojson": _collection([
            _point(*INSIDE[0], Common_Name="CHINESE ELM"),
            _point(*INSIDE[1], Common_Name="=HYPERLINK(1)"),
            _point(*OUTSIDE, Common_Name="OAK"),
        ]),
        "merged_pasadena_2048_0.6m_baseline.geojson": _collection([_point(bx, by)]),
        "predictions_4326_merged.geojson": _collection([
            {"type": "Feature", "properties": {"score": 0.9},
             "geometry": {"type": "Polygon", "coordinates": [BOX]}},
        ]),
    }


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    data = _data()
    folder = tmp_path_factory.mktemp("geojson")
    for name, body in data.items():
        (folder / name).write_text(json.dumps(body))

    def fake_get(url, *args, **kwargs):
        response = mock.Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = data[url.rsplit("/", 1)[-1]]
        return response

    sys.modules.pop("application", None)
    env = {k: v for k, v in os.environ.items() if not k.startswith("GREENCITY_")}
    env["GREENCITY_DATA_DIR"] = str(folder)
    with mock.patch.dict(os.environ, env, clear=True), mock.patch("requests.get", side_effect=fake_get):
        application = importlib.import_module("application")
    application.app.config["TESTING"] = True
    return application.app.test_client()


def _csv(response):
    return list(csv.DictReader(io.StringIO(response.get_data(as_text=True))))


def test_trees_geojson_for_a_block(client):
    response = client.get("/api/download_trees?blockID=1&models=training,baseline,deepforest")
    assert response.status_code == 200
    assert response.mimetype == "application/geo+json"
    assert 'filename="greencity_trees_block-1.geojson"' in response.headers["Content-Disposition"]
    features = response.get_json()["features"]
    by_model = {}
    for f in features:
        by_model[f["properties"]["model"]] = by_model.get(f["properties"]["model"], 0) + 1
    assert by_model == {"training": 2, "baseline": 1, "deepforest": 1}
    # The baseline layer is stored in feet (EPSG:2229) but downloads in lon/lat.
    baseline = next(f for f in features if f["properties"]["model"] == "baseline")
    lon, lat = baseline["geometry"]["coordinates"]
    assert lon == pytest.approx(INSIDE[0][0], abs=1e-6)
    assert lat == pytest.approx(INSIDE[0][1], abs=1e-6)


def test_trees_csv_has_lon_lat_and_box_centres(client):
    response = client.get("/api/download_trees?blockID=1&models=training,deepforest&format=csv")
    assert response.status_code == 200
    assert response.mimetype == "text/csv"
    rows = _csv(response)
    assert [r["model"] for r in rows] == ["training", "training", "deepforest"]
    assert float(rows[0]["lon"]) == pytest.approx(INSIDE[0][0], abs=1e-6)
    box = rows[2]
    assert float(box["lon"]) == pytest.approx(-118.1497, abs=1e-5)
    assert float(box["lat"]) == pytest.approx(34.1503, abs=1e-5)
    assert box["score"] == "0.9"


def test_csv_text_cannot_start_a_formula(client):
    rows = _csv(client.get("/api/download_trees?blockID=1&models=training&format=csv"))
    assert {r["Common_Name"] for r in rows} == {"CHINESE ELM", "'=HYPERLINK(1)"}


def test_trees_for_a_posted_polygon(client):
    polygon = {"type": "Polygon", "coordinates": [OTHER_BLOCK]}
    response = client.post("/api/download_trees", json={"models": ["training"], "polygon": polygon, "format": "csv"})
    assert response.status_code == 200
    assert 'filename="greencity_trees_area.csv"' in response.headers["Content-Disposition"]
    assert [r["Common_Name"] for r in _csv(response)] == ["OAK"]


def test_empty_selection_still_downloads(client):
    empty = [[-118.10, 34.10], [-118.099, 34.10], [-118.099, 34.101], [-118.10, 34.101], [-118.10, 34.10]]
    response = client.post("/api/download_trees", json={"models": ["training"], "polygon": {"type": "Polygon", "coordinates": [empty]}})
    assert response.status_code == 200
    assert response.get_json()["features"] == []
    response = client.post("/api/download_trees", json={"models": ["training"], "format": "csv", "polygon": {"type": "Polygon", "coordinates": [empty]}})
    assert response.status_code == 200
    assert _csv(response) == []


@pytest.mark.parametrize("url, status", [
    ("/api/download_trees?blockID=1", 400),
    ("/api/download_trees?blockID=1&models=nope", 400),
    ("/api/download_trees?blockID=1&models=training&format=xlsx", 400),
    ("/api/download_trees?models=training", 400),
    ("/api/download_trees?blockID=999&models=training", 404),
    ("/api/download_trees?models=training&polygon=notjson", 400),
    ("/api/report?models=nope", 400),
    ("/api/report?format=pdf", 400),
])
def test_bad_requests(client, url, status):
    response = client.get(url)
    assert response.status_code == status
    assert "error" in response.get_json()


@pytest.mark.parametrize("body", [
    ["training"],
    "training",
    {"models": 5, "blockID": "1"},
    {"models": ["training", 5], "blockID": "1"},
])
def test_malformed_post_body_is_a_400(client, body):
    response = client.post("/api/download_trees", json=body)
    assert response.status_code == 400
    assert "error" in response.get_json()


def test_point_is_not_a_selection_area(client):
    response = client.post("/api/download_trees", json={"models": ["training"], "polygon": {"type": "Point", "coordinates": [-118.1497, 34.1503]}})
    assert response.status_code == 400


def test_block_report_csv(client):
    response = client.get("/api/report?models=training,deepforest")
    assert response.status_code == 200
    assert 'filename="greencity_block_report.csv"' in response.headers["Content-Disposition"]
    rows = {r["OBJECTID"]: r for r in _csv(response)}
    assert set(rows) == {"1", "2"}
    one = rows["1"]
    assert one["GEOID10"] == "060374630001000"
    assert int(one["training_trees"]) == 2
    assert int(one["deepforest_trees"]) == 1
    assert int(rows["2"]["training_trees"]) == 1
    # count / area matches the density the map shows.
    density = client.get("/api/get_density?models=training").get_json()
    assert float(one["training_density"]) == pytest.approx(density["1"])
    assert int(one["training_trees"]) / float(one["area_ha"]) == pytest.approx(density["1"])
    expected_mean = (float(one["training_density"]) + float(one["deepforest_density"])) / 2
    assert float(one["mean_density"]) == pytest.approx(expected_mean)
    assert "baseline_trees" not in one


def test_block_report_defaults_to_all_models_and_has_geojson(client):
    response = client.get("/api/report?format=geojson")
    assert response.status_code == 200
    features = response.get_json()["features"]
    assert len(features) == 2
    props = features[0]["properties"]
    for model in ("training", "baseline", "deepforest"):
        assert f"{model}_trees" in props and f"{model}_density" in props
    assert features[0]["geometry"]["type"] == "Polygon"
