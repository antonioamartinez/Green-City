from flask import Flask, Response, jsonify, request, abort, render_template
import ctypes, gc, json, logging, os
import pandas as pd
import numpy as np
import geopandas as gpd
from pathlib import Path
from flask_cors import CORS
from shapely.geometry import shape
import requests
from werkzeug.exceptions import HTTPException, InternalServerError

# Log lines go to stderr, which gunicorn and Render keep. LOG_LEVEL=DEBUG for more.
logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("greencity")

app = Flask(__name__)
application = app  # Elastic Beanstalk looks for a callable named "application"
CORS(app)

blocks = None

# The map data lives in geojson/ next to this file, stored with Git LFS.
# GREENCITY_DATA_DIR points at another folder; GREENCITY_DATA_URL fetches the
# same file names over HTTP instead (for example from a bucket or a CDN).
DATA_DIR = Path(os.environ.get("GREENCITY_DATA_DIR") or Path(__file__).resolve().parent / "geojson")
DATA_URL = os.environ.get("GREENCITY_DATA_URL", "").strip()
headers = {
    "Accept": "application/json, text/plain, */*",
    "User-Agent": "greencity-app",
}
LFS_POINTER = b"version https://git-lfs.github.com/spec/v1"


def read_geojson(name):
    """Load one GeoJSON file from DATA_URL if it is set, otherwise from DATA_DIR."""
    if DATA_URL:
        url = DATA_URL.rstrip("/") + "/" + name
        logger.info("Loading %s", url)
        response = requests.get(url, headers=headers, timeout=120)
        response.raise_for_status()
        return response.json()
    path = DATA_DIR / name
    logger.info("Loading %s", path)
    with open(path, "rb") as f:
        raw = f.read()
    check_not_lfs_pointer(path, raw)
    return json.loads(raw)


def check_not_lfs_pointer(path, head):
    if head.startswith(LFS_POINTER):
        raise RuntimeError(
            f"{path} is a Git LFS pointer, not the data. "
            "Run `git lfs pull` in the repository to download the map data."
        )


def read_frame(name, crs):
    """Load one GeoJSON file as a GeoDataFrame in EPSG:<crs>.

    Local files go through pyogrio, which builds the frame without first
    turning the whole file into Python dicts. That keeps the app's peak memory
    under 512 MB, the limit on Render's free plan.
    """
    if DATA_URL:
        geojson = read_geojson(name)
        geoms = [shape(feature["geometry"]) for feature in geojson["features"]]
        props = [feature["properties"] for feature in geojson["features"]]
        return gpd.GeoDataFrame(props, geometry=geoms, crs=f"EPSG:{crs}")
    path = DATA_DIR / name
    logger.info("Loading %s", path)
    with open(path, "rb") as f:
        check_not_lfs_pointer(path, f.read(len(LFS_POINTER)))
    frame = gpd.read_file(path, engine="pyogrio")
    return frame.set_crs(f"EPSG:{crs}", allow_override=True)


def release_memory():
    """Hand memory freed while loading back to the OS (glibc only)."""
    gc.collect()
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except (OSError, AttributeError):
        pass


geojsonFiles = {
    "training": {"file": "Street_ROW_Trees.geojson","treeType": "pt", "crs": "4326", "model_output": None},
    "baseline": {"file": "merged_pasadena_2048_0.6m_baseline.geojson","treeType": "pt","crs": "2229", "model_output": None},
    "deepforest": {"file": "predictions_4326_merged.geojson","treeType": "box","crs": "4326", "model_output": None}
    #"deepforest": {"file": "deep_forest_init.geojson","treeType": "box","model_output": None},
    #"deepforest10cm": {"file": "pasadena_predictions_4326_10cm.geojson","treeType": "box","model_output": None},
    #"cv60cm": {"file": "merged_pasadena_60cm_cv.geojson","treeType": "pt","model_output": None},
    #"deepforest10cmMerged": {"file": "pasadena_merged_polygons_4326.geojson","treeType": "box","model_output": None}
}

def sanitize_gdf(gdf):
    for col in gdf.columns:
        if col != gdf.geometry.name:
            # Convert any problematic types to strings
            gdf[col] = gdf[col].apply(lambda x: str(x) if isinstance(x, (dict, list, np.ndarray)) else x)
    return gdf

def load_blocks():
    global blocks
    blocks = read_frame("2010_Census_Blocks.geojson", "4326")
    #blocks = gpd.read_file(path, engine="fiona")

    blocks["OBJECTID"] = blocks["OBJECTID"].astype(str).str.strip('"')
    blocks_proj = blocks.to_crs("EPSG:3857")
    blocks_proj["areaSqM"] = blocks_proj.geometry.area
    return blocks, blocks_proj

def process_model(file, model, tree_type, blocks, blocks_proj, crs):
    logger.info("Processing model %s from %s (treeType=%s)", model, file, tree_type)
    trees = read_frame(file, crs)
    #trees = gpd.read_file(os.path.join(geojson_dir, file), engine="fiona")
    if str(crs) != "4326":
        trees = trees.to_crs("EPSG:4326")
        
    trees_proj = trees.to_crs("EPSG:3857")

    if tree_type == "pt":
        joined = gpd.sjoin(trees_proj, blocks_proj, how="inner", predicate="within")
    elif tree_type == "box":
        trees_proj["center"] = trees_proj.geometry.centroid
        rect_centers = trees_proj.set_geometry("center")
        joined = gpd.sjoin(rect_centers, blocks_proj, how="inner", predicate="within")

    joined_latlon = joined.to_crs("EPSG:4326")
    tree_counts = joined.groupby("index_right").size().rename("treeCount")
    blocks_proj["treeCount"] = blocks_proj.index.map(tree_counts).fillna(0).astype(int)
    blocks_proj["density"] = (blocks_proj["treeCount"] / blocks_proj["areaSqM"]) * 10000

    logger.info("Finished processing model %s", model)
    return {
        "density": dict(zip(blocks_proj["OBJECTID"], blocks_proj["density"])),
        "count": dict(zip(blocks_proj["OBJECTID"], blocks_proj["treeCount"])),
        "gdf": trees
    }


def load_and_cache_data():
    blocks, blocks_proj = load_blocks()
    for model, info in geojsonFiles.items():
        result = process_model(info["file"], model, info["treeType"], blocks, blocks_proj, info["crs"])
        if result:
            geojsonFiles[model]["model_output"] = result
        release_memory()

# Initialize on startup
load_and_cache_data()


@app.route('/api/get_filtered_trees', methods=['GET', 'POST'])
def get_filtered_trees():

    global blocks, geojsonFiles

    if request.method == 'POST':
        data = request.get_json()
        if not data or "models" not in data:
            return jsonify({"error": "Missing 'models' in request"}), 400

        models = data["models"]

        if "blockID" in data:
            block_id = str(data["blockID"])
            block_row = blocks.loc[blocks['OBJECTID'] == block_id]
            if block_row.empty:
                return jsonify({"error": f"BlockID {block_id} not found"}), 404
            block_geom = block_row.iloc[0].geometry
        elif "polygon" in data:
            try:
                block_geom = shape(data["polygon"])
            except Exception as e:
                return jsonify({"error": f"Invalid polygon: {str(e)}"}), 400
        else:
            return jsonify({"error": "Missing 'blockID' or 'polygon' in request"}), 400
    else:  # GET
        block_id = request.args.get("blockID")
        models_param = request.args.get("models")
        if not block_id or not models_param:
            return jsonify({"error": "Missing 'blockID' or 'models' query parameters"}), 400
        block_id = str(block_id)
        models = models_param.split(",")
        block_row = blocks.loc[blocks['OBJECTID'] == str(block_id)]
        if block_row.empty:
            return jsonify({"error": f"BlockID {block_id} not found"}), 404
        block_geom = block_row.iloc[0].geometry

    # Area check (projected to EPSG:3857 for meters)
    #block_proj = block_row.to_crs("EPSG:3857")
    #area_sqm = block_proj.iloc[0].geometry.area
    #area_acres = area_sqm / 4046.8564224

    #if area_acres > 150:
        #return jsonify({"error": "bigArea"}), 413  # Payload Too Large


    response = {}

    for model in models:
        if model not in geojsonFiles:
            continue
        gdf = geojsonFiles[model]["model_output"]['gdf']
        if gdf is None or gdf.empty:
            response[model] = []
            continue
        
        tree_type = geojsonFiles[model]["treeType"]

        if tree_type == "pt":
            filtered_gdf = gdf[gdf.geometry.within(block_geom)]
        else:  # 'box' or other types
            filtered_gdf = gdf[gdf.geometry.intersects(block_geom)]
            '''
            centroids = gdf.geometry.centroid
            within_mask = centroids.within(block_geom)
            filtered_gdf = gdf[within_mask]
            '''
        #print(filtered_gdf)

        if not filtered_gdf.empty:
            features = filtered_gdf.__geo_interface__["features"]    
        else:
            features = []

        #response[model] = features
        #print(features)
        response[model] = {
            "type": "FeatureCollection",
            "features": json.loads(filtered_gdf.to_json())["features"]
        }
                    
    return jsonify(response)


@app.route('/api/get_density', methods=['GET', 'POST'])
def get_density():
    if request.method == 'POST':
        data = request.get_json()
        if not data or "models" not in data:
            return jsonify({"error": "Missing 'models' in POST data"}), 400
        model_names = data["models"]
    else:  # GET method
        models_param = request.args.get("models")
        if not models_param:
            return jsonify({"error": "Missing 'models' query parameter"}), 400
        model_names = models_param.split(",")

    combined_density = {}
    count_map = {}

    for model in model_names:
        model = model.strip()
        if model not in geojsonFiles:
            continue
        model_output = geojsonFiles[model].get("model_output")
        if not model_output or "density" not in model_output:
            continue

        density = model_output["density"]
        for obj_id, value in density.items():
            combined_density[obj_id] = combined_density.get(obj_id, 0) + value
            count_map[obj_id] = count_map.get(obj_id, 0) + 1

    # Average the densities
    for obj_id in combined_density:
        combined_density[obj_id] /= count_map[obj_id]

    return jsonify(combined_density)


# ---------------------------------------------------------------------------
# Downloads: the trees inside a selected area, and a per-block report.
# ---------------------------------------------------------------------------

DOWNLOAD_FORMATS = ("geojson", "csv")
CSV_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


class DownloadError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


@app.errorhandler(DownloadError)
def _download_error(err):
    return jsonify({"error": str(err)}), err.status


def _models_param(models):
    if isinstance(models, str):
        models = [m.strip() for m in models.split(",") if m.strip()]
    if models is not None and (
        not isinstance(models, list) or not all(isinstance(m, str) for m in models)
    ):
        raise DownloadError("'models' must be a list of model names")
    if not models:
        raise DownloadError("Missing 'models'")
    unknown = [m for m in models if m not in geojsonFiles]
    if unknown:
        raise DownloadError(f"Unknown model(s): {', '.join(unknown)}")
    return models


def _format_param(value, default):
    fmt = str(value or default).lower()
    if fmt not in DOWNLOAD_FORMATS:
        raise DownloadError(f"format must be one of {', '.join(DOWNLOAD_FORMATS)}")
    return fmt


def _download_params():
    """Read models, format and the selected area from a GET query or a POST body.

    Returns (models, fmt, geometry, label) and raises DownloadError on bad input.
    """
    if request.method == "POST":
        data = request.get_json(silent=True)
        if data is None:
            data = {}
        if not isinstance(data, dict):
            raise DownloadError("Body must be a JSON object")
    else:
        data = request.args
    models = _models_param(data.get("models"))
    fmt = _format_param(data.get("format"), "geojson")

    if data.get("blockID") not in (None, ""):
        block_id = str(data["blockID"])
        block_row = blocks.loc[blocks["OBJECTID"] == block_id]
        if block_row.empty:
            raise DownloadError(f"BlockID {block_id} not found", 404)
        return models, fmt, block_row.iloc[0].geometry, f"block-{block_id}"
    if data.get("polygon") is not None:
        polygon = data["polygon"]
        if isinstance(polygon, str):
            try:
                polygon = json.loads(polygon)
            except ValueError:
                raise DownloadError("Invalid polygon: not JSON") from None
        if isinstance(polygon, dict) and polygon.get("type") == "Feature":
            polygon = polygon.get("geometry")
        try:
            geom = shape(polygon)
        except Exception as e:
            raise DownloadError(f"Invalid polygon: {e}") from None
        if geom.is_empty or geom.geom_type not in ("Polygon", "MultiPolygon"):
            raise DownloadError("Invalid polygon: expected a Polygon or MultiPolygon")
        return models, fmt, geom, "area"
    raise DownloadError("Missing 'blockID' or 'polygon'")


def _trees_in(model, geom):
    """The model's trees inside geom, the same rule as /api/get_filtered_trees."""
    gdf = geojsonFiles[model]["model_output"]["gdf"]
    if geojsonFiles[model]["treeType"] == "pt":
        return gdf[gdf.geometry.within(geom)]
    return gdf[gdf.geometry.intersects(geom)]


def _safe_csv_cell(value):
    # Keep spreadsheet apps from reading a text cell as a formula.
    if isinstance(value, str) and value.startswith(CSV_FORMULA_START):
        return "'" + value
    return value


def _csv_response(df, filename):
    df = df.copy()
    for col in df.columns:
        if df[col].dtype == object:
            df[col] = df[col].map(_safe_csv_cell)
    return Response(
        df.to_csv(index=False),
        mimetype="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _geojson_response(body, filename):
    return Response(
        json.dumps(body),
        mimetype="application/geo+json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.route("/api/download_trees", methods=["GET", "POST"])
def download_trees():
    """Download the trees of the chosen models inside a block or a polygon.

    GeoJSON keeps each tree's geometry and adds a "model" property. CSV has one
    row per tree: model, lon, lat (the box centre for crown boxes) and the
    tree's own attributes.
    """
    models, fmt, geom, label = _download_params()

    frames = []
    for model in models:
        trees = _trees_in(model, geom)
        if trees.empty:
            continue
        trees = trees.copy()
        trees.insert(0, "model", model)
        frames.append(trees)
    if frames:
        selected = gpd.GeoDataFrame(pd.concat(frames, ignore_index=True), geometry="geometry", crs="EPSG:4326")
    else:
        selected = gpd.GeoDataFrame({"model": []}, geometry=[], crs="EPSG:4326")
    selected = sanitize_gdf(selected)
    filename = f"greencity_trees_{label}.{fmt}"

    if fmt == "geojson":
        return _geojson_response(json.loads(selected.to_json()), filename)

    # Box centres are computed in metres, then turned back into lon/lat.
    centres = selected.geometry.to_crs("EPSG:3857").centroid.to_crs("EPSG:4326") if len(selected) else selected.geometry
    table = pd.DataFrame(selected.drop(columns="geometry"))
    table.insert(1, "lon", [p.x for p in centres])
    table.insert(2, "lat", [p.y for p in centres])
    return _csv_response(table, filename)


@app.route("/api/report", methods=["GET"])
def block_report():
    """Per census block: area, and tree count and density (trees/ha) for each model.

    Area is the Web Mercator area the map densities use (about 1.46x true area here).

    ?models=training,baseline picks the models (all loaded models by default).
    ?format=csv (default) or geojson, which adds each block's outline.
    """
    models = _models_param(request.args.get("models") or list(geojsonFiles))
    fmt = _format_param(request.args.get("format"), "csv")

    report = blocks[["OBJECTID"]].copy()
    if "GEOID10" in blocks.columns:
        report["GEOID10"] = blocks["GEOID10"]
    # Same projection the density numbers use, so count / area_ha == density.
    report["area_ha"] = blocks.to_crs("EPSG:3857").geometry.area / 10000
    for model in models:
        output = geojsonFiles[model]["model_output"]
        report[f"{model}_trees"] = report["OBJECTID"].map(output["count"]).fillna(0).astype(int)
        report[f"{model}_density"] = report["OBJECTID"].map(output["density"]).fillna(0.0)
    report["mean_density"] = report[[f"{m}_density" for m in models]].mean(axis=1)

    if fmt == "geojson":
        with_shapes = gpd.GeoDataFrame(report, geometry=blocks.geometry, crs=blocks.crs)
        return _geojson_response(json.loads(with_shapes.to_json()), "greencity_block_report.geojson")
    return _csv_response(report, "greencity_block_report.csv")


# Errors under /api/ come back as JSON, like the errors the routes return
# themselves. Page routes keep Flask's HTML error pages.
@app.errorhandler(HTTPException)
def _http_error(err):
    if not request.path.startswith("/api/"):
        return err
    response = err.get_response()  # keeps headers such as Allow on a 405
    response.set_data(json.dumps({"error": err.description}))
    response.content_type = "application/json"
    return response


@app.errorhandler(Exception)
def _unhandled_error(err):
    if app.debug:
        raise err
    logger.exception("Unhandled error on %s %s", request.method, request.path)
    if request.path.startswith("/api/"):
        return jsonify({"error": "Internal server error"}), 500
    return InternalServerError(original_exception=err)


@app.route("/")
def home():
    return render_template("indexServer.html")

@app.route('/client')
def client():
    return render_template('indexClient.html')

@app.route('/srv')
def srv():
    return render_template('indexServer.html')

if __name__ == "__main__":
    #app.run(debug=True)
    # never enable the Werkzeug debugger on a public interface; opt in locally with FLASK_DEBUG=1
    app.run(host="0.0.0.0", port=5000, debug=os.environ.get("FLASK_DEBUG") == "1")