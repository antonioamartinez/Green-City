## 🌳 Web Application for Visualizations

This is an interactive web tool where users can:

- **Compare different model results** (tree points, canopy polygons).
- **Select areas** by census block, fixed area, or street segment.
- **Visualize results** as heatmaps and statistics for planning and reporting.
- **Switch between map views**: satellite, street, terrain.
- **Explore detailed tooltips** for map features.

---

### 📁 Project Structure

- **`greencityEc2/application.py`** — Server-side code  
  The Flask application and its API endpoints. It loads the census blocks and model GeoJSON from `greencityEc2/geojson/` when it starts, then answers density and tree-filter queries for the map.

- **`greencityEc2/geojson/`** — Map data, stored with Git LFS  
  `2010_Census_Blocks.geojson`, `Street_ROW_Trees.geojson` (the city's street tree inventory), `merged_pasadena_2048_0.6m_baseline.geojson` (VGG-16 tree points) and `predictions_4326_merged.geojson` (DeepForest crowns). Run `git lfs pull` after cloning. `GREENCITY_DATA_DIR` or `GREENCITY_DATA_URL` load them from another folder or a web address instead.

- **`greencityEc2/templates/` and `greencityEc2/static/`** — Client-side pages and static assets  
  HTML templates, JavaScript and CSS that render the interactive map UI, visualizations, and user interactions in the browser.

---

### 🧭 Web App Architecture & Flow

![Web App Architecture](./greencityEc2/static/assets/img/pic10.png)

---

### 🛠️ Tools and Platform

- **Leaflet**  
  A lightweight open-source JavaScript library for interactive maps.  
  _Chosen for its simplicity and flexibility in rendering geospatial data directly in the browser, perfect for integrating with custom map layers and user interactions._

- **OpenStreetMap**  
  A free, editable map of the world built by a community of mappers.  
  _Used as the base tile layer for maps in Leaflet, offering an open, community-driven alternative to Google Maps without API quotas or fees._

- **AWS (Amazon Web Services)**  
  Provides scalable cloud infrastructure.  
  _Chosen to host the Flask server and support backend services with reliable uptime, scalability, and integration with tools like EC2, S3, and Route 53._

- **Bootstrap**  
  A responsive front-end CSS framework.  
  _Used for layout and UI consistency across devices, enabling rapid development of responsive, mobile-friendly pages with minimal custom styling._
