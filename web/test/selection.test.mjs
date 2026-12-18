// Checks the selection maths against the built data in web/data.
// Run from the repo root: node --test web/test/*.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { open } from "node:fs/promises";
import vm from "node:vm";
import { fileURLToPath } from "node:url";
import { bboxAreaM2, measureBox, canopyInTile, polygonAreaInBox } from "../js/selection.js";
import { boxAround, ACRES_100_M2 } from "../js/geo.js";

const dataDir = fileURLToPath(new URL("../data/", import.meta.url));
vm.runInThisContext(readFileSync(fileURLToPath(new URL("../vendor/pmtiles.js", import.meta.url)), "utf8"));
const { PMTiles } = globalThis.pmtiles;

class FileSource {
  constructor(path) { this.path = path; }
  getKey() { return this.path; }
  async getBytes(offset, length) {
    const fh = await open(this.path, "r");
    const buf = Buffer.alloc(length);
    await fh.read(buf, 0, length, offset);
    await fh.close();
    return { data: buf.buffer.slice(buf.byteOffset, buf.byteOffset + length) };
  }
}

const archive = (name) => new PMTiles(new FileSource(dataDir + name));
const getter = (pm) => async (z, x, y) => (await pm.getZxy(z, x, y))?.data;
const meta = JSON.parse(readFileSync(dataDir + "meta.json", "utf8"));

test("a 100 acre box is 100 acres", () => {
  const box = boxAround([-118.14, 34.15]);
  const area = bboxAreaM2(box);
  assert.ok(Math.abs(area - ACRES_100_M2) / ACRES_100_M2 < 0.002, `area ${area}`);
});

test("a box around the whole city counts every tree once", async () => {
  const [w, s, e, n] = meta.bounds;
  const pad = 0.02;
  const result = await measureBox([w - pad, s - pad, e + pad, n + pad], {
    getTreeTile: getter(archive("trees.pmtiles")),
    getCanopyTile: getter(archive("canopy.pmtiles")),
    layerNames: Object.keys(meta.datasets),
    maxTreeTiles: 5000,
    maxCanopyTiles: 5000,
  });
  for (const [key, info] of Object.entries(meta.datasets)) {
    assert.equal(result.trees[key].length, info.total, key);
  }
  // The whole-city box holds all the canopy tiles, so it should match the
  // canopy total the build measured from the masks.
  const builtHa = meta.canopy_total_ha;
  const measuredHa = result.canopyM2 / 10000;
  assert.ok(Math.abs(measuredHa - builtHa) / builtHa < 0.02, `tiles ${measuredHa} ha, build ${builtHa} ha`);
});

test("canopy is not counted twice across tile edges", async () => {
  // Same area measured as one box and as two halves.
  const pm = getter(archive("canopy.pmtiles"));
  const opts = { getTreeTile: async () => undefined, getCanopyTile: pm, layerNames: [] };
  const box = boxAround([-118.135, 34.16]);
  const mid = (box[0] + box[2]) / 2;
  const whole = (await measureBox(box, opts)).canopyM2;
  const left = (await measureBox([box[0], box[1], mid, box[3]], opts)).canopyM2;
  const right = (await measureBox([mid, box[1], box[2], box[3]], opts)).canopyM2;
  assert.ok(Math.abs(whole - (left + right)) <= 1e-6 * whole + 1e-6, `${whole} vs ${left + right}`);
});

test("canopyInTile ignores tiles with no canopy layer", () => {
  assert.equal(canopyInTile(new ArrayBuffer(0), [16, 0, 0], [-1, -1, 1, 1]), 0);
});

test("block figures are numbers, or null where there is no canopy figure", () => {
  const blocks = JSON.parse(readFileSync(dataDir + "blocks.geojson", "utf8"));
  assert.ok(blocks.features.length > 0);
  for (const { properties: p } of blocks.features) {
    assert.equal(typeof p.OBJECTID, "number");
    for (const key of ["area_ha", ...Object.keys(meta.datasets).flatMap((k) => [`${k}_trees`, `${k}_per_ha`])]) {
      assert.equal(typeof p[key], "number", key);
    }
    assert.ok(p.canopy_pct === null || typeof p.canopy_pct === "number");
  }
});

test("the census block area inside a box", () => {
  const blocks = JSON.parse(readFileSync(dataDir + "blocks.geojson", "utf8"));
  const [w, s, e, n] = meta.bounds;
  const totalHa = blocks.features.reduce((a, f) => a + f.properties.area_ha, 0);
  // A box around the whole city holds all of every block.
  const wholeHa = polygonAreaInBox(blocks.features, [w - 0.01, s - 0.01, e + 0.01, n + 0.01]) / 10000;
  assert.ok(Math.abs(wholeHa - totalHa) / totalHa < 0.01, `${wholeHa} vs ${totalHa}`);
  // A box on the city's west edge is partly outside the blocks.
  const edge = boxAround([w, 34.236045]);
  const edgeHa = polygonAreaInBox(blocks.features, edge) / 10000;
  assert.ok(edgeHa > 0 && edgeHa < (0.9 * bboxAreaM2(edge)) / 10000, `${edgeHa}`);
});
