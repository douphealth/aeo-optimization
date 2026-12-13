// Renders aeo/dashboard/app.js against a data.json in Node with a minimal fake DOM, for tests/test_dashboard_v4.py.
// usage: node dashboard_harness.cjs <app.js> <data.json> <now ISO> <step> [<step> ...]
//   a step is a view (a hash without "#/"), or an action on what is on screen:
//   click:<button text | #id>   check:<element id>   type:<element id>=<text>   wait:<ms>
// prints JSON: {"header": text, "nav": [visible menu items], "chip": remote chip text, "views": {view: {"title": text, "main": text}},
//   "opened": [URLs given to window.open], "panel": the side panel's text, "toast": text, "api": [/api/* requests]}.
// No network: /api/session answers as HARNESS_SESSION says ("write": signed in; "access-off": Cloudflare Access not
// configured, as the live site answers today; "pending": the check never answers; unset: no control API), and every
// other /api/* request is refused. HARNESS_MORE_MS: more.json arrives that many ms after it was asked for. The process exits once the JSON is written (a pending check or a toast timer never
// holds it open).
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
    this.listeners = {}; this._qs = {}; this.value = ""; this.checked = false; this.disabled = false;
  }
  appendChild(c) { c.parentNode = this; this.children.push(c); return c; }
  append(...k) { k.forEach((c) => this.appendChild(typeof c === "string" ? new Text_(c) : c)); }
  prepend(c) { c.parentNode = this; this.children.unshift(c); }
  replaceChildren(...k) { this.children = []; this._text = null; this.append(...k); }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  removeAttribute(k) { delete this.attrs[k]; }
  addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); }
  querySelector(sel) { if (!this._qs[sel]) { this._qs[sel] = new El("span"); this._qs[sel].parentNode = this; } return this._qs[sel]; }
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
  documentElement: new El("html"), body: new El("body"), activeElement: null, title: "",
  getElementById(id) { if (!ids[id]) { ids[id] = new El("div"); ids[id].hidden = ["panel", "run-menu", "scrim"].includes(id); } return ids[id]; },
  createElement: (t) => new El(t), createElementNS: (ns, t) => new El(t), createTextNode: (t) => new Text_(t), createDocumentFragment: () => new El("#fragment"),
  addEventListener() {}, querySelector: () => null,
};
const location = { hash: "#/" + (hashes[0] || "today"), protocol: "http:" };
const store = {};
const opened = [], apiCalls = [], files = [];
const SESSION = process.env.HARNESS_SESSION || "", MORE_MS = Number(process.env.HARNESS_MORE_MS || 0);
const jsonResp = (obj, status) => ({ ok: (status || 200) < 400, status: status || 200, headers: { get: () => "application/json" }, json: async () => obj });
Object.assign(globalThis, {
  document, location, Node: Node_,
  window: { addEventListener(type, fn) { if (type === "hashchange") globalThis.__route = fn; }, scrollTo() {}, open(url) { opened.push(String(url)); return null; } },
  localStorage: { getItem: (k) => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); }, removeItem: (k) => { delete store[k]; } },
  matchMedia: () => ({ matches: false, addEventListener() {} }),
  setInterval: () => 0,
  fetch: async (url) => {
    if (url === "data.json") { const j = JSON.parse(fs.readFileSync(dataPath, "utf8")); return { ok: true, json: async () => j }; }
    // pages.json, index.json and more.json beside data.json (a build's lazy files), when the build wrote them
    const side = require("path").join(require("path").dirname(dataPath), String(url));
    // v22 (C32.F): sites/<domain>.json too; `files` lists every lazy file asked for, in order
    if (/^(sites\/)?[a-z0-9.-]+\.json$/.test(String(url)) && fs.existsSync(side)) { files.push(String(url)); if (url === "more.json" && MORE_MS) await new Promise((r) => setTimeout(r, MORE_MS)); const j = JSON.parse(fs.readFileSync(side, "utf8")); return { ok: true, json: async () => j }; }
    if (String(url).startsWith("/api/")) {
      apiCalls.push(String(url));
      if (url === "/api/session" && SESSION === "write") return jsonResp({ write: true, user: "owner", reason: "" });
      if (url === "/api/session" && SESSION === "access-off") return jsonResp({ write: false, user: null, reason: "Cloudflare Access is not configured for remote control" });
      if (url === "/api/session" && SESSION === "pending") return new Promise(() => {});
    }
    throw new Error("no network in tests");
  },
});
new Function(fs.readFileSync(require("path").join(require("path").dirname(appPath),"growth.js"),"utf8"))();
new Function(fs.readFileSync(appPath, "utf8"))();
const tick = () => new Promise((r) => setTimeout(r, 10));
// every element under the screen's roots, depth first
function* walkAll(e) { yield e; for (const c of e.children || []) if (c instanceof El) yield* walkAll(c); for (const c of Object.values(e._qs || {})) yield* walkAll(c); }
const roots = () => [ids.main, ids["panel-body"], ids["run-btn"], ids["remote-chip"]].filter(Boolean);
function find(pred) { for (const r of roots()) for (const e of walkAll(r)) if (pred(e)) return e; return null; }
const byId = (id) => ids[id] || find((e) => e.attrs.id === id);
const fire = (el, type) => (el.listeners[type] || []).forEach((fn) => fn({ type, target: el, currentTarget: el, stopPropagation() {}, preventDefault() {} }));
(async () => {
  await tick(); await tick(); await tick();
  const lis = [];
  const walk = (e) => { if (e.tagName === "LI") { if (!e.hidden) lis.push(e.textContent); return; } (e.children || []).forEach(walk); };
  walk(ids.nav);
  const out = { header: ids.updated.textContent, nav: lis, chip: ids["remote-chip"] ? ids["remote-chip"].querySelector(".chip-text").textContent : "", views: {} };
  for (const step of hashes) {
    const m = step.match(/^(click|check|type|wait):(.*)$/s);
    if (!m) {
      location.hash = "#/" + step;
      globalThis.__route();   // app.js's hashchange handler, as the browser would call it
      await tick();   // the route may request its own lazy slice
      out.views[step] = { title: ids["view-title"].textContent, main: ids.main.textContent };
      continue;
    }
    const [, act, arg] = m;
    if (act === "wait") { await new Promise((r) => setTimeout(r, Number(arg))); continue; }
    if (act === "click") {
      const el = arg.startsWith("#") ? byId(arg.slice(1)) : find((e) => (e.listeners.click || []).length && e.textContent.trim() === arg);
      if (!el) throw new Error("nothing to click: " + arg);
      fire(el, "click");
    } else if (act === "check") {
      const el = byId(arg); if (!el) throw new Error("no element " + arg);
      el.checked = true; fire(el, "change");
    } else {
      const i = arg.indexOf("="), el = byId(arg.slice(0, i)); if (!el) throw new Error("no element " + arg);
      el.value = arg.slice(i + 1); fire(el, "input");
    }
    await tick();
  }
  Object.assign(out, { opened, api: apiCalls, files, panel: ids["panel-body"] ? ids["panel-body"].textContent : "", toast: ids.toast ? ids.toast.textContent : "" });
  process.stdout.write(JSON.stringify(out), () => process.exit(0));
})().catch((e) => { process.stderr.write(String(e && e.stack || e)); process.exit(1); });
