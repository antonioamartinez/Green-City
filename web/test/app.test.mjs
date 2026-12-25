// Runs web/js/app.js against stub DOM and MapLibre objects, to check that the
// info panel leaves its loading line once the data arrives and that the
// script's top-level code runs in order.
// Run from the repo root: node --test web/test/*.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { fileURLToPath, pathToFileURL } from "node:url";

const page = pathToFileURL(fileURLToPath(new URL("../index.html", import.meta.url))).href;

class Element {
  innerHTML = "";
  textContent = "";
  classList = { toggle: () => false };
  setAttribute() {}
  addEventListener() {}
}

class Map {
  constructor() {
    this.handlers = {};
    maps.push(this);
  }
  on(event, ...args) {
    this.handlers[event] = args.at(-1);
  }
  addControl() {}
}
let maps;

// Loads a fresh copy of app.js. `fetchFile(url, elements)` stands in for fetch.
async function loadApp(name, fetchFile) {
  maps = [];
  const elements = {};
  globalThis.document = {
    getElementById: (id) => (elements[id] ??= new Element()),
    querySelectorAll: () => [],
  };
  globalThis.window = {
    location: { href: page },
    maplibregl: { Map, NavigationControl: class {}, ScaleControl: class {}, addProtocol() {} },
    pmtiles: { Protocol: class { tile() {} add() {} }, PMTiles: class {} },
  };
  globalThis.fetch = (url) => fetchFile(url, elements);
  const loaded = import(`../js/app.js?${name}`);
  return { elements, loaded };
}

const fromDisk = async (url) => ({ ok: true, json: async () => JSON.parse(await readFile(new URL(url), "utf8")) });

test("the info panel shows the data notes once the data loads, before the map's load event", async () => {
  const seen = [];
  const { elements, loaded } = await loadApp("ok", (url, els) => {
    seen.push(els.info?.innerHTML);
    return fromDisk(url);
  });
  await loaded;
  assert.equal(seen.length, 2);
  for (const html of seen) assert.match(html, /Loading the map data/);
  assert.match(elements.info.innerHTML, /About the data/);
  assert.match(elements.about.textContent, /^Data built /);
  assert.equal(maps.length, 1);
  assert.equal(elements.legend?.innerHTML ?? "", "");
  maps[0].handlers.load();
  assert.match(elements.legend.innerHTML, /legend-title/);
});

test("the info panel says so when the data fails to load", async () => {
  const { elements, loaded } = await loadApp("fail", async () => ({ ok: false, status: 404 }));
  await assert.rejects(loaded, /HTTP 404/);
  assert.match(elements.info.innerHTML, /didn't load/);
  assert.equal(maps.length, 0);
});
