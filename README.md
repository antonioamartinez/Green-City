# ![GreenCity Banner](https://github.com/user-attachments/assets/00728c5a-488f-46a6-98c2-6c11044e4baf)

**A Machine Learning Platform for Urban Tree Canopy Monitoring & Green Equity**

<p align="center">
  <a href="LICENSE">
    <img src="https://img.shields.io/badge/license-MIT-brightgreen.svg?style=flat-square" alt="License">
  </a>
  <a href="https://github.com/antonioamartinez/Green-City/graphs/contributors">
    <img src="https://img.shields.io/github/contributors/antonioamartinez/Green-City?style=flat-square&color=blueviolet" alt="Contributors">
  </a>
  <a href="https://github.com/antonioamartinez/Green-City/discussions">
  <img src="https://img.shields.io/badge/chat-on%20discussions-ff69b4?style=flat-square" alt="Discussions">
</a>
<a href="https://github.com/antonioamartinez/Green-City/stargazers">
  <img src="https://img.shields.io/github/stars/antonioamartinez/Green-City?style=flat-square&color=yellow" alt="Stars">
</a>
</p>

---

> “Cities can’t fix what they can’t see.”  
> — *GreenCity team*

---

## 🚀 Overview

![Equity Map Example](https://github.com/user-attachments/assets/e59be6cb-7cda-467e-8ad0-42f4568558f7)

Urban tree canopy is not distributed equitably. In many cities, wealthier neighborhoods enjoy cool, green streets—while under-resourced communities endure heat, pollution, and greater health risks. The data gap is real: Most urban tree inventories are outdated, incomplete, or prohibitively expensive to maintain.

**GreenCity** bridges this divide using cutting-edge machine learning and high-resolution aerial imagery. Our platform makes invisible tree canopy data *visible, measurable, and actionable*—empowering cities, advocates, and researchers to drive real environmental change.

---

## 🌱 Mission

GreenCity is dedicated to:

- **Democratizing green data:** Delivering up-to-date, high-quality tree canopy information to all communities.
- **Driving environmental justice:** Making inequity visible to inform policy, planning, and funding.
- **Empowering local action:** Equipping cities, researchers, and grassroots advocates with tools to grow healthier, fairer urban forests.

---

## 🛠️ Features

### 💡 Detection

- Three models find trees and canopy in 0.6 m aerial imagery of Pasadena: a VGG-16 point model for tree locations, DeepForest (RetinaNet) for crown boxes and a U-Net for canopy cover.
- The ingest notebook in [image_enhancement](image_enhancement/README.md) pulls NAIP image chips from Google Earth Engine for training.
- The DeepForest layers from 10 cm imagery are switched off in the Flask app's code, so both maps show 0.6 m results only.

### 🗺️ Maps

- **Static map** ([web/](web/README.md), published by the Pages workflow): colors Pasadena's census blocks by canopy cover, detected trees per hectare or street trees per hectare, with the U-Net canopy outlines, the detected trees and the city's street tree inventory on top. Basemaps are satellite, streets and terrain.
- **Measuring on the static map:** pick a census block, place a 100 acre box or use the current view to get its area, tree counts, trees per hectare and canopy cover.
- **Benefit estimates:** each selection also shows CO₂ and PM2.5 figures from flat rates (10 kg CO₂ and 0.015 kg PM2.5 per tree a year, 4.7 kg PM2.5 per hectare of canopy). The page multiplies the tree count and canopy area by those rates; no carbon or air quality model runs. Neither map has heat island or temperature data.
- **Flask app** ([deployment/greencityEc2](deployment/greencityEc2/application.py)): a Leaflet map of the same blocks where the street tree inventory, the VGG-16 points and the DeepForest boxes can be shown together to compare them.

### 📊 Downloads

- The static map offers a census block report (CSV) and the blocks with their figures (GeoJSON), and the trees inside a box or view as GeoJSON or CSV.
- The Flask app has a block report for the shown layers and the trees inside a selection, each as CSV or GeoJSON.

---

## 🔬 How It Works

### Data Pipeline

1. **Acquire imagery:** Google Earth Engine, ArcGIS, and other sources.
2. **Image filtering/enhancement:** Focused on sharpness, contrast, and urban density.
3. **Tree detection (VGG-16):** Finds tree points; 81% recall, 4.47m avg. localization error.
4. **Canopy detection (DeepForest):** RetinaNet-based crown detection, optimized for city clusters.
5. **Canopy cover segmentation (U-Net):** Pixel-level canopy masks on 60 cm imagery, trained on labels made from USGS 3DEP lidar. See [canopy_detection](canopy_detection/README.md#canopy-cover-segmentation-60-cm-imagery).
6. **Postprocessing:** Merges overlapping crowns, shapes polygons, and prepares data for the web app.

### Key Results

| Component             | Best Result                     |
|-----------------------|---------------------------------|
| Tree Point Detection  | 81% recall, 4.47m error         |
| Tree Point Detection (retuned threshold) | F1 0.641 on the test split (precision 0.650, recall 0.631) |
| Crown Detection       | 88% recall (with enhancement)   |
| Canopy Cover (U-Net, 60 cm) | F1 0.67, 3.8 pp cover error vs lidar on 65 test tiles (DeepForest boxes: F1 0.12) |
| Image Resolution      | 10cm/pixel imagery = best acc.  |

### Lessons Learned

- **High-res imagery is essential** (10cm+ for urban canopy)
- **City trees are harder:** Clusters, occlusions, and species mix confuse forest models
- **Visual storytelling moves policy:** Maps reveal patterns that stats alone cannot

---

## 🌍 Live Demo

[![Webpage Preview](https://i.postimg.cc/jdMk7w4G/Teaser-Preview.png)](https://postimg.cc/nCQk8L5k)

The static map in [web/](web/README.md) publishes to https://antonioamartinez.github.io/Green-City/ through GitHub Pages, once Pages is set to deploy from GitHub Actions (Settings > Pages).

### Rolling back a bad deploy

- **Static map (GitHub Pages):** revert the commit on `main` (`git revert <sha>` and push, or Revert on the merged pull request). The Pages workflow runs for any change under `web/` and publishes the reverted files. A build whose tests fail never publishes, so the last good site stays up.
- **Flask app (Render):** in the Render dashboard, open the service's Events, find the last good deploy and choose Rollback. Then revert the commit on `main`, or the next Manual Deploy brings the bad code back.

---

## 🔮 Roadmap

- 🌲 Tree species & health classification
- 🕒 Time-series tracking (canopy loss/gain)
- 📱 Citizen science validation (mobile)
- 🔥 Overlays: temperature, air quality
- 🧑‍🔬 Expert calibration per city

---

## ⚙️ Tech Stack

- **Machine Learning:** PyTorch, VGG-16, DeepForest (RetinaNet), U-Net
- **Geospatial:** GDAL, Rasterio, Shapely, GeoPandas, tippecanoe
- **Frontend:** MapLibre GL JS and PMTiles (static map), Leaflet.js and Bootstrap (Flask app)
- **Imagery:** Google Earth Engine, ArcGIS, OpenStreetMap
- **Lidar:** USGS 3DEP point clouds (Entwine Point Tiles on AWS), laspy

---

## 📦 Installation

> **Requirements:** Python 3.10+, pip, git

Each component installs and runs on its own.

1. **Clone the repo:**
   ```bash
   git clone https://github.com/antonioamartinez/Green-City
   cd Green-City
   ```

2. **Canopy detection and canopy cover (DeepForest, U-Net):**
   ```bash
   pip install -r canopy_detection/requirements.txt
   ```
   Commands for each step are in [canopy_detection/README.md](canopy_detection/README.md).

3. **Tree point detection (VGG-16):** run it in the Docker or Apptainer image described in [tree_point_prediction/README.md](tree_point_prediction/README.md).

4. **Web app (Flask + Leaflet):** the map data (census blocks and the three tree layers) is in the repo, stored with [Git LFS](https://git-lfs.com), so pull it first.
   ```bash
   git lfs pull --include="deployment/greencityEc2/geojson/*,deployment/greencityEc2/static/js/*"
   cd deployment/greencityEc2
   pip install -r requirements.txt
   python application.py
   ```
   Open `http://localhost:5000`. Set `FLASK_DEBUG=1` to turn on the debugger and `LOG_LEVEL=DEBUG` for more log detail. API errors come back as JSON with an `error` field. The app needs about 1 GB of memory and takes around 10 seconds to load the data. To keep the data somewhere else, set `GREENCITY_DATA_DIR` to a folder or `GREENCITY_DATA_URL` to a web address that serves the same four file names.

5. **Static map (MapLibre, no server code):** the page in `web/` reads prebuilt tiles and tables from `web/data/`. How to rebuild them and run the page locally is in [web/README.md](web/README.md).

---

## 🤝 Contributing

We welcome contributions!  
Whether you’re a developer, data scientist, urban ecologist, or passionate resident—your input matters.

- Open issues or propose features
- Send a pull request with a short before/after of what it changes
- CI runs `ruff check .` (rules in `ruff.toml`), the Flask app's tests and the static map's tests. Run them locally with `pip install -r deployment/greencityEc2/requirements-test.txt`, `pytest deployment/greencityEc2/tests` and `node --test web/test/*.test.mjs`.
- `.github/workflows/audit.yml` runs `pip-audit -r deployment/greencityEc2/requirements.txt` on every pull request and weekly, and fails on any known vulnerability in the Flask app's packages.
- Join discussions—help us shape the future of urban green equity!

---

## 👩‍🔬 Citation & Acknowledgements

GreenCity is developed by [Fengchen Liu](#), [Antonio Martinez](#), [Richard Oldham](#), and [Ming-hwei Carol Sun](#).  
Inspired by open data from the City of Pasadena and aerial imagery from open sources.

**Cite this project:**
```
Liu, F., Martinez, A., Oldham, R., Sun, M.-C. (2024). GreenCity: Urban Tree Canopy Monitor. https://github.com/antonioamartinez/Green-City
```

---

## 📄 License

[MIT License](LICENSE)

---

## 🌟 Vision

**GreenCity turns pixels into policy.**  
Our mission: Make urban tree canopy data accessible, accurate, and equitable for every city. In a warming world, *shade is survival—and data is power.*

---

**Grow with us—[star this repo](../../stargazers), [join the community](../../discussions), and help every city become greener, healthier, and more just.**
