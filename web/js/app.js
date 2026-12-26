// GreenCity static map. All the numbers come from files in data/, built by
// scripts/build_web_data.py; nothing here needs a server.

import { measureBox, polygonAreaInBox, CANOPY_ZOOM } from "./selection.js";
import { boxAround, bboxPolygon } from "./geo.js";
import { BASEMAPS, BLOCK_FILL_OPACITY, METRICS, NO_DATA, buildStyle, colorExpression } from "./style.js";

const { maplibregl, pmtiles } = window;

// Per-tree and per-hectare benefit figures, as used by the earlier app.
const CO2_KG_PER_TREE = 10;
const PM25_KG_PER_TREE = 0.015;
const PM25_KG_PER_CANOPY_HA = 4.7;
const SOURCES = {
  co2: "https://onetreeplanted.org/blogs/stories/how-much-co2-does-tree-absorb",
  pmTree: "https://www.itreetools.org/documents/560/i-Tree_Canopy_Air_Pollutant_Removal_and_Monetary_Value_Model_Descriptions.pdf",
  pmCanopy: "https://www.itreetools.org/documents/389/Reporte_Intec.pdf",
};

const $ = (id) => document.getElementById(id);
const dataUrl = (name) => new URL(`data/${name}`, window.location.href).href;
const fmt = (v, digits = 0) =>
  v === null || v === undefined || Number.isNaN(v)
    ? "n/a"
    : Number(v).toLocaleString("en-US", { maximumFractionDigits: digits, minimumFractionDigits: digits });
const escapeHtml = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

const protocol = new pmtiles.Protocol();
maplibregl.addProtocol("pmtiles", protocol.tile);
const treeArchive = new pmtiles.PMTiles(dataUrl("trees.pmtiles"));
const canopyArchive = new pmtiles.PMTiles(dataUrl("canopy.pmtiles"));
protocol.add(treeArchive);
protocol.add(canopyArchive);
const tileGetter = (archive) => async (z, x, y) => (await archive.getZxy(z, x, y))?.data;

const getJson = async (name) => {
  const r = await fetch(dataUrl(name));
  if (!r.ok) throw new Error(`${name}: HTTP ${r.status}`);
  return r.json();
};
$("info").innerHTML = `<p class="hint">Loading the map data…</p>`;
let meta, blocks;
try {
  [meta, blocks] = await Promise.all([getJson("meta.json"), getJson("blocks.geojson")]);
} catch (err) {
  $("info").innerHTML = `<h2>The map data didn't load</h2><p>Check the connection and reload the page.</p>`;
  throw err;
}
const datasetKeys = Object.keys(meta.datasets);
showDefaultInfo();

const map = new maplibregl.Map({
  container: "map",
  bounds: meta.bounds,
  fitBoundsOptions: { padding: 20 },
  maxZoom: 19,
  style: buildStyle({ meta, blocks, dataUrl, metric: "canopy_pct" }),
});
map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
map.addControl(new maplibregl.ScaleControl({ unit: "imperial" }), "bottom-right");

let metric = "canopy_pct";
let tool = "block";
let selectedBlock = null;
let lastSelection = null; // {bbox, result} for downloads
let requestId = 0;

function renderLegend() {
  const { colors, br } = colorExpression(meta, metric);
  const m = METRICS[metric];
  const rows = colors.map((c, i) => {
    const lo = br[i - 1];
    const hi = br[i];
    const text = i === 0 ? `under ${fmt(hi)}` : i === colors.length - 1 ? `${fmt(lo)} and up` : `${fmt(lo)} to ${fmt(hi)}`;
    return `<div><span class="swatch" style="background:${c}"></span>${text}</div>`;
  });
  if (metric === "canopy_pct") rows.push(`<div><span class="swatch" style="background:${NO_DATA}"></span>no imagery</div>`);
  $("legend").innerHTML = `<div class="legend-title">${m.label} (${m.unit})</div>${rows.join("")}`;
}

map.on("load", renderLegend);

// ----- controls -----

document.querySelectorAll('input[name="metric"]').forEach((el) =>
  el.addEventListener("change", () => {
    metric = el.value;
    map.setPaintProperty("blocks-fill", "fill-color", colorExpression(meta, metric).expr);
    renderLegend();
  }),
);

document.querySelectorAll('input[name="basemap"]').forEach((el) =>
  el.addEventListener("change", () => {
    for (const k of Object.keys(BASEMAPS)) map.setLayoutProperty(`base-${k}`, "visibility", k === el.value ? "visible" : "none");
  }),
);

// The block fill is hidden by opacity, not visibility, so blocks can still be
// clicked with their colours off.
$("layer-blocks").addEventListener("change", (e) => {
  map.setPaintProperty("blocks-fill", "fill-opacity", e.target.checked ? BLOCK_FILL_OPACITY : 0);
});
const toggles = {
  "layer-canopy": ["canopy-fill"],
  "layer-detected": ["trees-detected"],
  "layer-inventory": ["trees-inventory"],
};
for (const [id, layers] of Object.entries(toggles)) {
  $(id).addEventListener("change", (e) => {
    for (const l of layers) map.setLayoutProperty(l, "visibility", e.target.checked ? "visible" : "none");
  });
}

$("panel-toggle").addEventListener("click", () => {
  const panel = $("panel");
  const collapsed = panel.classList.toggle("collapsed");
  $("panel-toggle").textContent = collapsed ? "Show" : "Hide";
  $("panel-toggle").setAttribute("aria-expanded", String(!collapsed));
});

const TOOL_HINTS = {
  block: "Click a census block.",
  box: "Click the map to place a 100 acre box.",
  view: "Pan and zoom; the figures follow the view.",
};
function setTool(next) {
  tool = next;
  for (const t of ["block", "box", "view"]) {
    $(`tool-${t}`).classList.toggle("active", t === tool);
    $(`tool-${t}`).setAttribute("aria-pressed", String(t === tool));
  }
  $("tool-hint").textContent = TOOL_HINTS[tool];
  clearSelection();
  if (tool === "view") measureView();
}
for (const t of ["block", "box", "view"]) $(`tool-${t}`).addEventListener("click", () => setTool(t));

function clearSelection() {
  requestId++;
  lastSelection = null;
  if (selectedBlock !== null) map.setFeatureState({ source: "blocks", id: selectedBlock }, { selected: false });
  selectedBlock = null;
  map.getSource("selection")?.setData({ type: "FeatureCollection", features: [] });
  showDefaultInfo();
}

map.on("click", (e) => {
  if (tool === "block") {
    const f = map.queryRenderedFeatures(e.point, { layers: ["blocks-fill"] })[0];
    clearSelection();
    if (!f) return;
    selectedBlock = f.id;
    map.setFeatureState({ source: "blocks", id: f.id }, { selected: true });
    const props = blocks.features.find((b) => b.properties.OBJECTID === f.id)?.properties ?? f.properties;
    showBlockInfo(props);
  } else if (tool === "box") {
    measureArea(boxAround([e.lngLat.lng, e.lngLat.lat]), "100 acre box");
  }
});

let viewTimer;
map.on("moveend", () => {
  if (tool !== "view") return;
  clearTimeout(viewTimer);
  viewTimer = setTimeout(measureView, 250);
});
map.on("mouseenter", "blocks-fill", () => { if (tool !== "view") map.getCanvas().style.cursor = "pointer"; });
map.on("mouseleave", "blocks-fill", () => { map.getCanvas().style.cursor = ""; });

function measureView() {
  const b = map.getBounds();
  const [w, s, e, n] = meta.bounds;
  const bbox = [Math.max(b.getWest(), w), Math.max(b.getSouth(), s), Math.min(b.getEast(), e), Math.min(b.getNorth(), n)];
  if (bbox[0] >= bbox[2] || bbox[1] >= bbox[3]) {
    requestId++;
    lastSelection = null;
    $("info").innerHTML = `<h2>Current view</h2><p>The view is outside Pasadena.</p>`;
    return;
  }
  measureArea(bbox, "Current view", false);
}

// ----- figures -----

async function measureArea(bbox, title, drawBox = true) {
  const id = ++requestId;
  map.getSource("selection").setData(drawBox ? bboxPolygon(bbox) : { type: "FeatureCollection", features: [] });
  $("info").innerHTML = `<h2>${escapeHtml(title)}</h2><p>Counting trees and canopy…</p>`;
  let result;
  try {
    result = await measureBox(bbox, {
      getTreeTile: tileGetter(treeArchive),
      getCanopyTile: tileGetter(canopyArchive),
      layerNames: datasetKeys,
    });
  } catch (err) {
    if (id !== requestId) return;
    console.error(err);
    $("info").innerHTML = `<h2>${escapeHtml(title)}</h2><p>The map data didn't load. Check the connection and try again.</p>`;
    return;
  }
  if (id !== requestId) return; // a newer selection replaced this one
  if (result.tooLarge) {
    lastSelection = null;
    $("info").innerHTML = `<h2>${escapeHtml(title)}</h2><p>This area is too large to count. Zoom in, or use the 100 acre box.</p>`;
    return;
  }
  lastSelection = { bbox, result };
  const areaHa = result.areaM2 / 10000;
  // Canopy and the street tree inventory only cover the census blocks, so
  // canopy cover is worked out over the part of the area inside them.
  const cityHa = Math.min(areaHa, polygonAreaInBox(blocks.features, bbox) / 10000);
  const canopyHa = result.canopyM2 === null ? null : result.canopyM2 / 10000;
  const counts = Object.fromEntries(datasetKeys.map((k) => [k, result.trees[k].length]));
  let canopyNote = "";
  if (cityHa < 0.01) canopyNote = "This area is outside Pasadena, where there is no canopy data.";
  else if (canopyHa === null) canopyNote = `Zoom in to measure canopy (it is read at zoom ${CANOPY_ZOOM}).`;
  $("info").innerHTML = figuresHtml({
    title,
    areaHa,
    cityHa,
    counts,
    canopyHa: canopyNote ? null : canopyHa,
    canopyPct: canopyNote ? null : (canopyHa / cityHa) * 100,
    canopyNote,
    downloads: true,
  });
  $("dl-geojson").addEventListener("click", () => downloadSelection("geojson"));
  $("dl-csv").addEventListener("click", () => downloadSelection("csv"));
}

function showBlockInfo(p) {
  const counts = Object.fromEntries(datasetKeys.map((k) => [k, p[`${k}_trees`] ?? 0]));
  const hasCanopy = typeof p.canopy_pct === "number";
  $("info").innerHTML = figuresHtml({
    title: `Census block ${p.GEOID10}`,
    areaHa: p.area_ha,
    cityHa: p.area_ha,
    imagedPct: p.imaged_pct,
    counts,
    canopyHa: hasCanopy ? p.canopy_ha : null,
    canopyPct: hasCanopy ? p.canopy_pct : null,
    canopyNote: hasCanopy ? "" : "No canopy figure: the imagery covers less than half of this block.",
    downloads: false,
  });
}

function figuresHtml({ title, areaHa, cityHa, imagedPct, counts, canopyHa, canopyPct, canopyNote, downloads }) {
  const treeRows = datasetKeys.map((k) => {
    const n = counts[k];
    // The inventory only covers the city, so its density is over the city part.
    const perHa = k === "inventory" ? (cityHa >= 0.01 ? n / cityHa : null) : n / areaHa;
    return `<tr><th scope="row">${escapeHtml(meta.datasets[k].label)}</th><td>${fmt(n)}</td><td>${fmt(perHa, 1)}</td><td>${fmt(n * CO2_KG_PER_TREE)}</td><td>${fmt(n * PM25_KG_PER_TREE, 1)}</td></tr>`;
  });
  const canopy = canopyHa === null
    ? `<p class="hint">${escapeHtml(canopyNote)}</p>`
    : `<p><strong>Canopy:</strong> ${fmt(canopyPct, 1)}% cover, ${fmt(canopyHa, 2)} ha.
        It removes about ${fmt(canopyHa * PM25_KG_PER_CANOPY_HA, 1)} kg of PM2.5 a year.</p>`;
  const partial = [];
  // The simplified block outlines leave slivers, so allow half a percent.
  if (cityHa >= 0.01 && cityHa < areaHa * 0.995) {
    partial.push(`${fmt(cityHa, 2)} ha of it is in Pasadena. Canopy cover and street trees per hectare are for that part.`);
  }
  if (canopyHa !== null && typeof imagedPct === "number" && imagedPct < 95) {
    partial.push(`The imagery covers ${fmt(imagedPct)}% of this block, so the canopy figures are for that part.`);
  }
  return `
    <h2>${escapeHtml(title)}</h2>
    <p>Area: ${fmt(areaHa, 2)} ha (${fmt(areaHa * 2.47105, 1)} acres)</p>
    ${partial.length ? `<p class="hint">${escapeHtml(partial.join(" "))}</p>` : ""}
    ${canopy}
    <table>
      <thead><tr><th></th><th>Trees</th><th>Per ha</th><th>CO₂ kg/yr</th><th>PM2.5 kg/yr</th></tr></thead>
      <tbody>${treeRows.join("")}</tbody>
    </table>
    ${downloads ? `<p>Trees in this area: <button type="button" class="link" id="dl-geojson">GeoJSON</button> <button type="button" class="link" id="dl-csv">CSV</button></p>` : ""}
    <p class="hint">Estimates use ${CO2_KG_PER_TREE} kg CO₂ and ${PM25_KG_PER_TREE} kg PM2.5 per tree a year
      (<a href="${SOURCES.co2}" target="_blank" rel="noopener">CO₂</a>, <a href="${SOURCES.pmTree}" target="_blank" rel="noopener">PM2.5</a>)
      and ${PM25_KG_PER_CANOPY_HA} kg PM2.5 per hectare of canopy (<a href="${SOURCES.pmCanopy}" target="_blank" rel="noopener">i-Tree</a>).</p>`;
}

function showDefaultInfo() {
  $("info").innerHTML = `
    <h2>About the data</h2>
    <p class="hint">${datasetKeys.map((k) => `${escapeHtml(meta.datasets[k].about)} (${fmt(meta.datasets[k].total)} trees)`).join(" ")}
      Canopy comes from ${escapeHtml(meta.canopy_model)}. Areas are true areas, measured in an equal-area projection.</p>`;
  $("about").textContent = `Data built ${meta.built}.`;
}

function downloadSelection(format) {
  if (!lastSelection) return;
  const features = datasetKeys.flatMap((k) =>
    lastSelection.result.trees[k].map((f) => ({ ...f, properties: { dataset: k, ...f.properties } })),
  );
  let body;
  let type;
  if (format === "geojson") {
    body = JSON.stringify({ type: "FeatureCollection", features });
    type = "application/geo+json";
  } else {
    const propKeys = [...new Set(features.flatMap((f) => Object.keys(f.properties)))];
    const cell = (v) => (v === undefined || v === null ? "" : /[",\r\n]/.test(String(v)) ? `"${String(v).replace(/"/g, '""')}"` : String(v));
    const lines = [["longitude", "latitude", ...propKeys].join(",")];
    for (const f of features) {
      const [lng, lat] = f.geometry.coordinates;
      lines.push([lng.toFixed(6), lat.toFixed(6), ...propKeys.map((k) => cell(f.properties[k]))].join(","));
    }
    body = lines.join("\n");
    type = "text/csv";
  }
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([body], { type }));
  a.download = `greencity_trees.${format}`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

