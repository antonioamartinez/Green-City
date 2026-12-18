#!/usr/bin/env python
"""
build_web_data.py

Builds the data files for the static Green-City map in web/data/. Run it
once on a machine that has the map data, and again whenever the data changes.
The site itself does no processing: it only reads what this script writes.

Inputs
  --geojson_dir   the census blocks and tree GeoJSON
                  (deployment/greencityEc2/geojson, stored with Git LFS)
  --tile_dir      the 0.6 m Pasadena image tiles the canopy model ran on
  --canopy_masks  the masks/ folder written by
                  canopy_detection/10_predict_canopy_unet.py for those tiles

Outputs (web/data/)
  blocks.geojson      census blocks with tree counts, tree density and canopy cover
  block_report.csv    the same numbers as a table
  trees.pmtiles       tree points, one layer per dataset
  canopy.pmtiles      canopy outlines from the U-Net inside the census blocks
                      (the blocks cover the whole city, streets included)
  meta.json           dataset labels, colour breaks and build details

Needs geopandas, rasterio and tippecanoe (2.x, which writes PMTiles).

Example
  python scripts/build_web_data.py \
      --geojson_dir deployment/greencityEc2/geojson \
      --tile_dir tree_point_prediction/pasadena_tiles_2048_32/images \
      --canopy_masks canopy_run/masks
"""

import argparse
import datetime
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

import geopandas as gpd
import numpy as np
import rasterio
import shapely
from rasterio.features import rasterize, shapes
from rasterio.merge import merge
from rasterio.windows import Window
from shapely.geometry import shape

# Areas are measured in California Albers (EPSG:3310), an equal-area projection,
# so a block's hectares are its real hectares.
EQUAL_AREA = "EPSG:3310"

DATASETS = {
    "inventory": {
        "file": "Street_ROW_Trees.geojson",
        "label": "City street tree inventory",
        "about": "Street trees in the City of Pasadena's public tree inventory.",
        "keep": ["Common_Name", "Genus", "Species", "Trunk_Dia", "Address", "Street_Direction", "Street_Name", "Street_Type"],
    },
    "detected": {
        "file": "merged_pasadena_2048_0.6m_baseline.geojson",
        "label": "Trees detected in imagery",
        "about": "Tree locations found in 0.6 m aerial imagery by the VGG16 point model.",
        "keep": [],
    },
}

# A block whose imagery covers less than this share of it gets no canopy figure.
MIN_IMAGED_SHARE = 0.5
CANOPY_MIN_AREA_M2 = 4.0
CHUNK = 4096


def load_blocks(geojson_dir):
    blocks = gpd.read_file(Path(geojson_dir) / "2010_Census_Blocks.geojson").to_crs("EPSG:4326")
    blocks["OBJECTID"] = blocks["OBJECTID"].astype(int)
    blocks = blocks.sort_values("OBJECTID").reset_index(drop=True)
    blocks["area_ha"] = blocks.to_crs(EQUAL_AREA).geometry.area / 10000
    return blocks


def count_trees(blocks, trees):
    joined = gpd.sjoin(trees[["geometry"]], blocks[["OBJECTID", "geometry"]], how="inner", predicate="within")
    counts = joined.groupby("OBJECTID").size()
    return blocks["OBJECTID"].map(counts).fillna(0).astype(int)


def write_trees_geojson(trees, keep, path):
    out = trees[keep + ["geometry"]].copy()
    for col in keep:
        out[col] = out[col].where(out[col].notna(), None)
    out.to_file(path, driver="GeoJSON", COORDINATE_PRECISION=6)


def canopy_mosaic(tile_dir, mask_dir):
    """Mosaic the canopy masks, plus a mask of where imagery exists.

    The tiles overlap slightly; the first tile wins in the overlap.
    """
    masks = sorted(Path(mask_dir).glob("*.tif"))
    if not masks:
        raise SystemExit(f"no masks in {mask_dir}")
    canopy, transform = merge([str(p) for p in masks], method="first", nodata=None)
    canopy = canopy[0]
    with rasterio.open(masks[0]) as r:
        crs = r.crs

    imaged = np.zeros(canopy.shape, dtype=bool)
    for mask_path in masks:
        with rasterio.open(Path(tile_dir) / mask_path.name) as r:
            rgb = r.read([1, 2, 3])
            valid = (r.dataset_mask() > 0) & (rgb.max(0) > 0)
            col, row = ~transform * (r.transform.c, r.transform.f)
            row, col = int(round(row)), int(round(col))
            h, w = valid.shape
            imaged[row:row + h, col:col + w] |= valid
    canopy = (canopy > 0) & imaged
    return canopy, imaged, transform, crs


def canopy_by_block(blocks, canopy, imaged, transform, crs):
    blocks_native = blocks.to_crs(crs)
    index = rasterize(
        ((geom, i + 1) for i, geom in enumerate(blocks_native.geometry)),
        out_shape=canopy.shape, transform=transform, dtype="uint16", fill=0,
    )
    n = len(blocks) + 1
    imaged_px = np.bincount(index[imaged], minlength=n)
    canopy_px = np.bincount(index[canopy], minlength=n)

    pixel_m2 = abs(transform.a * transform.e) * crs.linear_units_factor[1] ** 2
    # Measured against the block's whole area, so a block that runs off the
    # edge of the imagery counts as only partly imaged.
    block_px = np.concatenate([[0], blocks["area_ha"].to_numpy() * 10000 / pixel_m2])
    share_imaged = np.minimum(np.divide(imaged_px, block_px, out=np.zeros(n), where=block_px > 0), 1)
    cover = np.divide(canopy_px, imaged_px, out=np.full(n, np.nan), where=imaged_px > 0) * 100
    cover[share_imaged < MIN_IMAGED_SHARE] = np.nan
    canopy_ha = canopy_px * pixel_m2 / 10000
    canopy_ha = np.where(np.isnan(cover), np.nan, canopy_ha)
    return cover[1:], canopy_ha[1:], share_imaged[1:] * 100, index


def canopy_polygons(inside, transform, crs, path):
    """Polygonize the canopy, chunk by chunk."""
    feats = []
    H, W = inside.shape
    for r0 in range(0, H, CHUNK):
        for c0 in range(0, W, CHUNK):
            win = Window(c0, r0, min(CHUNK, W - c0), min(CHUNK, H - r0))
            part = inside[r0:r0 + win.height, c0:c0 + win.width]
            if not part.any():
                continue
            tr = rasterio.windows.transform(win, transform)
            for geom, _ in shapes(part.astype("uint8"), mask=part, transform=tr):
                feats.append(shape(geom))
    gdf = gpd.GeoDataFrame(geometry=feats, crs=crs)
    area_m2 = gdf.geometry.area * crs.linear_units_factor[1] ** 2
    gdf = gdf[area_m2 >= CANOPY_MIN_AREA_M2]
    # Pixel staircase edges -> about half a pixel of simplification.
    gdf["geometry"] = gdf.geometry.simplify(abs(transform.a) * 0.5)
    gdf = gdf[~gdf.geometry.is_empty].to_crs("EPSG:4326")
    gdf.to_file(path, driver="GeoJSON", COORDINATE_PRECISION=6)
    return len(gdf)


def breaks(values, n=6):
    """Rounded quantile breaks for the map colours."""
    v = np.asarray([x for x in values if np.isfinite(x)])
    if not len(v):
        return []
    qs = np.quantile(v, np.linspace(0, 1, n + 1)[1:-1])
    out = []
    for q in qs:
        step = 1 if q < 20 else 5
        b = float(round(q / step) * step)
        if not out or b > out[-1]:
            out.append(b)
    return out


def tippecanoe(args):
    subprocess.run(["tippecanoe", "--quiet", "--force", *args], check=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--geojson_dir", required=True)
    ap.add_argument("--tile_dir", required=True)
    ap.add_argument("--canopy_masks", required=True)
    ap.add_argument("--out_dir", default=str(Path(__file__).resolve().parents[1] / "web" / "data"))
    args = ap.parse_args()
    if not shutil.which("tippecanoe"):
        raise SystemExit("tippecanoe 2.x is needed to write the .pmtiles files")

    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="greencity_"))

    blocks = load_blocks(args.geojson_dir)
    report = blocks[["OBJECTID", "GEOID10"]].copy()
    report["area_ha"] = blocks["area_ha"].round(4)

    layer_files = []
    totals = {}
    for key, info in DATASETS.items():
        trees = gpd.read_file(Path(args.geojson_dir) / info["file"]).to_crs("EPSG:4326")
        counts = count_trees(blocks, trees)
        report[f"{key}_trees"] = counts
        report[f"{key}_per_ha"] = (counts / blocks["area_ha"]).round(2)
        totals[key] = int(len(trees))
        path = tmp / f"{key}.geojson"
        write_trees_geojson(trees, info["keep"], path)
        layer_files.append((key, path))
        print(f"{key}: {len(trees)} trees, {int(counts.sum())} inside the census blocks", flush=True)

    canopy, imaged, transform, crs = canopy_mosaic(args.tile_dir, args.canopy_masks)
    cover, canopy_ha, imaged_pct, index = canopy_by_block(blocks, canopy, imaged, transform, crs)
    city_canopy = canopy & (index > 0)
    pixel_m2 = abs(transform.a * transform.e) * crs.linear_units_factor[1] ** 2
    canopy_total_ha = float(city_canopy.sum()) * pixel_m2 / 10000
    report["canopy_pct"] = np.round(cover, 2)
    report["canopy_ha"] = np.round(canopy_ha, 4)
    # canopy_pct and canopy_ha cover only the imaged part of a block.
    report["imaged_pct"] = np.round(imaged_pct, 1)
    n_polys = canopy_polygons(city_canopy, transform, crs, tmp / "canopy.geojson")
    print(f"canopy: {n_polys} polygons, {np.isfinite(cover).sum()} of {len(blocks)} blocks get a canopy figure", flush=True)
    del canopy, imaged, index, city_canopy

    report.to_csv(out / "block_report.csv", index=False)

    shaped = blocks[["OBJECTID", "GEOID10", "geometry"]].merge(report.drop(columns="GEOID10"), on="OBJECTID")
    shaped["geometry"] = shapely.set_precision(shaped.geometry.simplify(0.00001).values, 1e-6)
    # Numbers stay numbers; blocks without a canopy figure get null.
    (out / "blocks.geojson").write_text(shaped.to_json(na="null", drop_id=True))

    # Trees: every point is kept from zoom 13 up, so a selection read from the
    # zoom 15 tiles counts every tree.
    tippecanoe(["-o", str(out / "trees.pmtiles"), "-Z13", "-z15", "-r1",
                "--no-feature-limit", "--no-tile-size-limit",
                *[a for key, path in layer_files for a in ("-L", f"{key}:{path}")]])
    tippecanoe(["-o", str(out / "canopy.pmtiles"), "-Z11", "-z16", "-l", "canopy",
                "--coalesce-densest-as-needed", "--detect-shared-borders",
                str(tmp / "canopy.geojson")])

    meta = {
        "built": datetime.date.today().isoformat(),
        "bounds": [round(float(v), 5) for v in blocks.total_bounds],
        "datasets": {k: {"label": v["label"], "about": v["about"], "total": totals[k]} for k, v in DATASETS.items()},
        "breaks": {
            **{f"{k}_per_ha": breaks(report[f"{k}_per_ha"]) for k in DATASETS},
            "canopy_pct": breaks(report["canopy_pct"]),
        },
        # All canopy in the census blocks, including blocks too thinly imaged
        # to get a cover figure. The canopy tiles hold the same canopy.
        "canopy_total_ha": round(canopy_total_ha, 2),
        "canopy_model": "canopy_detection/canopy_unet.pt (U-Net, F1 0.67 against 2023 USGS lidar canopy)",
        "area": f"hectares in {EQUAL_AREA} (California Albers, equal area)",
    }
    (out / "meta.json").write_text(json.dumps(meta, indent=2))
    shutil.rmtree(tmp)
    for p in sorted(out.iterdir()):
        print(f"{p.name}: {p.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
