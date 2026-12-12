"""The dashboard's first-paint slice (engine v21, docs/engine-contracts.md C30.F).

data.json carries, for the heavy keys the today view and the menu read (FIRST_PAINT_KEYS), only the fields they read;
more.json carries the whole keys and replaces the slices when it arrives. Which fields: aeo/dashboard/first-paint.json,
a spec measured by running app.js in the dashboard harness with every read recorded (`probe`), over the today view for
the whole portfolio and for each site. Spec grammar: 1 keeps the value whole; {"[]": spec} applies to each element of
a list, and with {"[]by": "status", "[]when": {value: spec}} an element whose status has its own spec takes that one
(a closed action row is read for less than an open one); {"*": spec} keeps every key of an object and applies to
each value; otherwise only the keys listed are kept.

The app guards each slice with the same spec (app.js `guard`): a read the spec does not list, during a render, draws
the view's loading line instead of the slice; outside a render it stops with a notice. So a stale spec is never wrong,
only slower; tests/test_v21_dashboard.py checks the committed spec still covers what the today view reads.

Regenerate after changing what the today view or the menu reads:
    python -m aeo site --site-out <dist> && python -m aeo.firstpaint <dist>
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SPEC_FILE = HERE / "dashboard" / "first-paint.json"
FIRST_PAINT_KEYS = ("quality", "bloat", "links_hubs", "actions", "prepared_items", "outcomes", "intel", "refreshes", "sites", "weekly", "connections", "google")
SEP = "\u0001"
KEYS_MARK = "#keys"          # the probe saw the object's keys listed (Object.keys / entries / for-in)
JS_PROPS = {"length", "constructor", "filter", "map", "find", "findIndex", "some", "every", "reduce", "slice", "forEach",
            "includes", "indexOf", "concat", "join", "sort", "flatMap", "flat", "at", "keys", "values", "entries", "push",
            "toString", "valueOf", "hasOwnProperty", "toJSON", "then", "lastIndexOf", "reverse", "splice", "fill"}


def spec() -> dict:
    try:
        doc = json.loads(SPEC_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in doc.items() if k in FIRST_PAINT_KEYS}


def prune(value, sp):
    """`value` cut down to what `sp` lists (module docstring)."""
    if sp == 1 or not isinstance(value, (dict, list)):
        return value
    if isinstance(value, list):
        return [prune(x, element_spec(sp, x)) for x in value]
    if "*" in sp:
        return {k: prune(x, sp["*"]) for k, x in value.items()}
    return {k: prune(value[k], s) for k, s in sp.items() if k in value and k != "[]"}


def element_spec(sp: dict, x):
    by, when = sp.get("[]by"), sp.get("[]when") or {}
    if by and isinstance(x, dict) and str(x.get(by)) in when:
        return when[str(x.get(by))]
    return sp.get("[]", {})


def merge(a, b):
    if a == 1 or b == 1:
        return 1
    if not isinstance(a, dict) or not isinstance(b, dict):   # "[]by": the same field name on both sides
        return b
    out = dict(a)
    for k, v in b.items():
        out[k] = merge(out[k], v) if k in out else v
    return out


def to_spec(paths: list[list[str]], domains: set[str]) -> dict:
    """A spec from recorded read paths (segments; "[]" for an element, KEYS_MARK for a listing of keys). A site
    domain as a key becomes "*"; a node whose keys were listed keeps every key; a node read with no field read under
    it is kept whole."""
    tree: dict = {}
    for segs in paths:
        node = tree
        for s in segs:
            s = "*" if s in domains else s
            node = node.setdefault(s, {})

    def build(node: dict):
        kids = {k: v for k, v in node.items() if k not in JS_PROPS}
        listed = KEYS_MARK in kids
        kids.pop(KEYS_MARK, None)
        if not kids and not node:
            return 1                                   # read, nothing under it read: keep whole
        out = {k: build(v) for k, v in kids.items()}
        tagged = {k[3:]: out.pop(k) for k in list(out) if k.startswith("[]@")}
        if tagged:                                     # elements read by status: each status its own spec
            whole: object = out.get("[]", {})
            for v in tagged.values():
                whole = merge(whole, v) if whole != {} else v
            out.update({"[]": whole, "[]by": "status", "[]when": tagged})
        if listed:                                     # every key is needed: one spec for each value
            merged: object = {}
            for k, v in out.items():
                if k != "[]":
                    merged = merge(merged, v) if merged != {} else v
            out = {"*": merged if merged != {} else 1}
        return out
    return {k: build(v) for k, v in tree.items() if k in FIRST_PAINT_KEYS}


# ---------------------------------------------------------------- the probe (node + the dashboard harness)

RECORDER = r"""
    globalThis.__P = new Set(); globalThis.__ON = false;
    const __seen = new WeakMap();
    const __wrap = (obj, path) => {
      if (!obj || typeof obj !== "object") return obj;
      if (__seen.has(obj)) return __seen.get(obj);
      const rec = (p) => { if (globalThis.__ON) globalThis.__P.add(p.join("\u0001")); };
      const px = new Proxy(obj, {
        get(t, k) {
          if (typeof k !== "string") return t[k];
          const idx = Array.isArray(t) && /^[0-9]+$/.test(k);
          const tag = idx && path.length === 1 && t[k] && typeof t[k].status === "string" ? "[]@" + t[k].status : "[]";
          const p = path.concat([idx ? tag : k]);
          rec(p);
          return __wrap(t[k], p);
        },
        has(t, k) { if (typeof k === "string" && !(Array.isArray(t) && /^[0-9]+$/.test(k))) rec(path.concat([k])); return k in t; },
        ownKeys(t) { if (!Array.isArray(t)) rec(path.concat(["#keys"])); return Reflect.ownKeys(t); },
      });
      __seen.set(obj, px);
      return px;
    };
    for (const k of KEYS) if (DATA[k]) DATA[k] = __wrap(DATA[k], [k]);
"""


def probe(full_data: dict, harness: Path, app: Path, node: str = "node") -> list[list[str]]:
    """Read paths of the today view (portfolio and each site) and the menu, from app.js run on `full_data` (one
    data.json holding every key) in the dashboard harness."""
    src = app.read_text(encoding="utf-8")
    anchor = "    BOOTED = true;\n"
    on = "    RENDERING = true;\n"
    if src.count(anchor) != 1 or src.count(on) != 1:
        raise RuntimeError("app.js changed: the probe's anchors (BOOTED, RENDERING) are not found once")
    src = src.replace(anchor, RECORDER.replace("KEYS", json.dumps(list(FIRST_PAINT_KEYS))) + anchor)
    src = src.replace(on, on + "    globalThis.__ON = [\"command\",\"today\",\"websites\",\"review\",\"results\"].includes(view);\n")
    src = src.replace("    } finally { RENDERING = false; }\n", "    } finally { RENDERING = false; globalThis.__ON = false; }\n")
    hsrc = harness.read_text(encoding="utf-8").replace(
        "process.stdout.write(JSON.stringify(out)", "out.paths = [...globalThis.__P]; process.stdout.write(JSON.stringify(out)")
    data = dict(full_data)
    data["lazy"] = {k: v for k, v in (data.get("lazy") or {}).items() if k != "more"}
    sites = [s.get("domain") for s in data.get("sites") or [] if s.get("domain")]
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        (t / "app.js").write_text(src, encoding="utf-8")
        shutil.copyfile(app.with_name("growth.js"), t / "growth.js")
        (t / "h.cjs").write_text(hsrc, encoding="utf-8")
        (t / "data.json").write_text(json.dumps(data), encoding="utf-8")
        steps = ["command", "websites", "review", "results", "today"] + [f"today?site={d}" for d in sites] + ["today?site="]
        r = subprocess.run([node, str(t / "h.cjs"), str(t / "app.js"), str(t / "data.json"), "2026-12-12T08:00:00Z", *steps],
                           capture_output=True, text=True, encoding="utf-8", timeout=120)
        if r.returncode:
            raise RuntimeError(r.stderr[-2000:])
        return [p.split(SEP) for p in json.loads(r.stdout)["paths"]]


def full_data(dist: Path) -> dict:
    data = json.loads((dist / "data.json").read_text(encoding="utf-8"))
    more_p = dist / "more.json"
    if more_p.exists():
        more = json.loads(more_p.read_text(encoding="utf-8"))
        m = (data.get("lazy") or {}).get("more") or {}
        for k in [*(m.get("keys") or []), *(m.get("slices") or {})]:
            if k in more:
                data[k] = more[k]
    return data


def main(argv: list[str]) -> int:
    dist = Path(argv[0] if argv else "dist")
    node = shutil.which("node")
    if not node:
        print("node is not installed", file=sys.stderr)
        return 2
    data = full_data(dist)
    domains = {s.get("domain") for s in data.get("sites") or [] if s.get("domain")}
    paths = probe(data, HERE.parent / "tests" / "dashboard_harness.cjs", HERE / "dashboard" / "app.js", node)
    new = to_spec(paths, domains)
    old = spec()
    out = {k: merge(old[k], new[k]) if k in old and k in new else new.get(k, old.get(k)) for k in FIRST_PAINT_KEYS
           if k in old or k in new}
    SPEC_FILE.write_text(json.dumps(out, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(f"first-paint spec written: {SPEC_FILE} ({len(paths)} read paths)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
