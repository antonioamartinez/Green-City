// Small geometry helpers shared by the page and the tests.

export const ACRES_100_M2 = 100 * 4046.8564224;
const EARTH_RADIUS_M = 6371008.8;

// A square box of the given area (100 acres by default) centred on [lng, lat],
// as [west, south, east, north].
export function boxAround([lng, lat], areaM2 = ACRES_100_M2) {
  const half = Math.sqrt(areaM2) / 2;
  const dLat = (half / EARTH_RADIUS_M) * (180 / Math.PI);
  const dLng = dLat / Math.cos((lat * Math.PI) / 180);
  return [lng - dLng, lat - dLat, lng + dLng, lat + dLat];
}

export function bboxPolygon([w, s, e, n]) {
  return {
    type: "Feature",
    properties: {},
    geometry: { type: "Polygon", coordinates: [[[w, s], [e, s], [e, n], [w, n], [w, s]]] },
  };
}
