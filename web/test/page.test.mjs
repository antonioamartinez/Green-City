// Checks the page's link preview, search and accessibility markup.
// Run from the repo root: node --test web/test/*.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const web = (path) => fileURLToPath(new URL(`../${path}`, import.meta.url));
const html = readFileSync(web("index.html"), "utf8");
const SITE = "https://antonioamartinez.github.io/Green-City/";

const attr = (tag, name) => tag.match(new RegExp(`\\s${name}="([^"]*)"`))?.[1];
const meta = (key) => {
  const tag = html.match(new RegExp(`<meta[^>]+(?:property|name)="${key}"[^>]*>`))?.[0];
  return tag && attr(tag, "content");
};
// The path of a URL on the site, as a file under web/.
const sitePath = (url) => {
  assert.ok(url.startsWith(SITE), `${url} is not on ${SITE}`);
  return url.slice(SITE.length) || "index.html";
};

test("canonical, Open Graph and sitemap agree on the address", () => {
  const canonical = attr(html.match(/<link[^>]+rel="canonical"[^>]*>/)[0], "href");
  assert.equal(canonical, SITE);
  assert.equal(meta("og:url"), SITE);
  const sitemap = readFileSync(web("sitemap.xml"), "utf8");
  assert.deepEqual([...sitemap.matchAll(/<loc>([^<]+)<\/loc>/g)].map((m) => m[1]), [SITE]);
});

test("link previews have a title, description and a 1200x630 image", () => {
  assert.ok(meta("og:title"));
  assert.ok(meta("og:description"));
  assert.equal(meta("twitter:card"), "summary_large_image");
  assert.ok(meta("og:image:alt"));
  const png = readFileSync(web(sitePath(meta("og:image"))));
  assert.equal(png.toString("latin1", 1, 4), "PNG");
  assert.equal(png.readUInt32BE(16), 1200);
  assert.equal(png.readUInt32BE(20), 630);
  assert.ok(png.length < 300_000, `og image is ${png.length} bytes`);
});

test("structured data parses and its downloads exist", () => {
  const block = html.match(/<script type="application\/ld\+json">([\s\S]*?)<\/script>/)[1];
  const data = JSON.parse(block);
  assert.equal(data["@type"], "Dataset");
  assert.equal(data.url, SITE);
  assert.ok(data.name && data.description.length >= 50);
  for (const d of data.distribution) assert.ok(existsSync(web(sitePath(d.contentUrl))), d.contentUrl);
});

test("the page has a language, landmarks and a label on every control", () => {
  assert.match(html, /<html lang="en">/);
  assert.match(html, /<main[\s>]/);
  // Every input sits inside a <label> (the page labels controls by wrapping them).
  const withoutLabels = html.replace(/<label[\s>][\s\S]*?<\/label>/g, "");
  assert.doesNotMatch(withoutLabels, /<input[\s>]/);
  for (const img of html.match(/<img[^>]*>/g) ?? []) assert.ok(attr(img, "alt") !== undefined, img);
  for (const [button, text] of html.matchAll(/<button[^>]*>([^<]*)<\/button>/g)) {
    assert.ok(text.trim() || attr(button, "aria-label"), button);
  }
});

test("missing pages get a 404 page that links home with absolute paths", () => {
  const page = readFileSync(web("404.html"), "utf8");
  assert.match(page, /<meta name="robots" content="noindex">/);
  for (const [, href] of page.matchAll(/(?:href|src)="([^"]+)"/g)) {
    assert.ok(href.startsWith("/Green-City/"), `relative link ${href} breaks on nested paths`);
  }
});

test("with JavaScript off the info panel shows only the noscript note", () => {
  const info = html.match(/<section id="info"[^>]*>([\s\S]*?)<\/section>/)[1];
  assert.equal(info.replace(/<noscript>[\s\S]*?<\/noscript>/, "").trim(), "");
  assert.match(info, /<noscript>/);
});
