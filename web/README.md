# GreenCity static map

The map of Pasadena's tree canopy, tree counts and tree density by census
block. It is plain HTML, CSS and JavaScript reading prebuilt files from
`data/`, so any static host can serve it, and GitHub Pages does
(`.github/workflows/pages.yml`).

## What is on the map

- **Census block colors:** canopy cover (%), detected trees per hectare or
  street trees per hectare. Blocks the imagery covers less than half of have
  no canopy figure and show grey.
- **Canopy outlines:** canopy found by the U-Net in
  `canopy_detection/canopy_unet.pt` on the 0.6 m Pasadena tiles, inside the
  census blocks (which cover the whole city, streets included). The DeepForest
  canopy boxes from the Flask app are not on this map.
- **Trees:** the city's street tree inventory and the trees the VGG16 point
  model detected, from zoom 13 up.
- **Measure an area:** click a census block, place a 100 acre box, or use the
  current view. Box and view figures are counted in the browser from the tree
  and canopy tiles, and the trees inside can be downloaded as GeoJSON or CSV.
  Where a box or view runs past the city line, canopy cover is for the part
  inside the census blocks.

Areas are measured in California Albers (EPSG:3310), an equal-area
projection. The Flask app measured them in Web Mercator, which overstates
areas in Pasadena by about 46%, so tree densities here are higher than the
Flask app showed for the same trees.

## Files

| Path | What it is |
| --- | --- |
| `index.html`, `css/`, `js/` | the page |
| `404.html` | the page GitHub Pages shows for a missing address |
| `sitemap.xml` | the page's address, for search engines |
| `og-image.png` | the link preview picture, drawn by `scripts/build_og_image.py` |
| `vendor/` | MapLibre GL JS 5.24.1, PMTiles 4.5.0, @mapbox/vector-tile 3.0.0, pbf 4.0.2 and @mapbox/point-geometry 1.1.0, copied from npm; licenses in `vendor/licenses/` |
| `data/` | built by `scripts/build_web_data.py` |
| `test/` | checks the counting and canopy maths against `data/`, the page's preview, search and accessibility markup, and that `js/app.js` starts up against stub map objects |

## Rebuilding the data

Run this when the tree data or the canopy model changes. It needs geopandas,
rasterio and tippecanoe 2.x.

```bash
git lfs pull --include="deployment/greencityEc2/geojson/*"
cd canopy_detection
python 10_predict_canopy_unet.py --weights canopy_unet.pt \
    --tile_dir ../tree_point_prediction/pasadena_tiles_2048_32/images \
    --out_dir ../canopy_run
cd ..
python scripts/build_web_data.py \
    --geojson_dir deployment/greencityEc2/geojson \
    --tile_dir tree_point_prediction/pasadena_tiles_2048_32/images \
    --canopy_masks canopy_run/masks
python scripts/build_og_image.py
node --test web/test/*.test.mjs
```

The canopy step takes about an hour on a 4 core CPU.

## Running it locally

The page has to come from a web server that supports range requests (the
`.pmtiles` files are read in pieces):

```bash
cd web
npx http-server -p 8000
```

Then open `http://localhost:8000`.
