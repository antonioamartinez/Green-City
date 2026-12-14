// The map style: basemaps, census block colours, canopy and tree layers.

export const METRICS = {
  canopy_pct: { label: "Canopy cover", unit: "%" },
  detected_per_ha: { label: "Detected trees", unit: "per ha" },
  inventory_per_ha: { label: "Street trees", unit: "per ha" },
};
const PALETTE = ["#f7fcb9", "#d9f0a3", "#addd8e", "#78c679", "#31a354", "#006837"];
export const NO_DATA = "#9e9e9e";
export const BLOCK_FILL_OPACITY = ["interpolate", ["linear"], ["zoom"], 12, 0.6, 16, 0.35];

export const BASEMAPS = {
  satellite: {
    tiles: ["https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"],
    attribution: "Imagery © Esri, Maxar, Earthstar Geographics",
    maxzoom: 19,
  },
  streets: {
    tiles: ["https://tile.openstreetmap.org/{z}/{x}/{y}.png"],
    attribution: "© OpenStreetMap contributors",
    maxzoom: 19,
  },
  terrain: {
    tiles: ["https://tile.opentopomap.org/{z}/{x}/{y}.png"],
    attribution: "© OpenStreetMap contributors, SRTM | Style © OpenTopoMap (CC-BY-SA)",
    maxzoom: 17,
  },
};

// Fill colour for a block, by the build's quantile breaks. Blocks with no
// figure (canopy where there was no imagery) are grey.
export function colorExpression(meta, key) {
  const br = meta.breaks[key] || [];
  // One colour per class, spread across the palette.
  const colors = [PALETTE[0], ...br.map((_, i) => PALETTE[Math.round(((i + 1) * (PALETTE.length - 1)) / br.length)])];
  const step = br.length ? ["step", ["get", key], colors[0], ...br.flatMap((b, i) => [b, colors[i + 1]])] : colors[0];
  return { expr: ["case", ["==", ["typeof", ["get", key]], "number"], step, NO_DATA], colors, br };
}

const treeLayer = (key, color) => ({
  id: `trees-${key}`,
  type: "circle",
  source: "trees",
  "source-layer": key,
  layout: { visibility: "none" },
  paint: {
    "circle-color": color,
    "circle-radius": ["interpolate", ["linear"], ["zoom"], 13, 1.5, 17, 4],
    "circle-stroke-color": "#000",
    "circle-stroke-width": 0.5,
  },
});

export function buildStyle({ meta, blocks, dataUrl, metric }) {
  return {
    version: 8,
    sources: {
      ...Object.fromEntries(Object.entries(BASEMAPS).map(([k, b]) => [k, { type: "raster", tileSize: 256, ...b }])),
      blocks: { type: "geojson", data: blocks, promoteId: "OBJECTID" },
      canopy: { type: "vector", url: `pmtiles://${dataUrl("canopy.pmtiles")}` },
      trees: { type: "vector", url: `pmtiles://${dataUrl("trees.pmtiles")}` },
      selection: { type: "geojson", data: { type: "FeatureCollection", features: [] } },
    },
    layers: [
      ...Object.keys(BASEMAPS).map((k) => ({
        id: `base-${k}`,
        type: "raster",
        source: k,
        layout: { visibility: k === "satellite" ? "visible" : "none" },
      })),
      {
        id: "blocks-fill",
        type: "fill",
        source: "blocks",
        paint: {
          "fill-color": colorExpression(meta, metric).expr,
          "fill-opacity": BLOCK_FILL_OPACITY,
        },
      },
      {
        id: "canopy-fill",
        type: "fill",
        source: "canopy",
        "source-layer": "canopy",
        paint: { "fill-color": "#39d353", "fill-opacity": 0.45, "fill-outline-color": "#0b5d1e" },
      },
      {
        id: "blocks-line",
        type: "line",
        source: "blocks",
        paint: {
          "line-color": "#ffffff",
          "line-opacity": 0.6,
          "line-width": ["interpolate", ["linear"], ["zoom"], 12, 0.3, 16, 1],
        },
      },
      {
        id: "blocks-selected",
        type: "line",
        source: "blocks",
        paint: { "line-color": "#ffd400", "line-width": ["case", ["boolean", ["feature-state", "selected"], false], 3, 0] },
      },
      treeLayer("detected", "#ff9f1c"),
      treeLayer("inventory", "#4cc9f0"),
      { id: "selection-fill", type: "fill", source: "selection", paint: { "fill-color": "#ffd400", "fill-opacity": 0.1 } },
      { id: "selection-line", type: "line", source: "selection", paint: { "line-color": "#ffd400", "line-width": 2 } },
    ],
  };
}
