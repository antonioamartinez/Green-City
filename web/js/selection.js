// Counts trees and measures canopy inside a lng/lat box by reading the
// vector tiles directly, so the numbers do not depend on what the map has
// drawn. Works in the browser and in Node (see web/test/selection.test.mjs).

import { VectorTile } from "../vendor/vector-tile.js";
import Pbf from "../vendor/pbf.js";

export const TREE_ZOOM = 15; // trees.pmtiles keeps every point at zoom 15
export const CANOPY_ZOOM = 16; // canopy.pmtiles' most detailed zoom
const EARTH_RADIUS_M = 6371008.8;
const EQUATOR_M = 40075016.686;

const lngToX = (lng) => (lng + 180) / 360;
const latToY = (lat) => {
  const s = Math.sin((lat * Math.PI) / 180);
  return 0.5 - Math.log((1 + s) / (1 - s)) / (4 * Math.PI);
};
const yToLat = (y) => (Math.atan(Math.sinh(Math.PI * (1 - 2 * y))) * 180) / Math.PI;

// bbox is [west, south, east, north] in degrees.
export function bboxAreaM2([w, s, e, n]) {
  const rad = Math.PI / 180;
  return EARTH_RADIUS_M ** 2 * (e - w) * rad * (Math.sin(n * rad) - Math.sin(s * rad));
}

export function tilesForBBox([w, s, e, n], z) {
  const scale = 2 ** z;
  const x0 = Math.floor(lngToX(w) * scale);
  const x1 = Math.floor(lngToX(e) * scale);
  const y0 = Math.floor(latToY(n) * scale);
  const y1 = Math.floor(latToY(s) * scale);
  const tiles = [];
  for (let x = x0; x <= x1; x++) for (let y = y0; y <= y1; y++) tiles.push([z, x, y]);
  return tiles;
}

// The box in the tile's own coordinates (0..extent), cut to the tile itself so
// that features in a tile's buffer are not counted twice.
function clipRect([w, s, e, n], z, x, y, extent) {
  const scale = 2 ** z;
  const u = (lng) => (lngToX(lng) * scale - x) * extent;
  const v = (lat) => (latToY(lat) * scale - y) * extent;
  return {
    minU: Math.max(0, u(w)),
    maxU: Math.min(extent, u(e)),
    minV: Math.max(0, v(n)),
    maxV: Math.min(extent, v(s)),
  };
}

function decode(buffer) {
  return new VectorTile(new Pbf(new Uint8Array(buffer)));
}

// Returns {count, features} for each layer name given. Features are GeoJSON
// points with the tile's properties.
export function treesInTile(buffer, [z, x, y], bbox, layerNames) {
  const tile = decode(buffer);
  const out = {};
  for (const name of layerNames) {
    out[name] = [];
    const layer = tile.layers[name];
    if (!layer) continue;
    const r = clipRect(bbox, z, x, y, layer.extent);
    for (let i = 0; i < layer.length; i++) {
      const f = layer.feature(i);
      for (const ring of f.loadGeometry()) {
        for (const p of ring) {
          // Half-open on the tile edge so a point on the line is counted once.
          if (p.x >= r.minU && p.x < r.maxU && p.y >= r.minV && p.y < r.maxV) {
            out[name].push({
              type: "Feature",
              properties: { ...f.properties },
              geometry: { type: "Point", coordinates: [lngOf(p, x, z, layer.extent), latOf(p, y, z, layer.extent)] },
            });
          }
        }
      }
    }
  }
  return out;
}

const lngOf = (p, x, z, extent) => ((x + p.x / extent) / 2 ** z) * 360 - 180;
const latOf = (p, y, z, extent) => yToLat((y + p.y / extent) / 2 ** z);

// Sutherland-Hodgman against an axis-aligned rectangle. The signed area of
// the result is right even for concave rings.
export function clipRing(ring, r) {
  const edges = [
    (p) => p.x >= r.minU, (a, b) => cross(a, b, "x", r.minU),
    (p) => p.x <= r.maxU, (a, b) => cross(a, b, "x", r.maxU),
    (p) => p.y >= r.minV, (a, b) => cross(a, b, "y", r.minV),
    (p) => p.y <= r.maxV, (a, b) => cross(a, b, "y", r.maxV),
  ];
  let pts = ring;
  for (let k = 0; k < edges.length; k += 2) {
    const inside = edges[k];
    const at = edges[k + 1];
    const next = [];
    for (let i = 0; i < pts.length; i++) {
      const cur = pts[i];
      const prev = pts[(i + pts.length - 1) % pts.length];
      if (inside(cur)) {
        if (!inside(prev)) next.push(at(prev, cur));
        next.push(cur);
      } else if (inside(prev)) {
        next.push(at(prev, cur));
      }
    }
    pts = next;
    if (!pts.length) break;
  }
  return pts;
}

function cross(a, b, axis, value) {
  const other = axis === "x" ? "y" : "x";
  const t = (value - a[axis]) / (b[axis] - a[axis]);
  return { [axis]: value, [other]: a[other] + t * (b[other] - a[other]) };
}

export function signedArea(pts) {
  let s = 0;
  for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) s += (pts[j].x - pts[i].x) * (pts[j].y + pts[i].y);
  return s / 2;
}

// Square metres of canopy polygons inside the box for one tile. In vector
// tiles outer rings and holes wind in opposite directions, so the signed areas
// of all rings add up to the polygon area.
export function canopyInTile(buffer, [z, x, y], bbox, layerName = "canopy") {
  const layer = decode(buffer).layers[layerName];
  if (!layer) return 0;
  const r = clipRect(bbox, z, x, y, layer.extent);
  if (r.maxU <= r.minU || r.maxV <= r.minV) return 0;
  let units2 = 0;
  for (let i = 0; i < layer.length; i++) {
    const f = layer.feature(i);
    if (f.type !== 3) continue;
    for (const ring of f.loadGeometry()) {
      const clipped = clipRing(ring.map((p) => ({ x: p.x, y: p.y })), r);
      if (clipped.length >= 3) units2 += signedArea(clipped);
    }
  }
  // Web Mercator stretches by 1/cos(latitude); undo it at the box's middle.
  const lat = latOf({ y: (r.minV + r.maxV) / 2 }, y, z, layer.extent);
  const metresPerUnit = (EQUATOR_M / 2 ** z / layer.extent) * Math.cos((lat * Math.PI) / 180);
  return Math.abs(units2) * metresPerUnit ** 2;
}

// Runs the counts for a box. getTile(z, x, y) resolves to an ArrayBuffer, or
// undefined where there is no tile. Returns null for canopy when the box needs
// more than maxCanopyTiles tiles.
export async function measureBox(bbox, { getTreeTile, getCanopyTile, layerNames, maxTreeTiles = 400, maxCanopyTiles = 150 }) {
  const treeTiles = tilesForBBox(bbox, TREE_ZOOM);
  if (treeTiles.length > maxTreeTiles) return { tooLarge: true };
  const trees = Object.fromEntries(layerNames.map((n) => [n, []]));
  await Promise.all(treeTiles.map(async (t) => {
    const buf = await getTreeTile(...t);
    if (!buf) return;
    const found = treesInTile(buf, t, bbox, layerNames);
    for (const n of layerNames) trees[n].push(...found[n]);
  }));

  let canopyM2 = null;
  const canopyTiles = tilesForBBox(bbox, CANOPY_ZOOM);
  if (canopyTiles.length <= maxCanopyTiles) {
    const parts = await Promise.all(canopyTiles.map(async (t) => {
      const buf = await getCanopyTile(...t);
      return buf ? canopyInTile(buf, t, bbox) : 0;
    }));
    canopyM2 = parts.reduce((a, b) => a + b, 0);
  }
  return { tooLarge: false, areaM2: bboxAreaM2(bbox), trees, canopyM2 };
}

// Square metres of the polygons (GeoJSON Polygon or MultiPolygon features)
// that fall inside the box. Used for the part of a box that is inside the
// census blocks. Coordinates are projected flat around the box's middle
// latitude, which is accurate to well under 1% over a city.
export function polygonAreaInBox(features, [w, s, e, n]) {
  const rad = Math.PI / 180;
  const k = Math.cos(((s + n) / 2) * rad);
  const project = ([lng, lat]) => ({ x: lng * rad * EARTH_RADIUS_M * k, y: lat * rad * EARTH_RADIUS_M });
  const lo = project([w, s]);
  const hi = project([e, n]);
  // clipRing works on {x, y} against minU/maxU (x) and minV/maxV (y).
  const rect = { minU: lo.x, maxU: hi.x, minV: lo.y, maxV: hi.y };
  let total = 0;
  for (const f of features) {
    const g = f.geometry;
    const polys = g.type === "Polygon" ? [g.coordinates] : g.type === "MultiPolygon" ? g.coordinates : [];
    for (const poly of polys) {
      let a = 0;
      poly.forEach((ring, i) => {
        const clipped = clipRing(ring.map(project), rect);
        const ringArea = clipped.length >= 3 ? Math.abs(signedArea(clipped)) : 0;
        a += i === 0 ? ringArea : -ringArea; // holes subtract
      });
      total += Math.max(0, a);
    }
  }
  return total;
}
