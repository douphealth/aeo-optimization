// Renders aeo/dashboard/app.js against a data.json in Node with a minimal fake DOM, for tests/test_dashboard_v4.py.
// usage: node dashboard_harness.cjs <app.js> <data.json> <now ISO> <view> [<view> ...]   (a view is a hash without "#/")
// prints JSON: {"header": text, "nav": [visible menu items], "views": {view: {"title": text, "main": text}}}. No network: /api/* is refused.
"use strict";
const fs = require("fs");
const [appPath, dataPath, nowIso, ...hashes] = process.argv.slice(2);
const NOW = Date.parse(nowIso);
Date.now = () => NOW;

class Node_ { get textContent() { return ""; } }
class Text_ extends Node_ { constructor(t) { super(); this.t = String(t); } get textContent() { return this.t; } }
class El extends Node_ {
  constructor(tag) {
    super();
    this.tagName = String(tag).toUpperCase(); this.children = []; this.attrs = {}; this.style = {}; this.hidden = false; this._text = null; this.parentNode = null;
    this.classList = { add() {}, remove() {}, toggle() {}, contains: () => false };
  }
  appendChild(c) { c.parentNode = this; this.children.push(c); return c; }
  append(...k) { k.forEach((c) => this.appendChild(typeof c === "string" ? new Text_(c) : c)); }
  prepend(c) { c.parentNode = this; this.children.unshift(c); }
  replaceChildren(...k) { this.children = []; this._text = null; this.append(...k); }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  removeAttribute(k) { delete this.attrs[k]; }
  addEventListener() {}
  querySelector() { return new El("span"); }
  querySelectorAll() { return []; }
  focus() {} scrollIntoView() {} setSelectionRange() {}
  contains() { return false; }
  closest() { return null; }
  set className(v) { this.attrs.class = v; }
  get className() { return this.attrs.class || ""; }
  // block-level children are separated by " | " so a test can tell rows apart
  get textContent() { return this._text !== null ? this._text : this.children.map((c) => c.textContent).filter(Boolean).join(" | "); }
  set textContent(v) { this.children = []; this._text = String(v); }
}
const ids = {};
const document = {
  documentElement: new El("html"), activeElement: null, title: "",
  getElementById(id) { if (!ids[id]) { ids[id] = new El("div"); ids[id].hidden = ["panel", "run-menu", "scrim"].includes(id); } return ids[id]; },
  createElement: (t) => new El(t), createElementNS: (ns, t) => new El(t), createTextNode: (t) => new Text_(t),
  addEventListener() {}, querySelector: () => null,
};
const location = { hash: "#/" + (hashes[0] || "today"), protocol: "http:" };
const store = {};
Object.assign(globalThis, {
  document, location, Node: Node_,
  window: { addEventListener(type, fn) { if (type === "hashchange") globalThis.__route = fn; }, scrollTo() {} },
  localStorage: { getItem: (k) => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); }, removeItem: (k) => { delete store[k]; } },
  matchMedia: () => ({ matches: false, addEventListener() {} }),
  setInterval: () => 0,
  fetch: async (url) => {
    if (url === "data.json") { const j = JSON.parse(fs.readFileSync(dataPath, "utf8")); return { ok: true, json: async () => j }; }
    throw new Error("no network in tests");
  },
});
new Function(fs.readFileSync(appPath, "utf8"))();
setTimeout(() => {
  const lis = [];
  const walk = (e) => { if (e.tagName === "LI") { if (!e.hidden) lis.push(e.textContent); return; } (e.children || []).forEach(walk); };
  walk(ids.nav);
  const out = { header: ids.updated.textContent, nav: lis, views: {} };
  for (const h of hashes) {
    location.hash = "#/" + h;
    globalThis.__route();   // app.js's hashchange handler, as the browser would call it
    out.views[h] = { title: ids["view-title"].textContent, main: ids.main.textContent };
  }
  process.stdout.write(JSON.stringify(out));
}, 50);
