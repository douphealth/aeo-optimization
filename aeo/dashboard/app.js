/* AEO Command Center. Renders data.json (built by aeo/site.py). The only other requests go to the
   same-origin control API (/api/session, /api/decide, /api/run, /api/runs; docs/control-and-refresh.md).
   Without that API, every button shows the equivalent command and the GitHub Actions route instead.
   Data values are only ever inserted as text; refresh HTML goes through sanitize() and nothing else. */
(function () {
  "use strict";

  let DATA = null;
  const state = {
    site: "", view: "today", param: "", ownerAll: false,
    pages: { q: "", kind: "", code: "", sort: "demand", dir: -1, page: 0 },
    actions: { q: "", owner: "", source: "", auto: false, sort: "priority", dir: 1, page: 0, qsort: "impact", qdir: -1, qpage: 0 },
    opps: { sort: "impact", dir: -1, page: 0, msort: "impact", mdir: -1, mpage: 0 },
    targets: { sort: "priority", dir: 1, q: "", page: 0 },
    plan: { sort: "score", dir: -1, page: 0, isort: "date", idir: -1, ipage: 0 },
    idx: { sort: "bucket", dir: 1, page: 0, q: "", bucket: "", fsort: "est_clicks", fdir: -1, fpage: 0, bsort: "site", bdir: 1, bpage: 0, tsort: "risk", tdir: 1, tpage: 0 },
    gsc: { sort: "est_clicks", dir: -1, page: 0 },
    refresh: { filter: null },
    settings: { csort: "site", cdir: 1, cpage: 0 },
    auto: { sort: "date", dir: -1, page: 0, hsort: "name", hdir: -1, hpage: 0 },
    decisions: { sort: "applied", dir: -1, page: 0 },
    google: { sort: "start", dir: -1, page: 0 },
    quality: {},   // one table state per site: {sort, dir, page}
    ai: { sort: "sessions", dir: -1, page: 0, ssort: "sessions", sdir: -1, spage: 0, osort: "sessions", odir: -1, opage: 0 },
    intel: { sort: "revenue_score", dir: -1, page: 0, rsort: "site", rdir: 1, rpage: 0, csort: "site", cdir: 1, cpage: 0, fsort: "site", fdir: 1, fpage: 0, osort: "site", odir: 1, opage: 0 },
    bloat: { sort: "count", dir: -1, page: 0, hsort: "pagerank", hdir: -1, hpage: 0 },
    vault: { sort: "clicks", dir: -1, page: 0 },
    outcomes: { sort: "site", dir: 1, page: 0, psort: "updated", pdir: -1, ppage: 0 },
  };
  // Google's own pages, cited wherever the dashboard states one of its rules
  const G = {
    stay: "https://developers.google.com/search/docs/ranking/stay-informed",
    core: "https://developers.google.com/search/docs/appearance/core-updates",
    genai: "https://developers.google.com/search/docs/fundamentals/using-gen-ai-content",
    helpful: "https://developers.google.com/search/docs/fundamentals/creating-helpful-content",
    reviews: "https://developers.google.com/search/docs/specialty/ecommerce/write-high-quality-reviews",
    attribution: "https://developers.google.com/search/docs/fundamentals/gen-ai-attribution-factuality",
  };
  const NOTE_MAX = 4000;   // the control API's limit for a decision note (C3)
  const main = document.getElementById("main");
  const FIXES = ["faq_schema", "internal_links", "meta_trim", "internal_redirect", "internal_404", "duplicate_draft", "answer_box", "refresh", "prune_noindex"];
  FIXES.push("consolidate");
  const FIX_LABEL = { faq_schema: "FAQ schema", internal_links: "Internal links", meta_trim: "Trim long descriptions", internal_redirect: "Fix redirecting links", internal_404: "Fix links to 404s", duplicate_draft: "Draft duplicate copies", answer_box: "Answer boxes", refresh: "Auto-publish refreshes", prune_noindex: "Noindex pages with no traffic" };
  FIXES.push("content_tier_a");
  FIX_LABEL.content_tier_a = "No-new-fact content edits (Tier A)";
  FIXES.push("demand_draft"); FIX_LABEL.demand_draft = "Draft pages from search demand (drafts only)";
  FIX_LABEL.consolidate = "Merge overlapping posts";
  FIXES.push("seo_title"); FIX_LABEL.seo_title = "SEO titles from the page's words";
  FIXES.push("seo_description"); FIX_LABEL.seo_description = "Meta descriptions from the page's sentences";
  const STEP = {
    control: "Apply your decisions", pull: "Search data pull", doctor: "Data freshness check", crawl: "Crawler check + page audit",
    answers: "AI answers", alert: "Lost-citation alert", "answer-intel": "AI share of voice + answer accuracy", "bing-submit": "Bing URL submission", fix: "WordPress fixes", standup: "Daily standup",
    reddit: "Reddit threads", gsc: "Search Console analysis", opportunities: "SEO opportunities", indexation: "Indexation", bing: "Bing index check",
    triage: "URL triage", links: "Internal-link plan", monetize: "Monetization", plan: "90-day plan", impact: "Impact", weekly: "Weekly report draft",
    refresh: "Content refreshes", hunt: "Citation hunt", answerability: "Answerability pass", panel: "Question panel refresh",
    compare: "Comparison monitor", entity: "Entity audit", generate: "llms.txt + schema", "publish-index": "Publish-to-index check",
    execute: "Research, prepare & validate", prune: "Prune noindex", consolidate: "Consolidate overlapping posts",
    "seo-auto": "Automatic SEO titles & descriptions", demand: "Demand briefs & drafts",
    coord: "Sibling-engine coordination", revenue: "Revenue attribution", geo: "AI visibility & GEO",
  };
  const RUNS = [
    { command: "autopilot", label: "Autopilot", desc: "Everything the schedule says is due now, in order" },
    { command: "crawl", label: "Crawl", desc: "Crawler check and page audit" },
    { command: "pull", label: "Search data pull", desc: "Google Search Console, Bing and GA4 data" },
    { command: "gsc", label: "Search Console analysis", desc: "CTR gaps, page-1 pushes, declining pages" },
    { command: "refresh", label: "Content refreshes", desc: "Check open refreshes, publish the approved ones", local: "refresh --apply" },
  ];

  /* ---------------- DOM helpers ---------------- */
  function h(tag, props, ...kids) {
    const el = document.createElement(tag);
    if (props) {
      for (const [k, v] of Object.entries(props)) {
        if (v === null || v === undefined || v === false) continue;
        if (k === "class") el.className = v;
        else if (k === "text") el.textContent = v;
        else if (k === "css") Object.assign(el.style, v);   // CSSOM, allowed by the CSP (no style attributes)
        else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), (e) => whenLoaded(() => v(e)));
        else el.setAttribute(k, v === true ? "" : String(v));
      }
    }
    for (const kid of kids.flat(Infinity)) {
      if (kid === null || kid === undefined || kid === false) continue;
      el.appendChild(kid instanceof Node ? kid : document.createTextNode(String(kid)));
    }
    return el;
  }
  // replaceChildren does not flatten arrays or skip nulls; this does, like h()
  function fill(el, ...kids) {
    el.replaceChildren(...kids.flat(Infinity).filter((k) => k !== null && k !== undefined && k !== false));
    return el;
  }
  const SVGNS = "http://www.w3.org/2000/svg";
  function sv(tag, attrs, ...kids) {
    const el = document.createElementNS(SVGNS, tag);
    for (const [k, v] of Object.entries(attrs || {})) if (v !== null && v !== undefined) el.setAttribute(k, String(v));
    kids.flat().forEach((k) => k && el.appendChild(k));
    return el;
  }
  const ICONS = {
    home: "M3 11l9-7 9 7v9a1 1 0 0 1-1 1h-5v-6h-6v6H4a1 1 0 0 1-1-1z",
    inbox: "M3 13h5l1.5 3h5l1.5-3h5M5.5 5h13l2.5 8v6a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1v-6z",
    edit: "M4 20h4L19 9l-4-4L4 16zM14 6l4 4",
    trend: "M3 17l6-6 4 4 8-8M15 7h6v6",
    check: "M4 12.5l5 5L20 6.5",
    layers: "M12 3l9 5-9 5-9-5zM3 13l9 5 9-5",
    search: "M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14zM20 20l-4-4",
    spark: "M12 3l2 6 6 2-6 2-2 6-2-6-6-2 6-2z",
    link: "M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1",
    users: "M16 20v-1a4 4 0 0 0-4-4H7a4 4 0 0 0-4 4v1M9.5 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM21 20v-1a4 4 0 0 0-3-3.9M15.5 3.1a4 4 0 0 1 0 7.8",
    bot: "M5 9h14v10H5zM12 5v4M9 14h.01M15 14h.01M2 13v2M22 13v2",
    file: "M6 3h8l4 4v14H6zM14 3v4h4M9 12h6M9 16h6",
    coin: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM15 9.5c-.5-1-1.6-1.5-3-1.5-1.7 0-3 .8-3 2s1.3 1.7 3 2 3 .8 3 2-1.3 2-3 2c-1.4 0-2.5-.5-3-1.5M12 6.5V8M12 16v1.5",
    clock: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM12 7v5l3 2",
    doc: "M5 4h14v16H5zM9 8h6M9 12h6M9 16h4",
    gear: "M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M4.9 19.1L7 17M17 7l2.1-2.1",
    menu: "M4 6h16M4 12h16M4 18h16",
    play: "M7 4.5l12 7.5-12 7.5z",
    moon: "M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5z",
    sun: "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM12 2v2M12 20v2M2 12h2M20 12h2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4",
    x: "M6 6l12 12M18 6L6 18",
    copy: "M9 9h11v11H9zM5 15V4h11",
    external: "M14 4h6v6M20 4l-9 9M18 14v6H4V6h6",
    arrow: "M5 12h14M13 6l6 6-6 6",
    back: "M19 12H5M11 6l-6 6 6 6",
    alert: "M12 3l10 18H2zM12 10v4M12 17h.01",
    key: "M8 11a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM10.8 12.2L20 3M16.5 6.5l2.5 2.5M14.5 8.5l2 2",
    pause: "M9 5v14M15 5v14",
    globe: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM3 12h18M12 3c2.5 2.5 3.5 5.5 3.5 9s-1 6.5-3.5 9c-2.5-2.5-3.5-5.5-3.5-9s1-6.5 3.5-9z",
    mail: "M3 6h18v12H3zM3 7l9 6 9-6",
    shield: "M12 3l8 3v6c0 4.5-3.4 8.3-8 9-4.6-.7-8-4.5-8-9V6zM8.5 12l2.5 2.5 4.5-5",
    unlock: "M6 11h12v10H6zM9 11V7a3 3 0 0 1 5.8-1",
    pulse: "M3 12h4l3-7 4 14 3-7h4",
    merge: "M6 4v10a6 6 0 0 0 6 6h6M18 4v6a6 6 0 0 1-6 6M15 17l3 3-3 3",
    vault: "M4 5h16v14H4zM8 12a4 4 0 1 0 8 0 4 4 0 0 0-8 0zM12 10v4M10 12h4",
  };
  function icon(name, cls) {
    return sv("svg", { viewBox: "0 0 24 24", class: "icon" + (cls ? " " + cls : ""), "aria-hidden": "true", focusable: "false" }, sv("path", { d: ICONS[name] || "" }));
  }
  const safeHref = (u, base) => {
    if (typeof u !== "string" || !u.trim()) return null;
    try {
      const url = new URL(u.trim(), base || undefined);
      return url.protocol === "https:" || url.protocol === "http:" ? url.href : null;
    } catch (e) { return null; }
  };
  function link(u, label, cls) {
    if (typeof u === "string" && u.startsWith("#/")) return h("a", { href: u, class: cls }, label || u);
    const href = safeHref(u);
    if (!href) return h("span", { class: cls }, label || u || "");
    return h("a", { href, target: "_blank", rel: "noopener noreferrer", class: cls }, label || u);
  }

  /* ---------------- the refresh HTML sanitizer ---------------- */
  // Parse inertly, then rebuild from scratch: only these tags survive, only a[href] (http/https) keeps an
  // attribute. Elements that carry code or embedded content are dropped with everything inside them;
  // any other element is unwrapped (its text stays). Nothing is ever assigned through innerHTML.
  const KEEP = new Set(["P", "H2", "H3", "H4", "UL", "OL", "LI", "STRONG", "EM", "A", "TABLE", "THEAD", "TBODY", "TR", "TH", "TD", "BR"]);
  const DROP = new Set(["SCRIPT", "STYLE", "TEMPLATE", "IFRAME", "FRAME", "FRAMESET", "OBJECT", "EMBED", "APPLET", "NOSCRIPT", "SVG", "MATH",
    "TEXTAREA", "SELECT", "OPTION", "BUTTON", "FORM", "INPUT", "HEAD", "TITLE", "LINK", "META", "BASE", "IMG", "PICTURE", "SOURCE",
    "VIDEO", "AUDIO", "TRACK", "CANVAS", "MAP", "AREA", "PORTAL", "DIALOG"]);
  function sanitize(html, base) {
    const frag = document.createDocumentFragment();
    let doc;
    try { doc = new DOMParser().parseFromString(String(html || ""), "text/html"); } catch (e) { frag.appendChild(document.createTextNode(String(html || ""))); return frag; }
    (function walk(src, dst, depth) {
      if (!src || depth > 32) return;
      for (const node of Array.from(src.childNodes)) {
        if (node.nodeType === 3) { dst.appendChild(document.createTextNode(node.nodeValue)); continue; }
        if (node.nodeType !== 1) continue;
        const tag = String(node.tagName).toUpperCase();
        if (DROP.has(tag)) continue;
        if (!KEEP.has(tag)) { walk(node, dst, depth + 1); continue; }
        if (tag === "A") {
          const href = safeHref(node.getAttribute("href"), base);
          if (!href) { walk(node, dst, depth + 1); continue; }
          const a = document.createElement("a");
          a.href = href; a.target = "_blank"; a.rel = "noopener noreferrer nofollow";
          walk(node, a, depth + 1);
          dst.appendChild(a);
          continue;
        }
        const el = document.createElement(tag.toLowerCase());
        walk(node, el, depth + 1);
        dst.appendChild(el);
      }
    })(doc.body, frag, 0);
    return frag;
  }
  function rendered(text, base, cls) {
    const box = h("div", { class: "rendered" + (cls ? " " + cls : "") });
    if (/<[a-z!/]/i.test(String(text || ""))) box.appendChild(sanitize(text, base));
    else box.appendChild(h("p", null, String(text || "")));
    return box;
  }

  /* ---------------- formatting ---------------- */
  const isNum = (v) => typeof v === "number" && isFinite(v);
  const num = (v) => (v === null || v === undefined || v === "" || isNaN(v) ? "—" : Number(v).toLocaleString("en-US", { maximumFractionDigits: 1 }));
  const pct = (r) => (r === null || r === undefined || r === "" || isNaN(r) ? "—" : Math.round(r * 100) + "%");
  function change(cur, prior) {
    if (!isNum(cur) || !isNum(prior)) return null;
    if (prior === 0) return null;
    return (cur - prior) / prior;
  }
  function signed(r) {
    if (r === null || r === undefined) return "—";
    const v = Math.round(r * 100);
    return (v > 0 ? "+" : v < 0 ? "−" : "±") + Math.abs(v) + "%";
  }
  const short = (u) => String(u || "").replace(/^https?:\/\/(www\.)?/, "").replace(/\/$/, "");
  const pagePath = (u) => { try { const p = new URL(u).pathname; return p === "/" ? "/ (home)" : p; } catch (e) { return String(u || ""); } };
  const cap = (s) => String(s || "").charAt(0).toUpperCase() + String(s || "").slice(1);
  const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  function fmtDay(d) {
    const m = String(d || "").match(/^(\d{4})-(\d{2})-(\d{2})/);
    return m ? `${MON[+m[2] - 1]} ${+m[3]}` : (d ? String(d) : "—");
  }
  const tz = () => (DATA && DATA.timezone) || "UTC";
  const city = () => tz().split("/").pop().replace(/_/g, " ");
  function fmtWhen(iso) {
    const t = Date.parse(iso);
    if (isNaN(t)) return String(iso || "—");
    try {
      return new Intl.DateTimeFormat("en-GB", { timeZone: tz(), weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }).format(new Date(t));
    } catch (e) { return new Date(t).toUTCString(); }
  }
  function rel(iso) {
    const t = Date.parse(iso);
    if (isNaN(t)) return "";
    const diff = (t - Date.now()) / 1000, abs = Math.abs(diff);
    const rtf = new Intl.RelativeTimeFormat("en", { numeric: "auto" });
    if (abs < 60) return "just now";
    if (abs < 3600) return rtf.format(Math.round(diff / 60), "minute");
    if (abs < 86400) return rtf.format(Math.round(diff / 3600), "hour");
    return rtf.format(Math.round(diff / 86400), "day");
  }
  function daysBefore(day, n) {
    const t = Date.parse(String(day) + "T00:00:00Z");
    return isNaN(t) ? "" : new Date(t - n * 864e5).toISOString().slice(0, 10);
  }
  function badge(text, tone) { return h("span", { class: "badge b-" + (tone || "muted") }, text); }
  function scoreBadge(s) {
    if (s === null || s === undefined) return badge("—", "muted");
    const tone = s >= 80 ? "good" : s >= 55 ? "warn" : "bad";
    return h("span", { class: "badge score b-" + tone, title: "AEO score " + s + "/100" }, String(Math.round(s)));
  }
  function empty(msg, cmd) { return h("div", { class: "empty" }, msg, cmd ? [" Run ", h("code", null, cmd), "."] : null); }
  function block(o, ...body) {
    return h("section", { class: "section " + (o.cls || ""), id: o.id || null, "aria-labelledby": o.id ? o.id + "-h" : null },
      o.title ? h("div", { class: "section-head" }, h("div", null, h("h2", { id: o.id ? o.id + "-h" : null }, o.title), o.sub ? h("p", null, o.sub) : null),
        o.actions ? h("div", { class: "head-actions" }, o.actions) : null) : null, body);
  }
  const section = (title, sub, ...body) => block({ title, sub }, ...body);
  const card = (...kids) => h("div", { class: "card" }, kids);
  function kv(k, v) { return [h("dt", null, k), h("dd", null, v === null || v === undefined || v === "" ? "—" : v)]; }
  const line = (k, v) => h("div", { class: "line" }, h("span", null, k), h("span", null, v));
  const bySite = (rows) => (state.site ? rows.filter((r) => r.site === state.site) : rows);
  const siteRow = (d) => DATA.sites.find((s) => s.domain === d);
  const siteName = (d) => ((siteRow(d) || {}).name || d);
  function bar(rate) {
    const v = rate === null || rate === undefined ? 0 : Math.max(0, Math.min(1, rate));
    return h("div", { class: "bar", role: "img", "aria-label": pct(rate) }, h("span", { css: { width: (v * 100).toFixed(1) + "%" } }));
  }
  function announce(text) {
    const t = document.getElementById("toast");
    t.textContent = text;
    t.classList.add("show");
    clearTimeout(announce.timer);
    announce.timer = setTimeout(() => t.classList.remove("show"), 2600);
  }
  async function copyText(text, btn) {
    let ok = false;
    try { await navigator.clipboard.writeText(text); ok = true; } catch (e) {
      const ta = h("textarea", { class: "sr", readonly: true, "aria-hidden": "true" });
      ta.value = text;
      document.body.appendChild(ta);
      ta.select();
      try { ok = document.execCommand("copy"); } catch (e2) { ok = false; }
      ta.remove();
    }
    announce(ok ? "Copied to the clipboard" : "Copy failed: select the text and press Ctrl+C");
    if (btn && ok) {
      const old = btn.lastChild.textContent;
      btn.lastChild.textContent = "Copied";
      setTimeout(() => { btn.lastChild.textContent = old; }, 1600);
    }
  }
  function copyBtn(text, label) {
    const b = h("button", { type: "button", class: "btn small", "aria-label": label || "Copy" }, icon("copy"), h("span", null, "Copy"));
    b.addEventListener("click", () => copyText(text, b));
    return b;
  }
  function codeBlock(text, label) { return h("div", { class: "code" }, h("code", null, text), copyBtn(text, label || "Copy command")); }
  const repo = () => (DATA && DATA.repository) || "";
  const actionsUrl = () => (DATA.schedule && DATA.schedule.url) || (repo() ? `https://github.com/${repo()}/actions/workflows/aeo-autopilot.yml` : "");
  const docUrl = (anchor) => (repo() ? `https://github.com/${repo()}/blob/main/docs/control-and-refresh.md#${anchor || "remote-control-cloudflare-pages-functions-functionsapi"}` : "");

  /* ---------------- the GitHub route (no control API session) ----------------
     Without a signed-in control API session, a decision button opens a new GitHub issue in a new tab with the command
     the comment parser reads (aeo/comment_control.py) already in its body; .github/workflows/aeo-comment-control.yml
     records it for the repository owner only, replies once and closes the issue when the decision was saved. "Run now" opens the autopilot
     workflow's page, where GitHub shows "Run workflow". Nothing is sent from this page itself. */
  const ghRepo = () => (/^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/.test(repo()) ? repo() : "");
  // only once the session check has answered: until then a signed-in owner's click must not leave for GitHub
  const viaGitHub = () => remote.checked && !remote.write && !!ghRepo();
  const workflowUrl = () => (ghRepo() ? `https://github.com/${ghRepo()}/actions/workflows/aeo-autopilot.yml` : "");
  const inboxUrl = () => (ghRepo() ? `https://github.com/${ghRepo()}/issues?q=is%3Aissue%20is%3Aopen%20label%3Aaeo-inbox` : "");
  // kind|decision → the comment command (aeo/comment_control.py SIMPLE); a refresh approval is built by approveBody
  const ISSUE_CMD = { "refresh|reject": "reject", "action|done": "done", "action|dismiss": "dismiss", "site|pause": "pause", "site|resume": "resume",
    "fix|enable": "enable", "fix|disable": "disable", "panel|approve": "approve-panel", "weekly|approve": "approve-weekly" };
  const ISSUE_URL_MAX = 7500;   // GitHub refuses much longer new-issue addresses; a longer approval takes the workflow route
  function issueUrl(title, body) {
    if (!ghRepo() || !body) return null;
    const t = String(title || "AEO decision").replace(/@/g, "").replace(/\s+/g, " ").trim().slice(0, 120);   // never an @-mention
    const u = `https://github.com/${ghRepo()}/issues/new?title=${encodeURIComponent(t)}&body=${encodeURIComponent(body)}`;
    return u.length <= ISSUE_URL_MAX ? u : null;
  }
  function decisionBody(d) {
    const c = ISSUE_CMD[d.kind + "|" + d.decision], t = String(d.target || "");
    return c && /^[^\s@]+$/.test(t) ? `/${c} ${t}` : null;
  }
  // a line of owner text the parser would take for something else: a command, an `eN:`/`waive:` line or a fact check
  const parserLine = (l) => /^\/[a-z-]+(\s+\S+)?\s*$/i.test(l) || /^e\d+\s*:/i.test(l) || /^waive\s*:/i.test(l) ||
    ["factchecked", "ifactcheckedthis"].includes(l.toLowerCase().replace(/[^a-z]/g, ""));
  // the refresh approval as an issue body, or null when its text cannot travel that way unchanged
  function approveBody(id, note) {
    if (!/^[^\s@]+$/.test(id) || !note.fact_checked) return null;
    const out = [`/approve ${id}`, "fact-checked"];
    const field = (key, text) => {
      // Python's splitlines() also breaks lines at these, where this page would see one line: never sent that way
      if (/[\r\x0b\x0c\x1c-\x1f\x85\u2028\u2029]/.test(String(text))) return false;
      const lines = String(text).split(/\r?\n/).map((l) => l.trim());
      // a line the parser would misread, or an @-mention the new issue would send: the workflow route instead
      if (lines.some((l) => l && parserLine(l)) || /(^|[^\w`])@[A-Za-z0-9]/.test(String(text))) return false;
      out.push(`${key}: ${lines.join("\n")}`.replace(/\n{3,}/g, "\n\n"));
      return true;
    };
    for (const [k, v] of Object.entries(note.evidence || {})) if (!/^e\d+$/.test(k) || !field(k, v)) return null;
    if (note.waived && !field("waive", note.waived)) return null;
    return out.join("\n");
  }
  function openTab(url) {
    window.open(url, "_blank", "noopener,noreferrer");
  }

  /* ---------------- charts ---------------- */
  function series(daily) {
    if (!daily || !daily.start || !Array.isArray(daily.clicks)) return [];
    const t0 = Date.parse(daily.start + "T00:00:00Z");
    return daily.clicks.map((v, i) => [new Date(t0 + i * 864e5).toISOString().slice(0, 10), v]);
  }
  function sumSeries(list) {
    const m = new Map();
    for (const s of list) for (const [d, v] of s) if (v !== null && v !== undefined) m.set(d, (m.get(d) || 0) + v);
    return [...m.entries()].sort((a, b) => (a[0] < b[0] ? -1 : 1));
  }
  // list: [{name, cls ("s1"|"s2"), points: [[date, value|null]]}]
  function chart(list, opts) {
    opts = opts || {};
    list = list.filter((s) => s.points && s.points.some((p) => p[1] !== null && p[1] !== undefined));
    const dates = [...new Set(list.flatMap((s) => s.points.map((p) => p[0])))].sort();
    if (dates.length < 2) return opts.emptyText ? h("p", { class: "note" }, opts.emptyText) : null;
    const W = 600, H = opts.height || 60, pad = 3;
    const max = Math.max(1, ...list.flatMap((s) => s.points.map((p) => p[1] || 0)));
    const ix = new Map(dates.map((d, i) => [d, i]));
    const x = (i) => (i / (dates.length - 1)) * W;
    const y = (v) => pad + (1 - v / max) * (H - 2 * pad);
    const svg = sv("svg", { viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: "none", class: "chart", role: "img", "aria-label": opts.label || "" });
    // shaded date ranges (Google update windows), clipped to the chart's dates; drawn under the lines
    const last = dates[dates.length - 1];
    const bands = (opts.bands || []).map((b) => {
      const i0 = dates.findIndex((d) => d >= b.start);
      let i1 = -1;
      dates.forEach((d, i) => { if (d <= (b.end || last)) i1 = i; });
      return i0 < 0 || i1 < i0 ? null : Object.assign({ i0, i1 }, b);
    }).filter(Boolean);
    for (const b of bands) {
      svg.appendChild(sv("rect", { x: x(b.i0).toFixed(1), y: 0, width: Math.max(3, x(b.i1) - x(b.i0)).toFixed(1), height: H, class: "band " + (b.cls || "") },
        sv("title", null, document.createTextNode(b.label || ""))));
    }
    if (opts.grid) for (const f of [0, 0.5, 1]) svg.appendChild(sv("line", { x1: 0, x2: W, y1: y(max * f), y2: y(max * f), class: "grid", "vector-effect": "non-scaling-stroke" }));
    list.forEach((s, k) => {
      let d = "", pen = false, first = null, last = null;
      for (const [day, v] of s.points) {
        if (v === null || v === undefined) { pen = false; continue; }
        const px = x(ix.get(day)).toFixed(1), py = y(v).toFixed(1);
        d += (pen ? "L" : "M") + px + " " + py;
        pen = true;
        if (first === null) first = px;
        last = px;
      }
      if (k === 0 && opts.area && first !== null) {
        const area = d.replace(/M/g, "L").replace(/^L/, "M") + `L${last} ${H}L${first} ${H}Z`;
        svg.appendChild(sv("path", { d: area, class: "area " + s.cls }));
      }
      svg.appendChild(sv("path", { d, class: "line " + s.cls, "vector-effect": "non-scaling-stroke" }));
    });
    svg.bands = bands;   // the windows actually drawn: bandNote names these and nothing else
    if (!opts.interactive) return svg;
    // larger chart: axis labels, a hover / arrow-key read-out
    const box = h("div", { class: "chart-box", tabindex: "0", "aria-label": (opts.label || "") + ". Use the arrow keys to read daily values." });
    box.bands = bands;
    const guide = h("div", { class: "guide", hidden: true });
    const tip = h("div", { class: "tip", hidden: true });
    box.append(h("span", { class: "y-max", "aria-hidden": "true" }, num(max)), svg, guide, tip,
      h("div", { class: "axis", "aria-hidden": "true" }, h("span", null, fmtDay(dates[0])), h("span", null, fmtDay(dates[dates.length - 1]))));
    const lookup = list.map((s) => new Map(s.points));
    let cur = -1;
    const show = (i) => {
      cur = Math.max(0, Math.min(dates.length - 1, i));
      const w = svg.getBoundingClientRect().width || 1;
      const px = (cur / (dates.length - 1)) * w;
      guide.hidden = false; tip.hidden = false;
      guide.style.left = px + "px";
      fill(tip, h("strong", null, fmtDay(dates[cur])), list.map((s, k) => {
        const v = lookup[k].get(dates[cur]);
        return h("span", null, h("i", { class: "swatch " + (s.cls === "s1" ? "g" : "b"), "aria-hidden": "true" }), `${s.name}: ${v === null || v === undefined ? "no data" : num(v)}`);
      }), bands.filter((b) => cur >= b.i0 && cur <= b.i1).map((b) => h("span", { class: "tip-band" }, "During " + b.label)));
      const tw = tip.offsetWidth;
      tip.style.left = Math.max(0, Math.min(w - tw, px + 10 > w - tw ? px - tw - 10 : px + 10)) + "px";
    };
    const hide = () => { guide.hidden = true; tip.hidden = true; };
    box.addEventListener("pointermove", (e) => { const r = svg.getBoundingClientRect(); show(Math.round(((e.clientX - r.left) / r.width) * (dates.length - 1))); });
    box.addEventListener("pointerleave", hide);
    box.addEventListener("blur", hide);
    box.addEventListener("keydown", (e) => {
      if (e.key === "ArrowRight" || e.key === "ArrowLeft") { e.preventDefault(); show((cur < 0 ? dates.length - 1 : cur) + (e.key === "ArrowRight" ? 1 : -1)); }
      else if (e.key === "Home") { e.preventDefault(); show(0); } else if (e.key === "End") { e.preventDefault(); show(dates.length - 1); }
      else if (e.key === "Escape") hide();
    });
    return box;
  }
  function legend(items) {
    return h("div", { class: "legend" }, items.map(([cls, text]) => h("span", null, h("i", { class: "swatch " + cls, "aria-hidden": "true" }), text)));
  }
  // core and spam update windows (C1) as chart bands; a window still rolling out runs to the data's last day
  function updateBands() {
    return ((DATA.google || {}).updates || []).filter((u) => (u.kind === "core" || u.kind === "spam") && u.start && u.state !== "preannounced")
      .map((u) => ({ start: String(u.start).slice(0, 10), end: u.end ? String(u.end).slice(0, 10) : DATA.today, cls: u.kind,
        label: `${u.name} (${fmtDay(u.start)}–${u.end ? fmtDay(u.end) : "still rolling out"})` }));
  }
  // drawn: the bands chart() shaded (its element's .bands), never the update list itself: a window that starts
  // after the last day of search data (Search Console lags 2-3 days) is not on the chart, so it is not named
  function bandNote(drawn, first) {
    const shown = (drawn || []).filter((b) => !first || b.end >= first);
    if (!shown.length) return null;
    return h("p", { class: "note" }, h("i", { class: "swatch band-swatch", "aria-hidden": "true" }), " Shaded: ", shown.map((b) => b.label).join("; "),
      ". A change inside a shaded window coincides with a Google update; that alone does not show the update caused it.");
  }

  /* ---------------- lazy files: pages.json and index.json load when their view opens ---------------- */
  let TYPES = {};   // issue_types from data.json: {code: {category, points, message, fix, owner, auto}}
  // v18 (C27.D): set when data.json is the public summary and the private detail came through /api/detail
  let DETAIL = false;
  const LAZY = { pages: { file: "pages.json", state: "idle", err: "", then: null }, index: { file: "index.json", state: "idle", err: "", then: null },
    more: { file: "more.json", state: "idle", err: "", then: null } };
  // the keys every build normalizes (arrays, objects); v21 (C30.F): those in more.json are normalized when it arrives
  const ARRAY_KEYS = ["sites", "pages", "actions", "queue", "alerts", "opportunities", "monetize_items", "targets", "reports", "runlog", "gsc_items", "index_pages", "plan_top", "impact_rows", "refreshes", "run_history", "engines", "unlock", "prepared_items"];
  const OBJECT_KEYS = ["answers", "monetize", "comparison", "entity", "portfolio", "gsc", "indexation", "plans", "impact", "bing", "triage", "connections", "activity", "weekly", "schedule", "google", "quality", "issue_types", "lazy", "bloat", "links_hubs", "evidence_vault", "autonomy_stats", "outcomes", "helper_status", "writes"];
  let MORE_TOUCHED = false;   // a key from more.json was read before the file arrived (render shows its loading note)
  let RENDERING = false, BOOTED = false;
  // a read of data only more.json holds: in a render the view shows its loading line instead (never drawn from the
  // first-paint slice); after boot, outside a render (a button, a panel), it stops the handler instead of acting on
  // part of a row: whenLoaded() runs it again when the file is in
  const NOT_LOADED = new Error("more.json is not loaded yet");
  function miss() {
    MORE_TOUCHED = true;
    if (!moreReady(true) && BOOTED && !RENDERING) throw NOT_LOADED;
  }
  // v22 (C32.F): more.json's per-site keys come in dist/sites/<domain>.json. A view with a site chosen needs that
  // site's file; any other view needs every site's. A split key reads as the rows of the sites loaded, in the whole
  // key's order, and only once every site of the view's scope is in (never a partial portfolio).
  const SITE_FILES = {};      // domain -> {file, state, err}
  const splitInfo = () => (DATA && DATA.lazy && DATA.lazy.more) || {};
  const splitKeys = () => (Array.isArray(splitInfo().split) ? splitInfo().split : []);
  function scopeSites() {
    const all = Object.keys(splitInfo().sites || {});
    return state.site && all.includes(state.site) ? [state.site] : all;
  }
  // true once more.json and the scope's site files are in; with `load`, starts what is missing
  function moreReady(load) {
    if (!(load ? need("more") : LAZY.more.state === "ready")) return false;
    let ready = true;
    for (const d of scopeSites()) {
      const F = SITE_FILES[d] || (SITE_FILES[d] = { file: (DETAIL ? "api/detail?file=" : "") + splitInfo().sites[d], state: "idle", err: "" });
      if (F.state === "ready") continue;
      ready = false;
      if (load && F.state === "idle") loadSite(d, F);
    }
    return ready;
  }
  // more.json's state as one file: the first site file that failed, else loading until the scope is in
  function moreState() {
    if (LAZY.more.state !== "ready") return LAZY.more;
    const bad = scopeSites().map((d) => SITE_FILES[d]).find((F) => F && F.state === "error");
    return bad || { file: "the site data", state: moreReady(false) ? "ready" : "loading", err: "" };
  }
  function loadSite(d, F) {
    F.state = "loading";
    fetch(F.file, { cache: "no-cache" }).then((r) => { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); }).then((doc) => {
      if (doc && doc.generated && DATA.generated && doc.generated !== DATA.generated) {
        throw new Error(`${F.file} is from another build (${doc.generated}, this page ${DATA.generated}): reload the page`);
      }
      SITE_DOCS[d] = doc || {};
      MERGED.clear();
      F.state = "ready";
    }).catch((e) => { F.state = "error"; F.err = e.message; }).then(() => {
      render(true);
      if (moreReady(false) || F.state === "error") { const fn = LAZY.more.then; LAZY.more.then = null; if (fn) fn(); }
    });
  }
  const SITE_DOCS = {}, MERGED = new Map();
  let SPLIT = {};             // more.json's "split": {key: {type, n, rest, order}}
  // the whole key over the scope's sites, in the whole key's order (cached: a row read twice is the same row)
  function merged(k) {
    const sites = scopeSites(), id = k + "|" + sites.join(",");
    if (MERGED.has(id)) return MERGED.get(id);
    const m = SPLIT[k] || {};
    let v;
    if (m.type === "list") {
      const out = new Array(m.n);
      const put = (part) => { if (part && Array.isArray(part.i)) part.i.forEach((i, j) => { out[i] = part.rows[j]; }); };
      put(m.rest);
      for (const d of sites) put((SITE_DOCS[d] || {})[k]);
      v = out.filter((x) => x !== undefined);
      if (k === "queue") v = v.map((q) => expandIssue(q));
    } else {
      v = {};
      const rest = m.rest || {};
      for (const key of m.order || []) {
        if (Object.hasOwn(rest, key)) v[key] = rest[key];
        else if (sites.includes(key) && SITE_DOCS[key] && SITE_DOCS[key][k]) v[key] = SITE_DOCS[key][k].v;
      }
    }
    MERGED.set(id, v);
    return v;
  }
  // C31.F: an event handler built by h(). One that needs more.json before it is in waits for it, then acts (the last one
  // asked for; leaving the view drops it), or says why the file did not load.
  const loadError = (L) => `Could not load the rest of the data (${L.err})` + (/reload the page/.test(L.err) ? "" : ": reload the page");
  function whenLoaded(act) {
    try { return act(); } catch (e) {
      if (e !== NOT_LOADED) throw e;
      const L = moreState();
      if (L.state === "error") { announce(loadError(L)); return undefined; }
      announce("Loading the rest of the data. This opens as soon as it is in");
      LAZY.more.then = () => (moreState().state === "error" ? announce(loadError(moreState())) : whenLoaded(act));
      return undefined;
    }
  }
  // v21 (C30.F): the first-paint slice of a key (aeo/site.py FIRST_PAINT): reads the spec lists pass through; any other
  // field, or listing the keys of an object whose keys were cut, is a miss(). "[]": each element; "*": every key kept.
  const PASS = new Set(["toJSON", "then", "constructor", "hasOwnProperty", "valueOf", "toString"]);
  const GUARDS = new WeakMap();   // one proxy per object, so a row read twice is the same row
  // `at`: the object's path in DATA. A button drawn from the slice keeps its row: once more.json is in, what the slice
  // lacks is read from the whole row at the same path (the slice keeps every array's length and order)
  function guard(value, spec, at) {
    if (spec === 1 || !value || typeof value !== "object") return value;
    if (!GUARDS.has(value)) GUARDS.set(value, guardNew(value, spec, at));
    return GUARDS.get(value);
  }
  function guardNew(value, spec, at) {
    const loaded = (t) => (LAZY.more.state === "ready" && at.reduce((o, k) => (o ? o[k] : o), DATA)) || t;
    const whole = (t) => { miss(); return loaded(t); };
    if (Array.isArray(value)) {
      const when = spec["[]when"] || {}, by = spec["[]by"];
      const el = (x) => (by && x && typeof x === "object" && Object.hasOwn(when, String(x[by])) ? when[String(x[by])]
        : spec["[]"] === undefined ? {} : spec["[]"]);
      return new Proxy(value, { get: (t, k) => (typeof k === "string" && /^[0-9]+$/.test(k) ? guard(t[k], el(t[k]), [...at, k]) : t[k]) });
    }
    if (spec["*"] !== undefined) return new Proxy(value, { get: (t, k) => (typeof k === "string" ? guard(t[k], spec["*"], [...at, k]) : t[k]) });
    return new Proxy(value, {
      get: (t, k) => {
        if (typeof k !== "string" || PASS.has(k)) return t[k];
        if (Object.hasOwn(spec, k)) return guard(t[k], spec[k], [...at, k]);
        const w = whole(t);
        return w === t ? undefined : w[k];
      },
      has: (t, k) => k in (typeof k === "string" && !Object.hasOwn(spec, k) ? whole(t) : t),
      ownKeys: (t) => Reflect.ownKeys(whole(t)),
      getOwnPropertyDescriptor: (t, k) => Object.getOwnPropertyDescriptor(t, k) || Object.getOwnPropertyDescriptor(loaded(t), k),
    });
  }
  function normalize(k) {
    if (ARRAY_KEYS.includes(k)) DATA[k] = Array.isArray(DATA[k]) ? DATA[k] : [];
    else if (OBJECT_KEYS.includes(k)) DATA[k] = DATA[k] && typeof DATA[k] === "object" ? DATA[k] : {};
    if (k === "queue") DATA.queue = DATA.queue.map((q) => expandIssue(q));
  }
  // until more.json is in, each of its keys reads as empty and starts the download
  function deferKeys(keys) {
    const split = splitKeys();
    for (const k of split) {
      Object.defineProperty(DATA, k, { configurable: true, enumerable: true,
        get: () => { if (!moreReady(false)) { miss(); return ARRAY_KEYS.includes(k) ? [] : {}; } return merged(k); },
        set: () => {} });
    }
    for (const k of keys.filter((x) => !split.includes(x))) {
      Object.defineProperty(DATA, k, { configurable: true, enumerable: true,
        get: () => { miss(); return ARRAY_KEYS.includes(k) ? [] : {}; },
        set: (v) => { Object.defineProperty(DATA, k, { configurable: true, enumerable: true, writable: true, value: v }); } });
    }
  }
  function applyMore(doc) {
    const m = (DATA.lazy || {}).more || {};
    SPLIT = doc.split && typeof doc.split === "object" ? doc.split : {};
    const split = splitKeys();
    for (const k of [...(m.keys || []), ...Object.keys(m.slices || {})].filter((x) => !split.includes(x))) {
      Object.defineProperty(DATA, k, { configurable: true, enumerable: true, writable: true, value: doc[k] });
      normalize(k);
    }
  }
  // an issue is its code (all fields from the table) or {code, the fields that differ}
  const expandIssue = (i, types) => (typeof i === "string" ? Object.assign({ code: i }, (types || TYPES)[i]) : Object.assign({}, (types || TYPES)[i && i.code], i));
  // rows grouped by site, without the fields equal to the file's defaults (aeo/site.py pack_rows)
  function unpack(doc) {
    const out = [], defs = doc.defaults || {}, same = doc.same_as_url || [];
    for (const [site, rows] of Object.entries(doc.sites || {})) {
      for (const r of Array.isArray(rows) ? rows : []) {
        for (const [k, v] of Object.entries(defs)) if (!(k in r)) r[k] = v;
        for (const k of same) if (!(k in r)) r[k] = r.url;
        r.site = site;
        out.push(r);
      }
    }
    return out;
  }
  // rows a lazy file holds, from data.json; null when this build does not say (then the file decides)
  const lazyTotal = (name) => { const l = (DATA.lazy || {})[name]; return l && isNum(l.rows) ? l.rows : null; };
  // true once the file is in; otherwise starts its download (once) and the view shows lazyNote()
  function need(name) {
    const L = LAZY[name];
    if (L.state === "ready") return true;
    if (L.state === "idle") {
      L.state = "loading";
      fetch(L.file, { cache: "no-cache" }).then((r) => { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); }).then((doc) => {
        // v21 review: a file of another build (a deploy between the two downloads) is never mixed in
        if (doc && doc.generated && DATA.generated && doc.generated !== DATA.generated) {
          throw new Error(`${L.file} is from another build (${doc.generated}, this page ${DATA.generated}): reload the page`);
        }
        if (name === "more") { applyMore(doc); L.state = "ready"; return; }
        const types = Object.assign({}, TYPES, doc.issue_types || {});
        const rows = unpack(doc);
        if (name === "pages") { rows.forEach((p) => { p.issues = (p.issues || []).map((i) => expandIssue(i, types)); }); DATA.pages = rows; }
        else DATA.index_pages = rows;
        L.state = "ready";
      }).catch((e) => { L.state = "error"; L.err = e.message; }).then(() => {
        // a view drawn whole from the first-paint slice stays as it is (open rows, focus): only the menu counts change
        if (name === "more" && !MORE_TOUCHED) paintNav(); else render(true);
        const fn = L.then;
        L.then = null;
        if (fn) fn();
      });
    }
    return false;
  }
  function lazyNote(name) {
    const L = name === "more" ? moreState() : LAZY[name];
    if (L.state === "error") {
      return h("div", { class: "empty" }, `Could not load ${L.file} (${L.err}). `,
        h("button", { type: "button", class: "btn small", onclick: () => { L.state = "idle"; if (name === "more") moreReady(true); else need(name); render(); } }, "Try again"));
    }
    return h("p", { class: "note", role: "status" }, `Loading ${L.file}…`);
  }
  function openPage(url) {
    if (need("pages")) {
      const p = DATA.pages.find((x) => x.url === url);
      if (p) pagePanel(p); else announce("No audit row for that page in this build");
      return;
    }
    openPanel("Page details", h("div", { class: "panel-body" }, lazyNote("pages")));
    LAZY.pages.then = () => { if (!panel.hidden) openPage(url); };
  }

  /* ---------------- sortable, paginated table ---------------- */
  function table(cols, rows, st, keys, onRow, opts) {
    opts = typeof opts === "number" ? { limit: opts } : (opts || {});
    const [sk, dk, pk] = keys || ["sort", "dir", "page"];
    const col = cols.find((c) => c.key === st[sk]) || cols[0];
    const val = col.sort || ((r) => r[col.key]);
    const sorted = rows.slice().sort((a, b) => {
      const x = val(a), y = val(b);
      if (x === y) return 0;
      if (x === null || x === undefined || x === "") return 1;
      if (y === null || y === undefined || y === "") return -1;
      return (x > y ? 1 : -1) * (st[dk] || 1);
    });
    const size = opts.pageSize || 0;
    let view = opts.limit ? sorted.slice(0, opts.limit) : sorted;
    let pager = null;
    if (size && view.length > size) {
      const pages = Math.ceil(view.length / size);
      const page = Math.max(0, Math.min(pages - 1, st[pk] || 0));
      st[pk] = page;
      const go = (p) => { st[pk] = p; render(); const t = document.getElementById(opts.id); if (t) t.scrollIntoView({ block: "nearest" }); };
      pager = h("div", { class: "pager" },
        h("span", null, `${num(page * size + 1)}–${num(Math.min(view.length, (page + 1) * size))} of ${num(view.length)}`),
        h("button", { type: "button", class: "btn small", disabled: page === 0, onclick: () => go(0), "aria-label": "First page" }, "«"),
        h("button", { type: "button", class: "btn small", disabled: page === 0, onclick: () => go(page - 1) }, "Previous"),
        h("span", null, `Page ${page + 1} of ${pages}`),
        h("button", { type: "button", class: "btn small", disabled: page >= pages - 1, onclick: () => go(page + 1) }, "Next"),
        h("button", { type: "button", class: "btn small", disabled: page >= pages - 1, onclick: () => go(pages - 1), "aria-label": "Last page" }, "»"));
      view = view.slice(page * size, (page + 1) * size);
    }
    const head = h("tr", null, cols.map((c) => {
      const sort = st[sk] === c.key ? (st[dk] > 0 ? "ascending" : "descending") : null;
      return h("th", { class: c.num ? "num" : null, "aria-sort": sort, scope: "col" },
        c.nosort ? c.label : h("button", { type: "button", onclick: () => { if (st[sk] === c.key) st[dk] *= -1; else { st[sk] = c.key; st[dk] = c.num ? -1 : 1; } st[pk] = 0; render(); } }, c.label));
    }));
    const body = view.map((r) => h("tr", onRow ? { class: "click", tabindex: "0", onclick: (e) => { if (!e.target.closest("a,button")) onRow(r); }, onkeydown: (e) => { if ((e.key === "Enter" || e.key === " ") && e.target === e.currentTarget) { e.preventDefault(); onRow(r); } } } : null,
      cols.map((c) => {
        const v = c.render ? c.render(r) : (c.num ? num(r[c.key]) : (r[c.key] ?? ""));
        return h("td", { class: (c.num ? "num " : "") + (c.cls || ""), "data-label": opts.stack ? String(c.label) : null }, opts.stack ? h("div", { class: "td-v" }, v) : v);
      })));
    // opts.stack: on narrow screens each row becomes a labelled block (app.css .table-wrap.stack), no sideways scroll
    return h("div", { class: "table-wrap" + (opts.stack ? " stack" : ""), id: opts.id || null },
      h("table", null, opts.caption ? h("caption", { class: "sr" }, opts.caption) : null, h("thead", null, head), h("tbody", null, body)), pager);
  }

  /* ---------------- dialog panel ---------------- */
  const panel = document.getElementById("panel");
  let lastFocus = null;
  function openPanel(title, body) {
    if (panel.hidden) lastFocus = document.activeElement;
    document.getElementById("panel-title").textContent = title;
    document.getElementById("panel-body").replaceChildren(body);
    panel.hidden = false;
    document.body.style.overflow = "hidden";
    document.getElementById("panel-close").focus();
  }
  function closePanel() {
    panel.hidden = true;
    document.body.style.overflow = "";
    if (lastFocus && lastFocus.isConnected && lastFocus.focus) lastFocus.focus();
  }
  document.getElementById("panel-close").appendChild(icon("x"));
  document.getElementById("panel-close").addEventListener("click", closePanel);
  panel.addEventListener("click", (e) => { if (e.target === panel) closePanel(); });
  panel.addEventListener("keydown", (e) => {
    if (e.key !== "Tab") return;
    const f = [...panel.querySelectorAll("a[href],button:not([disabled]),input,select,textarea,[tabindex='0']")].filter((x) => x.offsetParent !== null);
    if (!f.length) return;
    if (e.shiftKey && document.activeElement === f[0]) { e.preventDefault(); f[f.length - 1].focus(); }
    else if (!e.shiftKey && document.activeElement === f[f.length - 1]) { e.preventDefault(); f[0].focus(); }
  });

  /* ---------------- remote control ---------------- */
  const remote = { checked: false, available: false, write: false, user: null, reason: "checking" };
  const sent = new Map(); // rebuilt from the authenticated operation ledger, never from browser storage
  let ledger = [], ledgerError = "";
  async function refreshOperations() {
    if (!remote.write) return;
    try {
      const result = await api("/api/operations");
      ledger = result.operations || [];
      ledgerError = "";
      const applied = new Set((DATA?.decisions?.applied || []).map(x => x.id));
      sent.clear();
      for (const x of ledger.slice().reverse()) if (x.recorded && !applied.has("d-"+x.id.slice(0,32)))
        sent.set(x.command+"|"+x.target,{kind:x.command,target:x.target,decision:x.decision,at:x.created});
    } catch (e) { ledgerError = e.message; }
  }
  function operations() {
    const rows = ledger.filter(o=>!state.site || !o.site || o.site===state.site);
    return h("section",{class:"card os-box"},h("div",{class:"os-row"},h("h2",null,"Operation history"),
      remote.write?h("button",{class:"btn small",onclick:async()=>{await refreshOperations();render();}},"Refresh"):null),
      h("p",{class:"note"},!remote.write?remoteLine():ledgerError || "Workflow status only. Live verification is reported separately."),
      rows.map(o=>h("div",{class:"os-row"},h("span",null,o.command," ",o.target||o.site||"portfolio"," · ",rel(o.created)),
        badge(o.state==="expired"?"outcome unknown":o.state,["failed","unknown","expired"].includes(o.state)?"bad":"info"),
        o.receipts?h("span",{class:"note"},Object.entries(o.receipts).map(([k,v])=>v+" "+k).join(" · ")):null,
        o.run_id?link("https://github.com/"+repo()+"/actions/runs/"+o.run_id,"Run "+o.run_id):null)));
  }
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  async function api(path, opts) {
    opts = opts || {};
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), opts.timeout || 15000);
    try {
      const r = await fetch(path, {
        method: opts.method || "GET", credentials: "same-origin", cache: "no-store", signal: ctrl.signal,
        headers: Object.assign({ accept: "application/json" }, opts.body ? { "content-type": "application/json" } : {}),
        body: opts.body ? JSON.stringify({...opts.body,revision:DATA?.revision}) : undefined,
      });
      const ct = r.headers.get("content-type") || "";
      const j = ct.includes("application/json") ? await r.json().catch(() => null) : null;
      if (!j) throw new Error(r.ok ? "no control API at this address" : "HTTP " + r.status);
      if (!r.ok || j.error) throw new Error(j.error || "HTTP " + r.status);
      return j;
    } catch (e) {
      throw e.name === "AbortError" ? new Error("timed out") : e;
    } finally { clearTimeout(timer); }
  }
  async function checkSession() {
    if (location.protocol === "file:") {
      Object.assign(remote, { available: false, write: false, reason: "this page was opened as a local file" });
    } else {
      try {
        const j = await api("/api/session", { timeout: 8000 });
        Object.assign(remote, { available: true, write: j.write === true, user: j.user || null, reason: j.write === true ? "" : (j.reason || "read-only") });
      } catch (e) {
        Object.assign(remote, { available: false, write: false, reason: "the control API is not deployed at this address" });
      }
    }
    remote.checked = true;
    if (DATA) await refreshOperations();
    paintRemote();
    if (DATA) render(true);
  }
  function paintRemote() {
    const chip = document.getElementById("remote-chip");
    chip.classList.toggle("on", remote.write);
    const gh = remote.checked && viaGitHub();
    chip.querySelector(".chip-text").textContent = !remote.checked ? "Checking…" : remote.write ? "Remote control on" : gh ? "Acts through GitHub" : "Read-only";
    chip.setAttribute("title", remote.write ? `Signed in as ${remote.user || "owner"}: buttons act directly`
      : gh ? "Decision buttons open a GitHub issue with the command filled in; Run now opens the autopilot workflow on GitHub" : `Buttons show the command: ${remote.reason}`);
    chip.setAttribute("aria-label", remote.write ? `Remote control on, signed in as ${remote.user || "owner"}`
      : gh ? "Acts through GitHub. Open settings" : `Read-only: ${remote.reason}. Open settings`);
    const rb = document.getElementById("run-btn");
    rb.setAttribute("aria-haspopup", gh ? "false" : "true");
    rb.setAttribute("title", gh ? "Opens the autopilot workflow on GitHub (new tab): choose Run workflow" : "Start a run");
  }
  function remoteLine() {
    if (!remote.checked) return "Checking whether this page can act for you…";
    if (remote.write) return `Signed in as ${remote.user || "owner"}.`;
    if (viaGitHub()) return "This page acts through GitHub: the button opens a new issue with the command filled in. Submit it, and the engine records the decision (for the repository owner only), replies there and closes the issue once it is saved.";
    if (remote.available) return `This page is read-only for you (${remote.reason}), so here is the same step to run yourself.`;
    return `Remote control is off here (${remote.reason}), so here is the same step to run yourself.`;
  }
  function progressList() {
    const ol = h("ol", { class: "progress", "aria-live": "polite" });
    return {
      el: ol,
      add(text) {
        const st = h("span", { class: "st run", "aria-hidden": "true" });
        const tx = h("span", null, text);
        ol.appendChild(h("li", null, st, tx));
        const set = (cls, mark, t) => { st.className = "st " + cls; st.textContent = mark; if (t !== undefined) fill(tx, t); };
        return { ok: (t) => set("ok", "✓", t), fail: (t) => set("fail", "!", t), update: (t) => fill(tx, t) };
      },
    };
  }
  function confirmPanel(o) {
    const id = "note-" + Math.random().toString(36).slice(2, 8);
    const note = o.note === false ? null : h("textarea", { id, rows: "2", placeholder: "Optional. Stored in the repository, which is public: no personal details" });
    const prog = progressList();
    const go = h("button", { type: "button", class: "btn " + (o.danger ? "danger" : "primary") }, o.cta || "Confirm");
    const cancel = h("button", { type: "button", class: "btn ghost", onclick: closePanel }, "Cancel");
    go.addEventListener("click", async () => {
      go.disabled = true;
      cancel.textContent = "Close";
      try { await o.send(note ? note.value.trim() : "", prog); } catch (e) { prog.add("").fail("Failed: " + e.message); go.disabled = false; }
    });
    openPanel(o.title, h("div", { class: "panel-body" }, o.what ? h("p", null, o.what) : null, h("p", { class: "note" }, remoteLine()),
      note ? [h("label", { for: id }, "Note (public)"), note] : null, h("div", { class: "row-actions" }, go, cancel), prog.el));
  }
  function commandPanel(o) {
    const url = actionsUrl();
    openPanel(o.title, h("div", { class: "panel-body" },
      o.what ? h("p", null, o.what) : null,
      h("p", { class: "note" }, viaGitHub() ? "You start this one yourself as a workflow run on GitHub: nothing has been sent, and no issue is opened. The steps:" : remoteLine()),
      h("h3", null, "From GitHub (works in the GitHub mobile app)"),
      h("ol", { class: "plain-steps" },
        h("li", null, "Open ", url ? link(url, "Actions → AEO autopilot") : "Actions → AEO autopilot", " and choose ", h("strong", null, "Run workflow"), "."),
        h("li", null, "Command: ", h("code", null, o.command)),
        o.args ? h("li", null, "Args: ", h("code", null, o.args), " ", copyBtn(o.args, "Copy args")) : null,
        o.site ? h("li", null, "Site: ", h("code", null, o.site)) : null,
        h("li", null, "Press ", h("strong", null, "Run workflow"), ". The result is committed and shows here after the next dashboard build.")),
      h("h3", null, "Or on your computer, in the repository folder"),
      codeBlock(o.local),
      h("p", { class: "note" }, "To use these buttons directly, put the dashboard behind Cloudflare Access and set the Pages secrets: ",
        docUrl() ? link(docUrl(), "how to enable remote control") : "docs/control-and-refresh.md", ".")));
  }
  // d: {kind, target, decision, title, what, cta, danger}
  function decide(d) {
    const args = `${d.kind} ${d.target} ${d.decision}`;
    const viaIssue = viaGitHub() ? issueUrl("AEO: " + (d.title || describe(d)), decisionBody(d)) : null;
    if (viaIssue) {
      openTab(viaIssue);
      announce("Opened a GitHub issue with the command: submit it to record the decision");
      return;
    }
    if (!remote.write) return commandPanel({ title: d.title, what: d.what, command: "decide", args, local: `python -m aeo decide ${args}` });
    confirmPanel({
      title: d.title, what: d.what, note: d.fixed ? false : undefined, cta: d.cta || cap(d.decision), danger: d.danger,
      send: async (note, prog) => {
        const step = prog.add("Recording the decision in the repository…");
        const j = await api("/api/decide", { method: "POST", body: { kind: d.kind, target: d.target, decision: d.decision, note: d.fixed || note } });
        step.ok("Decision recorded" + (j.decision && j.decision.id ? ` (${j.decision.id})` : ""));
        await refreshOperations();
        render(true);
        if (j.run && j.run.error) { prog.add("").fail(`The control run did not start (${j.run.error}). The decision applies on the next scheduled run.`); return; }
        await watchRuns(prog,j.operation);
      },
    });
  }
  function runOnGitHub() {
    openTab(workflowUrl());
    announce("Opened the autopilot workflow on GitHub: choose Run workflow");
  }
  function runNow(r) {
    const site = state.site;
    if (viaGitHub() && !["safe","recovery","execute","revert-content"].includes(r.command)) return runOnGitHub();
    const what = `${r.desc}, for ${site ? siteName(site) : "every site"}. It runs as a GitHub Actions run of the autopilot workflow.`;
    if (!remote.write) return commandPanel({ title: `Run: ${r.label}`, what, command: r.command, site, args:r.record, local: `python -m aeo ${r.local || r.command}${r.record?" "+r.record:""}` + (site ? ` --site ${site}` : "") });
    confirmPanel({
      title: `Run: ${r.label}`, what, cta: "Start run", note: false,
      send: async (note, prog) => {
        const step = prog.add("Asking GitHub to start the run…");
        const j = await api("/api/run", { method: "POST", body: { command: r.command, site, record:r.record } });
        step.ok("Run requested");
        await watchRuns(prog,j.operation);
      },
    });
  }
  async function watchRuns(prog, op) {
    if (!op?.id) { prog.add("").update("No operation ID returned. Check operation history."); return; }
    const step = prog.add("Request "+op.id.slice(0,10)+" · "+op.state);
    for(let i=0;i<48;i++){
      await sleep(i ? 8000 : 3000);
      if (panel.hidden) return;
      try {
        const run=(await api("/api/operations?id="+op.id)).operations?.[0];
        if (!run || run.id!==op.id) continue;
        const message=[run.state+" · ",run.run_id?link("https://github.com/"+repo()+"/actions/runs/"+run.run_id,"Workflow "+run.run_id):"No run ID"];
        if (run.state==="finished") {
          step.ok([...message,". Check the next build for verified effects."]);runsCache=null;
        } else if (["failed","unknown","expired","cancelled"].includes(run.state)) step.fail(message);
        else {step.update(message);continue;}
        await refreshOperations();render(true);return;
      } catch (e) { step.update("Status unavailable · "+e.message); }
    }
    step.update("Still unresolved. Check operation history.");
  }
  function pendingMap() {
    const m = new Map();
    for (const d of (DATA.decisions.pending || [])) m.set(d.kind + "|" + d.target, d);
    for (const [k, v] of sent) if (!m.has(k)) m.set(k, v);
    return m;
  }
  function sentBadge(p) { return badge(`${cap(p.decision)} sent${p.at ? " " + rel(p.at) : ""}: applies on the next run`, "info"); }
  function describe(d) {
    const t = String(d.target || "");
    if (d.kind === "refresh") { const r = DATA.refreshes.find((x) => x.id === t); return `${cap(d.decision)} refresh ${r ? pagePath(r.url) : t}`; }
    if (d.kind === "action") return `Mark action #${t} ${d.decision === "dismiss" ? "dismissed" : "done"}`;
    if (d.kind === "panel") { const [dom, picks] = t.split(":"); return `Approve question panel changes ${picks === "all" ? "(all)" : picks || ""} on ${siteName(dom)}`; }
    if (d.kind === "weekly") return `Publish the weekly report for ${siteName(t)}`;
    if (d.kind === "site") return `${cap(d.decision)} ${siteName(t)}`;
    if (d.kind === "fix") { const [dom, fix] = t.split(":"); return `${d.decision === "enable" ? "Turn on" : "Turn off"} ${FIX_LABEL[fix] || fix} on ${siteName(dom)}`; }
    return `${d.kind} ${t} ${d.decision}`;
  }

  /* ---------------- derived: inbox, health, scope ---------------- */
  function refreshDecision(r, decision) {
    const n = (r.ops || []).length;
    return {
      kind: "refresh", target: r.id, decision, danger: decision === "reject",
      title: `${decision === "approve" ? "Approve" : "Reject"} the refresh of ${pagePath(r.url)}`,
      cta: decision === "approve" ? "Approve refresh" : "Reject refresh",
      what: decision === "approve"
        ? `The engine publishes ${n} edit${n === 1 ? "" : "s"} to ${short(r.url)} on its next run, with a backup and a live re-check. The SEO title and meta description stay manual (Yoast).`
        : `The refresh is marked rejected. Nothing on ${short(r.url)} changes.`,
    };
  }
  const refreshTone = { drafted: "warn", awaiting: "warn", approved: "info", published: "good", saved: "warn", unverified: "warn", failed: "bad", stale: "warn", rejected: "muted" };
  const refreshLabel = { drafted: "awaiting approval", awaiting: "awaiting approval", approved: "approved", published: "published", saved: "saved, not seen live", unverified: "saved, unverified", failed: "failed", stale: "stale", rejected: "rejected" };
  // v13: a refresh saved to WordPress counts as published only when the live re-check saw it (result.status "live")
  const refreshState = (r) => {
    if (r.status !== "published") return r.status;
    const st = (r.result || {}).status;
    return st === "live" ? "published" : st === "unverified" ? "unverified" : "saved";
  };
  // a refresh the owner still has to decide on ("awaiting" is the C3 name; older records say "drafted")
  const awaiting = (r) => r.status === "drafted" || r.status === "awaiting";

  /* ---------------- refresh approval with evidence (docs/engine-contracts.md C3) ---------------- */
  function evidenceOf(r) {
    const items = (Array.isArray(r.evidence_needed) ? r.evidence_needed : []).filter((e) => e && e.id);
    const req = r.requires && typeof r.requires === "object" ? r.requires : {};
    const ids = Array.isArray(req.evidence) ? req.evidence.map(String) : items.map((e) => String(e.id));
    return { items, required: new Set(ids) };
  }
  // growth_warning: a sentence, or {words_before, words_after, pct, message}
  function growthText(g) {
    if (!g) return "";
    if (typeof g === "string") return g;
    if (typeof g !== "object") return String(g);
    const b = g.words_before, a = g.words_after;
    const pctTxt = isNum(g.pct) ? ` (${g.pct > 0 ? "+" : ""}${Math.round(g.pct * (Math.abs(g.pct) <= 5 ? 100 : 1))}%)` : isNum(b) && isNum(a) && b ? ` (${signed((a - b) / b)})` : "";
    const words = isNum(b) && isNum(a) ? `The page grows from ${num(b)} to ${num(a)} words${pctTxt}.` : "";
    return [words, g.message || g.text || ""].filter(Boolean).join(" ");
  }
  // The approval note exactly as every route sends it (control API, the workflow's note field, the local command):
  // compact JSON with ' and the curly single quotes as \u escapes, since PowerShell ends a '…' string at any of
  // them. check() measures this text, so "Ready to approve" means it fits the 4,000-character limit everywhere.
  const noteText = (obj) => JSON.stringify(obj).replace(/['\u2018-\u201b]/g, (c) => "\\u" + c.charCodeAt(0).toString(16).padStart(4, "0"));
  const psQuote = (s) => "'" + String(s).replace(/['\u2018-\u201b]/g, "$&$&") + "'";
  // Windows PowerShell 5.1 drops the double quotes inside a native command's argument (PowerShell 7 keeps them),
  // so the note goes in an environment variable that Python reads itself: the same text in both, and in pwsh
  const decideCommand = (id, text) => `$env:AEO_NOTE = ${psQuote(text)}; python -c "import os,sys;from aeo.cli import main;` +
    `sys.exit(main(['decide',*sys.argv[1:],'--note',os.environ['AEO_NOTE']]))" refresh ${psQuote(id)} approve`;
  function approvePanel(r) {
    const { items, required } = evidenceOf(r);
    const n = (r.ops || []).length;
    const fields = items.map((e, k) => {
      const id = "ev-" + k;
      const ta = h("textarea", { id, rows: "3", "aria-describedby": id + "-d" });
      const need_ = required.has(String(e.id));
      return { e, ta, el: h("div", { class: "ev-field" },
        h("label", { for: id }, e.ask || String(e.id), h("span", { class: need_ ? "req" : "opt" }, need_ ? " (required)" : " (optional)")),
        h("div", { class: "note flush", id: id + "-d" }, [e.kind ? cap(e.kind) : "", e.anchor ? `goes under the heading “${e.anchor}”, in your words` : "goes on the page in your words"].filter(Boolean).join(" · ")),
        ta) };
    });
    const fc = h("input", { type: "checkbox", id: "fc-box" });
    const waiver = items.length ? h("textarea", { id: "waive-box", rows: "2", placeholder: "Why this refresh should go out without the evidence above" }) : null;
    const status = h("p", { class: "note", role: "status" });
    const go = h("button", { type: "button", class: "btn primary", disabled: true }, icon("check"), "Approve refresh");
    const cancel = h("button", { type: "button", class: "btn ghost", onclick: closePanel }, "Cancel");
    const prog = progressList();
    const out = h("div", { class: "stack" });
    const read = () => {
      const evidence = {};
      for (const f of fields) { const v = f.ta.value.trim(); if (v) evidence[String(f.e.id)] = v; }
      const note = { fact_checked: fc.checked, evidence };
      const w = waiver ? waiver.value.trim() : "";
      if (w) note.waived = w;
      return note;
    };
    const check = () => {
      const note = read();
      const text = noteText(note);
      const missing = [...required].filter((id) => !note.evidence[id]);
      const todo = [];
      if (!note.fact_checked) todo.push("tick “I fact-checked this draft”");
      if (missing.length && !note.waived) todo.push(`answer ${missing.length} required question${missing.length === 1 ? "" : "s"} or give a reason to skip ${missing.length === 1 ? "it" : "them"}`);
      if (text.length > NOTE_MAX) todo.push(`shorten the answers by ${num(text.length - NOTE_MAX)} characters`);
      go.disabled = todo.length > 0;
      status.textContent = todo.length ? "To approve: " + todo.join("; ") + "." : `Ready to approve (${num(text.length)} of ${num(NOTE_MAX)} characters).`;
      return todo.length ? null : note;
    };
    for (const el of [...fields.map((f) => f.ta), waiver].filter(Boolean)) el.addEventListener("input", check);
    fc.addEventListener("change", check);
    go.addEventListener("click", async () => {
      const note = check();
      if (!note) return;
      const text = noteText(note);
      const viaIssue = viaGitHub() ? issueUrl(`AEO: approve the refresh of ${pagePath(r.url)}`, approveBody(r.id, note)) : null;
      if (viaIssue) {
        openTab(viaIssue);
        fill(out, h("p", { class: "note" }, "A GitHub issue with this approval opened in a new tab. Submit it: the engine records the approval, replies with what will go on the page word for word, and closes the issue once it is saved. ",
          link(viaIssue, "Open it again")));
        return;
      }
      if (!remote.write) {
        // the note goes in the workflow's own note field: it reaches the engine as one argument, unchanged
        const args = `refresh ${r.id} approve`;
        fill(out, h("h3", null, "From GitHub (works in the GitHub mobile app)"),
          h("ol", { class: "plain-steps" },
            h("li", null, "Open ", actionsUrl() ? link(actionsUrl(), "Actions → AEO autopilot") : "Actions → AEO autopilot", " and choose ", h("strong", null, "Run workflow"), "."),
            h("li", null, "Command: ", h("code", null, "decide")),
            h("li", null, "Args: ", h("code", null, args), " ", copyBtn(args, "Copy args")),
            h("li", null, "Note: ", copyBtn(text, "Copy note"), h("div", { class: "code" }, h("code", null, text))),
            h("li", null, "Press ", h("strong", null, "Run workflow"), ".")),
          h("h3", null, "Or on your computer, in the repository folder (PowerShell 5.1 or 7)"),
          codeBlock(decideCommand(r.id, text)),
          h("p", { class: "note" }, "The note is stored in the repository, which is public. Your evidence goes on the page as you typed it."));
        return;
      }
      go.disabled = true;
      cancel.textContent = "Close";
      try {
        const step = prog.add("Recording the approval in the repository…");
        const j = await api("/api/decide", { method: "POST", body: { kind: "refresh", target: r.id, decision: "approve", note: text } });
        step.ok("Approval recorded" + (j.decision && j.decision.id ? ` (${j.decision.id})` : ""));
        await refreshOperations();
        render(true);
        if (j.run && j.run.error) { prog.add("").fail(`The control run did not start (${j.run.error}). The approval applies on the next scheduled run.`); return; }
        await watchRuns(prog,j.operation);
      } catch (e) { prog.add("").fail("Failed: " + e.message); go.disabled = false; }
    });
    const gw = growthText(r.growth_warning);
    openPanel(`Approve the refresh of ${pagePath(r.url)}`, h("div", { class: "panel-body" },
      h("p", null, `The engine publishes ${n} edit${n === 1 ? "" : "s"} to ${short(r.url)} on its next run, with a backup and a live re-check.`),
      r.blocked ? h("div", { class: "callout bad" }, h("strong", null, "Blocked on the last run: "), String(r.blocked)) : null,
      gw ? h("div", { class: "callout warn" }, h("strong", null, "Growth warning: "), gw) : null,
      items.length ? [h("h3", null, `Your evidence (${items.length})`),
        h("p", { class: "note flush" }, "What only you can say: it goes on the page exactly as you type it. Google's review guidance asks for evidence of own use and first-hand reasons: ",
          link(G.reviews, "write high-quality reviews"), "."),
        fields.map((f) => f.el),
        h("label", { for: "waive-box" }, "Or skip the evidence, with a reason"), waiver] : null,
      h("div", { class: "fc-row" }, h("label", { for: "fc-box", class: "check-line" }, fc, h("span", null, h("strong", null, "I fact-checked this draft"), " (required)")),
        h("p", { class: "note flush" }, "Google asks that AI-generated text, titles and meta descriptions included, is checked by a person: ", link(G.genai, "using generative AI content"), ".")),
      h("p", { class: "note" }, remoteLine()),
      status,
      h("div", { class: "row-actions" }, go, cancel),
      prog.el, out));
    check();
  }
  function panelChooser(sites) {
    const pm = pendingMap();
    openPanel("Question panel proposals", h("div", { class: "panel-body" },
      h("p", null, "Each site's tracker got new question proposals from real search queries. Review a site to pick which ones to approve."),
      h("ul", { class: "inbox" }, sites.map((s) => {
        const pend = [...pm.entries()].find(([k]) => k.startsWith("panel|" + s.domain + ":"));
        const n = (s.proposals || []).reduce((a, p) => a + (p.items || []).length, 0);
        return h("li", null, h("span", { class: "kind t-warn" }, icon("users")),
          h("div", { class: "min0" }, h("div", { class: "title" }, s.name), h("div", { class: "detail" }, `${n} proposed change${n === 1 ? "" : "s"}`)),
          h("div", { class: "acts" }, pend ? sentBadge(pend[1]) : h("button", { type: "button", class: "btn small", onclick: () => panelReview(s, s.proposals[0]) }, "Review")));
      }))));
  }
  // an answer engine is connected: the last data check saw a key, or (no check recorded) an engine is live
  // the owner decided not to use any AI provider (sites.yaml ai.provider none): AI features read "not used (owner decision)"
  const aiOff = () => !!((DATA.ai || {}).off || ((DATA.setup || {}).ai || {}).off);
  function enginesLive() {
    if (aiOff()) return false;
    const su = DATA.setup || {};
    if (su.ai_connected === true || su.ai_connected === false) return su.ai_connected;
    return (DATA.engines || []).some((e) => e.live);
  }
  const ownerNames = () => new Set(["owner", String(DATA.owner || "").toLowerCase()].filter(Boolean));
  const priorityRank = (a) => { const m = String(a.priority || "").match(/^p?(\d)/i); return m ? +m[1] : 9; };
  // priority fields (docs contract A, aeo/priority.py): priority P1-P4, value (est., in unit; null = unvalued),
  // basis, confidence and executor (auto = the engine does it, owner = you, info = watched only, never in Do next)
  // priority.sort_key exactly: critical rows, priority, then unit (clicks before AI sessions before page counts), then
  // value x confidence x risk weight (unvalued -1, after every valued row of its priority), then the cheaper measured
  // handler, the date added and the id; used only between rows without the backend's rank. A row
  // without a P1-P4 priority sorts after every prioritised one, by its legacy impact.
  const UNIT_RANK = { "clicks/28d": 0, "ai_sessions/28d": 1, pages: 2 };
  const CONF_WEIGHT = { high: 1, medium: 0.6, low: 0.35 };
  const RISK_WEIGHT = { low: 1, medium: 0.7, high: 0.35 };
  function sortKey(a) {
    const p = String(a.priority || "");
    if (!/^P[1-4]$/.test(p)) return [9, 9, -(Number(a.impact) || 0), String(a.added || ""), Number(a.id) || 0];
    const cw = Object.prototype.hasOwnProperty.call(CONF_WEIGHT, a.confidence || "low") ? CONF_WEIGHT[a.confidence || "low"] : 0.35;
    const rw = Object.prototype.hasOwnProperty.call(RISK_WEIGHT, a.risk || "") ? RISK_WEIGHT[a.risk] : 0.7;
    const fw = isNum(a.freshness) ? a.freshness : 1;   // v22 (C32.E): priority.freshness, set by the engine
    const w = isNum(a.value) ? a.value * cw * rw * fw : -1;
    const unit = Object.prototype.hasOwnProperty.call(UNIT_RANK, a.unit) ? UNIT_RANK[a.unit] : 3;
    return [a.critical ? 0 : 1, +p[1], a.index_evidence ? 0 : 1, unit, String(a.unit || ""), isNum(a.value) ? 0 : 1, -w,
      isNum(a.cost_seconds) && a.cost_seconds > 0 ? a.cost_seconds : Infinity, String(a.added || ""), Number(a.id) || 0];
  }
  function actionOrder(a, b) {
    if (Number.isInteger(a.rank) && Number.isInteger(b.rank)) return a.rank - b.rank;
    const x = sortKey(a), y = sortKey(b);
    for (let i = 0; i < x.length; i++) if (x[i] !== y[i]) return x[i] < y[i] ? -1 : 1;
    return 0;
  }
  const EXEC = { auto: "Engine will do", owner: "You decide or do", info: "Watching" };
  // without an executor (an action from before contract A), an action assigned to the owner is the owner's
  const execOf = (a) => (EXEC[a.executor] ? a.executor : ownerNames().has(String(a.owner || "").toLowerCase()) ? "owner" : "");
  // open actions to do: a row held for a Google update (priority.apply sets `held` with the reason) is never a to-do;
  // heldActions lists those for the collapsed "Held" group
  function openActions(exec, only) {
    return DATA.actions.filter((a) => a.status !== "done" && !a.held && !a.grouped_into && (!only || a.site === only) && (!exec || execOf(a) === exec)).sort(actionOrder);
  }
  function heldActions(only) {
    return DATA.actions.filter((a) => a.status !== "done" && a.held && !a.grouped_into && (!only || a.site === only)).sort(actionOrder);
  }
  // a group row (v14, docs/engine-contracts.md C24.H): one to-do for several rows of the same kind of work on a site.
  // Its members stay open (grouped_into) and are listed here, never as to-dos of their own. Text nodes only.
  function membersList(a) {
    const ms = Array.isArray(a.member_rows) ? a.member_rows.filter((m) => m && m.id) : [];
    if (!ms.length) return null;
    return h("details", { class: "members" }, h("summary", null, `${ms.length} rows in this group`),
      h("ul", { class: "plain" }, ms.map((m) => h("li", null, `#${m.id} ${m.action || ""}`,
        m.link ? [" ", link(m.link, "open page", "small-link")] : null))));
  }
  // the owner queue (docs/engine-contracts.md C17.C, aeo/priority.py in_focus): by default only P1/P2 rows and rows
  // with an estimated gain of 1+ clicks or AI-assistant sessions per 28 days; "show all" (state.ownerAll) lists the
  // rest. A cross-site template ask (`group`, written by priority.apply) is one row naming its sites; its Done or
  // Dismiss closes it on every site (control.apply, store.close_group).
  const FOCUS_UNITS = { "clicks/28d": 1, "ai_sessions/28d": 1 };
  const inFocus = (a) => /^P[12]$/.test(String(a.priority || "")) || (isNum(a.value) && !!FOCUS_UNITS[a.unit] && a.value >= 1);
  function collapseGroups(rows) {
    const seen = new Set();
    return rows.filter((a) => { if (!a.group) return true; if (seen.has(a.group)) return false; seen.add(a.group); return true; });
  }
  function ownerQueue(only, all) { const rows = collapseGroups(openActions("owner", only)); return all ? rows : rows.filter(inFocus); }
  // the owner's own open actions, by priority (P1 first), then estimated value, impact, oldest first; never an info row
  function ownerActions(only, n) { return ownerQueue(only, state.ownerAll).slice(0, n); }
  function ownerTotal(only) { return ownerQueue(only, state.ownerAll).length; }
  function ownerHidden(only) { return ownerQueue(only, true).length - ownerQueue(only, false).length; }
  function ownerToggle(only) {
    const hidden = ownerHidden(only);
    if (!hidden && !state.ownerAll) return null;
    return h("button", { type: "button", class: "btn small ghost", "aria-pressed": state.ownerAll ? "true" : "false",
      onclick: () => { state.ownerAll = !state.ownerAll; render(); } },
      state.ownerAll ? "Only P1/P2 and valued" : `Show all (${num(hidden)} more)`);
  }
  const PRIO_TONE = { P1: "bad", P2: "warn", P3: "info", P4: "muted" };
  const UNIT = { "clicks/28d": "clicks/28d", "ai_sessions/28d": "AI-assistant sessions/28d", pages: "pages" };
  function prioBadge(a) {
    const p = String(a.priority || "").toUpperCase();
    return PRIO_TONE[p] ? h("span", { class: "badge prio b-" + PRIO_TONE[p], title: `Priority ${p} (P1 is the highest)` }, p) : null;
  }
  // "est. 1,676 clicks/28d": a value is only ever shown in its own unit, never added across units
  const valueText = (a) => (isNum(a.value) ? `est. ${num(a.value)} ${UNIT[a.unit] || a.unit || ""}`.trim() : a.priority ? "unvalued" : null);
  function prioMeta(a) {
    const v = valueText(a);
    return [prioBadge(a), v ? badge(v, isNum(a.value) ? "info" : "muted") : null, a.confidence ? badge(`${a.confidence} confidence`, "muted") : null];
  }
  const EXEC_BADGE = { auto: ["engine will do", "good"], owner: ["your action", "accent"], info: ["watching", "muted"] };
  const EXEC_CLASS_BADGE = {
    AUTO_EXECUTE: ["auto-execute", "good"],
    AUTO_RESEARCH: ["auto-research", "info"],
    AUTO_PREPARE: ["auto-prepare", "info"],
    AUTO_VALIDATE: ["auto-validate", "info"],
    BLOCKED_DEPENDENCY: ["blocked", "bad"],
    MONITOR: ["monitor", "muted"],
    HUMAN_APPROVAL_REQUIRED: ["approval required", "accent"],
  };
  function preparedButton(a) {
    if (!a || !a.prepared) return null;
    // v19 (C28.E): a group row carries every member's findings; one button per report, named by its site
    if (Array.isArray(a.prepared_all) && a.prepared_all.length > 1) {
      const btns = a.prepared_all.map((path) => (DATA.prepared_items || []).find((x) => x.path === path)).filter(Boolean)
        .map((p) => h("button", { type: "button", class: "btn small", onclick: () => openPreparedPanel(p) }, `Inspect ${siteName(p.site)}`));
      if (btns.length) return h("span", { class: "acts" }, ...btns);
    }
    const p = (DATA.prepared_items || []).find((x) => x.path === a.prepared);
    if (p) return h("button", { type: "button", class: "btn small", onclick: () => openPreparedPanel(p) }, "Inspect findings");
    const m = String(a.prepared).match(/^data\/helper\/([^/]+)-status\.json$/);
    if (m && (DATA.helper_status || {})[m[1]]) {
      const hs = DATA.helper_status[m[1]];
      return h("button", { type: "button", class: "btn small", onclick: () => openHelperPanel(hs) }, "Inspect blocker");
    }
    return null;
  }
  function actionItem(a) {
    const ex = execOf(a), eb = EXEC_BADGE[ex], ec = EXEC_CLASS_BADGE[a.execution];
    const many = (a.group_sites || []).length > 1 ? a.group_sites : null;
    const prepBtn = preparedButton(a);
    return { group: ex === "owner" ? "owner" : "action", tone: a.execution === "BLOCKED_DEPENDENCY" ? "bad" : "muted",
      icon: a.execution === "BLOCKED_DEPENDENCY" ? "alert" : ex === "auto" ? "play" : ex === "info" ? "clock" : "check",
      title: a.action, detail: [a.held, Array.isArray(a.members) && a.members.length ? `${a.members.length} rows: ${a.members.map((i) => "#" + i).join(", ")}` : "",
        a.evidence].filter(Boolean).join(" · "), basis: a.basis ? `Basis: ${a.basis}` : "",
      meta: [...prioMeta(a), ec ? badge(ec[0], ec[1]) : (eb ? badge(eb[0], eb[1]) : null),
        a.handler ? badge(a.handler, "muted") : null,
        a.risk === "high" ? badge("high risk", "warn") : null,
        many ? h("span", { class: "badge b-accent", title: "The same ask on these sites; Done or Dismiss closes it on all of them: " + many.map(siteName).join(", ") }, `${many.length} sites`)
          : badge(siteName(a.site), "muted"),
        a.priority ? null : badge(`impact ${num(a.impact)}`, "muted"), a.added ? badge(`since ${fmtDay(a.added)}`, "muted") : null,
        a.link ? link(a.link, "open page", "small-link") : null],
      acts: [prepBtn, actionButtons(a)].filter(Boolean) };
  }
  // "Watching": monitor-only actions, collapsed, never in a Do next list
  function watchingBox(only, emptyText) {
    const rows = openActions("info", only);
    if (!rows.length) return emptyText ? h("p", { class: "note" }, emptyText) : null;
    return h("details", { class: "watching" }, h("summary", null, `Watching (${num(rows.length)}): monitor only, nothing to do yet`),
      inboxList(rows.slice(0, 30).map(actionItem)), rows.length > 30 ? h("p", { class: "note" }, `${num(rows.length - 30)} more in `, h("a", { href: "#/actions" }, "Actions"), ".") : null);
  }
  // "Held": rows held for a Google update, collapsed and labelled with the reason, never a to-do until the hold ends
  function heldBox(only) {
    const rows = heldActions(only);
    if (!rows.length) return null;
    return h("details", { class: "watching held" }, h("summary", null, `Held (${num(rows.length)}): held for a Google update, not judged until it settles`),
      inboxList(rows.slice(0, 30).map(actionItem)), rows.length > 30 ? h("p", { class: "note" }, `${num(rows.length - 30)} more in `, h("a", { href: "#/actions" }, "Actions"), ".") : null);
  }
  // only = one site; grouped = several panel sites as one row; owners = how many owner actions to add
  function inbox(only, grouped, owners) {
    const pm = pendingMap(), items = [];
    for (const r of DATA.refreshes) {
      if (!awaiting(r) || (only && r.site !== only)) continue;
      const p = pm.get("refresh|" + r.id);
      const href = "#/refresh/" + encodeURIComponent(r.id);
      const ev = evidenceOf(r).items.length;
      items.push({
        group: "decision", tone: r.blocked ? "bad" : "info", icon: "edit", sent: !!p,
        title: h("a", { href }, "Content refresh: " + pagePath(r.url)), detail: r.blocked ? `Blocked: ${r.blocked}` : r.why,
        meta: [badge(siteName(r.site), "muted"), badge(`${(r.ops || []).length} edits`, "muted"),
          ev ? badge(`${ev} evidence question${ev === 1 ? "" : "s"}`, "accent") : null,
          r.growth_warning ? badge("growth warning", "warn") : null,
          r.preview ? badge(r.preview.ok ? "preview applies" : "preview: needs a look", r.preview.ok ? "good" : "warn") : null, p ? sentBadge(p) : null],
        acts: p ? [h("a", { class: "btn small", href }, "View")] : [h("a", { class: "btn small", href }, "Review"),
          r.preview_url ? h("a", { class: "btn small", href: r.preview_url, target: "_blank", rel: "noopener" }, "Before/after") : null,
          h("button", { type: "button", class: "btn small primary", onclick: () => approvePanel(r) }, "Approve")],
      });
    }
    const allPanelSites = DATA.sites.filter((s) => (!only || s.domain === only) && (s.proposals || []).length);
    // proposals change which questions the answer tracker asks: moot (and not shown) while no answer engine asks any
    // without AI (owner decision) the panel's buyer questions feed Reddit research and demand briefs: still a decision
    const panelSites = allPanelSites.length && !enginesLive() && !aiOff() ? [] : allPanelSites;
    for (const a of owners ? ownerActions(only, owners) : []) items.push(actionItem(a));
    if (grouped && panelSites.length > 2) {
      const open = panelSites.filter((s) => ![...pm.keys()].some((k) => k.startsWith("panel|" + s.domain + ":")));
      const n = panelSites.reduce((a, s) => a + s.proposals.reduce((b, p) => b + (p.items || []).length, 0), 0);
      items.push({
        group: "decision", tone: "warn", icon: "users", sent: !open.length,
        title: `Question panels: ${n} proposed changes on ${panelSites.length} sites`,
        detail: "New questions for the AI-answer tracker, taken from real search queries. Nothing changes until you approve.",
        meta: [badge(`${open.length} site${open.length === 1 ? "" : "s"} waiting`, "muted")],
        acts: [h("button", { type: "button", class: "btn small", onclick: () => panelChooser(panelSites) }, "Review")],
      });
    }
    for (const s of grouped && panelSites.length > 2 ? [] : panelSites) {
      for (const p of s.proposals || []) {
        const pend = [...pm.entries()].find(([k]) => k.startsWith("panel|" + s.domain + ":"));
        const n = (p.items || []).length;
        items.push({
          group: "decision", tone: "warn", icon: "users", sent: !!pend,
          title: `Question panel: ${n} proposed change${n === 1 ? "" : "s"} on ${s.name}`,
          detail: (p.items || []).slice(0, 3).map((it) => it.new).filter(Boolean).join(" · "),
          meta: [badge(fmtDay(p.date), "muted"), p.quota ? badge(`quota after: ${num(p.quota.projected)}/${num(p.quota.quota)}`, "muted") : null, pend ? sentBadge(pend[1]) : null],
          acts: pend ? [] : [h("button", { type: "button", class: "btn small", onclick: () => panelReview(s, p) }, "Review")],
        });
      }
    }
    const wk = DATA.weekly || {};
    const drafts = (wk.drafts || []).filter((d) => !d.published && (!only || d.site === only));
    if (drafts.length) {
      const waiting = drafts.filter((d) => !pm.get("weekly|" + d.site));
      items.push({
        group: "decision", tone: "info", icon: "mail", sent: !waiting.length,
        title: drafts.length === 1 ? `Weekly report draft: ${drafts[0].name}` : `Weekly report drafts: ${drafts.length} sites`,
        detail: "Drafted for you; nothing is published to the report channel until you approve it.",
        meta: [badge(fmtDay(wk.date), "muted"), waiting.length < drafts.length ? badge(`${drafts.length - waiting.length} approved, waiting for the run`, "info") : null],
        acts: [h("button", { type: "button", class: "btn small", onclick: () => weeklyReview(drafts) }, "Review")],
      });
    }
    const su = DATA.setup || {};
    // the AI keys, the Claude key and the bypass token are steps in the "Unlock next" card
    const inUnlock = new Set(["AEO_BYPASS_TOKEN", "ANTHROPIC_API_KEY"]);
    const otherMissing = (su.items || []).filter((i) => i.set === false && !i.not_used && i.group !== "AI answers" && !inUnlock.has(i.secret));
    if (!only && otherMissing.length) {
      items.push({ group: "setup", tone: "muted", icon: "key", title: `${otherMissing.length} more engine secret${otherMissing.length === 1 ? "" : "s"} missing`,
        detail: otherMissing.map((i) => `${i.secret}: ${i.unlocks}`).join(" · "),
        acts: [h("a", { class: "btn small", href: "#/settings/secrets" }, "Settings")] });
    }
    const wp = (su.wordpress || []).filter((w) => !w.set && (!only || w.site === only));
    if (wp.length) {
      items.push({ group: "setup", tone: "muted", icon: "key", title: wp.length === 1 ? `WordPress fixer is off on ${siteName(wp[0].site)}` : `WordPress fixer is off on ${wp.length} sites`,
        detail: `No ${wp.length === 1 ? wp[0].secret : "WP_AUTH_<DOMAIN>"} secret in the last run, so fixes and approved refreshes cannot be saved there.`,
        acts: [h("a", { class: "btn small", href: "#/settings/secrets" }, "How to connect")] });
    }
    const problemTitle = { index_coverage: "Google index coverage loss", gsc_coverage: "Search Console coverage" };
    for (const p of su.problems || []) {
      if (only && !(p.sites || []).includes(only)) continue;
      items.push({ group: "setup", tone: "warn", icon: "alert", title: problemTitle[p.kind] || "Search data is stale or missing", detail: p.text,
        acts: [h("a", { class: "btn small", href: "#/settings/data" }, "Data sources")] });
    }
    return items;
  }
  const openDecisions = (only) => inbox(only).filter((i) => i.group === "decision" && !i.sent).length;
  function inboxList(items, emptyText) {
    if (!items.length) return h("div", { class: "inbox-empty" }, h("span", { class: "kind t-good" }, icon("check")), emptyText || "Nothing needs your decision.");
    return h("ul", { class: "inbox" }, items.map((it) => h("li", null,
      h("span", { class: "kind t-" + it.tone }, icon(it.icon)),
      h("div", { class: "min0" }, h("div", { class: "title" }, it.title), it.detail ? h("div", { class: "detail" }, it.detail) : null,
        it.basis ? h("div", { class: "detail basis" }, it.basis) : null,
        it.meta && it.meta.filter(Boolean).length ? h("div", { class: "meta" }, it.meta) : null),
      h("div", { class: "acts" }, it.acts || []))));
  }
  function health(s) {
    const sig = [];
    const ix = s.index ? s.index.rate : null;
    const blocked = ((s.crawler || {}).blocked_ai || []).length;
    if (blocked) sig.push([3, "bad", `${blocked} AI bot${blocked === 1 ? "" : "s"} blocked`]);
    if (ix !== null && ix !== undefined) {
      if (ix < 0.25) sig.push([3, "bad", `${pct(ix)} indexed`]);
      else if (ix < 0.6) sig.push([2, "warn", `${pct(ix)} indexed`]);
    }
    for (const [name, w] of [["Google", (s.search || {}).google], ["Bing", (s.search || {}).bing]]) {
      const r = w ? change(w.clicks, w.prior) : null;
      if (r !== null && r <= -0.25 && w.prior >= 20) sig.push([2, "warn", `${name} clicks ${signed(r)}`]);
    }
    const stale = Object.entries(s.data_status || {}).filter(([, v]) => v && v !== "ok").length;
    if (stale) sig.push([1, "warn", `${stale} data source${stale === 1 ? "" : "s"} stale`]);
    sig.sort((a, b) => b[0] - a[0]);
    if (sig.length) return { tone: sig[0][1], text: sig[0][2], all: sig.map((x) => x[2]) };
    return { tone: "good", text: ix !== null && ix !== undefined ? `${pct(ix)} indexed` : "No flags", all: [] };
  }
  function topAction(domain) {
    return openActions("", domain).find((a) => execOf(a) !== "info") || null;
  }
  function indexPriorOf(s) {
    const cutoff = daysBefore(DATA.today, 7);
    const earlier = (s.index_history || []).filter((x) => String(x[0]) <= cutoff && x[2]);
    if (!earlier.length) return null;
    const [d, i, t] = earlier[earlier.length - 1];
    return { indexed: i, total: t, rate: t ? i / t : null, date: d };
  }
  function scope(one) {
    const since = daysBefore(DATA.today, 6);
    if (one) {
      const s = one.search || {};
      const acts = DATA.actions.filter((a) => a.site === one.domain);
      return {
        google: s.google, bing: s.bing, ai: s.ai, index: one.index, indexPrior: indexPriorOf(one), answers: one.answers7 || {},
        actions: one.open_actions, added7: acts.filter((a) => String(a.added || "") >= since).length,
        closed7: acts.filter((a) => a.status === "done" && String(a.done || "") >= since).length, plan: one.plan_clicks,
        gSeries: series(s.daily && s.daily.google), bSeries: series(s.daily && s.daily.bing), name: one.name,
      };
    }
    const p = DATA.portfolio;
    return {
      google: p.google, bing: p.bing, ai: p.ai,
      index: p.index_total ? { indexed: p.indexed, total: p.index_total, rate: p.indexed / p.index_total } : null,
      indexPrior: p.index_prior, answers: { answers: p.answers7, named_rate: p.named_rate7, cited_rate: p.cited_rate7 },
      actions: p.open_actions, added7: p.actions_added7, closed7: p.actions_closed7, plan: p.plan_clicks,
      gSeries: sumSeries(DATA.sites.map((s) => series(s.search && s.search.daily && s.search.daily.google))),
      bSeries: sumSeries(DATA.sites.map((s) => series(s.search && s.search.daily && s.search.daily.bing))),
      name: `${DATA.sites.length} sites`,
    };
  }

  /* ---------------- Today ---------------- */
  function deltaChip(cur, prior, noPrior) {
    if (prior === null || prior === undefined) return h("span", { class: "delta none" }, noPrior || "no prior window yet");
    const r = change(cur, prior);
    if (r === null) return h("span", { class: "delta none" }, prior === 0 ? "prior was 0" : "—");
    const dir = Math.abs(r) < 0.005 ? "flat" : r > 0 ? "up" : "down";
    return h("span", { class: "delta " + dir }, (dir === "up" ? "▲ " : dir === "down" ? "▼ " : "") + signed(r), h("span", { class: "sr" }, " vs the prior 28 days"));
  }
  function kpi(o) {
    return h("div", { class: "kpi" },
      h("div", { class: "label" }, o.swatch ? h("span", { class: "swatch " + o.swatch, "aria-hidden": "true" }) : null, o.label),
      o.off ? [h("div", { class: "value off" }, o.off), o.fix ? h("div", { class: "sub" }, o.fix) : null]
        : [h("div", { class: "value" }, o.value, o.unit ? h("small", null, o.unit) : null), o.trend ? h("div", { class: "trend-row" }, o.trend) : null,
          o.sub ? h("div", { class: "sub" }, o.sub) : null],
      o.chart || null);
  }
  /* AI visibility from data the engine already has (data.json ai_visibility, docs contract B): GA4 AI-assistant sessions over
     28 days vs the 28 before, page eligibility and Bing AI citations. Missing stays missing; sessions are never added
     to clicks or money; under 10 sessions is too_few and is never turned into a % change. */
  const AI_FEW = 10;
  function aiVisRows(only) {
    const A = DATA.ai_visibility || {};
    return (only ? [only] : DATA.sites.map((s) => s.domain)).map((d) => ({ ...(A[d] && typeof A[d] === "object" ? A[d] : { status: "missing" }), site: d }));
  }
  const aiHas = (r) => r.status === "measured" || r.status === "too_few";
  function aiTotals(rows) {
    const have = rows.filter((r) => aiHas(r) && isNum(r.sessions));
    const el = rows.filter((r) => r.eligible && isNum(r.eligible.checked) && isNum(r.eligible.eligible));
    const bing = rows.filter((r) => r.bing_ai && r.bing_ai.status === "measured" && isNum(r.bing_ai.citations));
    const sum = (list, f) => list.reduce((n, r) => n + f(r), 0);
    const sessions = have.length ? sum(have, (r) => r.sessions) : null;
    // a prior is only summed when every site counted has one (a partial sum would fake a trend)
    const prior = have.length && have.every((r) => isNum(r.prior_sessions)) ? sum(have, (r) => r.prior_sessions) : null;
    const ends = have.map((r) => (r.period || {}).end).filter(Boolean).sort(), starts = have.map((r) => (r.period || {}).start).filter(Boolean).sort();
    return { sessions, prior, sites: have.length, rows: rows.length, start: starts[0] || null, end: ends[ends.length - 1] || null,
      status: sessions === null ? "missing" : have.length === 1 ? have[0].status : sessions < AI_FEW ? "too_few" : "measured",
      eligible: el.length ? { checked: sum(el, (r) => r.eligible.checked), eligible: sum(el, (r) => r.eligible.eligible), sites: el.length } : null,
      bing: bing.length ? { citations: sum(bing, (r) => r.bing_ai.citations), sites: bing.length } : null,
      losses: rows.reduce((n, r) => n + (r.losses || []).length, 0),
      // losses are a count only when every site was judged; a held or missing site would make 0 read as "nothing lost"
      lossesJudged: rows.length > 0 && rows.every((r) => r.losses_status === "evaluated"),
      lossesHeld: rows.some((r) => r.losses_status === "held") };
  }
  // the sites whose losses were not judged, with why: "held (reason)" or "missing (reason)"
  function lossesUnjudged(rows) {
    return rows.filter((r) => r.losses_status !== "evaluated").map((r) => `${siteName(r.site)}: ${r.losses_status === "held" ? "not judged (held)" : "missing"}` +
      (r.losses_reason ? ` (${r.losses_reason})` : ""));
  }
  const fewText = (n) => `too few to judge: ${num(n)} session${n === 1 ? "" : "s"}, under ${AI_FEW}`;
  function aiSessionsKpi(one, ga4) {
    const label = "AI-assistant sessions · 28d vs prior";
    const t = aiTotals(aiVisRows(one ? one.domain : ""));
    if (t.status === "missing") {
      // no geo ai_visibility yet: GA4's own AI-referral window, when the search pull has one
      if (ga4 && isNum(ga4.sessions)) {
        return kpi({ label, value: num(ga4.sessions), trend: ga4.sessions < AI_FEW ? badge(fewText(ga4.sessions), "muted") : deltaChip(ga4.sessions, ga4.prior, "prior 28 days not in GA4 pull"),
          sub: `GA4 AI referrals${ga4.end ? " to " + fmtDay(ga4.end) : ""}`, chart: h("p", { class: "note flush" }, h("a", { href: "#/ai" }, "AI visibility")) });
      }
      return kpi({ label, off: "Not measured yet", fix: h("a", { href: "#/ai" }, "Measured from GA4 by the geo step") });
    }
    const few = t.status === "too_few";
    return kpi({ label, value: num(t.sessions), unit: "sessions",
      trend: few ? badge(fewText(t.sessions), "muted") : deltaChip(t.sessions, t.prior, "prior 28 days not covered"),
      sub: [few ? (isNum(t.prior) ? `prior 28 days: ${num(t.prior)} · not compared · ` : "not compared · ") : isNum(t.prior) ? `vs ${num(t.prior)} before · ` : "",
        one ? "" : `${t.sites} of ${t.rows} sites · `, t.end ? "to " + fmtDay(t.end) : ""].join(""),
      chart: h("p", { class: "note flush" }, h("a", { href: "#/ai" }, "By source and page")) });
  }
  function aiEligibleKpi(one) {
    const label = "AI-eligible important pages";
    const e = aiTotals(aiVisRows(one ? one.domain : "")).eligible;
    if (!e || !e.checked) return kpi({ label, off: "Not checked yet", fix: "Indexed, open to AI search bots and answer-first: checked by the geo step" });
    return kpi({ label, value: `${num(e.eligible)} of ${num(e.checked)}`, sub: "Indexed by Google, open to AI search bots and answer-first",
      chart: h("div", { class: "kpi-bar" }, bar(e.eligible / e.checked)) });
  }
  function kpiGrid(one) {
    const sc = scope(one);
    const g = sc.google, b = sc.bing, ai = sc.ai, ix = sc.index, a = sc.answers || {};
    const fix = (text) => h("a", { href: "#/settings/secrets" }, text);
    const cards = [];
    cards.push(g ? kpi({ label: "Google organic clicks · 28d", swatch: "g", value: num(g.clicks), trend: deltaChip(g.clicks, g.prior, "prior 28 days not pulled"),
      sub: `${g.prior !== null && g.prior !== undefined ? `vs ${num(g.prior)} before · ` : ""}to ${fmtDay(g.end)}`,
      chart: chart([{ name: "Google", cls: "s1", points: sc.gSeries }], { area: true, height: 44, label: `Google clicks per day, last ${sc.gSeries.length} days` }) })
      : kpi({ label: "Google organic clicks · 28d", swatch: "g", off: "Not connected", fix: fix("Connect Search Console (GSC_SERVICE_ACCOUNT_JSON)") }));
    cards.push(b ? kpi({ label: "Bing organic clicks · 28d", swatch: "b", value: num(b.clicks), trend: deltaChip(b.clicks, b.prior, "prior 28 days not pulled"),
      sub: `${b.prior !== null && b.prior !== undefined ? `vs ${num(b.prior)} before · ` : ""}to ${fmtDay(b.end)}`,
      chart: chart([{ name: "Bing", cls: "s2", points: sc.bSeries }], { height: 44, label: `Bing clicks per day, last ${sc.bSeries.length} days` }) })
      : kpi({ label: "Bing organic clicks · 28d", swatch: "b", off: "Not connected", fix: fix("Connect Bing Webmaster (BING_API_KEY)") }));
    if (ix && ix.total) {
      const pr = sc.indexPrior;
      const pts = pr && pr.rate !== null && pr.rate !== undefined ? Math.round((ix.rate - pr.rate) * 100) : null;
      cards.push(kpi({ label: "Sitemap URLs indexed by Google", value: pct(ix.rate), sub: `${num(ix.indexed)} of ${num(ix.total)} sitemap URLs`,
        trend: pts === null ? h("span", { class: "delta none" }, "no earlier check to compare")
          : h("span", { class: "delta " + (pts > 0 ? "up" : pts < 0 ? "down" : "flat") }, `${pts > 0 ? "+" : pts < 0 ? "−" : "±"}${Math.abs(pts)} pts since ${fmtDay(pr.date)}`),
        chart: h("div", { class: "kpi-bar" }, bar(ix.rate)) }));
    } else cards.push(kpi({ label: "Sitemap URLs indexed by Google", off: "No URL Inspection data", fix: fix("Needs GSC_SERVICE_ACCOUNT_JSON") }));
    cards.push(aiSessionsKpi(one, ai), aiEligibleKpi(one));
    // answer-engine rates only where an answer tracker actually ran; no key is asked for anywhere else
    if (a.answers > 0) {
      cards.push(kpi({ label: "AI answer visibility · 7d", value: pct(a.named_rate), unit: "named", trend: badge(`${pct(a.cited_rate)} cited`, "info"),
        sub: `${num(a.answers)} answers across the tracked engines` }));
    }
    cards.push(kpi({ label: "Open actions", value: num(sc.actions), sub: `${num(sc.added7)} added · ${num(sc.closed7)} closed in 7 days`,
      trend: h("a", { href: "#/actions", class: "small-link" }, "See the list") }));
    cards.push(sc.plan !== null && sc.plan !== undefined
      ? kpi({ label: "90-day plan", value: "+" + num(sc.plan), unit: "est. clicks/mo", sub: "Organic clicks a month after confidence haircuts (est.), not a forecast" })
      : kpi({ label: "90-day plan", off: "No plan yet", fix: "Built every Monday from the Search Console findings" }));
    return h("div", { class: "kpis" }, cards);
  }
  function clicksWord(w) {
    if (!w) return "no data";
    const r = change(w.clicks, w.prior);
    return [h("strong", null, `${num(w.clicks)} clicks`), r === null ? "" : ` (${signed(r)})`];
  }
  function hero(one) {
    const dec = openDecisions(one ? one.domain : "");
    const lr = DATA.last_run, sc = scope(one);
    const bits = [];
    bits.push(dec ? [h("strong", null, `${dec} decision${dec === 1 ? "" : "s"}`), dec === 1 ? " waits for you." : " wait for you."] : "Nothing waits for your decision.");
    const fr = runFreshness();
    if (lr && lr.finished) bits.push([" The last autopilot run ", h("strong", null, lr.outcome === "success" ? "succeeded" : `ended: ${lr.outcome || "unknown"}`), ` ${rel(lr.finished)}.`]);
    if (fr.tone !== "good") bits.push([" ", h("strong", null, fr.text)]);
    if (sc.google || sc.bing) bits.push([" Over 28 days Google sent ", clicksWord(sc.google), " and Bing ", clicksWord(sc.bing), ", each vs the 28 days before."]);
    const problems = (DATA.setup.problems || []).length;
    if (problems && !one) bits.push(` ${problems} data source${problems === 1 ? " is" : "s are"} stale or missing.`);
    const trouble = runTrouble(), errs = trouble.errs.length + trouble.stuck.length;
    const tone = (lr && lr.outcome && lr.outcome !== "success") || errs || fr.tone === "bad" ? "bad" : dec || problems || fr.tone === "warn" ? "warn" : "good";
    return h("section", { class: "hero tone-" + tone, "aria-label": "Status" }, h("p", { class: "hero-line" }, bits),
      h("p", { class: "hero-meta" }, `Data as of ${fmtDay(DATA.today)} · ${one ? one.name : DATA.sites.length + " sites"} · built ${rel(DATA.generated)}`));
  }
  function upcoming(n) {
    const now = Date.now();
    return ((DATA.schedule || {}).next || []).filter((r) => Date.parse(r.at) > now).slice(0, n);
  }
  function dailySteps() {
    const mornings = ((DATA.schedule || {}).week || []).map((w) => new Set(w.morning || []));
    if (!mornings.length) return new Set();
    // "the morning chain": steps on at least 5 of the 7 mornings (Reddit runs on weekdays only)
    const all = new Set(mornings.flatMap((m) => [...m]));
    return new Set([...all].filter((s) => mornings.filter((m) => m.has(s)).length >= Math.min(5, mornings.length)));
  }
  function slotSummary(r) {
    if (r.slot === "afternoon" || (r.steps || []).length <= 2) return (r.steps || []).map((s) => STEP[s] || s).join(", ") || "nothing scheduled";
    const base = dailySteps();
    const extra = (r.steps || []).filter((s) => !base.has(s)).map((s) => STEP[s] || s);
    return `Morning chain (${(r.steps || []).length} steps)` + (extra.length ? ` plus ${extra.join(", ")}` : "");
  }
  /* Run freshness, computed in the browser at view time: a build can be hours old, so "succeeded" alone says nothing
     about whether the engine still runs. Slots are due from 05:00 and 15:00 in the engine's timezone (schedule.due). */
  const H = 3600e3;
  function zoneParts(t, zone) {
    const p = {};
    for (const x of new Intl.DateTimeFormat("en-US", { timeZone: zone, hourCycle: "h23", year: "numeric", month: "numeric", day: "numeric", hour: "numeric", minute: "numeric", second: "numeric" })
      .formatToParts(new Date(t))) p[x.type] = +x.value;
    return p;
  }
  // the UTC instant of a wall-clock hour in `zone` (two passes settle a DST change)
  function zonedTime(y, m, d, hour, zone) {
    const wall = Date.UTC(y, m - 1, d, hour);
    let t = wall;
    for (let i = 0; i < 2; i++) { const p = zoneParts(t, zone); t = wall - (Date.UTC(p.year, p.month - 1, p.day, p.hour % 24, p.minute, p.second) - Math.floor(t / 1000) * 1000); }
    return t;
  }
  function dueSlots(now) {
    const hours = ((DATA.schedule || {}).due || []).filter((s) => s && isNum(s.hour));
    const slots = hours.length ? hours : [{ slot: "morning", hour: 5 }, { slot: "afternoon", hour: 15 }];
    let zone = tz();
    try { zoneParts(now, zone); } catch (e) { zone = "UTC"; }
    const p = zoneParts(now, zone), list = [];
    for (let k = -2; k <= 1; k++) {
      const d = new Date(Date.UTC(p.year, p.month - 1, p.day + k));
      for (const s of slots) list.push({ slot: s.slot, at: zonedTime(d.getUTCFullYear(), d.getUTCMonth() + 1, d.getUTCDate(), s.hour, zone) });
    }
    list.sort((a, b) => a.at - b.at);
    return { last: list.filter((x) => x.at <= now).pop() || null, next: list.find((x) => x.at > now) || null };
  }
  const ageText = (ms) => (ms < 48 * H ? `${Math.max(1, Math.round(ms / H))} h` : `${Math.round(ms / (24 * H))} days`);
  const hhmm = (t) => { try { return new Intl.DateTimeFormat("en-GB", { timeZone: tz(), hour: "2-digit", minute: "2-digit" }).format(new Date(t)); } catch (e) { return new Date(t).toISOString().slice(11, 16) + " UTC"; } };
  // tone: good | warn (a due slot passed 3+ h ago with no run finished after it) | bad (no run for 26+ h, or none recorded)
  function runFreshness(now) {
    now = now || Date.now();
    const lr = DATA.last_run, fin = lr && Date.parse(lr.finished);
    const { last, next } = dueSlots(now);
    if (!lr || isNaN(fin)) return { tone: "bad", short: "no run recorded", text: "No autopilot run is recorded (data/last-run.json).", last, next };
    const age = now - fin;
    if (age > 26 * H) return { tone: "bad", short: `no run for ${ageText(age)}`, text: `No run has finished for ${ageText(age)} (over 26 h): the autopilot is not running.`, last, next, age };
    if (last && fin < last.at && now - last.at > 3 * H) {
      return { tone: "warn", short: `missed the ${hhmm(last.at)} slot`, last, next, age,
        text: `The ${last.slot} slot was due at ${hhmm(last.at)} ${city()}, ${ageText(now - last.at)} ago, and no run has finished since.` };
    }
    return { tone: "good", short: "on schedule", text: "", last, next, age };
  }
  function nextDueText(fr) {
    return fr.next ? `next slot ${fr.next.slot} at ${hhmm(fr.next.at)} ${city()} (in ${ageText(fr.next.at - Date.now())})` : "";
  }
  // contract D: the engine's own record of its slots (doctor, data/connections.json freshness.autopilot)
  function autopilotRecord() {
    const ap = ((DATA.connections || {}).freshness || {}).autopilot;
    if (!ap || typeof ap !== "object") return null;
    const stale = ap.stale === true || ap.status === "stale";
    return h("div", { class: "meta" }, badge(stale ? "engine record: stale" : `engine record: ${ap.status || "ok"}`, stale ? "warn" : "good"), " ",
      `last morning ${ap.last_morning ? fmtDay(ap.last_morning) : "none recorded"} · last afternoon ${ap.last_afternoon ? fmtDay(ap.last_afternoon) : "none recorded"}`,
      isNum(ap.age_days) ? ` · ${num(ap.age_days)} day${ap.age_days === 1 ? "" : "s"} old (expected every ${num(ap.cadence_days || 1)})` : "",
      (DATA.connections || {}).checked ? ` · as of the data check of ${fmtDay(DATA.connections.checked)}` : "");
  }
  // the engine's own clock (aeo-tick.yml): it writes no record, so its last tick is not in this build; GitHub has it
  function tickLine() {
    const t = (DATA.schedule || {}).tick, lr = DATA.last_run;
    if (!t) return null;
    return h("p", { class: "note flush" }, "Own clock: the AEO tick workflow re-arms itself about every hour and starts the autopilot when a slot is due",
      t.rearm ? ` (its cron ${t.rearm} restarts a broken chain)` : "", ". ",
      lr && lr.event === "wake" ? "The last run was started by it. " : "",
      "Its own last tick is not recorded in this build", t.url ? [": ", link(t.url, "see it on GitHub")] : "", ".");
  }
  const EVENT = { schedule: "scheduled", wake: "clock wake-up", workflow_dispatch: "started by hand" };
  function lastRunBlock() {
    const lr = DATA.last_run;
    const fr = runFreshness();
    if (!lr || !lr.finished) return [h("p", { class: "note" }, "No run recorded yet (data/last-run.json)."), autopilotRecord(), tickLine()];
    const ok = lr.outcome === "success";
    const outTone = ok ? "good" : lr.outcome === "cancelled" ? "warn" : "bad";
    const tone = [outTone, fr.tone].includes("bad") ? "bad" : [outTone, fr.tone].includes("warn") ? "warn" : "good";
    return [h("div", { class: "run-status" }, h("span", { class: "big-dot " + tone, "aria-hidden": "true" }),
      h("div", { class: "min0" }, h("div", null, h("strong", null, ok ? "Succeeded" : cap(lr.outcome || "unknown")), ` ${rel(lr.finished)}`,
        fr.tone !== "good" ? [" ", badge(fr.short, fr.tone)] : null),
        fr.text ? h("div", { class: "run-warn t-" + fr.tone }, fr.text) : null,
        h("div", { class: "meta" }, `Run #${lr.run_number || "?"} · ${EVENT[lr.event] || lr.event || ""} · ${fmtWhen(lr.finished)} ${city()}`, " · ", link(lr.url, "open run")),
        fr.next ? h("div", { class: "meta" }, cap(nextDueText(fr))) : null,
        autopilotRecord())),
      tickLine()];
  }
  function tile(label, v, missing) {
    return h("div", { class: "tile" }, h("div", { class: "n" + (v === null || v === undefined ? " off" : "") }, v === null || v === undefined ? (missing || "not recorded") : num(v)), h("div", { class: "l" }, label));
  }
  function fixesMissing() {
    const wp = (DATA.setup || {}).wordpress || [];
    return wp.length && wp.every((w) => !w.set) ? "fixer off: no WP secret" : "no fixer log yet";
  }
  function activityTiles() {
    const a = DATA.activity || {};
    return h("div", { class: "tiles" },
      tile("Fixes saved to WordPress", a.fixes_saved, fixesMissing()),
      tile("URLs submitted to Bing", a.bing_submitted, "no submission log"),
      tile(isNum(a.refreshes_saved) && a.refreshes_saved > 0 ? `Refreshes live (${num(a.refreshes_saved)} saved, not seen live)` : "Refreshes live",
        a.refreshes_published, "none drafted yet"),
      tile("Actions closed", a.actions_closed));
  }
  function runNowButton(cls) {
    return h("button", { type: "button", class: "btn " + (cls || ""), onclick: (e) => (viaGitHub() ? runOnGitHub() : openRunMenu(e.currentTarget)) }, icon("play"), "Run now");
  }
  function autopilotCard() {
    const next = upcoming(3);
    return h("section", { class: "card", "aria-labelledby": "ap-h" },
      h("div", { class: "card-head" }, h("h2", { id: "ap-h" }, "Autopilot"), h("a", { href: "#/autopilot", class: "small-link" }, "Runs & schedule")),
      lastRunBlock(),
      h("h3", { class: "mini-h" }, `Next runs (${city()})`),
      next.length ? h("ul", { class: "next-runs" }, next.map((r) => h("li", null, h("span", { class: "when" }, fmtWhen(r.at)), h("span", { class: "what" }, slotSummary(r)))))
        : h("p", { class: "note" }, "No upcoming run in this build's schedule. Rebuild the dashboard to refresh it."),
      h("h3", { class: "mini-h" }, `Last 7 days (since ${fmtDay((DATA.activity || {}).since)})`),
      activityTiles(),
      h("div", { class: "row-actions" }, runNowButton("primary"), h("a", { class: "btn", href: "#/decisions" }, "Decisions")));
  }
  function clicksCard(one) {
    const sc = scope(one);
    const bands = updateBands();
    const first = [sc.gSeries, sc.bSeries].map((s) => (s.find((p) => p[1] !== null && p[1] !== undefined) || [])[0]).filter(Boolean).sort()[0];
    const c = chart([{ name: "Google", cls: "s1", points: sc.gSeries }, { name: "Bing", cls: "s2", points: sc.bSeries }],
      { interactive: true, grid: true, height: 200, area: true, bands, label: `Organic clicks per day for ${sc.name}, Google and Bing, last 90 days`, emptyText: "No daily search data yet." });
    return h("section", { class: "card section", "aria-labelledby": "clicks-h" },
      h("div", { class: "card-head" }, h("div", null, h("h2", { id: "clicks-h" }, "Organic clicks per day"),
        h("p", { class: "meta" }, "Google Search Console and Bing Webmaster daily totals, 90 days. Shown side by side, never added.")),
      legend([["g", "Google"], ["b", "Bing"]])), c, c ? bandNote(c.bands, first) : null);
  }

  /* ---------------- run failures (C7), Google phase (C1), unlock next ---------------- */
  // the errors still open across recent runs (C7; site.py keeps each until a later run did that step cleanly)
  // and the autopilot slots that started but wrote no summary
  function runTrouble() {
    const ls = DATA.last_summary || {};
    return { ls, errs: Array.isArray(ls.errors) ? ls.errors : [], stuck: Array.isArray(ls.unfinished) ? ls.unfinished : [] };
  }
  function failureBanner() {
    const { ls, errs, stuck } = runTrouble();
    if (!errs.length && !stuck.length) return null;
    const n = ls.error_count || errs.length;
    const runOf = (e) => `${e.slot || "the"} run of ${fmtDay(e.day)}`;
    const runs = [...new Set(errs.map((e) => e.run || ls.name))];
    const steps = [...new Set(errs.map((e) => STEP[e.step] || e.step).filter(Boolean))];
    // one line per step and error text: the same failure on 6 sites is one line, not 6
    const groups = new Map();
    for (const e of errs) {
      const k = e.step + "|" + e.error;
      if (!groups.has(k)) groups.set(k, { step: e.step, error: e.error, sites: [], runs: new Set(), files: new Set() });
      if (e.site) groups.get(k).sites.push(e.site);
      groups.get(k).runs.add(runOf(e.day ? e : ls));
      if (e.run || ls.name) groups.get(k).files.add(e.run || ls.name);
    }
    const lines = [...groups.values()];
    const where = (g) => (g.sites.length > 1 ? `${g.sites.length} sites` : g.sites.length ? siteName(g.sites[0]) : "all sites");
    const head = [];
    if (n) head.push(runs.length > 1 ? `${n} open error${n === 1 ? "" : "s"} from ${runs.length} runs` : `${n} error${n === 1 ? "" : "s"} in the ${runOf(errs[0].day ? errs[0] : ls)}`);
    if (stuck.length) head.push(`${stuck.length} run${stuck.length === 1 ? "" : "s"} with no summary`);
    const todo = [];
    // each unfinished run with its own attempt count: "the morning run of Dec 1 (started 2 times)"
    const stuckRuns = stuck.map((r) => runOf(r) + (r.attempts > 1 ? ` (started ${r.attempts} times)` : "")).join(" and the ");
    const one = stuck.length === 1;
    if (stuck.length) todo.push(`open the run log of the ${stuckRuns}: ${one ? "it" : "each"} started but wrote no summary (${one ? "it" : "they"} crashed or timed out), so ${one ? "its" : "their"} steps may not have run`);
    if (n) todo.push(`fix the cause of each error below, then run ${steps.length === 1 ? "that step" : "those steps"} again (${steps.join(", ")})`);
    // the lines past the first 4: name the run files that hold them
    const hidden = [...new Set(lines.slice(4).flatMap((g) => [...g.files]))].map((f) => `data/runs/${f}.json`);
    const aside = Array.isArray(ls.set_aside) ? ls.set_aside.length : 0;
    return h("section", { class: "banner bad", "aria-labelledby": "fail-h" },
      h("div", { class: "banner-head" }, icon("alert"), h("h2", { id: "fail-h" }, head.join(" · "))),
      h("p", null, h("strong", null, "Do next: "), todo.join("; ") + ". Until then that work is missing."),
      lines.length ? h("ul", { class: "plain" }, lines.slice(0, 4).map((g) => h("li", { title: g.sites.map(siteName).join(", ") || null },
        h("strong", null, `${STEP[g.step] || g.step} · ${where(g)}: `), g.error, runs.length > 1 ? h("span", { class: "meta" }, ` (${[...g.runs].join(", ")})`) : null))) : null,
      lines.length > 4 ? h("p", { class: "note flush" }, `${lines.length - 4} more in ${hidden.length ? hidden.join(", ") : "Runs & schedule"}.`) : null,
      aside ? h("p", { class: "note flush" }, `${aside} older error${aside === 1 ? " is" : "s are"} set aside: on a paused site, a site no longer in sites.yaml or a step switched off there, so no run will redo ${aside === 1 ? "it" : "them"}.`) : null,
      h("div", { class: "row-actions" }, actionsUrl() ? link(actionsUrl(), "Open the runs on GitHub", "btn small") : null,
        h("a", { class: "btn small", href: "#/autopilot" }, "Runs & schedule"), runNowButton("small")));
  }
  const PHASE = {
    quiet: ["good", "No Google update rolling out"], preannounced: ["info", "Update announced"],
    rolling_out: ["warn", "Update rolling out"], settling: ["warn", "Update finished, data settling"],
  };
  function phaseLine(p) {
    if (p.state === "rolling_out") return `Judge ranking changes 7 days after it completes${p.eval_from ? `: from ${fmtDay(p.eval_from)}` : ""}.`;
    if (p.state === "settling") return `Judge ranking changes from ${fmtDay(p.eval_from)}.`;
    if (p.state === "preannounced") return "Google has announced it without a start date. Changes measured now fall before it.";
    return "Changes measured now are outside any update window.";
  }
  function phaseBlock(compact) {
    const g = DATA.google || {}, p = g.phase;
    if (!p) return h("p", { class: "note" }, "No update data yet. The engine reads Google's Search Status Dashboard once a day (", h("code", null, "python -m aeo updates"), ").");
    const [tone, label] = PHASE[p.state] || ["muted", cap(p.state)];
    return h("div", { class: "phase" },
      h("div", { class: "pill-list" }, badge(label, tone), p.update ? h("strong", null, p.update) : null),
      h("p", null, phaseLine(p)),
      p.url ? h("p", { class: "note flush" }, link(p.url, "Google's status page for this update")) : null,
      compact ? null : h("p", { class: "note" }, "Google's guidance: wait until an update has finished, then compare at least a week of data before and after (",
        link(G.stay, "stay informed"), ", ", link(G.core, "core updates"), ")."));
  }
  function googleCard() {
    const g = DATA.google || {};
    const docs = (g.docs || []).slice(0, 2);
    return h("section", { class: "card", "aria-labelledby": "gu-h" },
      h("div", { class: "card-head" }, h("h2", { id: "gu-h" }, "Google updates"), h("a", { href: "#/google", class: "small-link" }, "Details")),
      phaseBlock(true),
      docs.length ? [h("h3", { class: "mini-h" }, "Latest Search Central changes"),
        h("ul", { class: "plain doc-list" }, docs.map((d) => h("li", null, h("span", { class: "d" }, fmtDay(d.date)), link(d.url, d.title))))] : null);
  }
  // the setup steps still open, most valuable first; remote control comes from this page's own session check
  function unlockItems() {
    const items = (DATA.unlock || []).slice();
    // acting through GitHub needs no setup, so the control API is not a step to do then
    if (remote.checked && !remote.write && !viaGitHub()) {
      items.push({ key: "remote", title: "Remote control (Cloudflare Access)", state: remote.available ? "missing" : "unknown", detail: remote.reason,
        unlocks: "Approve refreshes, close actions and start runs from this page on any device, behind your own login",
        commands: [".venv\\Scripts\\python.exe infra\\setup_remote.py --emails you@example.com"] });
    }
    return items;
  }
  function unlockList(items) {
    return h("ol", { class: "unlock" }, items.map((u) => h("li", null,
      h("div", { class: "u-head" }, h("strong", null, u.title), badge(u.state === "missing" ? "not set" : "not checked", u.state === "missing" ? "warn" : "muted")),
      h("p", null, u.unlocks + "."),
      u.detail ? h("p", { class: "note flush" }, cap(u.detail) + ".") : null,
      (u.commands || []).map((c) => codeBlock(c)))));
  }
  function unlockCard(limit) {
    const items = unlockItems();
    if (!items.length) return null;
    const shown = limit ? items.slice(0, limit) : items;
    return h("section", { class: "card section", "aria-labelledby": "un-h" },
      h("div", { class: "card-head" }, h("div", null, h("h2", { id: "un-h" }, "Unlock next"),
        h("p", { class: "meta" }, "Each step switches on more of the engine. Most valuable first; run the command in the repository folder (PowerShell).")),
        limit && items.length > limit ? h("a", { href: "#/settings/unlock", class: "small-link" }, `All ${items.length}`) : null),
      unlockList(shown));
  }
  function siteCard(s) {
    const g = (s.search || {}).google, b = (s.search || {}).bing, hl = health(s);
    const top = topAction(s.domain), issue = !top && (s.top_issues || [])[0];
    const mini = (w) => {
      if (!w) return h("span", { class: "mini-delta none" }, "not connected");
      const r = change(w.clicks, w.prior);
      return h("span", { class: "mini-delta " + (r === null ? "none" : r > 0.005 ? "up" : r < -0.005 ? "down" : "none") }, r === null ? "no prior" : signed(r));
    };
    const metric = (label, sw, n, extra) => h("div", { class: "m" }, h("div", { class: "l" }, sw ? h("i", { class: "swatch " + sw, "aria-hidden": "true" }) : null, label), h("div", { class: "n" }, n, extra));
    const href = "#/site/" + encodeURIComponent(s.domain);
    return h("article", { class: "card site-card", "aria-labelledby": "sc-" + s.domain.replace(/\W/g, "") },
      h("div", { class: "card-head" },
        h("div", { class: "min0" }, h("h3", { id: "sc-" + s.domain.replace(/\W/g, "") }, h("a", { href }, s.name)), h("p", { class: "meta" }, link("https://" + s.domain + "/", s.domain))),
        h("div", { class: "pill-list right" }, s.paused ? badge("Paused", "muted") : null, h("span", { class: "badge b-" + hl.tone, title: hl.all.join(" · ") || "No flags" }, hl.text))),
      h("div", { class: "site-metrics" },
        metric("Google 28d", "g", g ? num(g.clicks) : "—", mini(g)),
        metric("Bing 28d", "b", b ? num(b.clicks) : "—", mini(b)),
        metric("Indexed", null, s.index ? pct(s.index.rate) : "—", s.index ? null : h("span", { class: "mini-delta none" }, "no data"))),
      s.index ? bar(s.index.rate) : null,
      chart([{ name: "Google", cls: "s1", points: series(((s.search || {}).daily || {}).google) }, { name: "Bing", cls: "s2", points: series(((s.search || {}).daily || {}).bing) }],
        { height: 48, label: `${s.name}: Google and Bing clicks per day, 90 days` }),
      h("div", { class: "do-next" }, h("div", { class: "mini-h flush" }, "Top issue"),
        h("div", { class: "clip" }, top ? top.action : issue ? `${issue.code.replace(/_/g, " ")} on ${num(issue.count)} pages` : "No open actions.")),
      h("div", { class: "foot" }, h("span", { class: "meta" }, `${num(s.open_actions)} open actions · AEO score ${s.score ?? "—"}`),
        h("a", { href, class: "btn small" }, "Open site", icon("arrow"))));
  }
  // "Next 5" (v13): the five highest-ranked open actions the engine or the owner can execute now. priority.sort_key
  // order (actionOrder), P1/P2 and valued rows first (in_focus), one row per cross-site template ask; never a
  // watch-only (info) row nor one held for a Google update (openActions leaves those out). Text nodes only.
  function nextFive(only) {
    const rows = collapseGroups(openActions("", only).filter((a) => execOf(a) === "auto" || execOf(a) === "owner"));
    return rows.map((a, i) => [a, i]).sort((x, y) => (inFocus(x[0]) === inFocus(y[0]) ? x[1] - y[1] : inFocus(x[0]) ? -1 : 1))
      .slice(0, 5).map((x) => x[0]);
  }
  function nextFiveCard(only) {
    const rows = nextFive(only), pm = pendingMap();
    const who = { auto: "Engine (automatic fix)", owner: "You" };
    return h("section", { class: "card", id: "next5", "aria-labelledby": "next5-h" },
      h("div", { class: "card-head" }, h("div", null, h("h2", { id: "next5-h" }, "Next 5"),
        h("p", { class: "meta" }, "The highest-ranked open actions that can be done now, by priority then est. value (P1/P2 and valued first). Watch-only rows and rows held for a Google update are left out."))),
      rows.length ? h("ol", { class: "plain next5" }, rows.map((a) => {
        const sent = pm.get("action|" + a.id);
        const value = isNum(a.value) ? `est. ${num(a.value)} ${UNIT[a.unit] || a.unit || ""}`.trim() + `, ${a.confidence || "low"} confidence` : "unvalued (no data supports an estimate)";
        const state_ = sent ? `${sent.decision} sent, applies on the next run` : `${a.status || "open"}${a.added ? " since " + fmtDay(a.added) : ""}`;
        return h("li", { class: "next5-row" },
          h("div", { class: "title" }, prioBadge(a), " ", a.action),
          h("div", { class: "note" }, `Evidence: ${a.evidence || a.basis || "none recorded"}`),
          membersList(a),
          h("div", { class: "meta" }, `Value: ${value} · Who: ${who[execOf(a)]} · State: ${state_} · ${siteName(a.site)}`));
      })) : h("p", { class: "note" }, "No open action can be done now."));
  }
  function todayView() {
    if (!DATA.sites.length) return [empty("No sites configured yet. Add them to sites.yaml, then", "python -m aeo daily")];
    const one = state.site ? siteRow(state.site) : null;
    const items = inbox(state.site, true, 5);
    const pick = (g) => items.filter((i) => i.group === g);
    const decisions = pick("decision");
    // decisions first, then your top actions by priority, then setup; sent decisions last. Never a watch-only (info) row.
    const shown = decisions.filter((i) => !i.sent).concat(pick("owner"), pick("setup"), decisions.filter((i) => i.sent)).slice(0, 10);
    const total = items.length - pick("owner").length + ownerTotal(state.site);
    const engine = openActions("auto", state.site).length, watching = openActions("info", state.site).length, held = heldActions(state.site).length;
    const sites = one ? [one] : DATA.sites;
    return [
      failureBanner(),
      helperDiagnosticBanner(one),
      hero(one),
      nextFiveCard(state.site),
      h("div", { class: "grid-2" },
        h("section", { class: "card", "aria-labelledby": "inbox-h" },
          h("div", { class: "card-head" }, h("div", null, h("h2", { id: "inbox-h" }, "Inbox"),
            h("p", { class: "meta" }, "Decisions waiting for you, then your top actions. ", remote.write ? "Buttons act directly." : viaGitHub() ? "Buttons open GitHub with the decision filled in." : "Buttons show the command or the GitHub route.")),
            h("a", { href: "#/decisions", class: "small-link" }, `All (${total})`)),
          inboxList(shown, "Nothing waits for you."),
          engine || watching || held ? h("p", { class: "note" }, engine ? `The engine will do ${plural(engine, "action")} on its own` : "",
            engine && watching ? " · " : "", watching ? `${plural(watching, "action")} watched, nothing to do yet` : "",
            (engine || watching) && held ? " · " : "", held ? `${plural(held, "action")} held for a Google update` : "", " (", h("a", { href: "#/decisions" }, "Inbox"), ").") : null),
        h("div", { class: "stack" }, googleCard(), autopilotCard())),
      kpiGrid(one),
      labStrip(one),
      clicksCard(one),
      intelSummaryCard(one),
      one ? null : unlockCard(3),
      block({ title: one ? "This site" : "Sites", sub: "Health names the biggest flag: index share, AI bots blocked, a 25%+ click drop (on 20+ prior clicks) or stale data. Lines: Google and Bing clicks per day." },
        h("div", { class: "cards" }, sites.map(siteCard))),
    ];
  }

  /* ---------------- Decisions ---------------- */
  function engineBlock(only) {
    const rows = openActions("auto", only);
    return block({ title: "Engine will do", sub: `${plural(rows.length, "action")} an automatic fix covers: the WordPress fixer does them on its own where it is switched on for the site. Dismiss one to stop it.` },
      card(inboxList(rows.slice(0, 10).map(actionItem), "Nothing is queued for the engine."),
        rows.length > 10 ? h("p", { class: "note" }, `${num(rows.length - 10)} more in `, h("a", { href: "#/actions" }, "Actions"), ".") : null));
  }
  function decisionsView() {
    const items = inbox(state.site, false, 10);
    const decisions = items.filter((i) => i.group === "decision" || i.group === "info"), setup = items.filter((i) => i.group === "setup");
    const owned = items.filter((i) => i.group === "owner"), ownedAll = ownerTotal(state.site);
    const pm = pendingMap();
    const pending = [...pm.values()].filter((d) => !state.site || String(d.target || "").split(":")[0] === state.site || d.kind === "refresh" || d.kind === "action");
    const applied = (DATA.decisions.applied || []);
    return [
      block({ title: "Waiting for you", sub: "Refreshes to approve, question-panel proposals and weekly report drafts. Nothing changes on a site until you decide." },
        card(inboxList(decisions, "Nothing waits for your decision."))),
      block({ title: "You decide or do", sub: `${num(owned.length)} of ${num(ownedAll)} open actions that need you, by priority (P1 first), then estimated value. Values are est., in their own unit, never added across units. ` +
          (state.ownerAll ? "Showing every open action." : `Showing P1/P2 and actions with an estimated gain of 1+ per 28 days${ownerHidden(state.site) ? `; ${num(ownerHidden(state.site))} more behind "Show all"` : ""}.`) + " An ask that is the same on several sites is one row.",
        actions: h("span", { class: "pill-list" }, ownerToggle(state.site), ownedAll > owned.length ? h("a", { class: "btn small", href: "#/actions" }, "All actions") : null) },
        card(inboxList(owned, "No open action needs you."))),
      engineBlock(state.site),
      block({ title: "Watching", sub: "Monitor-only findings: nothing to do until they change. Never in Today's list." },
        card(watchingBox(state.site, "Nothing is being watched."), heldBox(state.site))),
      block({ title: "Sent, waiting for the engine", sub: "Recorded decisions the engine has not applied yet. It applies them at the start of its next run (the control API starts one right away)." },
        pending.length ? table([
          { key: "at", label: "Sent", render: (d) => (d.at ? `${fmtWhen(d.at)} (${rel(d.at)})` : "—") },
          { key: "what", label: "Decision", cls: "title-cell", sort: (d) => describe(d), render: (d) => [h("div", null, describe(d)), h("div", { class: "url" }, `${d.kind} ${d.target} ${d.decision}`)] },
          { key: "by", label: "By", render: (d) => d.by || "—" },
          { key: "note", label: "Note", render: (d) => d.note || "—" },
        ], pending, { sort: "at", dir: -1 }) : empty("No decisions in flight.")),
      unlockCard(),
      block({ title: "Setup and data", sub: "Other connections and data freshness." }, card(inboxList(setup, "Every other engine secret the last run checked is set, and search data is fresh."))),
      block({ title: "Recently applied", sub: "The last 50 decisions the engine applied, with its outcome." },
        applied.length ? table([
          { key: "applied", label: "Applied", render: (d) => fmtDay(d.applied) },
          { key: "what", label: "Decision", cls: "title-cell", sort: (d) => describe(d), render: (d) => describe(d) },
          { key: "result", label: "Outcome", cls: "title-cell" },
          { key: "by", label: "By", render: (d) => d.by || "—" },
        ], applied, state.decisions, null, null, { pageSize: 25 }) : empty("No decision applied yet.")),
    ];
  }
  function panelReview(s, p) {
    const boxes = (p.items || []).map((it) => {
      const id = `pp-${s.domain.replace(/\W/g, "")}-${it.n}`;
      const box = h("input", { type: "checkbox", id, checked: true });
      return { it, box, el: h("li", null, h("label", { for: id }, box, h("span", null,
        h("strong", null, `#${it.n} ${it.kind === "SWAP" ? "Replace" : it.kind === "ADD" ? "Add" : cap(String(it.kind || "").toLowerCase())}: `), it.new || "",
        it.old ? h("div", { class: "note" }, `replaces: ${it.old}`) : null,
        h("div", { class: "note" }, [it.why, it.source].filter(Boolean).join(" · ")))) ) };
    });
    const go = h("button", { type: "button", class: "btn primary" }, "Approve selected");
    go.addEventListener("click", () => {
      const picks = boxes.filter((b) => b.box.checked).map((b) => b.it.n);
      if (!picks.length) { announce("Select at least one proposal"); return; }
      const target = `${s.domain}:${picks.length === boxes.length ? "all" : picks.join(",")}`;
      decide({ kind: "panel", target, decision: "approve", title: `Approve panel changes on ${s.name}`, cta: "Approve",
        what: `${picks.length} question change${picks.length === 1 ? "" : "s"} (${picks.join(", ")}) go into the tracker's panel. Each one is a baseline break for alerts.` });
    });
    const q = p.quota || {};
    openPanel(`Question panel proposals: ${s.name}`, h("div", { class: "panel-body" },
      h("p", null, `Proposed ${fmtDay(p.date)} from real search queries. Approving changes which questions the AI-answer tracker asks.`),
      q.quota ? h("p", { class: "note" }, `Quota: ${num(q.used)} used, ${num(q.per_day)} a day now; ${num(q.projected)} of ${num(q.quota)} projected after these changes.`) : null,
      h("ul", { class: "check-list" }, boxes.map((b) => b.el)),
      h("div", { class: "row-actions" }, go),
      h("p", { class: "note" }, "To skip them all instead: ", h("code", null, `python -m aeo panel --approve skip --site ${s.domain}`))));
  }
  function weeklyReview(drafts) {
    let cur = 0;
    const holder = h("div", { class: "panel-body" });
    const pick = drafts.length > 1 ? h("select", { id: "weekly-site", "aria-label": "Site" }, drafts.map((d, i) => h("option", { value: String(i) }, d.name))) : null;
    const draw = () => {
      const d = drafts[cur];
      const p = pendingMap().get("weekly|" + d.site);
      fill(holder,
        pick ? [h("label", { for: "weekly-site" }, "Site"), pick] : null,
        h("p", { class: "note" }, `Draft for ${d.name}, ${fmtDay(DATA.weekly.date)}. `, link(d.url, "open on GitHub")),
        h("pre", { class: "draft" }, d.text || ""),
        p ? sentBadge(p) : h("div", { class: "row-actions" }, h("button", { type: "button", class: "btn primary", onclick: () => decide({
          kind: "weekly", target: d.site, decision: "approve", title: `Publish the weekly report for ${d.name}`, cta: "Approve and publish",
          what: "The engine rebuilds this report from the latest data and posts it to the report channel on its next run." }) }, "Approve and publish")));
    };
    if (pick) pick.addEventListener("change", () => { cur = +pick.value; draw(); pick.focus(); });
    draw();
    openPanel(drafts.length > 1 ? `Weekly report drafts (${drafts.length})` : `Weekly report draft: ${drafts[0].name}`, holder);
  }

  /* ---------------- Content refreshes ---------------- */
  const REFRESH_FILTERS = [
    ["open", "Awaiting approval", (r) => awaiting(r)],
    ["approved", "Approved", (r) => r.status === "approved"],
    ["published", "Published (live)", (r) => refreshState(r) === "published"],
    ["saved", "Saved, not seen live", (r) => refreshState(r) === "saved" || refreshState(r) === "unverified"],
    ["problem", "Failed or stale", (r) => r.status === "failed" || r.status === "stale"],
    ["rejected", "Rejected", (r) => r.status === "rejected"],
    ["all", "All", () => true],
  ];
  function refreshListView() {
    const rows = bySite(DATA.refreshes);
    if (!DATA.refreshes.length) return [draftsIssueNote(), empty("No content refreshes yet. The engine drafts them every morning from flagged and declining pages; ask for one any time, or run", "python -m aeo refresh --draft"), tierAView()];
    const st = state.refresh;
    const pm = pendingMap();
    if (!st.filter) {   // open on the first status that has refreshes in it
      const firstFull = ["open", "approved", "problem", "published"].find((k) => rows.some(REFRESH_FILTERS.find((x) => x[0] === k)[2]));
      st.filter = firstFull || "all";
    }
    const f = REFRESH_FILTERS.find((x) => x[0] === st.filter) || REFRESH_FILTERS[0];
    const shown = rows.filter(f[2]);
    const filters = h("div", { class: "filters", role: "group", "aria-label": "Filter by status" }, REFRESH_FILTERS.map(([key, label, fn]) =>
      h("button", { type: "button", "aria-pressed": String(st.filter === key), onclick: () => { st.filter = key; render(); } }, `${label} (${rows.filter(fn).length})`)));
    return [
      h("p", { class: "note lead" }, "A refresh is a set of exact edits to one post. Approve it and the engine publishes it with a backup and a live re-check; the SEO title and meta description you paste into Yoast yourself."),
      draftsIssueNote(),
      filters,
      shown.length ? h("div", { class: "refresh-list" }, shown.map((r) => {
        const p = pm.get("refresh|" + r.id);
        return h("a", { class: "card refresh-item", href: "#/refresh/" + encodeURIComponent(r.id) },
          h("div", { class: "top" }, badge(refreshLabel[refreshState(r)] || r.status, refreshTone[refreshState(r)]), p ? sentBadge(p) : null, badge(siteName(r.site), "muted"),
            h("span", { class: "meta" }, `${fmtDay(r.created)} · ${r.source || ""} · ${(r.ops || []).length} edits`)),
          h("div", { class: "page" }, pagePath(r.url)),
          r.why ? h("div", { class: "why clip" }, r.why) : null);
      })) : empty(`No refresh is ${f[1].toLowerCase()}.`),
      tierAView(),
    ];
  }
  // the morning's "AEO drafts <date>" issue (aeo/drafts_issue.py): one comment there approves the batch
  function draftsIssueNote() {
    const d = DATA.drafts_issue;
    if (!d || !d.open) return null;
    return h("div", { class: "callout" }, h("strong", null, `${plural(d.open, "draft")} wait in one list. `),
      "Approve them all with one comment ", h("code", null, "/approve-all"), " (your fact check for that batch), or ",
      h("code", null, "/approve 1,3"), " / ", h("code", null, "/reject 2"), " on ",
      d.url ? h("a", { href: d.url, target: "_blank", rel: "noopener" }, `issue #${d.issue}`) : `issue #${d.issue}`, ".");
  }
  // Tier A: content edits that add no new facts, published without the fact check (aeo/modules/tier_a.py)
  // what one Tier A edit did, in words (Content refreshes, and Website → Changes in growth.js)
  const editText = (x) => (x.type === "summary_added" ? `Summary added: “${x.after}”`
    : `Removed: ${(x.sentences || []).map((t) => `“${t}”`).join(" ")}${x.paragraph_removed ? " (paragraph removed)" : ""}`);
  function tierAView() {
    const rows = bySite(DATA.content_edits || []);   // v22 (C32.F): the chosen site's edits, as every list
    const what = (e) => (e.edits || []).map(editText).join(" · ");
    return block({ title: "No-new-fact edits (Tier A)", sub: "Published without your fact check: unverifiable first-person money claims removed, answer-first summaries built only from the page's own text. Each has a backup; the undo command restores it while the post is unchanged since." },
      rows.length ? h("div", { class: "refresh-list" }, rows.map((e) => h("div", { class: "card refresh-item" },
        h("div", { class: "top" }, badge(e.fix === "content_revert" ? "undo" : (e.undone ? "undone" : e.result || "?"),
          e.result === "live" && !e.undone ? "good" : e.result === "reverted" || e.result === "revert_failed" || e.result === "error" ? "bad" : "muted"),
          badge(siteName(e.site), "muted"), e.ymyl ? badge("YMYL page", "warn") : null,
          h("span", { class: "meta" }, `${fmtDay(e.date)} · ${e.fix === "content_revert" ? `undo of ${e.of}` : `${num(e.words_before)} → ${num(e.words_after)} words`}`)),
        h("div", { class: "page" }, pagePath(e.url)),
        e.fix === "content_revert" ? (e.detail ? h("div", { class: "why" }, e.detail) : null) : h("div", { class: "why clip" }, what(e)),
        e.undo ? h("div", { class: "note" }, "Undo: ", h("code", null, e.undo)) : null))) : empty("No Tier A edit yet."));
  }
  const OP_LABEL = {
    replace_paragraph: "Replace paragraph", insert_after_paragraph: "Insert after paragraph", insert_before_heading: "Insert before heading",
    insert_after_heading: "Insert after heading", replace_heading: "Replace heading", remove_section: "Remove section",
    remove_paragraph: "Remove paragraph", remove_jsonld: "Remove JSON-LD block",
    insert_at_start: "Insert at the top", remove_sentences: "Remove sentences",
  };
  function opCard(op, i, r) {
    const kind = String(op.op || "");
    const skipped = ((r.preview || {}).skipped || []).find((s) => Number(s.op) === i + 1);
    const removal = kind.startsWith("remove_"), insert = kind.startsWith("insert_");
    let beforeSide, afterSide;
    if (kind === "remove_section") {
      beforeSide = h("div", { class: "op-side before" }, h("div", { class: "side-label" }, "Removed"),
        h("div", { class: "rendered removed" }, h("h3", null, op.match || "")), h("p", { class: "note" }, "The heading and everything under it, up to the next heading of the same or higher level."));
    } else if (kind === "remove_jsonld") {
      beforeSide = h("div", { class: "op-side before" }, h("div", { class: "side-label" }, "Removed"), h("pre", { class: "source" }, op.match || ""));
    } else {
      beforeSide = h("div", { class: "op-side " + (insert ? "anchor" : "before") }, h("div", { class: "side-label" }, insert ? (kind.includes("heading") ? "Next to heading" : "After paragraph") : removal ? "Removed" : "Before"),
        rendered(op.match, r.url, removal ? "removed" : ""), insert ? null : h("p", { class: "note" }, "Matched by its visible text in the live post."));
    }
    afterSide = kind === "remove_sentences" && !op.paragraph_removed && op.paragraph_after
      ? h("div", { class: "op-side after" }, h("div", { class: "side-label" }, "Paragraph after"), h("p", null, op.paragraph_after))
      : removal ? h("div", { class: "op-side after" }, h("div", { class: "side-label" }, "After"), h("div", { class: "rendered gone" }, op.paragraph_removed ? "Removed from the page, with the rest of its paragraph." : "Removed from the page."))
      : h("div", { class: "op-side after" }, h("div", { class: "side-label" }, insert ? "Inserted" : "After"), rendered(op.html || "", r.url));
    const src = h("div", { hidden: true }, op.match ? [h("div", { class: "mini-h flush" }, "Match"), h("pre", { class: "source" }, op.match)] : null,
      op.html ? [h("div", { class: "mini-h flush" }, "New HTML"), h("pre", { class: "source" }, op.html)] : null);
    const toggle = h("button", { type: "button", class: "btn small ghost", "aria-expanded": "false" }, "Show source");
    toggle.addEventListener("click", () => { src.hidden = !src.hidden; toggle.setAttribute("aria-expanded", String(!src.hidden)); toggle.textContent = src.hidden ? "Show source" : "Hide source"; });
    const drops = (op.allow_drop || []).filter(Boolean);
    return h("article", { class: "card op" },
      h("div", { class: "op-head" }, h("h3", null, `Edit ${i + 1} · ${OP_LABEL[kind] || cap(kind.replace(/_/g, " "))}`),
        badge(op.required === false ? "optional" : "required", op.required === false ? "muted" : "info"),
        skipped ? badge("skipped in preview", "warn") : null),
      h("div", { class: "op-body" }, beforeSide, afterSide),
      h("div", { class: "op-foot" }, toggle,
        skipped ? h("span", { class: "note" }, `Preview: ${skipped.reason || "skipped"}`) : null,
        drops.length ? h("span", { class: "note" }, "May drop links: ", drops.map((u, k) => [k ? ", " : "", link(u, short(u))])) : null),
      h("div", { class: "op-src" }, src));
  }
  function seoField(label, proposed, current, max) {
    if (!proposed) return null;
    const len = [...String(proposed)].length;
    return h("div", { class: "copy-field" },
      h("div", { class: "label-row" }, h("strong", null, label), h("span", { class: "pill-list" }, badge(`${len} characters`, len > max ? "warn" : "muted"), copyBtn(proposed, "Copy " + label.toLowerCase()))),
      h("div", { class: "val" }, proposed),
      current !== undefined ? h("div", { class: "note" }, "Now: ", current ? current : h("em", null, "empty")) : null);
  }
  function decisionBar(r) {
    const p = pendingMap().get("refresh|" + r.id);
    const msg = (t) => h("p", { class: "msg" }, t);
    if (p) return h("div", { class: "decision-bar" }, msg(`${cap(p.decision)} sent ${p.at ? rel(p.at) : ""}${p.by ? " by " + p.by : ""}. The engine applies it at the start of its next run.`));
    if (awaiting(r)) {
      const ev = evidenceOf(r).items.length;
      return h("div", { class: "decision-bar" + (r.blocked ? " blocked" : "") },
        msg(r.blocked ? `Blocked on the last run: ${r.blocked}. Approve again with what is missing.`
          : `This refresh needs your decision${ev ? `, your answers to ${ev} evidence question${ev === 1 ? "" : "s"}` : ""} and a fact-check.`),
        h("div", { class: "pill-list" },
          h("button", { type: "button", class: "btn danger", onclick: () => decide(refreshDecision(r, "reject")) }, "Reject"),
          h("button", { type: "button", class: "btn primary", onclick: () => approvePanel(r) }, icon("check"), "Approve")));
    }
    const ap = r.approved || {}, res = r.result || {};
    const wpNeed = ((DATA.setup || {}).wordpress || []).find((w) => w.site === r.site && !w.set);
    const text = r.status === "approved" ? `Approved ${ap.on ? "on " + fmtDay(ap.on) : ""}${ap.via ? " via " + ap.via : ""}. ` +
        (wpNeed ? `Waiting for WordPress access: add the ${wpNeed.secret} secret (${wpNeed.command.replace(/--only \S+/, "--wordpress")}) and it publishes on the next run.`
          : "The engine publishes it on its next run.")
      : refreshState(r) === "published" ? `Published ${res.date ? "on " + fmtDay(res.date) : ""}: seen on the live page.`
      : r.status === "published" ? `Saved to WordPress ${res.date ? "on " + fmtDay(res.date) : ""}; not seen on the live page${res.status ? ` (${res.status})` : ""}.`
      : r.status === "failed" ? `Publishing failed${res.detail ? ": " + res.detail : ""}.`
      : r.status === "stale" ? "Stale: its anchors no longer match the live post. The engine redrafts it; nothing is forced."
      : r.status === "rejected" ? "Rejected. Nothing on the page changed." : cap(r.status || "");
    return h("div", { class: "decision-bar" }, msg(text), safeHref(r.url) ? link(r.url, "Open the live page", "btn small") : null);
  }
  function refreshDetailView(id) {
    const r = DATA.refreshes.find((x) => x.id === id);
    if (!r) return [h("a", { class: "back", href: "#/refresh" }, icon("back"), "All refreshes"), empty(`No refresh with id ${id} in this build.`)];
    const pv = r.preview, res = r.result, ops = r.ops || [];
    const out = [h("a", { class: "back", href: "#/refresh" }, icon("back"), "All refreshes")];
    out.push(h("div", { class: "card" },
      h("div", { class: "card-head" }, h("div", { class: "min0" }, h("h2", null, pagePath(r.url)), h("p", { class: "meta" }, link(r.url, short(r.url)))),
        h("div", { class: "pill-list right" }, badge(refreshLabel[refreshState(r)] || r.status || "?", refreshTone[refreshState(r)]))),
      h("dl", { class: "kv" }, kv("Site", siteName(r.site)), kv("Created", fmtDay(r.created)), kv("Source", r.source), kv("Post ID", r.post_id), kv("Refresh ID", h("code", null, r.id)),
        r.drafted_by ? kv("Drafted by", `${r.drafted_by.provider} ${r.drafted_by.model}`) : null),
      r.why ? [h("h3", { class: "mini-h" }, "Why"), h("p", null, r.why)] : null,
      r.quality && ((r.quality.stale_years || []).length || (r.quality.claims || []).length) ? [h("h3", { class: "mini-h" }, "Content checks"),
        h("ul", { class: "plain" }, (r.quality.stale_years || []).map((y) => h("li", null, `${y.year} presented as current (${y.where}): “${y.text}”`)),
          (r.quality.claims || []).map((c) => h("li", null, `Unverifiable ${c.kind} claim: “${c.text}”`)))] : null,
      (r.target_queries || []).length ? [h("h3", { class: "mini-h" }, "Target queries"), h("div", { class: "chips" }, r.target_queries.map((q) => badge(`“${q}”`, "accent")))] : null,
      r.growth_warning ? h("div", { class: "callout warn" }, h("strong", null, "Growth warning: "), growthText(r.growth_warning)) : null,
      evidenceOf(r).items.length ? [h("h3", { class: "mini-h" }, "Evidence the engine asks you for"),
        h("ul", { class: "plain" }, evidenceOf(r).items.map((e) => h("li", null, e.ask || e.id, e.anchor ? h("span", { class: "note" }, ` · under “${e.anchor}”`) : null)))] : null));
    out.push(decisionBar(r));
    const cur = r.seo_current || {};
    if (r.seo_title || r.meta_description || (r.manual || []).length) {
      out.push(block({ title: "SEO title and meta description", sub: "Applied by hand in Yoast: copy each one into the post's Yoast SEO box." },
        h("div", { class: "card stack" }, seoField("SEO title", r.seo_title, cur.title, 60), seoField("Meta description", r.meta_description, cur.meta_description, 160),
          (r.manual || []).length ? [h("h3", { class: "mini-h flush" }, "Manual steps"), h("ul", { class: "plain" }, r.manual.map((m) => h("li", null, m)))] : null)));
    }
    out.push(block({ title: `Edits (${ops.length})`, sub: "Before is the live text the edit is anchored on; after is the new HTML as it will render (only safe tags are shown)." },
      ops.length ? h("div", { class: "stack" }, ops.map((op, i) => opCard(op, i, r))) : empty("This refresh has no edits.")));
    const facts = [];
    if (pv) {
      facts.push(h("section", { class: "card", "aria-label": "Preview" }, h("h3", null, "Preview"),
        h("div", { class: "lines" },
          line("Result", badge(pv.ok ? "all required edits apply" : "does not apply cleanly", pv.ok ? "good" : "warn")),
          pv.date ? line("Checked", fmtDay(pv.date) + (pv.against ? ` against ${pv.against}` : "")) : null,
          pv.applied !== undefined ? line("Edits applied", `${num(pv.applied)} of ${num(ops.length)}`) : null,
          pv.words_before !== undefined ? line("Words", `${num(pv.words_before)} → ${num(pv.words_after)}${isNum(pv.words_before) && isNum(pv.words_after) ? ` (${pv.words_after - pv.words_before >= 0 ? "+" : "−"}${num(Math.abs(pv.words_after - pv.words_before))})` : ""}`) : null,
          (pv.added_headings || []).length ? line("Headings added", pv.added_headings.join(", ")) : null,
          (pv.removed_headings || []).length ? line("Headings removed", pv.removed_headings.join(", ")) : null,
          pv.stale ? line("Stale", String(pv.stale === true ? "anchors no longer match" : pv.stale)) : null,
          pv.error ? line("Error", pv.error) : null,
          r.preview_url ? line("Before/after", h("a", { href: r.preview_url, target: "_blank", rel: "noopener" }, "Open the preview")) : null),
        (pv.skipped || []).length ? h("ul", { class: "plain note" }, pv.skipped.map((s) => h("li", null, `Edit ${s.op}: ${s.reason || "skipped"}`))) : null));
    } else facts.push(h("section", { class: "card" }, h("h3", null, "Preview"), h("p", { class: "note" }, "Not previewed yet. The engine checks every draft against the live page before it asks you.")));
    facts.push(h("section", { class: "card", "aria-label": "Publish result" }, h("h3", null, "Publish result"), res ? h("div", { class: "lines" },
      line("Status", badge(res.status || "?", res.status === "live" ? "good" : res.status === "saved" || res.status === "unverified" || res.status === "stale" ? "warn" : "bad")),
      line("Date", fmtDay(res.date)), res.detail ? line("Detail", res.detail) : null, res.backup ? line("Backup", h("code", null, res.backup)) : null)
      : h("p", { class: "note" }, r.status === "approved" ? "Waiting for the next run." : "Not published.")));
    out.push(block({ title: "Checks" }, h("div", { class: "grid-even" }, facts)));
    if ((r.sources || []).length) out.push(block({ title: "Sources" }, card(h("ul", { class: "plain" }, r.sources.map((s) => h("li", null, link(s.url, short(s.url)), s.supports ? h("span", { class: "note" }, ` · supports: ${s.supports}`) : null))))));
    if ((r.history || []).length) out.push(block({ title: "History" }, card(h("ol", { class: "timeline" }, r.history.map((e) => h("li", null, h("span", { class: "d" }, fmtDay(e.date)), h("span", null, h("strong", null, cap(e.event)), e.detail ? ` · ${e.detail}` : "")))))));
    if (awaiting(r) && !pendingMap().get("refresh|" + r.id)) {
      // phones: the decision stays in reach at the bottom of the screen
      out.push(h("div", { class: "dock-spacer", "aria-hidden": "true" }), h("div", { class: "action-dock", role: "group", "aria-label": "Decide on this refresh" },
        h("button", { type: "button", class: "btn danger", onclick: () => decide(refreshDecision(r, "reject")) }, "Reject"),
        h("button", { type: "button", class: "btn primary", onclick: () => approvePanel(r) }, icon("check"), "Approve")));
    }
    return out;
  }

  /* ---------------- Site ---------------- */
  function fixSwitch(s, f) {
    const pm = pendingMap();
    const p = pm.get(`fix|${s.domain}:${f}`);
    const on = (s.fixes || []).includes(f);
    if (s.fixes === null) return h("button", { type: "button", role: "switch", "aria-checked": "mixed", class: "switch", disabled: true,
      title: "sites.yaml could not be read: whether this fixer is on is unknown" },
      h("span", { class: "track", "aria-hidden": "true" }), h("span", null, FIX_LABEL[f]), badge("unknown", "warn"));
    return h("button", { type: "button", role: "switch", "aria-checked": String(on), class: "switch" + (p ? " pending" : ""),
      title: p ? `${cap(p.decision)} sent; applies on the next run` : null,
      onclick: () => decide({ kind: "fix", target: `${s.domain}:${f}`, decision: on ? "disable" : "enable", cta: on ? "Turn off" : "Turn on",
        title: `${on ? "Turn off" : "Turn on"} ${FIX_LABEL[f]} on ${s.name}`,
        what: f === "content_tier_a" ? (on ? "The engine stops removing unverifiable first-person money claims and adding answer-first summaries built from the page's own text. Drafts with new facts still wait for you as before."
            : "The engine removes unverifiable first-person money claims and adds answer-first summaries built only from the page's own text, without asking you (at most 3 pages a site a day, each with a backup and an undo). New facts, health or money advice and product claims still wait for you.")
          : (f === "seo_title" || f === "seo_description") ? (on ? `The engine stops writing ${f === "seo_title" ? "SEO titles" : "meta descriptions"}; what it wrote stays (undo one with "revert" on the page's SEO meta).`
            : `The engine writes ${f === "seo_title" ? "SEO titles" : "meta descriptions"} built only from the page's own words where Search Console shows a missing, cut-off or off-query one or a CTR well below its positions (at most 5 pages a site a day, never over a title or description you set, with a backup, an undo and the modified date kept).`)
          : f === "refresh" ? (on ? "Engine-drafted refreshes will wait for your approval again." : "Engine-drafted refreshes publish without asking you first. Owner requests still follow the same checks.")
          : `${on ? "Stops" : "Starts"} the ${FIX_LABEL[f]} fixer on this site from the next run${on ? "" : " (it needs the site's WP_AUTH secret)"}. This overrides sites.yaml.` }) },
    h("span", { class: "track", "aria-hidden": "true" }), h("span", null, FIX_LABEL[f]), p ? badge("sent", "info") : null);
  }
  function pauseButton(s) {
    const p = pendingMap().get("site|" + s.domain);
    if (p) return badge(`${cap(p.decision)} sent`, "info");
    const d = s.paused ? "resume" : "pause";
    return h("button", { type: "button", class: "btn small" + (s.paused ? " primary" : ""), onclick: () => decide({ kind: "site", target: s.domain, decision: d,
      title: `${cap(d)} ${s.name}`, cta: cap(d),
      what: d === "pause" ? "The engine skips this site on every run (no crawls, fixes or refreshes) until you resume it." : "The engine includes this site again from its next run." }) },
    icon(s.paused ? "play" : "pause"), s.paused ? "Resume" : "Pause");
  }
  function actionButtons(a) {
    const p = pendingMap().get("action|" + a.id);
    if (p) return sentBadge(p);
    const also = (a.group_sites || []).length > 1 ? ` (and the same ask on ${a.group_sites.length - 1} other site${a.group_sites.length === 2 ? "" : "s"})` : "";
    const mk = (d, label) => h("button", { type: "button", class: "btn small" + (d === "done" ? "" : " ghost"), onclick: (e) => { e.stopPropagation(); decide({ kind: "action", target: String(a.id), decision: d,
      title: `${d === "done" ? "Mark done" : "Dismiss"}: action #${a.id}${also}`, cta: label, what: a.action }); } }, label);
    return h("span", { class: "pill-list" }, mk("done", "Done"), mk("dismiss", "Dismiss"));
  }
  function siteView(domain) {
    const s = siteRow(domain);
    if (!s) return [empty(`No site ${domain} in this build.`)];
    const hl = health(s), c = s.crawler || {}, ix = (DATA.indexation || {})[domain], bx = (DATA.bing || {})[domain];
    // Do next: yours and the engine's, by priority then estimated value; watch-only rows stay collapsed below
    const doNext = openActions("", domain).filter((a) => execOf(a) !== "info");
    const acts = doNext.slice(0, 6);
    const wp = ((DATA.setup || {}).wordpress || []).find((w) => w.site === domain);
    return [
      h("div", { class: "card site-head" },
        h("div", { class: "card-head" }, h("div", { class: "min0" }, h("h2", null, s.name),
          h("p", { class: "meta" }, link("https://" + domain + "/", domain), s.master ? [" · ", link(s.master, "master doc")] : null)),
          h("div", { class: "pill-list right" }, s.paused ? badge("Paused", "muted") : null, badge(hl.text, hl.tone), scoreBadge(s.score), pauseButton(s))),
        hl.all.length > 1 ? h("p", { class: "note" }, "Flags: " + hl.all.join(" · ")) : null),
      kpiGrid(s),
      clicksCard(s),
      h("div", { class: "grid-2" },
        h("section", { class: "card", "aria-labelledby": "s-inbox" }, h("div", { class: "card-head" }, h("h2", { id: "s-inbox" }, "Needs your decision")), inboxList(inbox(domain))),
        h("section", { class: "card", "aria-labelledby": "s-act" }, h("div", { class: "card-head" }, h("h2", { id: "s-act" }, "Do next"), h("a", { class: "small-link", href: "#/actions" }, "All actions")),
          acts.length ? inboxList(acts.map(actionItem)) : h("p", { class: "note" }, "No open actions."),
          doNext.length > acts.length ? h("p", { class: "note" }, `${num(doNext.length - acts.length)} more in `, h("a", { href: "#/actions" }, "Actions"), ".") : null,
          watchingBox(domain), heldBox(domain))),
      block({ title: "Search, index and crawlers" }, h("div", { class: "grid-even" },
        h("section", { class: "card" }, h("h3", null, "Google index"), ix ? [bar(ix.rate), h("div", { class: "lines" },
          line("Indexed", `${num(ix.indexed)} of ${num(ix.total)} (${pct(ix.rate)})`), line("Crawled, not indexed", num((ix.counts || {}).crawled)),
          line("Discovered, not crawled", num((ix.counts || {}).discovered)), line("Unknown to Google", num((ix.counts || {}).unknown)), line("Inspected", fmtDay(ix.inspected)))]
          : h("p", { class: "note" }, "No URL Inspection data."), h("p", { class: "note" }, h("a", { href: "#/indexation" }, "Indexation details"))),
        h("section", { class: "card" }, h("h3", null, "Bing"), bx ? h("div", { class: "lines" },
          line("In Bing's index", bx.in_index == null ? "—" : num(bx.in_index)), line("Sitemap URLs", num(bx.sitemap_urls)),
          line("Clicks, 28d (Bing's window)", (bx.traffic || {}).clicks == null ? "—" : `${num(bx.traffic.clicks)} (prior ${num(bx.traffic.clicks_prior)})`),
          line("Submitted this week", num(bx.submitted_7d)), line("Crawl to", fmtDay(bx.crawl_end))) : h("p", { class: "note" }, "No Bing data.")),
        h("section", { class: "card" }, h("h3", null, "Crawlers"), c.updated ? h("div", { class: "lines" },
          line("Checked", fmtDay(c.updated)), line("Pages in baseline", num(c.pages)), line("AI bots blocked", (c.blocked_ai || []).join(", ") || "none"),
          line("llms.txt", c.llms_status === 200 ? `covers ${pct(c.llms_coverage)} of the sitemap` : `missing (HTTP ${c.llms_status || "—"})`)) : h("p", { class: "note" }, "No crawler baseline yet.")),
        h("section", { class: "card" }, h("h3", null, "Automatic fixes"),
          h("p", { class: "note" }, wp ? (wp.set ? `${wp.secret} is set.` : `${wp.secret} is not set, so nothing is saved to WordPress yet.`) : "WordPress status unknown."),
          h("div", { class: "controls-grid" }, FIXES.map((f) => fixSwitch(s, f)))))),
      intelSiteSection(domain),
      h("p", { class: "note" }, "Filtered views for this site: ", h("a", { href: "#/pages" }, "pages"), " · ", h("a", { href: "#/actions" }, "actions"), " · ",
        h("a", { href: "#/indexation" }, "indexation"), " · ", h("a", { href: "#/refresh" }, "refreshes"), " · ", h("a", { href: "#/intel" }, "growth intelligence")),
    ];
  }

  /* ---------------- existing analysis views ---------------- */
  function issueBox(i) {
    return h("div", { class: "issue" },
      h("div", { class: "row" }, badge(i.category || "", "info"), h("strong", null, i.code), badge("−" + (i.points || 0), "muted"),
        i.owner ? badge(i.owner, "muted") : null, i.auto ? badge("auto-fix: " + i.auto, "good") : null),
      h("p", null, i.fix || ""), h("p", { class: "msg" }, i.message || ""));
  }
  // score.CATEGORIES order, then the older scorer's "authority": a row shows the parts it was scored with, so a
  // page audited before the re-score keeps its answer and structure values instead of three dashes
  const PART_ORDER = ["crawl", "experience", "accuracy", "trust", "answer", "structure", "discover", "authority"];
  const partKeys = (parts) => [...PART_ORDER.filter((k) => isNum(parts[k])), ...Object.keys(parts).filter((k) => !PART_ORDER.includes(k) && isNum(parts[k])).sort()];
  function pagePanel(p) {
    const parts = p.parts && typeof p.parts === "object" ? p.parts : {};
    openPanel(p.title || short(p.url), h("div", { class: "panel-body" },
      h("p", null, link(p.url, short(p.url))),
      h("div", { class: "parts" }, h("div", null, h("div", { class: "n" }, p.score ?? "—"), h("div", { class: "l" }, "score")),
        partKeys(parts).map((k) => h("div", null, h("div", { class: "n" }, num(parts[k])), h("div", { class: "l" }, k)))),
      h("dl", { class: "kv" },
        kv("Site", siteName(p.site)), kv("Kind", p.kind), kv("Question", p.question), kv("Title", p.title),
        kv("Words", num(p.words)), kv("Search demand", num(p.demand)), kv("Clicks / impressions", num(p.clicks) + " / " + num(p.impressions)),
        kv("Position", p.position ? num(p.position) : "—"), kv("Schema", (p.types || []).join(", ") || "none"),
        kv("FAQ pairs", num(p.faq)), kv("Updated", p.modified || p.published || "—"), kv("Author", p.author || "—"),
        kv("Affiliate links", num(p.affiliate_links) + (p.ads ? " · ads" : "") + (p.disclosure ? " · disclosure" : "")),
        kv("Inlinks", num(p.inlinks)), kv("Last checked", p.checked || "—")),
      h("h3", null, `${(p.issues || []).length} fixes`),
      (p.issues || []).length ? p.issues.slice().sort((a, b) => b.points - a.points).map(issueBox) : h("p", { class: "note" }, "No issues found.")));
  }
  const sel = (value, options, label, on) => h("select", { "aria-label": label, onchange: (e) => { on(e.target.value); render(); } },
    h("option", { value: "" }, label), options.map((o) => h("option", { value: o, selected: o === value }, o)));
  const searchBox = (st, placeholder, label) => h("input", { type: "search", placeholder, value: st.q, "aria-label": label,
    oninput: debounce((e) => { st.q = e.target.value; for (const k of Object.keys(st)) if (/page$/.test(k)) st[k] = 0; render(true); }) });

  function actionsView() {
    const st = state.actions;
    const acts = bySite(DATA.actions.filter((a) => a.status !== "done")).sort(actionOrder);   // ties keep priority, then value
    // the owners of the rows in view (v22, C32.F: a site view holds only its site's page fixes)
    const owners = [...new Set(acts.map((a) => a.owner).concat(bySite(DATA.queue).map((q) => q.owner)).filter(Boolean))].sort();
    const sources = [...new Set(acts.map((a) => a.source).filter(Boolean))].sort();
    const q = st.q.toLowerCase();
    const match = (txt) => !q || String(txt).toLowerCase().includes(q);
    const tracked = acts.filter((a) => (!st.owner || a.owner === st.owner) && (!st.source || a.source === st.source) && match(a.action + " " + (a.evidence || "")));
    const queue = bySite(DATA.queue).filter((r) => (!st.owner || r.owner === st.owner) && (!st.auto || r.auto) && match(r.fix + " " + r.url + " " + r.code));
    const toolbar = h("div", { class: "toolbar" }, searchBox(st, "Search actions, pages, fixes…", "Search actions"),
      sel(st.owner, owners, "All owners", (v) => { st.owner = v; st.page = 0; st.qpage = 0; }),
      sel(st.source, sources, "All sources", (v) => { st.source = v; st.page = 0; }),
      h("label", null, h("input", { type: "checkbox", checked: st.auto, onchange: (e) => { st.auto = e.target.checked; st.qpage = 0; render(); } }), " automatic fixes only"));
    const trackedTable = tracked.length ? table([
      { key: "priority", label: "Priority", sort: priorityRank, render: (a) => prioBadge(a) || "—" },
      { key: "value", label: "Est. value", num: true, sort: (a) => (isNum(a.value) ? a.value : null),
        render: (a) => [valueText(a) || "—", a.confidence ? h("div", { class: "cell-sub" }, `${a.confidence} confidence`) : null] },
      { key: "impact", label: "Impact", num: true },
      { key: "action", label: "Action", cls: "title-cell", render: (a) => [h("div", null, a.action), a.evidence ? h("div", { class: "url" }, a.evidence) : null,
        a.basis ? h("div", { class: "url" }, "Basis: " + a.basis) : null, membersList(a),
        a.grouped_into ? h("div", { class: "url" }, `in group #${a.grouped_into}`) : null] },
      { key: "site", label: "Site", render: (a) => siteName(a.site) },
      { key: "owner", label: "Owner", render: (a) => [badge(a.owner || "—", "muted"), EXEC_BADGE[a.executor] ? [" ", badge(EXEC_BADGE[a.executor][0], EXEC_BADGE[a.executor][1])] : null,
        a.held ? [" ", h("span", { class: "badge b-muted", title: a.held }, "held")] : null] },
      { key: "source", label: "Source" },
      { key: "added", label: "Added" },
      { key: "id", label: "#", num: true },
      { key: "decide", label: "Close", nosort: true, render: actionButtons },
    ], tracked, st, ["sort", "dir", "page"], null, { pageSize: 40, id: "t-actions" }) : empty("No open tracked actions. The daily alert, comparison monitor and docs pass add them;", "python -m aeo daily");
    const queueTable = queue.length ? table([
      { key: "impact", label: "Impact", num: true },
      { key: "fix", label: "Fix", cls: "title-cell", render: (r) => [h("div", null, r.fix), h("div", { class: "url" }, r.message)] },
      { key: "url", label: "Page", render: (r) => link(r.url, pagePath(r.url), "url") },
      { key: "code", label: "Check", render: (r) => [badge(r.code, "info"), r.auto ? [" ", badge("auto", "good")] : null] },
      { key: "owner", label: "Owner" },
    ], queue, st, ["qsort", "qdir", "qpage"], (r) => openPage(r.url), { pageSize: 50, id: "t-queue" })
      : empty("No page fixes yet. The crawler audit fills this;", "python -m aeo crawl");
    return [toolbar,
      section("Tracked actions", `${tracked.length} open · from alerts, the comparison monitor, the weekly report and the docs pass. Done or Dismiss goes through the decision log.`, trackedTable),
      section("Page fixes", `${num(queue.length)} fixes ranked by points × search demand. "auto" fixes are applied by the WordPress fixer when it is on for the site.`, queueTable)];
  }

  function pagesView() {
    const st = state.pages;
    if (lazyTotal("pages") === 0) return [empty("No pages audited yet.", "python -m aeo crawl")];
    if (!need("pages")) return [lazyNote("pages")];
    let rows = bySite(DATA.pages);
    if (!DATA.pages.length) return [empty("No pages audited yet.", "python -m aeo crawl")];
    const kinds = [...new Set(rows.map((r) => r.kind).filter(Boolean))].sort();
    const codes = [...new Set(rows.flatMap((r) => (r.issues || []).map((i) => i.code)))].sort();
    const q = st.q.toLowerCase();
    rows = rows.filter((r) => (!st.kind || r.kind === st.kind) && (!st.code || (r.issues || []).some((i) => i.code === st.code)) &&
      (!q || (r.url + " " + (r.title || "") + " " + (r.question || "")).toLowerCase().includes(q)));
    const toolbar = h("div", { class: "toolbar" }, searchBox(st, "Search URL, title or question…", "Search pages"),
      sel(st.kind, kinds, "All kinds", (v) => { st.kind = v; st.page = 0; }),
      sel(st.code, codes, "Any finding", (v) => { st.code = v; st.page = 0; }),
      h("span", { class: "count" }, `${num(rows.length)} pages`));
    return [toolbar, table([
      { key: "score", label: "Score", num: true, render: (r) => scoreBadge(r.score) },
      { key: "title", label: "Page", cls: "title-cell", render: (r) => [h("div", { class: "clip" }, r.title || pagePath(r.url)), h("div", { class: "url" }, short(r.url))] },
      { key: "kind", label: "Kind" },
      { key: "demand", label: "Demand", num: true },
      { key: "clicks", label: "Clicks", num: true },
      { key: "words", label: "Words", num: true },
      { key: "issues", label: "Top fixes", nosort: true, render: (r) => h("div", { class: "pill-list" }, (r.issues || []).slice().sort((a, b) => b.points - a.points).slice(0, 3).map((i) => badge(i.code, i.points >= 10 ? "bad" : "warn"))) },
    ], rows, st, null, pagePanel, { pageSize: 50, id: "t-pages", caption: "Audited pages" })];
  }

  // every answer is an API observation: the providers' developer APIs with web search, not the consumer apps
  const API_NOTE = "API observations: each engine's developer API with web search, not the ChatGPT, Claude, Gemini or Perplexity apps or Google AI Overviews.";
  const avgPos = (v) => (isNum(v) ? "#" + num(v) : "—");
  function answersView() {
    const sites = (state.site ? [state.site] : Object.keys(DATA.answers));
    if (!sites.length || !sites.some((d) => DATA.answers[d])) {
      return [h("div", { class: "empty" }, "No AI answers recorded for this selection. AI visibility is measured without them: ", h("a", { href: "#/ai" }, "AI visibility"), ".")];
    }
    return sites.filter((d) => DATA.answers[d]).map((d) => {
      const a = DATA.answers[d];
      const engines = Object.keys(a.engines).sort();
      const rates = table([
        { key: "engine", label: "Engine" },
        { key: "a7", label: "Answers 7d", num: true },
        { key: "n7", label: "Mentioned 7d", render: (r) => h("div", null, pct(r.n7), bar(r.n7)), sort: (r) => r.n7 },
        { key: "c7", label: "Cited 7d", render: (r) => h("div", null, pct(r.c7), bar(r.c7)), sort: (r) => r.c7 },
        { key: "r7", label: "Recommended 7d", render: (r) => h("div", null, pct(r.r7), bar(r.r7)), sort: (r) => r.r7 },
        { key: "p7", label: "Avg position 7d", render: (r) => avgPos(r.p7), sort: (r) => r.p7 },
        { key: "n28", label: "Mentioned 28d", render: (r) => pct(r.n28), sort: (r) => r.n28 },
        { key: "c28", label: "Cited 28d", render: (r) => pct(r.c28), sort: (r) => r.c28 },
        { key: "r28", label: "Recommended 28d", render: (r) => pct(r.r28), sort: (r) => r.r28 },
        { key: "err", label: "Errors 7d", num: true },
      ], engines.map((e) => {
        const x = a.engines[e], d7 = x.d7 || {}, d28 = x.d28 || {};
        return { engine: e, a7: d7.answers || 0, n7: d7.named_rate, c7: d7.cited_rate, r7: d7.recommended_rate, p7: d7.avg_rank,
          n28: d28.named_rate, c28: d28.cited_rate, r28: d28.recommended_rate, err: d7.errors || 0 };
      }), { sort: "engine", dir: 1 });
      const head = h("tr", null, h("th", { scope: "col" }, "Question"), engines.map((e) => h("th", { scope: "col", class: "cell" }, e)));
      const rows = a.matrix.map((q) => h("tr", null,
        h("td", { class: "title-cell" }, h("div", null, q.question), q.monitor ? badge(q.monitor, q.monitor === "brand" ? "info" : "muted") : null),
        engines.map((e) => {
          const c = q.cells[e];
          if (!c) return h("td", { class: "cell" }, h("span", { class: "note" }, "—"));
          const marks = c.error ? h("span", { class: "dot err", title: c.error }, "!") :
            h("span", { class: "mark" }, h("span", { class: "dot " + (c.named ? "on-n" : "off") }, "N"), h("span", { class: "dot " + (c.cited ? "on-c" : "off") }, "C"),
              h("span", { class: "dot " + (c.recommended ? "on-r" : "off") }, "R"));
          const said = c.error ? "error" : `${c.named ? "named" : "not named"}, ${c.cited ? "cited" : "not cited"}, ${c.recommended ? "recommended" : "not recommended"}`;
          return h("td", { class: "cell" }, h("button", { type: "button", class: "btn ghost small", "aria-label": `${e}: ${said}`, onclick: () => answerPanel(q, e, c) }, marks));
        })));
      const matrix = h("div", { class: "table-wrap matrix" }, h("table", null, h("thead", null, head), h("tbody", null, rows)));
      const doms = h("div", { class: "pill-list" }, (a.top_domains || []).map((t) => badge(`${t.domain} · ${t.count}`, t.domain.endsWith(d) ? "good" : "muted")));
      return section(siteName(d), "Latest answer per question and engine. N = brand mentioned, C = our page cited, R = recommended (put forward as an answer). " + API_NOTE,
        rates, h("div", { class: "legend" }, h("span", null, h("span", { class: "dot on-n" }, "N"), " mentioned"), h("span", null, h("span", { class: "dot on-c" }, "C"), " cited"),
          h("span", null, h("span", { class: "dot on-r" }, "R"), " recommended"), h("span", null, h("span", { class: "dot err" }, "!"), " engine error")),
        matrix, h("h3", { class: "mini-h" }, "Most cited domains (28 days, all questions)"), doms, intelBlock(d, a.intel));
    });
  }
  // answer_intel (data/answer-intel/<domain>.json): discovery questions only; brand questions feed the accuracy check
  function intelBlock(d, x) {
    if (!x) return h("p", { class: "note" }, "Share of voice, open questions, fan-out gaps and brand accuracy appear after the answer-intel step reads fresh answers.");
    const scope = x.scope || "discovery questions only (category + buyer); brand questions are never in a discovery rate";
    const vis = x.visibility || {}, ve = vis.engines || {};
    const visRows = Object.keys(ve).sort().map((e) => ({ engine: e, ...ve[e] }));
    if (vis.overall && visRows.length > 1) visRows.push({ engine: "all engines", ...vis.overall });
    const rate = (r, k) => (r.answers ? pct(r[k] / r.answers) : "—");
    const visTable = visRows.length ? table([
      { key: "engine", label: "Engine" },
      { key: "answers", label: "Answers", num: true },
      { key: "mentioned", label: "Mentioned", render: (r) => `${num(r.mentioned)} (${rate(r, "mentioned")})`, sort: (r) => r.mentioned },
      { key: "cited", label: "Cited", render: (r) => `${num(r.cited)} (${rate(r, "cited")})`, sort: (r) => r.cited },
      { key: "recommended", label: "Recommended", render: (r) => `${num(r.recommended)} (${rate(r, "recommended")})`, sort: (r) => r.recommended },
      { key: "avg_rank", label: "Avg list position", render: (r) => avgPos(r.avg_rank), sort: (r) => r.avg_rank },
      { key: "avg_citation", label: "Avg first citation", render: (r) => avgPos(r.avg_citation), sort: (r) => r.avg_citation },
    ], visRows, { sort: "engine", dir: 1 }) : h("p", { class: "note" }, "No discovery answers in the window.");
    const sov = (x.sov || {}).overall || {};
    const sovTable = (sov.domains || []).length ? table([
      { key: "domain", label: "Cited domain", render: (r) => badge(r.domain, r.kind === "own" ? "good" : r.kind === "competitor" ? "warn" : "muted") },
      { key: "kind", label: "Kind" },
      { key: "citations", label: "Citations", num: true },
      { key: "share", label: "Share of voice", render: (r) => h("div", null, pct(r.share), bar(r.share)), sort: (r) => r.share },
      { key: "answers", label: "Answers citing it", num: true },
    ], sov.domains, { sort: "citations", dir: -1 }) : h("p", { class: "note" }, "No citations in discovery answers.");
    const plats = Object.entries(sov.platforms || {}).filter(([, v]) => v && v.citations);
    const platPills = h("div", { class: "pill-list" }, plats.map(([k, v]) => badge(`${k} · ${v.citations} (${pct(v.share)})`, k === "own" ? "good" : "muted")));
    const byEngine = Object.entries((x.sov || {}).engines || {}).map(([e, v]) => {
      const own = (v.platforms || {}).own || {};
      return badge(`${e}: own ${pct(own.share)} of ${num(v.citations)}`, "muted");
    });
    const opens = x.open_questions || [];
    const openTable = opens.length ? table([
      { key: "question", label: "Question", cls: "title-cell" },
      { key: "why", label: "Why open", cls: "title-cell" },
      { key: "engines", label: "Engines", render: (r) => (r.engines || []).join(", "), sort: (r) => (r.engines || []).length },
      { key: "impressions", label: "Demand (impr.)", render: (r) => (isNum(r.impressions) ? "est. " + num(r.impressions) : "unknown"), sort: (r) => r.impressions },
    ], opens, { sort: "impressions", dir: -1 }) : h("p", { class: "note" }, "None: every discovery question has a site recommended by at least one engine.");
    const fan = x.fanout || {};
    const gaps = fan.gaps || [];
    const fanTable = gaps.length ? table([
      { key: "search", label: "Search the engine ran", cls: "title-cell", render: (r) => `“${r.search}”` },
      { key: "answers", label: "Answers", num: true },
      { key: "engines", label: "Engines", render: (r) => (r.engines || []).join(", "), sort: (r) => (r.engines || []).length },
      { key: "impressions", label: "Search Console impr.", render: (r) => (isNum(r.impressions) ? num(r.impressions) : "—"), sort: (r) => r.impressions },
      { key: "page", label: "Nearest page", render: (r) => (r.page ? link(r.page, pagePath(r.page), "url") : "—") },
    ], gaps, { sort: "answers", dir: -1 }) : h("p", { class: "note" }, `No recurring fan-out search without a page (${num(fan.recurring || 0)} recurring, ${num(fan.answers_with_searches || 0)} answers reported their searches` +
      ((fan.engines_not_reporting || []).length ? `; not reported by ${fan.engines_not_reporting.join(", ")}` : "") + ").");
    const acc = x.accuracy || {};
    const flags = acc.flags || [];
    const accBody = !acc.compared ? h("p", { class: "note" }, acc.note || "Not compared.") : flags.length ? table([
      { key: "field", label: "Fact" },
      { key: "said", label: "Answers say", cls: "title-cell" },
      { key: "canonical", label: "Canonical", cls: "title-cell" },
      { key: "engines", label: "Engines", render: (r) => (r.engines || []).join(", "), sort: (r) => (r.engines || []).length },
      { key: "sources", label: "Likely source", nosort: true, render: (r) => [(r.sources || []).length ? h("ul", { class: "plain" }, r.sources.slice(0, 3).map((u) => h("li", null, link(u, short(u))))) : "none cited",
        h("div", { class: "note" }, r.basis || "")] },
    ], flags, { sort: "field", dir: 1 }) : h("p", { class: "note" }, "No brand answer contradicts the canonical record.");
    const w = x.window || {};
    return h("div", { class: "sub-block" },
      h("p", { class: "note" }, `${fmtDay(w.start)}–${fmtDay(w.end)} · ${scope}. ${x.observation || API_NOTE}`),
      h("h3", { class: "mini-h" }, "Discovery visibility (28 days)"), visTable,
      h("h3", { class: "mini-h" }, "Share of voice (discovery questions, 28 days)"), sovTable, platPills, h("div", { class: "pill-list" }, byEngine),
      h("h3", { class: "mini-h" }, "Open questions (no site recommended, or only forums/aggregators)"), openTable,
      h("h3", { class: "mini-h" }, "Fan-out searches no page answers"), fanTable,
      h("h3", { class: "mini-h" }, "Brand-answer accuracy (brand questions): trace and correct the source"), accBody);
  }
  function answerPanel(q, engine, c) {
    const rec = c.recommended === null || c.recommended === undefined ? badge("recommendation not read", "muted") : badge(c.recommended ? "recommended" : "not recommended", c.recommended ? "good" : "muted");
    openPanel(`${engine}: ${q.question}`, h("div", { class: "panel-body" },
      h("p", null, badge(c.named ? "brand mentioned" : "not mentioned", c.named ? "good" : "muted"), " ", badge(c.cited ? "our page cited" : "not cited", c.cited ? "info" : "muted"), " ", rec,
        isNum(c.rank) ? [" ", badge(`list position ${c.rank} of ${c.of}`, "info")] : null, " ", h("span", { class: "note" }, `${c.date} · ${c.model || ""}`)),
      h("p", { class: "note" }, (c.via ? c.via + " · " : "") + API_NOTE + (c.country ? ` Country ${c.country}: ${c.location || "not recorded"}.` : "")),
      c.error ? h("p", { class: "msg" }, c.error) : h("blockquote", null, c.snippet + (c.snippet && c.snippet.length >= 300 ? "…" : "")),
      h("h3", null, "Cited pages"), c.citations && c.citations.length ? h("ul", { class: "plain" }, c.citations.map((u) => h("li", null, link(u, short(u))))) : h("p", { class: "note" }, "None."),
      h("h3", null, "Searches the engine ran"), c.searches && c.searches.length ? h("ul", { class: "plain" }, c.searches.map((s) => h("li", null, s))) : h("p", { class: "note" }, "None reported by this engine's API.")));
  }

  function gscSection() {
    const gitems = bySite(DATA.gsc_items || []);
    const gsums = Object.entries(DATA.gsc || {}).filter(([d]) => !state.site || d === state.site);
    const tone = { ctr_opportunity: "warn", page1_opportunity: "info", cannibalization: "bad", declining_page: "bad", rising_query: "good" };
    const chg = (a, b) => (b ? ` (${a >= b ? "+" : "−"}${Math.abs(Math.round(((a - b) / b) * 100))}%)` : "");
    const cards = gsums.length ? h("div", { class: "cards" }, gsums.map(([d, g]) => {
      const s = g.summary || {};
      return h("div", { class: "card" }, h("h3", null, siteName(d)), h("div", { class: "lines" },
        line("Window", (g.window || []).join(" → ")),
        line("Clicks", num(s.clicks) + chg(s.clicks, s.clicks_prior)),
        line("Impressions", num(s.impressions) + chg(s.impressions, s.impressions_prior)),
        line("Mode", (g.mode || "") + (g.low_volume ? " · low volume" : ""))));
    })) : null;
    const rows = gitems.length ? table([
      { key: "est_clicks", label: "Est. clicks/28d", num: true },
      { key: "type", label: "Type", render: (r) => badge(String(r.type || "").replace(/_/g, " "), tone[r.type] || "muted") },
      { key: "action", label: "Action", cls: "title-cell", render: (r) => [h("div", null, r.action), r.draft ? h("div", { class: "note" }, `Draft title: ${r.draft.title} · ${r.draft.meta_description}`) : null] },
      { key: "query", label: "Query", render: (r) => (r.query ? `“${r.query}”` : "—") },
      { key: "evidence", label: "Evidence", cls: "title-cell" },
      { key: "page", label: "Page", render: (r) => (r.page ? link(r.page, pagePath(r.page), "url") : "—") },
    ], gitems, state.gsc, null, null, { pageSize: 40, id: "t-gsc" }) : empty("No Search Console findings yet.", "python -m aeo pull && python -m aeo gsc");
    return section("Search Console analysis", "search-console-seo: CTR gaps, page-1 pushes, split queries, declining pages and rising queries. Every projection is est.", cards, h("div", { class: "gap" }), rows);
  }
  function opportunitiesView() {
    const st = state.opps;
    const opps = bySite(DATA.opportunities);
    return [gscSection(), section("Search opportunities", "Striking-distance queries, low click-through, content gaps and decaying pages (Search Console + Bing).",
      opps.length ? table([
        { key: "impact", label: "Impact", num: true },
        { key: "type", label: "Type", render: (r) => badge(r.type, { striking: "info", ctr: "warn", gap: "good", decay: "bad" }[r.type] || "muted") },
        { key: "action", label: "Action", cls: "title-cell", render: (r) => [h("div", null, r.action), r.query ? h("div", { class: "url" }, `“${r.query}”`) : null] },
        { key: "page", label: "Page", render: (r) => r.page ? link(r.page, pagePath(r.page), "url") : "—" },
        { key: "impressions", label: "Impr.", num: true },
        { key: "position", label: "Pos.", num: true },
        { key: "ctr", label: "CTR", render: (r) => (r.ctr !== undefined && r.ctr !== null ? pct(r.ctr) : "—") + (r.expected_ctr ? ` / ${pct(r.expected_ctr)}` : ""), sort: (r) => r.ctr },
      ], opps, st, null, null, { pageSize: 40, id: "t-opps" }) : empty("No search opportunities yet. They need Search Console data;", "python -m aeo pull && python -m aeo opportunities"))];
  }
  function monetizationView() {
    const st = state.opps;
    const mons = state.site ? (DATA.monetize[state.site] ? { [state.site]: DATA.monetize[state.site] } : {}) : DATA.monetize;
    const items = bySite(DATA.monetize_items);
    return [section("Monetization", "Pages with demand but no affiliate links, ads or email capture; affiliate links without rel=sponsored or a disclosure. Not valued in clicks, and never added to them.",
      Object.keys(mons).length ? h("div", { class: "cards" }, Object.entries(mons).map(([d, m]) => {
        const s = m.summary || {};
        return h("div", { class: "card" }, h("h3", null, siteName(d)), h("div", { class: "lines" },
          ["pages", "monetized", "affiliate_pages", "ad_pages", "no_disclosure"].filter((k) => s[k] !== undefined).map((k) => line(cap(k.replace(/_/g, " ")), num(s[k])))));
      })) : null, h("div", { class: "gap" }),
      items.length ? table([
        { key: "impact", label: "Impact", num: true },
        { key: "issue", label: "Issue", render: (r) => badge(r.issue, "warn") },
        { key: "action", label: "Action", cls: "title-cell" },
        { key: "url", label: "Page", render: (r) => link(r.url, pagePath(r.url), "url") },
      ], items, st, ["msort", "mdir", "mpage"], null, { pageSize: 40, id: "t-money" }) : empty("No monetization findings yet.", "python -m aeo monetize"))];
  }
  function brandView() {
    const out = [];
    const comps = state.site ? (DATA.comparison[state.site] ? { [state.site]: DATA.comparison[state.site] } : {}) : DATA.comparison;
    // competitors come from AI answers: with no comparison data the section is not drawn at all
    const withComps = Object.fromEntries(Object.entries(comps).filter(([, c]) => (c.competitors || []).length));
    const cmpPages = Object.entries(comps).flatMap(([d, c]) => (c.pages || []).map((p) => ({ ...p, site: d })));
    // without AI answers (owner decision) the comparison step still lists the site's own comparison and review pages
    if (cmpPages.length) out.push(section("Your comparison and review pages", "From the last audit: Search Console impressions and clicks, and pages unchanged for 90+ days. Which competitors AI answers name is not measured without AI answer tracking.",
      table([
        { key: "url", label: "Page", cls: "title-cell", render: (r) => [link(r.url, pagePath(r.url), "url"), state.site ? null : h("div", { class: "cell-sub" }, siteName(r.site))] },
        { key: "impressions", label: "Impressions", num: true, sort: (r) => (isNum(r.impressions) ? r.impressions : null) },
        { key: "clicks", label: "Clicks", num: true, sort: (r) => (isNum(r.clicks) ? r.clicks : null) },
        { key: "modified", label: "Last changed", render: (r) => [r.modified ? fmtDay(r.modified) : "—", r.stale ? [" ", badge("stale", "warn")] : null] },
        { key: "competitors", label: "Competitors named", nosort: true, render: (r) => (r.competitors || []).join(", ") || "—" },
      ], cmpPages, { sort: "impressions", dir: -1 })));
    if (Object.keys(withComps).length) out.push(section("Competitors in AI answers", "Who engines name next to you, and whether you have a page that earns the citation.",
      Object.entries(withComps).map(([d, c]) => h("div", { class: "sub-block" }, h("h3", { class: "mini-h" }, siteName(d)), table([
        { key: "name", label: "Competitor" },
        { key: "named", label: "Named", num: true },
        { key: "absent", label: "We were absent", num: true },
        { key: "status", label: "Status", render: (r) => badge(r.status || "—", /NO PAGE/.test(r.status) ? "bad" : /NOT CITED/.test(r.status) ? "warn" : "good") },
        { key: "page", label: "Our page", render: (r) => r.page ? link(r.page, pagePath(r.page), "url") : "—" },
        { key: "cited30", label: "Cited 30d", num: true },
      ], (c.competitors || []).slice(0, 15), { sort: "named", dir: -1 })))));

    const ents = state.site ? (DATA.entity[state.site] ? { [state.site]: DATA.entity[state.site] } : {}) : DATA.entity;
    const conflicts = Object.entries(ents).flatMap(([d, e]) => (e.conflicts || []).map((c) => ({ ...c, site: d })));
    out.push(section("Entity consistency", "How your brand is described across your pages and profiles, against the canonical facts.",
      !Object.keys(ents).length ? empty("No entity audit yet.", "python -m aeo entity") : conflicts.length ? table([
        { key: "site", label: "Site", render: (r) => siteName(r.site) },
        { key: "surface", label: "Surface", render: (r) => link(r.surface, short(r.surface), "url") },
        { key: "field", label: "Field" },
        { key: "theirs", label: "Says", cls: "title-cell" },
        { key: "canonical", label: "Should say", cls: "title-cell" },
        { key: "owner", label: "Owner" },
      ], conflicts, { sort: "site", dir: 1 }) : empty("No conflicts found in the last entity audit.")));
    return out;
  }

  /* ---------------- AI visibility (data.json ai_visibility, contract B; measured from GA4, Google and Bing) ---------------- */
  const AI_STATUS = { measured: ["measured", "good"], too_few: [`too few (under ${AI_FEW})`, "muted"], missing: ["missing", "warn"] };
  const INDEX_BADGE = { indexed: ["indexed", "good"], not_indexed: ["not indexed", "bad"], unknown: ["unknown", "muted"] };
  const BING_AI_HINT = "Not measured: in Bing Webmaster Tools open AI Performance, export the CSV and add it to this site's data; the next geo step (python -m aeo geo) reads it.";
  const yesNo = (v, yes, no) => (v === true ? badge(yes, "good") : v === false ? badge(no, "bad") : badge("unknown", "muted"));
  const periodText = (p) => (p && (p.start || p.end) ? `${fmtDay(p.start)} to ${fmtDay(p.end)}` : "—");
  function aiChange(cur, prior, few) {
    if (few) return h("span", { class: "muted-text" }, "not compared");
    return isNum(prior) ? deltaChip(cur, prior) : h("span", { class: "muted-text" }, "no prior");
  }
  function aiView() {
    const rows = aiVisRows(state.site), have = rows.filter(aiHas), t = aiTotals(rows);
    const few = t.status === "too_few";
    const geo = (intel() || {}).geo || {};
    const lead = h("p", { class: "lead" }, "Measured from data the engine already has: GA4 sessions from AI assistants (28 days vs the 28 before), each page's Google index state, " +
      "AI crawler access and answer-first intro, and Bing's own AI citations. Sessions are never added to clicks or money; under 10 sessions is too few to compare." +
      (aiOff() ? " AI answer tracking (asking ChatGPT, Gemini, Perplexity or Claude): not used (owner decision). Which AI crawlers may fetch each page: " : ""),
      aiOff() ? h("a", { href: "#/crawlers" }, "Crawlers") : null, aiOff() ? "." : null);
    const siteTable = table([
      { key: "site", label: "Site", render: (r) => siteName(r.site) },
      { key: "status", label: "Status", render: (r) => badge(...(AI_STATUS[r.status] || AI_STATUS.missing)) },
      { key: "sessions", label: "AI sessions 28d", num: true, sort: (r) => (isNum(r.sessions) ? r.sessions : null) },
      { key: "prior_sessions", label: "Prior 28d", num: true, sort: (r) => (isNum(r.prior_sessions) ? r.prior_sessions : null) },
      { key: "change", label: "Change", nosort: true, render: (r) => (aiHas(r) ? aiChange(r.sessions, r.prior_sessions, r.status === "too_few") : "—") },
      { key: "eligible", label: "AI-eligible pages", sort: (r) => (r.eligible && r.eligible.checked ? r.eligible.eligible / r.eligible.checked : null),
        render: (r) => (r.eligible && isNum(r.eligible.checked) ? `${num(r.eligible.eligible)} of ${num(r.eligible.checked)}` : "—") },
      { key: "bing", label: "Bing AI citations", sort: (r) => (r.bing_ai && isNum(r.bing_ai.citations) ? r.bing_ai.citations : null),
        render: (r) => (r.bing_ai && r.bing_ai.status === "measured" ? num(r.bing_ai.citations) : h("span", { class: "muted-text" }, "missing")) },
      { key: "period", label: "Period", nosort: true, render: (r) => h("span", { class: "cell-sub" }, periodText(r.period), r.updated ? ` · updated ${fmtDay(r.updated)}` : "") },
    ], rows, state.ai, ["ssort", "sdir", "spage"], null, { id: "t-ai-sites", stack: true, caption: "AI visibility by site" });
    if (!have.length && !rows.some((r) => r.eligible || (r.bing_ai && r.bing_ai.status === "measured"))) {
      return [lead, missingBox(`No AI visibility data yet for ${rows.length === 1 ? siteName(rows[0].site) : "any site"} (data/geo/<site>.json ai_visibility).`, "geo"),
        aiActions(rows, geo)];
    }
    // sessions by source, summed over the selected sites (a prior only when every site with that source has one)
    const src = new Map();
    for (const r of have) for (const s of r.by_source || []) {
      const x = src.get(s.source) || { source: s.source, sessions: 0, prior: 0, priorOk: true };
      x.sessions += isNum(s.sessions) ? s.sessions : 0;
      if (isNum(s.prior)) x.prior += s.prior; else x.priorOk = false;
      src.set(s.source, x);
    }
    const sources = [...src.values()].map((x) => ({ ...x, prior: x.priorOk ? x.prior : null }));
    const pages = have.flatMap((r) => (r.pages || []).map((p) => ({ ...p, site: r.site })));
    const bingRows = rows.filter((r) => r.bing_ai);
    const bingMissing = bingRows.filter((r) => r.bing_ai.status !== "measured");
    const losses = rows.flatMap((r) => (r.losses || []).map((l) => ({ ...l, site: r.site })));
    return [lead,
      h("div", { class: "tiles ai-tiles" },
        tileText("AI-assistant sessions · 28d", t.sessions === null ? "missing" : num(t.sessions), t.sessions === null),
        tileText(few ? "Change vs prior 28d: too few to compare" : "Change vs prior 28d", few ? "—" : isNum(t.prior) && t.prior > 0 ? signed(change(t.sessions, t.prior)) : "no prior", few || !isNum(t.prior)),
        tileText("AI-eligible important pages", t.eligible ? `${num(t.eligible.eligible)} of ${num(t.eligible.checked)}` : "not checked", !t.eligible),
        tileText("Bing AI citations", t.bing ? num(t.bing.citations) : "missing", !t.bing),
        tileText("Pages losing AI sessions", t.lossesJudged ? num(t.losses) : t.lossesHeld ? "not judged (held)" : "missing", !t.lossesJudged)),
      block({ id: "ai-sites", title: "By site", sub: `${t.sites} of ${t.rows} site${t.rows === 1 ? "" : "s"} measured${t.end ? `, to ${fmtDay(t.end)}` : ""}. Too few (under ${AI_FEW}) is shown as a count, never as a % change.` }, siteTable),
      block({ id: "ai-sources", title: "By source", sub: "GA4 sessions from each AI assistant, 28 days vs the 28 before." },
        sources.length ? table([
          { key: "source", label: "Source" },
          { key: "sessions", label: "Sessions 28d", num: true },
          { key: "prior", label: "Prior 28d", num: true },
          { key: "change", label: "Change", nosort: true, render: (x) => aiChange(x.sessions, x.prior, few || x.sessions + (x.prior || 0) < AI_FEW) },
        ], sources, state.ai, ["osort", "odir", "opage"], null, { id: "t-ai-src", stack: true, caption: "AI-assistant sessions by source" }) : empty("No AI-assistant source recorded in the period.")),
      block({ id: "ai-pages", title: "By page", sub: "The pages AI assistants send visits to, with what decides whether they can be cited: Google's index state, AI crawler access, an answer-first intro and Bing's AI citations." },
        pages.length ? table([
          { key: "url", label: "Page", cls: "title-cell", render: (p) => [link(p.url, pagePath(p.url), "url"), state.site ? null : h("div", { class: "cell-sub" }, siteName(p.site))] },
          { key: "sessions", label: "Sessions 28d", num: true },
          { key: "sources", label: "Sources", nosort: true, render: (p) => (p.sources || []).join(", ") || "—" },
          { key: "google_index", label: "Google index", render: (p) => h("span", { class: "badge b-" + (INDEX_BADGE[p.google_index] || INDEX_BADGE.unknown)[1], title: p.google_verdict || null }, (INDEX_BADGE[p.google_index] || INDEX_BADGE.unknown)[0]) },
          { key: "crawlers_ok", label: "AI crawlers", render: (p) => yesNo(p.crawlers_ok, "allowed", "blocked"), sort: (p) => (p.crawlers_ok === null || p.crawlers_ok === undefined ? null : +p.crawlers_ok) },
          { key: "answer_first", label: "Answer-first", render: (p) => yesNo(p.answer_first, "yes", "no"), sort: (p) => (p.answer_first === null || p.answer_first === undefined ? null : +p.answer_first) },
          { key: "bing_ai_citations", label: "Bing AI cites", num: true, sort: (p) => (isNum(p.bing_ai_citations) ? p.bing_ai_citations : null) },
        ], pages, state.ai, null, null, { pageSize: 25, id: "t-ai-pages", stack: true, caption: "Pages AI assistants send visits to" }) : empty("No page received AI-assistant sessions in the period.")),
      block({ id: "ai-bing", title: "Bing AI Performance", sub: "How often Bing's AI answers (Copilot) cite each site, from Bing Webmaster Tools' AI Performance report." },
        bingRows.filter((r) => r.bing_ai.status === "measured").length ? h("div", { class: "cards" }, bingRows.filter((r) => r.bing_ai.status === "measured").map((r) => {
          const b = r.bing_ai;
          return h("div", { class: "card" }, h("h3", null, siteName(r.site)), h("div", { class: "lines" },
            line("Citations", num(b.citations)), line("Period", periodText(b.period)),
            (b.pages || [])[0] ? line("Most cited page", link(b.pages[0].url, pagePath(b.pages[0].url), "url")) : null,
            (b.queries || [])[0] ? line("Top query", `“${b.queries[0].query}” · ${num(b.queries[0].citations)}`) : null));
        })) : null,
        bingMissing.length ? h("p", { class: "note" }, h("strong", null, `Missing for ${bingMissing.length === rows.length ? (rows.length === 1 ? siteName(rows[0].site) : "every site") : bingMissing.map((r) => siteName(r.site)).join(", ")}. `),
          (bingMissing.find((r) => r.bing_ai.hint) || { bing_ai: {} }).bing_ai.hint || BING_AI_HINT) : null),
      block({ id: "ai-losses", title: "Losses", sub: "Pages whose AI-assistant sessions fell against the prior 28 days." },
        losses.length ? h("ul", { class: "gap-list" }, losses.map((l) => h("li", null, h("div", { class: "gap-text" }, link(l.url, pagePath(l.url), "url")),
          h("div", { class: "meta" }, badge(`${num(l.prior)} → ${num(l.recent)} sessions`, "warn"), state.site ? null : badge(siteName(l.site), "muted")),
          l.note ? h("div", { class: "note flush" }, l.note) : null))) : t.lossesJudged ? h("p", { class: "note" }, "No page lost AI-assistant sessions in the period.") : null,
        t.lossesJudged ? null : h("p", { class: "note" }, "Not judged: " + lossesUnjudged(rows).join(" · "))),
      aiActions(rows, geo)];
  }
  // the GEO step's actions (data/geo, via intel.geo): est. with their confidence, first-hand evidence over volume
  function aiActions(rows, geo) {
    const withActs = rows.filter((r) => ((geo[r.site] || {}).actions || []).length);
    return block({ id: "ai-actions", title: "GEO actions", sub: "What would make these pages easier for AI assistants to find and cite. Estimates say est. and carry their confidence." },
      withActs.length ? h("div", { class: "cards" }, withActs.map((r) => h("div", { class: "card" }, h("h3", null, siteName(r.site)),
        h("ul", { class: "gap-list" }, geo[r.site].actions.slice(0, 5).map(geoAction)))))
        : missingBox("No GEO action listed for this selection.", "geo"));
  }

  function citationsView() {
    const st = state.targets;
    const q = st.q.toLowerCase();
    const rows = bySite(DATA.targets).filter((r) => !q || (r.url + " " + (r.title || "") + " " + (r.domain || "")).toLowerCase().includes(q));
    if (!DATA.targets.length) return [h("div", { class: "empty" }, "No citation targets recorded. See ", h("a", { href: "#/ai" }, "AI visibility"), ".")];
    return [h("div", { class: "toolbar" }, searchBox(st, "Search targets…", "Search targets"), h("span", { class: "count" }, `${rows.length} targets`)),
      section("Citation targets", "Pages engines cite for your questions, ranked by feasibility and citation impact. Outreach is a human step: nothing is sent.",
        table([
          { key: "priority", label: "Priority", render: (r) => badge(r.priority || "—", r.priority === "P1" ? "good" : r.priority === "P2" ? "info" : "muted") },
          { key: "score", label: "Score", num: true },
          { key: "title", label: "Page", cls: "title-cell", render: (r) => [h("div", { class: "clip" }, link(r.url, r.title || short(r.url))), h("div", { class: "url" }, r.domain || "")] },
          { key: "type", label: "Type" },
          { key: "feasibility", label: "Feasibility" },
          { key: "cites", label: "Cites", num: true },
          { key: "engines", label: "Engines", render: (r) => (r.engines || []).join(", "), sort: (r) => (r.engines || []).length },
          { key: "contact", label: "Contact", render: (r) => safeHref(r.contact) ? link(r.contact, "route") : (r.contact || "—") },
          { key: "status", label: "Status", render: (r) => badge(r.status || "—", r.status === "Listed" ? "good" : r.status === "Dropped" ? "bad" : "muted") },
        ], rows, st, null, null, { pageSize: 40, id: "t-targets" }))];
  }

  function crawlersView() {
    const sites = state.site ? DATA.sites.filter((s) => s.domain === state.site) : DATA.sites;
    const checked = sites.filter((s) => s.crawler && s.crawler.updated);
    if (!checked.length) return [empty("No crawler baseline yet.", "python -m aeo crawl")];
    const tokens = [...new Set(checked.flatMap((s) => Object.keys(s.crawler.robots || {})))];
    const head = h("tr", null, h("th", { scope: "col" }, "Site"), tokens.map((t) => h("th", { scope: "col", class: "cell" }, t)));
    const rows = checked.map((s) => h("tr", null, h("td", null, s.name),
      tokens.map((t) => { const ok = (s.crawler.robots || {})[t]; return h("td", { class: "cell" }, ok === undefined ? "—" : ok ? badge("allowed", "good") : badge("blocked", "bad")); })));
    const robots = section("robots.txt access", "What each crawler token may fetch on the homepage, from the latest robots.txt.",
      h("div", { class: "table-wrap matrix" }, h("table", null, h("thead", null, head), h("tbody", null, rows))));
    const cards = h("div", { class: "cards" }, checked.map((s) => {
      const c = s.crawler;
      const uas = Object.keys(c.user_agents || {}).sort();
      return h("div", { class: "card" },
        h("div", { class: "card-head" }, h("h3", null, s.name), h("span", { class: "meta" }, "checked " + fmtDay(c.updated))),
        h("div", { class: "lines" },
          line("Pages in baseline", num(c.pages)), line("Sitemap URLs", num(c.sitemap_urls)),
          line("llms.txt", c.llms_status === 200 ? `${num(c.llms_urls)} links · covers ${pct(c.llms_coverage)} of sitemap` : `missing (HTTP ${c.llms_status || "—"})`),
          c.llms_dead ? line("Dead llms.txt links", num(c.llms_dead)) : null,
          line("AI bots blocked", (c.blocked_ai || []).join(", ") || "none")),
        h("div", { class: "table-wrap flat" }, h("table", null, h("thead", null, h("tr", null, h("th", { scope: "col" }, "Crawler"), h("th", { class: "num", scope: "col" }, "Fetches"), h("th", { class: "num", scope: "col" }, "Empty shell"), h("th", { class: "num", scope: "col" }, "Not 200"))),
          h("tbody", null, uas.map((u) => h("tr", null, h("td", null, u), h("td", { class: "num" }, num(c.user_agents[u])),
            h("td", { class: "num" }, (c.shells || {})[u] ? badge(String(c.shells[u]), "warn") : "0"), h("td", { class: "num" }, (c.errors || {})[u] ? badge(String(c.errors[u]), "bad") : "0")))))));
    }));
    return [robots, section("Crawler fetches", "Each page fetched as Googlebot and GPTBot daily; critical and most-cited pages as all six crawlers.", cards)];
  }

  function planView() {
    const out = [];
    const plans = Object.entries(DATA.plans || {}).filter(([d]) => !state.site || d === state.site);
    if (!plans.length) return [empty("No 90-day plan yet. It is built every Monday from the Search Console, indexation and link findings;", "python -m aeo plan")];
    const top = state.site
      ? plans.flatMap(([d, p]) => (p.phases || []).flatMap((ph) => (ph.items || []).map((x) => ({ ...x, site: d }))))
      : (DATA.plan_top || []);
    out.push(section(state.site ? "Highest-value work" : "Where the next week pays most",
      "Ranked by adjusted annual clicks per week of effort, the new-business-pitch-builder way. Estimates against a CTR curve after confidence haircuts (est.), not a forecast.",
      table([
        { key: "score", label: "Score", num: true },
        { key: "site", label: "Site", render: (r) => siteName(r.site) },
        { key: "area", label: "Area", render: (r) => badge(r.area, "info") },
        { key: "title", label: "Work", cls: "title-cell", render: (r) => [h("div", null, r.title), r.evidence ? h("div", { class: "url" }, r.evidence) : null] },
        { key: "adjusted_monthly_clicks", label: "Est. clicks/mo (adj.)", num: true },
        { key: "raw_monthly_clicks", label: "Est. raw", num: true },
        { key: "confidence", label: "Conf.", render: (r) => pct(r.confidence), sort: (r) => r.confidence },
        { key: "effort_weeks", label: "Weeks", num: true },
        { key: "owner", label: "Owner" },
      ], top, state.plan, null, null, { pageSize: 30, id: "t-plan" })));
    for (const [d, p] of plans) {
      const hd = p.headline || {};
      const sub = `+${num(hd.adjusted_monthly_clicks)} organic clicks a month est. across ${num(hd.pages)} pages (non-overlapping; ${num(hd.site_wide_items)} site-wide items listed, not added)` +
        (p.headline_value ? ` · separately ≈ ${num(p.headline_value)} a month in money (est.)` : "");
      const phaseCards = h("div", { class: "cards" }, (p.phases || []).map((ph) => h("div", { class: "card" },
        h("h3", null, ph.title), h("p", { class: "note" }, ph.focus),
        h("ul", { class: "plain" }, (ph.workstreams || []).map((w) => h("li", null, h("strong", null, w.workstream), h("div", { class: "note flush" }, "driver: " + w.driver)))),
        (ph.items || []).length ? h("div", { class: "lines" }, ph.items.slice(0, 6).map((x) => line(x.title, "+" + num(x.adjusted_monthly_clicks) + " est."))) : null)));
      const other = p.other || {};
      const streams = [["ai_visibility", "AI visibility (not valued in clicks)"], ["monetization", "Monetization (not valued in clicks)"], ["search_hygiene", "Search hygiene (not valued in clicks)"]]
        .filter(([k]) => (other[k] || []).length)
        .map(([k, label]) => h("div", { class: "card" }, h("h3", null, label), h("ul", { class: "plain" }, other[k].map((a) => h("li", null, `#${a.id} ${a.owner}: ${a.action}`)))));
      out.push(section(`${siteName(d)}: 90-day plan`, sub, phaseCards, streams.length ? [h("div", { class: "gap" }), h("div", { class: "cards" }, streams)] : null));
    }
    // what works: every engine change kind against matched unchanged pages, 28 days before and after (aeo/modules/impact.py)
    const works = bySite(Object.entries(DATA.impact || {}).flatMap(([d, x]) => Object.entries((x && x.works) || {})
      .filter(([, v]) => v && v.units).map(([k, v]) => ({ ...v, kind: k, site: d }))));
    const pctTxt = (x) => (x === null || x === undefined ? "—" : (x >= 0 ? "+" : "") + Math.round(x * 100) + "%");
    // impact.LABELS: the verdict's metric in words
    const METRIC_LABEL = { clicks: "Google clicks", impressions: "Google impressions", bing_clicks: "Bing clicks", bing_impressions: "Bing impressions", ai_referrals: "AI-assistant visits", ai_citations: "AI-answer citations" };
    if (works.length) out.push(section("What works", "Each kind of engine change, measured on the changed pages against unchanged pages of the same site with the same trend, 28 days before and after (est., correlation not proof). Crawl / index: whether Google crawled or indexed the changed pages within 14 days, against matched unchanged pages (est., percentage points); more indexing holds a switch-off, more crawling does not. A kind that hurts clicks with confidence is switched off by the engine; switch it back on in Controls.",
      table([
        { key: "site", label: "Site", render: (r) => siteName(r.site) },
        { key: "kind", label: "Change", render: (r) => badge(FIX_LABEL[r.kind] || r.kind, "info") },
        { key: "units", label: "Pages changed", num: true },
        { key: "n", label: "Measured", render: (r) => num(((r[r.primary || "clicks"] || {}).n) || 0), sort: (r) => ((r[r.primary || "clicks"] || {}).n) || 0 },
        { key: "effect", label: "Est. effect", render: (r) => { const p = r[r.primary || "clicks"] || {}; return p.effect_pct === undefined ? "—" : `${pctTxt(p.effect_pct)} ${METRIC_LABEL[r.primary] || r.primary || ""}`; } },
        { key: "ci", label: "95% interval", render: (r) => { const c = (r[r.primary || "clicks"] || {}).ci95_pct; return c ? `${pctTxt(c[0])} to ${pctTxt(c[1])}` : "—"; } },
        { key: "verdict", label: "Verdict", render: (r) => badge(r.switched_off ? "hurts: switched off" : r.verdict, r.verdict === "helps" ? "good" : r.verdict === "hurts" ? "bad" : "muted") },
        // index and crawl reads 14 days after the change, against matched unchanged pages (percentage points; never a switch-off)
        { key: "index", label: "Crawl / index (14 d)", render: (r) => ["crawl", "index"].map((m) => { const x = (r.index || {})[m] || {}; return x.effect_pp === undefined ? `${m}: ${x.verdict || "—"}` : `${m} est. ${x.effect_pp >= 0 ? "+" : ""}${x.effect_pp} pts (n=${x.n}, ${x.verdict})`; }).join(" · ") },
        { key: "why", label: "Why", cls: "title-cell", render: (r) => [r.why || "", r.note ? ` ${r.note}` : "", r.switch ? ` ${r.switch}` : ""].join("") },
      ], works, state.plan, ["wsort", "wdir", "wpage"], null, { pageSize: 30, id: "t-works" })));
    const imp = bySite(DATA.impact_rows || []);
    out.push(section("Impact", "Before/after Search Console clicks for every change, against the rest of the site over the same windows. Correlation, not proof.",
      imp.length ? table([
        { key: "date", label: "Changed" },
        { key: "site", label: "Site", render: (r) => siteName(r.site) },
        { key: "type", label: "Change", render: (r) => badge(r.type, r.source === "fixer" ? "good" : "info") },
        { key: "url", label: "Page", render: (r) => link(r.url, pagePath(r.url), "url") },
        { key: "status", label: "Status", cls: "title-cell" },
        { key: "clicks", label: "Clicks before → after", render: (r) => (r.before && r.after ? `${num(r.before.clicks)} → ${num(r.after.clicks)}` : "—"), sort: (r) => (r.after ? r.after.clicks : null) },
        { key: "click_gain", label: "Gain vs site trend", render: (r) => (r.click_gain === null || r.click_gain === undefined ? "—" : (r.click_gain >= 0 ? "+" : "") + num(r.click_gain)), sort: (r) => r.click_gain },
        { key: "lift", label: "Lift vs site", render: (r) => (r.lift === null || r.lift === undefined ? "—" : (r.lift >= 0 ? "+" : "") + Math.round(r.lift * 100) + "%"), sort: (r) => r.lift },
      ], imp, state.plan, ["isort", "idir", "ipage"], null, { pageSize: 30, id: "t-impact" }) : empty("No changes tracked yet. The fixer's saves, published refreshes and the title or description edits the crawler sees are measured here.")));
    return out;
  }

  function indexationView() {
    const st = state.idx, out = [];
    const sites = Object.entries(DATA.indexation || {}).filter(([d]) => !state.site || d === state.site);
    if (!sites.length) out.push(empty("No Google index data yet. It comes from Search Console URL Inspection (API secret or the portfolio repository);", "python -m aeo pull && python -m aeo indexation"));
    if (sites.length) out.push(section("Google index coverage", "Google's own verdict per sitemap URL, joined with the crawl of the same page. A page that is not indexed cannot rank or be cited.",
      h("div", { class: "cards" }, sites.map(([d, x]) => {
        const c = x.counts || {};
        return h("div", { class: "card" }, h("h3", null, siteName(d)), bar(x.rate), h("div", { class: "lines" },
          line("Indexed", `${num(x.indexed)} of ${num(x.total)} (${pct(x.rate)})`),
          line("Crawled, not indexed", num(c.crawled || 0)),
          line("Discovered, not crawled", num(c.discovered || 0)),
          line("Unknown to Google", num(c.unknown || 0)),
          line("Technical", num(c.technical || 0)),
          line("Outdated Google verdict", num(c.stale || 0)),
          line("Inspected", x.inspected || "—")),
          h("p", { class: "note" }, "Value per newly indexed page: " + (x.value_basis || "—")));
      }))));
    const findings = sites.flatMap(([d, x]) => (x.findings || []).map((f) => ({ ...f, site: d })));
    if (findings.length) {
      out.push(section("What moves pages into the index", "Site-level fixes, ranked by the clicks they unlock (est.).", table([
        { key: "est_clicks", label: "Est. clicks/28d", num: true },
        { key: "site", label: "Site", render: (r) => siteName(r.site) },
        { key: "owner", label: "Owner" },
        { key: "action", label: "Action", cls: "title-cell" },
      ], findings, st, ["fsort", "fdir", "fpage"], null, { pageSize: 30, id: "t-findings" })));
    }
    const bsites = Object.entries(DATA.bing || {}).filter(([d]) => !state.site || d === state.site);
    if (bsites.length) {
      out.push(section("Bing index (feeds Copilot and ChatGPT search)", "Bing's own crawl and index counts. Far more indexed URLs than the sitemap lists means old, parameter or archive URLs compete for crawl and quality signals.",
        h("div", { class: "cards" }, bsites.map(([d, x]) => {
          const t = x.traffic || {}, ago = x.in_index_28d_ago;
          const errs = Object.entries(x.errors_by_type || {}).map(([k, v]) => `${k} ${v}`).join(", ");
          return h("div", { class: "card" }, h("h3", null, siteName(d)), h("div", { class: "lines" },
            line("In Bing's index", x.in_index == null ? "—" : num(x.in_index) + (ago != null ? ` (${x.in_index - ago >= 0 ? "+" : "−"}${num(Math.abs(x.in_index - ago))} in 28d)` : "")),
            line("Sitemap URLs", num(x.sitemap_urls || 0)),
            line("Bing clicks, 28d", t.clicks == null ? "—" : `${num(t.clicks)} (prior ${num(t.clicks_prior)})`),
            line("Crawl issues (Bing's last crawl)", errs || "none"),
            line("Submitted to Bing", x.submitted_total ? `${num(x.submitted_7d)} this week, ${num(x.submitted_total)} total` : "—"),
            line("Data", `${x.source || "?"} · crawl to ${x.crawl_end || "?"}`)));
        }))));
      const bf = bsites.flatMap(([d, x]) => (x.findings || []).map((f) => ({ ...f, site: d })));
      if (bf.length) out.push(section("Bing fixes", "From Bing's own numbers; not valued in clicks.", table([
        { key: "site", label: "Site", render: (r) => siteName(r.site) },
        { key: "owner", label: "Owner" },
        { key: "action", label: "Action", cls: "title-cell" },
        { key: "evidence", label: "Evidence", cls: "title-cell" },
      ], bf, st, ["bsort", "bdir", "bpage"], null, { pageSize: 30, id: "t-bing" })));
    }
    const trows = Object.entries(DATA.triage || {}).filter(([d]) => !state.site || d === state.site)
      .flatMap(([d, x]) => (x.review || []).map((r) => ({ ...r, site: d })));
    if (trows.length) {
      out.push(section("URL triage: protect historical value", "Broken, suppressed or canonicalized URLs that earned clicks or impressions (Google + Bing). Provisional: review each one; never an automatic redirect, delete or noindex.", table([
        { key: "risk", label: "Risk", render: (r) => badge(r.risk, r.risk === "critical" ? "bad" : r.risk === "high" ? "warn" : "muted"), sort: (r) => ["critical", "high", "medium", "low"].indexOf(r.risk) },
        { key: "site", label: "Site", render: (r) => siteName(r.site) },
        { key: "url", label: "URL", render: (r) => link(r.url, pagePath(r.url), "url") },
        { key: "class", label: "State" },
        { key: "status_source", label: "Status from" },
        { key: "clicks", label: "Clicks", num: true },
        { key: "impressions", label: "Impr.", num: true },
        { key: "reason", label: "Why", cls: "title-cell" },
      ], trows, st, ["tsort", "tdir", "tpage"], null, { pageSize: 30, id: "t-triage" })));
    }
    const q = st.q.toLowerCase();
    const buckets = ["technical", "stale", "discovered", "unknown", "crawled", "utility", "other"];
    const tone = { technical: "bad", stale: "warn", discovered: "warn", unknown: "warn", crawled: "info", utility: "muted" };
    // the per-URL verdicts are index.json, fetched the first time this view opens
    const ready = !sites.length || lazyTotal("index") === 0 || need("index");
    const rows = (ready ? bySite(DATA.index_pages || []) : []).filter((r) => (!st.bucket || r.bucket === st.bucket) &&
      (!q || (r.url + " " + (r.title || "") + " " + (r.reason || "")).toLowerCase().includes(q)));
    const toolbar = h("div", { class: "toolbar" }, searchBox(st, "Search pages…", "Search index pages"),
      sel(st.bucket, buckets, "All states", (v) => { st.bucket = v; st.page = 0; }),
      h("span", { class: "count" }, `${num(rows.length)} pages`));
    if (sites.length && !ready) out.push(section("Pages out of the index", "Why each page is out and what moves it in.", lazyNote("index")));
    else if (sites.length) out.push(section("Pages out of the index", "Why each page is out and what moves it in.", toolbar,
      rows.length ? table([
        { key: "bucket", label: "State", render: (r) => badge(r.bucket, tone[r.bucket] || "muted"), sort: (r) => buckets.indexOf(r.bucket) },
        { key: "url", label: "Page", render: (r) => link(r.url, pagePath(r.url), "url") },
        { key: "reason", label: "Why", cls: "title-cell" },
        { key: "action", label: "Do", cls: "title-cell" },
        { key: "words", label: "Words", num: true },
        { key: "score", label: "AEO", num: true },
        { key: "inlinks", label: "Inlinks", num: true },
        { key: "last_crawl", label: "Last crawl" },
      ], rows, st, null, null, { pageSize: 50, id: "t-index" }) : empty("No pages match.")));
    out.push(h("p", { class: "note" }, "Where each number comes from and how fresh it is: ", h("a", { href: "#/settings/data" }, "Settings → Data sources"), "."));
    return out;
  }

  /* ---------------- Google updates (C1) ---------------- */
  const UPDATE_TONE = { preannounced: "info", rolling_out: "warn", complete: "muted" };
  function impactPanel(r) {
    openPanel(`${r.update}: ${siteName(r.site)}`, h("div", { class: "panel-body" },
      h("p", null, `Clicks ${num((r.pre || {}).clicks)} → ${num((r.post || {}).clicks)} (${isNum(r.change_pct) ? (r.change_pct > 0 ? "+" : "") + num(r.change_pct) + "%" : "—"}), ` +
        `${fmtDay((r.pre || {}).start)}–${fmtDay((r.pre || {}).end)} vs ${fmtDay((r.post || {}).start)}–${fmtDay((r.post || {}).end)}.`),
      r.note ? h("p", { class: "note" }, r.note) : null,
      (r.pages || []).length ? table([
        { key: "url", label: "Page", render: (p) => link(p.url, pagePath(p.url), "url") },
        { key: "pre_clicks", label: "Before", num: true },
        { key: "post_clicks", label: "After", num: true },
        { key: "change", label: "Change", num: true },
      ], r.pages, { sort: "change", dir: 1 }) : h("p", { class: "note" }, "No page breakdown in this file."),
      h("p", { class: "note" }, "These pages moved while the update rolled out: that coincides with the update and does not show it caused the change.")));
  }
  function googleView() {
    const g = DATA.google || {};
    if (!g.phase && !(g.impact || []).length) return [empty("No Google update data yet. The engine reads Google's Search Status Dashboard and the Search Central changelog once a day;", "python -m aeo updates")];
    const one = state.site ? siteRow(state.site) : null;
    const ups = g.updates || [];
    const impact = bySite(g.impact || []);
    const out = [
      h("section", { class: "card", "aria-labelledby": "gp-h" }, h("div", { class: "card-head" }, h("h2", { id: "gp-h" }, "Now"),
        g.fetched ? h("span", { class: "meta" }, `Checked ${fmtWhen(g.fetched)}`) : null), phaseBlock(false)),
      clicksCard(one),
    ];
    out.push(block({ title: "Update windows", sub: "Google's ranking updates from its Search Status Dashboard. Core and spam windows are the shaded bands on the chart." },
      ups.length ? table([
        { key: "name", label: "Update", cls: "title-cell", render: (u) => (u.url ? link(u.url, u.name) : u.name) },
        { key: "kind", label: "Kind", render: (u) => badge(u.kind || "other", u.kind === "core" ? "warn" : u.kind === "spam" ? "info" : "muted") },
        { key: "state", label: "State", render: (u) => badge(String(u.state || "").replace(/_/g, " "), UPDATE_TONE[u.state] || "muted") },
        { key: "start", label: "Start", sort: (u) => u.start || u.announced || "", render: (u) => (u.start ? fmtDay(u.start) : u.announced ? `announced ${fmtDay(u.announced)}` : "—") },
        { key: "end", label: "End", render: (u) => (u.end ? fmtDay(u.end) : u.start ? "rolling out" : "—") },
        { key: "days", label: "Days", num: true, sort: (u) => (u.start && u.end ? (Date.parse(u.end) - Date.parse(u.start)) / 864e5 : null),
          render: (u) => (u.start && u.end ? num(Math.round((Date.parse(u.end) - Date.parse(u.start)) / 864e5)) : "—") },
      ], ups, state.google, null, null, { pageSize: 12, id: "t-updates" }) : empty("No update in Google's list yet.")));
    out.push(block({ title: "Search Central changes", sub: "The 5 newest entries from Google's documentation changelog, blog and crawling changelog." },
      (g.docs || []).length ? card(h("ul", { class: "plain doc-list" }, g.docs.map((d) => h("li", null, h("span", { class: "d" }, fmtDay(d.date)),
        h("span", null, link(d.url, d.title), " ", badge(d.source === "blog" ? "blog" : d.source === "crawling" ? "crawling docs" : "docs", "muted")))))) : empty("No changelog entries fetched yet.")));
    out.push(block({ title: "Impact per site", sub: "Google clicks before and after each completed update, written 7 days after it ends. A change here coincides with the update; it does not show the update caused it." },
      impact.length ? table([
        { key: "update", label: "Update", cls: "title-cell" },
        { key: "site", label: "Site", render: (r) => siteName(r.site) },
        { key: "pre", label: "Clicks before", num: true, sort: (r) => (r.pre || {}).clicks, render: (r) => num((r.pre || {}).clicks) },
        { key: "post", label: "Clicks after", num: true, sort: (r) => (r.post || {}).clicks, render: (r) => num((r.post || {}).clicks) },
        { key: "change_pct", label: "Change", num: true, render: (r) => (isNum(r.change_pct) ? h("span", { class: "delta " + (r.change_pct > 0.5 ? "up" : r.change_pct < -0.5 ? "down" : "flat") }, (r.change_pct > 0 ? "+" : r.change_pct < 0 ? "−" : "±") + num(Math.abs(r.change_pct)) + "%") : "—") },
        { key: "note", label: "Note", cls: "title-cell" },
      ], impact, { sort: "change_pct", dir: 1 }, null, impactPanel) : empty("No completed update has its 7 days of after-data yet.")));
    return out;
  }

  /* ---------------- Quality signals (C4) ---------------- */
  const SIGNALS = {
    about: ["About page", "An About page: who runs the site and why"],
    editorial_policy: ["Editorial policy", "A page on how you research, test and update posts"],
    author_pages: ["Author pages", "One page per author, linked from each post"],
    contact: ["Contact page", "A contact page with a working way to reach you"],
  };
  const MISSING = {
    first_hand: "your own photos, measurements or test notes", author: "a named author with a bio page", evidence: "proof you used it (photos, results)",
    measurements: "numbers from your own testing", photos: "original photos", original_images: "original photos", methodology: "how you tested and picked",
    how_tested: "how you tested and picked", disclosure: "an affiliate disclosure near the top", date: "a last-updated date that matches a real change",
    updated: "a last-updated date that matches a real change", sources: "links to sources for the facts", citations: "links to sources for the facts",
    pros_cons: "pros and cons from your own use", comparison: "a side-by-side comparison from use", reviews: "first-hand reasons for each pick",
  };
  const missingLabel = (m) => String(m || "").replace(/_/g, " ");
  function qualityCard(d, q) {
    const st = state.quality[d] || (state.quality[d] = { sort: "clicks_28d", dir: -1, page: 0 });
    const sig = q.site_signals || {}, ev = q.edit_velocity || null;
    const sigKeys = Object.keys(SIGNALS).concat(Object.keys(sig).filter((k) => !SIGNALS[k]));
    const missingSig = sigKeys.filter((k) => sig[k] === false);
    const days = (ev && ev.days) || [];
    const peak = days.reduce((a, x) => (isNum(x.share) && (!a || x.share > a.share) ? x : a), null);
    const exposed = q.exposed || [];
    return h("section", { class: "card section", "aria-labelledby": "q-" + d.replace(/\W/g, "") },
      h("div", { class: "card-head" }, h("div", { class: "min0" }, h("h2", { id: "q-" + d.replace(/\W/g, "") }, siteName(d)), h("p", { class: "meta" }, `Checked ${fmtDay(q.day)}`)),
        h("div", { class: "pill-list right" }, missingSig.length ? badge(`${missingSig.length} trust page${missingSig.length === 1 ? "" : "s"} missing`, "warn") : badge("trust pages found", "good"),
          ev && ev.alert ? badge("bulk date changes", "bad") : null, exposed.length ? badge(`${q.exposed_total || exposed.length} exposed pages`, "warn") : null)),
      h("div", { class: "grid-even" },
        h("div", null, h("h3", { class: "mini-h flush" }, "Site signals"),
          h("ul", { class: "plain sig-list" }, sigKeys.filter((k) => k in sig).map((k) => {
            const [label, add] = SIGNALS[k] || [cap(missingLabel(k)), ""];
            return h("li", null, badge(sig[k] ? "found" : sig[k] === false ? "missing" : "not checked", sig[k] ? "good" : sig[k] === false ? "warn" : "muted"), " ",
              h("strong", null, label), sig[k] === false && add ? h("span", { class: "note" }, ` · add: ${add}`) : null);
          })),
          missingSig.length ? h("p", { class: "note" }, "Google's page on AI features names author and About pages as helpful: ", link(G.attribution, "attribution and factuality"), ".") : null),
        h("div", null, h("h3", { class: "mini-h flush" }, "Edit velocity"),
          !ev ? h("p", { class: "note" }, "Not measured.")
            : ev.alert ? h("div", { class: "callout bad" }, h("strong", null, "Do next: stop bulk date changes. "),
              peak ? `On ${fmtDay(peak.date)}, ${num(peak.modified)} posts (${pct(peak.share)} of all posts) changed their modified date in one day.` : "Many posts changed their modified date on one day.",
              " Google warns against changing a page's date without a substantial change: ", link(G.helpful, "creating helpful content"), ".")
              : h("p", { class: "note flush" }, peak ? `Highest single-day share of posts modified: ${pct(peak.share)} (${fmtDay(peak.date)}, ${num(peak.modified)} posts).` : "No modified dates recorded."),
          days.length > 1 ? chart([{ name: "Posts modified", cls: "s1", points: days.map((x) => [String(x.date).slice(0, 10), isNum(x.modified) ? x.modified : null]) }],
            { height: 40, label: `${siteName(d)}: posts modified per day` }) : null)),
      h("h3", { class: "mini-h" }, `Most exposed pages (${num(q.exposed_total || exposed.length)})`),
      exposed.length ? [h("p", { class: "note flush" }, "Buying-intent pages (best, vs, reviews, alternatives, lists) without first-hand evidence. Google's review guidance asks for evidence of own use, measurements and first-hand reasons for each pick: ",
        link(G.reviews, "write high-quality reviews"), "."),
        table([
          { key: "title", label: "Page", cls: "title-cell", render: (r) => [h("div", { class: "clip" }, r.title || pagePath(r.url)), link(r.url, pagePath(r.url), "url")] },
          { key: "intent", label: "Intent", render: (r) => badge(r.intent || "—", "info") },
          { key: "missing", label: "Missing", nosort: true, render: (r) => h("div", { class: "pill-list" }, (r.missing || []).map((m) => badge(missingLabel(m), "warn"))) },
          { key: "affiliate_links", label: "Affiliate links", num: true },
          { key: "clicks_28d", label: "Clicks 28d", num: true },
          { key: "add", label: "What to add", cls: "title-cell", nosort: true, render: (r) => cap((r.missing || []).map((m) => MISSING[m] || missingLabel(m)).join("; ")) || "—" },
        ], exposed, st, null, null, { pageSize: 20, id: "t-q-" + d.replace(/\W/g, "") })] : h("p", { class: "note" }, "No exposed page found."));
  }
  function qualityView() {
    const all = DATA.quality || {};
    // sites with the most to fix first: a bulk-edit alert, then missing trust pages, then exposed pages
    const weight = (q) => ((q.edit_velocity || {}).alert ? 1e6 : 0) + Object.values(q.site_signals || {}).filter((v) => v === false).length * 1e4 + (q.exposed_total || 0);
    const doms = Object.keys(all).filter((d) => !state.site || d === state.site).sort((a, b) => weight(all[b]) - weight(all[a]));
    if (!doms.length) return [empty(Object.keys(all).length ? "No quality check for this site yet." : "No quality signals yet. The crawler writes them per site;", "python -m aeo crawl")];
    return [h("p", { class: "note lead" }, "Trust pages, bulk date changes and the commercial pages with the least first-hand evidence, per site. Fix the missing evidence before adding words.")]
      .concat(doms.map((d) => qualityCard(d, all[d])));
  }

  /* ---------------- Autopilot + reports ---------------- */
  let runsCache = null;
  function runsBox() {
    const box = h("div", null, h("p", { class: "note" }, "Loading workflow runs…"));
    if (!remote.available) {
      box.replaceChildren(card(h("p", null, "Live run status comes from the control API, which is not available here. ", actionsUrl() ? link(actionsUrl(), "See every run on GitHub") : "", ".")));
      return box;
    }
    const draw = (rows, err) => box.replaceChildren(err ? card(h("p", { class: "note" }, `Could not load runs (${err}). `, link(actionsUrl(), "Open GitHub Actions"), "."))
      : rows.length ? table([
        { key: "started", label: "Started", render: (r) => `${fmtWhen(r.started)} (${rel(r.started)})` },
        { key: "title", label: "Run", cls: "title-cell", render: (r) => r.title || r.event || "—" },
        { key: "status", label: "Status", render: (r) => r.status === "completed" ? badge(r.conclusion || "done", r.conclusion === "success" ? "good" : r.conclusion === "cancelled" ? "muted" : "bad") : badge(String(r.status || "").replace(/_/g, " "), "info") },
        { key: "event", label: "Trigger" },
        { key: "url", label: "", nosort: true, render: (r) => link(r.url, "open") },
      ], rows, { sort: "started", dir: -1 }) : empty("No runs returned."));
    if (runsCache && Date.now() - runsCache.at < 30000) draw(runsCache.rows, runsCache.err);
    else api("/api/runs", { timeout: 10000 }).then((j) => { runsCache = { at: Date.now(), rows: j.runs || [], err: j.reason || null }; draw(runsCache.rows, runsCache.err); })
      .catch((e) => { runsCache = { at: Date.now(), rows: [], err: e.message }; draw([], e.message); });
    return box;
  }
  // v22 (C32.B): `python -m aeo locks-check` (data/connections.json locks_check): observe -> enforce evidence, report only
  function locksBlock() {
    const lc = (DATA.connections || {}).locks_check;
    const sub = "Whether the shared write lock could move from observe to enforce. Turning enforce on stays the owner's repository variable AEO_SHARED_LOCKS.";
    if (!lc) return block({ title: "Shared write lock", sub }, empty("No lock check recorded yet.", "python -m aeo locks-check"));
    const tone = lc.verdict === "enforcing" || String(lc.verdict).startsWith("ready") ? "good" : lc.verdict === "off" ? "muted" : "warn";
    const sib = (lc.siblings || {}).publishes_nothing || {}, conf = (lc.siblings || {}).conflicts || {};
    return block({ title: "Shared write lock", sub: sub + ` Checked ${fmtDay(lc.checked)}.` },
      h("section", { class: "card" },
        h("p", null, badge(String(lc.verdict || "unknown"), tone), " mode ", String(lc.mode || "?")),
        h("dl", { class: "kv" },
          kv("Store", lc.configured ? `${lc.store} (${lc.reachable === true ? "reachable" : lc.reachable === false ? "unreachable" : "not checked"})` : "not configured"),
          kv(`Locked writes, ${lc.days} days`, `${lc.locked_writes} of ${lc.needed_locked_writes} needed (${lc.writes} writes)`),
          kv("Refusals", String((lc.refusals || []).length)),
          kv("Own leftover locks", String(((lc.own_stale || {}).live || []).length + ((lc.own_stale || {}).journal_notes || 0))),
          kv("Unresolved write outcomes", `${lc.open_outcomes} open, ${lc.dead_letters} past 3 runs`),
          kv("Siblings publishing nothing", Object.keys(sib).map((k) => `${k} (${sib[k].checked || "?"})`).join(", ")),
          kv("Write conflicts for the owner", Object.keys(conf).map((k) => `${k}: ${conf[k].owner}`).join(", "))),
        (lc.why || []).length ? h("ul", { class: "plain" }, lc.why.map((w) => h("li", null, String(w)))) : null));
  }
  function writerReadinessBlock() {
    const report = (DATA.connections || {}).writer_readiness;
    if (!report || typeof report !== "object") return null;
    const counts = {};
    for (const writers of Object.values(report.sites || {})) {
      for (const [writer, value] of Object.entries(writers || {})) {
        const c = counts[writer] || (counts[writer] = { staged: 0, monitor: 0 });
        for (const scope of Object.values(value.scopes || {})) {
          if (scope.status === "staged_coverage") c.staged++;
          else c.monitor++;
        }
      }
    }
    return block({ title: "Portfolio writer readiness",
      sub: "Staged fence checks are evidence only. Production enforcement remains unverified." },
      h("section", { class: "card" }, h("dl", { class: "kv" },
        kv("ACE coverage source", String(report.source || "unknown").replaceAll("_", " ")),
        ...Object.entries(counts).map(([writer, c]) => kv(writer, num(c.staged) + " staged / " + num(c.monitor) + " monitor-only")))));
  }
  function autopilotView() {
    const sc = DATA.schedule || {};
    const base = dailySteps();
    const chips = (steps) => h("div", { class: "steps" }, (steps || []).map((s) => h("span", { class: "step" + (base.has(s) ? "" : " extra") }, STEP[s] || s)));
    const slots = (sc.slots || []).map((s) => s.slot);
    const auto = sc.mode === "auto";   // cli.resolve_slot: hourly wake-ups, each slot once a day
    const week = sc.week || [];
    const next = upcoming(10);
    const hist = DATA.run_history || [];
    const log = bySite(DATA.runlog || []);
    return [
      h("div", { class: "grid-even" },
        h("section", { class: "card" }, h("div", { class: "card-head" }, h("h2", null, "Last run"), runNowButton("primary small")), lastRunBlock(),
          h("p", { class: "note" }, auto ? `Wakes ${/^\d+ \* \* \* \*$/.test(sc.wake || "") ? "every hour" : "on its crons"} (${sc.wake}) and runs only what is due: ` : "Schedule: ",
            (sc.due || []).length ? `due from ${sc.due.map((d) => `${String(d.hour).padStart(2, "0")}:00 (${d.slot})`).join(" and ")} ${city()}; ` : "",
            (sc.slots || []).map((s, i) => [i ? " · " : "", `${s.slot} ${auto ? "from " : ""}${s.local} ${city()} (${s.utc} UTC)`]), ". ", actionsUrl() ? link(actionsUrl(), "Workflow on GitHub") : "")),
        h("section", { class: "card" }, h("div", { class: "card-head" }, h("h2", null, `Last 7 days`)), activityTiles(),
          h("p", { class: "note" }, "Counts come from the fix history, Bing's submission log, refresh records and the action tracker."))),
      locksBlock(),
      writerReadinessBlock(),
      block({ title: "Workflow runs", sub: "The last 10 runs of the autopilot workflow, live from GitHub through the control API." }, runsBox()),
      block({ title: "Next runs", sub: auto ? `Times in ${city()}: the first hourly wake-up from each slot's hour. The other wake-ups find nothing due and exit; a late or dropped one moves the run to the next hour.`
        : `Times in ${city()}. GitHub may start a scheduled run a few minutes late.` },
        next.length ? table([
          { key: "at", label: "When", render: (r) => h("span", { class: "nowrap" }, fmtWhen(r.at)) },
          { key: "slot", label: "Slot", render: (r) => badge(r.slot, r.slot === "morning" ? "accent" : "muted") },
          { key: "steps", label: "Runs", cls: "title-cell", nosort: true, render: (r) => chips(r.steps) },
        ], next, { sort: "at", dir: 1 }) : empty("No upcoming runs in this build's schedule. Rebuild the dashboard.")),
      block({ title: "Weekly schedule", sub: "What each slot runs by weekday, from the workflow's cron slots and the engine's cadence. Highlighted steps run only that day; the answerability pass runs on the first Tuesday of the month only." },
        week.length ? h("div", { class: "table-wrap" }, h("table", null, h("thead", null, h("tr", null, h("th", { scope: "col" }, "Day"), slots.map((s) => h("th", { scope: "col" }, cap(s))))),
          h("tbody", null, week.map((w) => h("tr", null, h("th", { scope: "row" }, w.day), slots.map((s) => h("td", null, chips(w[s])))))))) : empty("The workflow file was not found when the dashboard was built.")),
      block({ title: "Engine runs", sub: "Steps each run executed (data/runs/)." },
        hist.length ? table([
          { key: "name", label: "Run", render: (r) => `${fmtDay(r.day)} · ${r.slot}` },
          { key: "errors", label: "Errors", num: true, render: (r) => (r.errors ? badge(`${r.errors} error${r.errors === 1 ? "" : "s"}`, "bad") : r.errors === 0 ? "0" : "—") },
          { key: "steps", label: "Steps", cls: "title-cell", nosort: true, render: (r) => chips(r.steps) },
        ], hist, state.auto, ["hsort", "hdir", "hpage"], null, { pageSize: 10, id: "t-hist" }) : empty("No run summaries yet.")),
      block({ title: "Run log", sub: "One line per module run, newest first." },
        log.length ? table([
          { key: "date", label: "Date" }, { key: "module", label: "Module" }, { key: "site", label: "Site", render: (r) => siteName(r.site) }, { key: "summary", label: "Summary", cls: "title-cell" },
        ], log, state.auto, null, null, { pageSize: 25, id: "t-runlog" }) : empty("No module runs logged yet.")),
    ];
  }
  function reportsView() {
    const out = [];
    out.push(section("Posts by day", "Every post the engine wrote (\"Do next\" first). The same text goes to Slack, Discord or Telegram when configured.",
      DATA.reports.length ? h("div", { class: "cards" }, DATA.reports.map((r) => h("div", { class: "card" }, h("h3", null, fmtDay(r.date) + ", " + r.date.slice(0, 4)),
        h("ul", { class: "plain" }, r.files.map((f) => h("li", null, f.url ? link(f.url, f.name) : f.name)))))) : empty("No reports yet.", "python -m aeo daily")));
    out.push(section("Master docs", "One AEO master doc per site: action tracker, alert log, changelog, entity audit, weekly results.",
      h("div", { class: "pill-list" }, DATA.sites.map((s) => s.master ? link(s.master, s.name, "badge b-info") : badge(s.name, "muted")))));
    if (repo()) out.push(h("p", { class: "note" }, "Repository: ", link(`https://github.com/${repo()}`, repo()), " · ", link(`https://github.com/${repo()}/actions`, "workflow runs")));
    return out;
  }

  /* ---------------- Settings ---------------- */
  const optionalKey = (r) => !!r.not_used || (r.group === "AI answers" && r.set !== true);
  function settingsView() {
    const su = DATA.setup || {};
    const conn = DATA.connections || {};
    const status = (v) => (v === true ? badge("set", "good") : v === false ? badge("missing", "bad") : badge("unknown", "muted"));
    const crow = Object.entries(conn.sites || {}).filter(([d]) => !state.site || d === state.site).flatMap(([d, v]) =>
      // one row per source: an object without a status (the WordPress secret, an older check's per-site freshness) is not one
      Object.entries(v || {}).filter(([k, e]) => k !== "wordpress" && e && typeof e === "object" && e.status).map(([k, e]) => ({ site: d, kind: k, ...e })));
    // contract D: the autopilot's own freshness row (doctor), when the data check recorded one
    const ap = (conn.freshness || {}).autopilot;
    if (ap && typeof ap === "object") {
      crow.unshift({ site: "", kind: "autopilot", status: ap.stale === true ? "stale" : ap.status || "?", end: ap.end, age_days: ap.age_days,
        source: `last morning ${ap.last_morning ? fmtDay(ap.last_morning) : "none"} · last afternoon ${ap.last_afternoon ? fmtDay(ap.last_afternoon) : "none"}` });
    }
    const kindLabel = { gsc: "Search Console", url_inspection: "URL Inspection", bing: "Bing Webmaster", ga4: "GA4", autopilot: "Autopilot runs" };
    const theme = (() => { try { return localStorage.getItem("aeo-theme") || ""; } catch (e) { return ""; } })();
    const sites = state.site ? DATA.sites.filter((s) => s.domain === state.site) : DATA.sites;
    const unl = unlockItems();
    return [
      block({ id: "unlock", title: "Unlock next", sub: "The setup steps still open, most valuable first, each with what it switches on and the command (PowerShell, in the repository folder)." },
        unl.length ? card(unlockList(unl)) : empty("Every step the engine can check is done.")),
      block({ id: "remote", title: "Remote control", sub: "Approve, reject, pause and run from this page, on any device." },
        viaGitHub() ? card(h("div", { class: "run-status" }, h("span", { class: "big-dot good", "aria-hidden": "true" }),
          h("div", null, h("strong", null, "Acts through GitHub"),
            h("div", { class: "meta" }, "A decision button opens a new GitHub issue with the command filled in. Submit it: the engine records the decision " +
              "(only for the repository owner), replies with what it recorded and closes the issue once it is saved (otherwise it stays open with the reason). Run now opens the autopilot workflow, where GitHub shows Run workflow."))),
          h("ul", { class: "plain" },
            h("li", null, link(workflowUrl(), "Autopilot workflow (Run workflow)")),
            h("li", null, link(inboxUrl(), "Owner inbox: the AEO inbox issue"), " · messages for you when no Telegram, Slack or Discord channel is set"),
            h("li", null, "Commands can also go in a comment on any issue, one per line, for example ", h("code", null, "/done 12"), ".")))
        : card(h("div", { class: "run-status" }, h("span", { class: "big-dot " + (remote.write ? "good" : "warn"), "aria-hidden": "true" }),
          h("div", null, h("strong", null, remote.write ? `On: signed in as ${remote.user || "owner"}` : remote.available ? "Read-only" : "Off on this address"),
            h("div", { class: "meta" }, remote.write ? "Buttons record each decision in control/decisions/ and start GitHub Actions runs." : `Reason: ${remote.reason}. Buttons show the command and the GitHub route instead.`))),
          h("h3", { class: "mini-h" }, "How to turn it on"),
          h("ol", { class: "plain-steps" },
            h("li", null, "Deploy the dashboard with its ", h("code", null, "functions/api"), " folder (Cloudflare Pages does this from the repository)."),
            h("li", null, "Put the Pages project behind Cloudflare Access (Zero Trust → Access → Applications) for your email only."),
            h("li", null, "In Pages → Settings → Variables and Secrets, set ", ["GITHUB_TOKEN", "GITHUB_REPO", "CF_ACCESS_TEAM_DOMAIN", "CF_ACCESS_AUD"].map((k, i) => [i ? ", " : "", h("code", null, k)]),
              " and optionally ", h("code", null, "ALLOWED_EMAILS"), ".")),
          docUrl() ? h("p", { class: "note" }, link(docUrl(), "Full instructions: docs/control-and-refresh.md")) : null,
          h("p", { class: "note" }, "Without it, every decision still works from GitHub (mobile app included): ", actionsUrl() ? link(actionsUrl(), "Actions → AEO autopilot → Run workflow") : "Actions → AEO autopilot → Run workflow",
            ", command ", h("code", null, "decide"), ", args such as ", h("code", null, "refresh r-plantastichaven-3426-20261201 approve"), "."))),
      block({ id: "secrets", title: "Engine secrets", sub: su.checked ? `As seen by the engine's last data check on ${fmtDay(su.checked)} (data/connections.json). Values are never shown, only whether they are set.` : "The engine has not recorded a data check yet (python -m aeo doctor)." },
        (su.items || []).length ? table([
          { key: "secret", label: "Secret", render: (r) => h("code", null, r.secret) },
          // the AI-answer tracker's API keys are optional: AI visibility is measured without them, so an unset one is not a gap
          { key: "set", label: "Status", render: (r) => (optionalKey(r) ? badge(r.not_used || "optional, not used", "muted") : status(r.set)),
            sort: (r) => (optionalKey(r) ? 1.5 : r.set === false ? 0 : r.set === true ? 2 : 1) },
          { key: "unlocks", label: "Unlocks", cls: "title-cell" },
          { key: "command", label: "Set it (PowerShell)", nosort: true, render: (r) => (r.set === true || optionalKey(r) ? h("span", { class: "note flush" }, "—") : copyBtn(r.command, `Copy the setup command for ${r.secret}`)) },
        ], su.items, { sort: "set", dir: 1 }) : empty("No secret status recorded yet.", "python -m aeo doctor"),
        su.drafting ? h("p", { class: "note" }, su.drafting.not_used
          ? "AI drafting and AI answer tracking: not used (owner decision). AI visibility is measured from GA4 AI-assistant sessions, Bing's AI Performance export and the crawler's AI-bot checks; Tier A adds quick answers copied word for word from each page's own text."
          : su.drafting.available
          ? `Drafting: on, via ${(su.drafting.providers || []).join(", ")} (refresh drafts: ${(su.drafting.tiers || {}).flagship || "?"}).`
          : "Drafting: off in the last run (no AI provider was set up), so refreshes, intros and replies were not drafted.") : null,
        (su.wordpress || []).length ? [h("h3", { class: "mini-h" }, "WordPress logins (one per site)"), table([
          { key: "site", label: "Site", render: (r) => siteName(r.site) },
          { key: "secret", label: "Secret", render: (r) => h("code", null, r.secret) },
          { key: "set", label: "Status", render: (r) => status(r.set) },
          { key: "unlocks", label: "Unlocks", cls: "title-cell" },
          { key: "command", label: "Set it", nosort: true, render: (r) => (r.set ? "—" : copyBtn(r.command, `Copy the setup command for ${r.secret}`)) },
        ], su.wordpress, { sort: "site", dir: 1 })] : null),
      block({ id: "setup", title: "Setup commands (PowerShell, in the repository folder)", sub: "The setup script asks for each missing secret with hidden input, tests it against the real service, and saves it to GitHub. Nothing is printed or written to disk." },
        h("div", { class: "stack" },
          h("div", null, h("div", { class: "mini-h flush" }, "Set everything that is missing"), codeBlock(su.command || ".venv\\Scripts\\python.exe infra\\setup_secrets.py")),
          h("div", null, h("div", { class: "mini-h flush" }, "Only Search Console and Bing"), codeBlock((su.command || ".venv\\Scripts\\python.exe infra\\setup_secrets.py") + " --search")),
          h("div", null, h("div", { class: "mini-h flush" }, "Show what is set, ask nothing"), codeBlock((su.command || ".venv\\Scripts\\python.exe infra\\setup_secrets.py") + " --check")))),
      block({ id: "data", title: "Data sources and freshness", sub: `Checked ${fmtDay(conn.checked)}. Stale (over 10 days) or missing sources are named in the standup.` },
        crow.length ? table([
          { key: "site", label: "Site", render: (r) => (r.site ? siteName(r.site) : "Engine") },
          { key: "kind", label: "Source", render: (r) => kindLabel[r.kind] || r.kind },
          { key: "status", label: "Status", render: (r) => badge(r.status || "?", r.status === "ok" ? "good" : r.status === "stale" ? "warn" : "bad") },
          { key: "source", label: "From" },
          { key: "end", label: "Data to", render: (r) => fmtDay(r.end) },
          { key: "age_days", label: "Age (days)", num: true },
        ], crow, state.settings, ["csort", "cdir", "cpage"], null, { pageSize: 40, id: "t-conn" }) : empty("No data check recorded yet.", "python -m aeo doctor")),
      helperDiagnosticsBlock(state.site || ""),
      block({ id: "sites", title: "Site controls", sub: "Pause a site, or switch its automatic fixes. Each switch is a decision the engine applies on its next run; it overrides sites.yaml." },
        h("div", { class: "cards" }, sites.map((s) => {
          const wp = (su.wordpress || []).find((w) => w.site === s.domain);
          return h("div", { class: "card" }, h("div", { class: "card-head" }, h("div", { class: "min0" }, h("h3", null, h("a", { href: "#/site/" + encodeURIComponent(s.domain) }, s.name)),
            h("p", { class: "meta" }, s.paused ? "Paused" : "Active", wp ? ` · ${wp.set ? "WordPress login set" : "no WordPress login"}` : "", s.submit ? " · Bing submission on" : "")), pauseButton(s)),
            h("div", { class: "controls-grid" }, FIXES.map((f) => fixSwitch(s, f))));
        }))),
      block({ id: "appearance", title: "Appearance" }, card(h("div", { class: "filters", role: "radiogroup", "aria-label": "Colour theme" },
        [["", "Match the system"], ["light", "Light"], ["dark", "Dark"]].map(([v, label]) => h("button", { type: "button", role: "radio", "aria-checked": String(theme === v),
          onclick: () => { setTheme(v); render(); } }, label))))),
    ];
  }

  /* ---------------- Growth intelligence (data.json `intel`, built by aeo/site.py _intel) ----------------
     Missing data stays missing (never 0), money is shown in its own currency and never added to clicks,
     sessions or another currency, and estimates say est. */
  const INTEL_FILL = {
    plan: { cmd: "python -m aeo plan", needs: "value_per_visit in sites.yaml (owner_set) or measured revenue" },
    revenue: { cmd: "python -m aeo revenue", needs: "GA4 revenue through GSC_SERVICE_ACCOUNT_JSON, or value_per_visit in sites.yaml" },
    geo: { cmd: "python -m aeo geo" },
    coord: { cmd: "python -m aeo coord" },
    gsc: { cmd: "python -m aeo pull", needs: "GSC_SERVICE_ACCOUNT_JSON" },
    ga4: { cmd: "python -m aeo pull", needs: "ga4_properties in sites.yaml and GSC_SERVICE_ACCOUNT_JSON" },
    bing: { cmd: "python -m aeo pull", needs: "BING_API_KEY" },
    url_inspection: { cmd: "python -m aeo pull", needs: "GSC_SERVICE_ACCOUNT_JSON" },
    publish_index: { cmd: "python -m aeo publish-index" },
    crawl: { cmd: "python -m aeo crawl" },
    site: { cmd: "python -m aeo site" },
  };
  const SRC_LABEL = { gsc: "Search Console", ga4: "GA4", bing: "Bing", url_inspection: "URL Inspection", answers: "AI answers", publish_index: "Publish-to-index", crawl: "Crawl" };
  const FRESH_KEYS = ["gsc", "ga4", "bing", "url_inspection", "publish_index", "crawl"];
  const CHANNEL_SRC = ["gsc", "ga4", "bing", "url_inspection"];
  const GA4_CHANNELS = ["Organic Search", "AI Assistant", "Direct", "Referral", "Organic Social"];
  const REV_STATUS = { measured: ["Measured", "good"], owner_set: ["Owner-set", "info"], not_tracked: ["Not tracked", "warn"], no_ga4: ["No GA4", "warn"], missing: ["Missing", "muted"], unknown: ["Status unknown", "muted"] };
  const GAP_SRC = { revenue: "revenue", ga4: "GA4", monetize: "monetization", ga4_affiliate: "GA4 affiliate clicks" };
  const intel = () => (DATA && DATA.intel) || null;
  const intelSites = () => (state.site ? DATA.sites.filter((s) => s.domain === state.site) : DATA.sites).map((s) => s.domain);
  const plural = (n, word) => `${num(n)} ${word}${n === 1 ? "" : "s"}`;
  function fillHint(key) {
    const f = INTEL_FILL[key];
    return f ? ["Fill it with ", h("code", null, f.cmd), f.needs ? ` (needs ${f.needs})` : "", "."] : null;
  }
  const fillText = (key) => (INTEL_FILL[key] ? INTEL_FILL[key].cmd + (INTEL_FILL[key].needs ? ` (needs ${INTEL_FILL[key].needs})` : "") : "");
  function missingBox(msg, key) { return h("div", { class: "empty" }, msg, " ", fillHint(key)); }
  const noIntel = () => missingBox("This build has no growth intelligence (data.json has no intel key).", "site");
  function money(v, cur, digits) {
    if (!isNum(v)) return "—";
    const d = digits ?? (Math.abs(v) < 1 && v !== 0 ? 4 : 2);
    if (cur) {
      try { return new Intl.NumberFormat("en-US", { style: "currency", currency: cur, maximumFractionDigits: d }).format(v); } catch (e) { /* not an ISO code */ }
      return `${v.toLocaleString("en-US", { maximumFractionDigits: d })} ${cur}`;
    }
    return v.toLocaleString("en-US", { maximumFractionDigits: d });
  }
  function revBadge(status) { const [t, tone] = REV_STATUS[status] || REV_STATUS.unknown; return badge(t, tone); }
  function basisBadge(b) {
    return b === "measured" ? badge("measured", "good") : b === "owner_set" ? badge("owner_set", "info") : badge(b ? String(b) : "basis unknown", "muted");
  }
  function srcBadge(st, key) {
    if (!st || st.status === "missing" || !st.end) return h("span", { class: "badge b-warn", title: `${SRC_LABEL[key] || key} missing. ${fillText(key)}` }, "missing");
    const stale = st.stale === true || st.status === "stale";
    const tone = st.status === "error" ? "bad" : stale ? "warn" : "good";
    const age = isNum(st.age_days) ? `${st.age_days}d` : "";
    const title = `${SRC_LABEL[key] || key}: data to ${fmtDay(st.end)}${age ? `, ${age} old` : ""}${isNum(st.cadence_days) ? `, expected every ${st.cadence_days}d` : ""}`;
    return h("span", { class: "badge b-" + tone, title }, st.status === "error" ? "error" : stale ? `stale · ${age}` : age || "ok");
  }
  function tileText(label, text, off) {
    return h("div", { class: "tile" }, h("div", { class: "n" + (off ? " off" : "") }, text), h("div", { class: "l" }, label));
  }
  function intelCounts(sites) {
    const I = intel() || {};
    const c = { stale: 0, missing: 0, gaps: 0, gapSites: 0, measured: 0, sites: sites.length };
    for (const d of sites) {
      const f = (I.freshness || {})[d] || {};
      for (const k of FRESH_KEYS) {
        const x = f[k];
        if (!x || x.status === "missing" || !x.end) c.missing++;
        else if (x.stale === true || x.status === "stale") c.stale++;
      }
      const g = ((I.tracking_gaps || {})[d] || []).length;
      c.gaps += g;
      if (g) c.gapSites++;
      if ((((I.revenue || {}).sites || {})[d] || {}).status === "measured") c.measured++;
    }
    return c;
  }

  function intelPriorities() {
    const P = (intel() || {}).priorities;
    const sub = "Plan work ranked by its estimated value per week of effort (revenue score = adj. clicks × value per visit × 12 ÷ weeks). " +
      "Value and clicks are separate columns and never added. Estimates against a CTR curve after confidence haircuts (est.).";
    if (!P || P.status !== "ok") {
      return block({ id: "intel-priorities", title: "Revenue priorities", sub },
        missingBox("No revenue-weighted priorities yet: data/plan/portfolio.json has no revenue_top.", "plan"));
    }
    const rows = bySite(DATA.plan_revenue_top || []);
    const valued = P.value_sites || [];
    if (!rows.length) {
      return block({ id: "intel-priorities", title: "Revenue priorities", sub },
        missingBox(valued.length ? `No valued work for ${state.site ? siteName(state.site) : "these sites"} in the plan of ${fmtDay(P.updated)}.`
          : "No site sets value_per_visit in sites.yaml, so no work is valued in money; clicks stay ranked in the 90-day plan.", "plan"));
    }
    return block({ id: "intel-priorities", title: "Revenue priorities", sub: sub + ` Plan of ${fmtDay(P.updated)}; valued sites: ${valued.map(siteName).join(", ") || "—"}.` },
      table([
        { key: "revenue_score", label: "Revenue score", num: true },
        { key: "site", label: "Site", render: (r) => siteName(r.site) },
        { key: "title", label: "Work", cls: "title-cell", render: (r) => [h("div", null, r.title), r.page ? link(r.page, pagePath(r.page), "url") : null, r.evidence ? h("div", { class: "url" }, r.evidence) : null] },
        { key: "adjusted_monthly_value", label: "Est. value/mo", num: true, render: (r) => (isNum(r.adjusted_monthly_value) ? "≈ " + money(r.adjusted_monthly_value, null, 2) + " est." : "—") },
        { key: "value_basis", label: "Value basis", render: (r) => basisBadge(r.value_basis) },
        { key: "adjusted_monthly_clicks", label: "Est. clicks/mo (adj.)", num: true },
        { key: "confidence", label: "Conf.", render: (r) => pct(r.confidence), sort: (r) => r.confidence },
        { key: "effort_weeks", label: "Weeks", num: true },
        { key: "owner", label: "Owner" },
      ], rows, state.intel, null, null, { pageSize: 15, id: "t-intel-pri", stack: true, caption: "Revenue priorities" }),
      h("p", { class: "note" }, "owner_set: the value per visit you set in sites.yaml (no currency stated there). measured: revenue the engine measured. Basis unknown: the plan row's value does not match either."));
  }

  function rollupCard(g) {
    const period = g.start || g.end ? `${fmtDay(g.start)} to ${fmtDay(g.end)}` : "—";
    return h("div", { class: "card" },
      h("h3", null, `${g.currency}: ${money(g.revenue_per_organic_visit, g.currency)} per organic visit`),
      h("div", { class: "lines" },
        line("Organic revenue", money(g.organic_revenue, g.currency, 2)), line("Organic sessions", num(g.organic_sessions)),
        line("Sites", (g.sites || []).map(siteName).join(", ") || "—"), line("Period", period + (g.periods_differ ? " (sites differ)" : ""))),
      (g.left_out || []).length ? h("p", { class: "note" }, `Left out, revenue or sessions missing: ${g.left_out.map(siteName).join(", ")}.`) : null);
  }
  function rpvCell(r) {
    if (isNum(r.revenue_per_organic_visit)) {
      return [money(r.revenue_per_organic_visit, r.currency), r.currency ? null : h("div", { class: "cell-sub" }, "no currency stated"),
        r.rpv_computed ? h("div", { class: "cell-sub" }, "revenue ÷ sessions") : null];
    }
    const word = { not_tracked: "not tracked", no_ga4: "no GA4", missing: "missing" }[r.status] || "missing";
    return [h("span", { class: "muted-text" }, word),
      isNum(r.owner_value_per_visit) ? h("div", { class: "cell-sub" }, `owner-set ${money(r.owner_value_per_visit, null)} per visit (sites.yaml, no currency)`) : null];
  }
  function intelRevenue() {
    const I = intel();
    const sub = "Per site, from data/revenue/<site>.json. Each currency is rolled up on its own and never added to another; " +
      "missing revenue is shown as missing, not 0. Revenue is never added to clicks or AI visibility.";
    if (!I) return block({ id: "intel-revenue", title: "Revenue per organic visit", sub }, noIntel());
    const R = (I.revenue || {}).sites || {};
    const rows = intelSites().map((d) => ({ ...(R[d] || { status: "missing" }), site: d }));
    const missing = rows.filter((r) => r.status === "missing").length;
    const rollup = state.site ? [] : ((I.revenue || {}).rollup || []);
    return block({ id: "intel-revenue", title: "Revenue per organic visit", sub },
      rollup.length ? h("div", { class: "cards intel-gap" }, rollup.map(rollupCard)) : null,
      rows.length && missing === rows.length
        ? missingBox(`No revenue data yet for ${rows.length === 1 ? siteName(rows[0].site) : `any of ${rows.length} sites`} (data/revenue/<site>.json).`, "revenue")
        : missing ? h("p", { class: "note" }, `${plural(missing, "site")} without revenue data. `, fillHint("revenue")) : null,
      rows.length ? table([
        { key: "site", label: "Site", render: (r) => siteName(r.site) },
        { key: "status", label: "Status", render: (r) => revBadge(r.status) },
        { key: "revenue_per_organic_visit", label: "Revenue per organic visit", nosort: true, render: rpvCell },
        { key: "organic_revenue", label: "Organic revenue", nosort: true, render: (r) => [money(r.organic_revenue, r.currency, 2),
          r.revenue_by_type ? h("div", { class: "cell-sub" }, Object.entries(r.revenue_by_type).map(([k, v]) => `${k} ${money(v, r.currency, 2)}`).join(" · ")) : null] },
        { key: "organic_sessions", label: "Organic sessions", num: true },
        { key: "currency", label: "Currency", render: (r) => r.currency || "—" },
        { key: "period", label: "Period · attribution", nosort: true, render: (r) => h("span", { class: "cell-sub" },
          [r.period ? `${fmtDay(r.period.start)} to ${fmtDay(r.period.end)}` : "period —", r.attribution ? r.attribution : null].filter(Boolean).join(" · ")) },
      ], rows, state.intel, ["rsort", "rdir", "rpage"], null, { id: "t-intel-rev", stack: true, caption: "Revenue per organic visit by site" }) : null);
  }

  function intelChannels() {
    const I = intel();
    const sub = "Which data sources each site has (age to the build day) and GA4 sessions by channel over GA4's window. " +
      "AI Assistant is GA4's channel; the source list also counts AI referrers GA4 files elsewhere. Sessions, not clicks.";
    if (!I) return block({ id: "intel-channels", title: "Channel coverage", sub }, noIntel());
    const C = I.channels || {};
    const rows = intelSites().map((d) => ({ ...(C[d] || {}), site: d }));
    const ga = (r) => (r.ga4 && r.ga4.status === "ok" ? r.ga4 : null);
    const chVal = (r, name) => (ga(r) ? ((ga(r).by_channel || {})[name] || 0) : null);   // GA4 lists every channel it saw
    const cols = [{ key: "site", label: "Site", render: (r) => siteName(r.site) }]
      .concat(CHANNEL_SRC.map((k) => ({ key: "src_" + k, label: SRC_LABEL[k], nosort: true, render: (r) => srcBadge((r.sources || {})[k], k) })))
      .concat(GA4_CHANNELS.map((name, i) => ({ key: "ch_" + name, label: name, num: true, sort: (r) => chVal(r, name),
        render: (r) => (ga(r) ? num(chVal(r, name)) : i > 0 ? "—" : h("span", { class: "muted-text" }, r.ga4 && r.ga4.status === "empty" ? "no sessions recorded" : "GA4 missing")) })))
      .concat([{ key: "ga4_window", label: "GA4 window", nosort: true, render: (r) => (ga(r) ? `${fmtDay(ga(r).start)} to ${fmtDay(ga(r).end)}` : "—") }]);
    const ai = rows.filter((r) => ga(r) && (ga(r).ai_sources || []).length);
    const noGa = rows.filter((r) => !ga(r) && !(r.ga4 && r.ga4.status === "empty"));
    const emptyGa = rows.filter((r) => r.ga4 && r.ga4.status === "empty");
    return block({ id: "intel-channels", title: "Channel coverage", sub },
      table(cols, rows, state.intel, ["csort", "cdir", "cpage"], null, { id: "t-intel-ch", stack: true, caption: "Data sources and GA4 channel sessions by site" }),
      noGa.length ? h("p", { class: "note" }, `GA4 missing for ${noGa.map((r) => siteName(r.site)).join(", ")}. `, fillHint("ga4")) : null,
      emptyGa.length ? h("p", { class: "note" }, `GA4 is connected but recorded no sessions for ${emptyGa.map((r) => siteName(r.site)).join(", ")}: see Tracking gaps.`) : null,
      ai.length ? h("div", { class: "card intel-gap" }, h("h3", null, "AI-assistant sessions by source"),
        h("ul", { class: "plain" }, ai.map((r) => h("li", null, h("strong", null, siteName(r.site)), `: ${plural(ga(r).ai_sessions, "session")} · `,
          ga(r).ai_sources.map((x) => `${x.source} ${num(x.sessions)}`).join(" · "))))) : null);
  }

  function gapList(items) {
    return h("ul", { class: "gap-list" }, items.map((g) => h("li", null,
      h("div", { class: "gap-text" }, g.text), g.fix ? h("div", { class: "note flush" }, h("strong", null, "Fix: "), g.fix) : null,
      h("div", { class: "meta" }, badge(GAP_SRC[g.source] || g.source || "—", "muted")))));
  }
  function intelGaps() {
    const I = intel();
    const sub = "Measurement holes that hide revenue or AI traffic, merged from the revenue module, monetization and GA4's affiliate-click export. One finding is listed once.";
    if (!I) return block({ id: "intel-gaps", title: "Tracking gaps", sub }, noIntel());
    const T = I.tracking_gaps || {};
    const sites = intelSites();
    const withGaps = sites.filter((d) => (T[d] || []).length);
    const clean = sites.filter((d) => Array.isArray(T[d]) && !T[d].length);
    return block({ id: "intel-gaps", title: "Tracking gaps", sub },
      withGaps.length ? h("div", { class: "cards" }, withGaps.map((d) => h("div", { class: "card" }, h("h3", null, siteName(d)), gapList(T[d]))))
        : h("p", { class: "note" }, "No tracking gap found in the revenue, monetization and GA4 data this build read."),
      clean.length && withGaps.length ? h("p", { class: "note" }, `No gap found for ${clean.map(siteName).join(", ")}.`) : null);
  }

  function freshCell(f, k) {
    return h("div", { class: "fresh" }, srcBadge(f, k), f && f.end ? h("div", { class: "cell-sub" }, "to " + fmtDay(f.end)) : null);
  }
  function intelFreshness() {
    const I = intel();
    if (!I) return block({ id: "intel-fresh", title: "Source freshness" }, noIntel());
    const F = I.freshness || {}, cad = I.cadence_days || {};
    const rows = intelSites().map((d) => ({ ...(F[d] || {}), site: d }));
    const c = intelCounts(intelSites());
    const bad = FRESH_KEYS.filter((k) => rows.some((r) => !r[k] || !r[k].end || r[k].stale === true || r[k].status === "stale"));
    return block({ id: "intel-fresh", title: "Source freshness",
      sub: `${plural(c.stale, "stale source")}, ${num(c.missing)} missing. Age counts from each source's last data day to ${fmtDay(DATA.today)}; stale means older than its expected cadence (in the column head).` },
      table([{ key: "site", label: "Site", render: (r) => siteName(r.site) }].concat(FRESH_KEYS.map((k) => ({
        key: k, label: `${SRC_LABEL[k]} (${isNum(cad[k]) ? cad[k] + "d" : "?"})`, sort: (r) => (r[k] && isNum(r[k].age_days) ? r[k].age_days : null), render: (r) => freshCell(r[k], k) }))),
      rows, state.intel, ["fsort", "fdir", "fpage"], null, { id: "t-intel-fresh", stack: true, caption: "Source freshness by site" }),
      bad.length ? h("div", { class: "card intel-gap" }, h("h3", null, "Refresh what is stale or missing"),
        h("ul", { class: "plain" }, bad.map((k) => h("li", null, h("strong", null, SRC_LABEL[k] + ": "), h("code", null, INTEL_FILL[k].cmd),
          INTEL_FILL[k].needs ? ` (needs ${INTEL_FILL[k].needs})` : "")))) : null);
  }

  function geoAction(a) {
    const conf = isNum(a.confidence) ? (a.confidence <= 1 ? pct(a.confidence) : num(a.confidence)) + " conf." : a.confidence ? `${a.confidence} conf.` : null;
    const imp = isNum(a.est_impact) ? `est. ${a.est_impact > 0 ? "+" : ""}${num(a.est_impact)}${a.impact_unit ? " " + a.impact_unit : ""}` : a.est_impact ? (/^est\.?\s/i.test(String(a.est_impact)) ? String(a.est_impact) : `est. ${a.est_impact}`) : null;
    return h("li", null, h("div", { class: "gap-text" }, a.url ? link(a.url, a.title) : a.title),
      a.evidence ? h("div", { class: "note flush" }, a.evidence) : null,
      h("div", { class: "meta" }, imp ? badge(imp, "info") : badge("impact not estimated", "muted"), conf ? badge(conf, "muted") : null,
        a.effort !== null && a.effort !== undefined ? badge(`effort ${isNum(a.effort) ? num(a.effort) : a.effort}`, "muted") : null, a.owner ? badge(a.owner, "muted") : null));
  }
  function geoCard(d, g, limit) {
    const n = (v) => (isNum(v) ? v : null);
    const acts = (g.actions || []).slice(0, limit || 10), pages = (g.citation_pages || []).slice(0, limit || 10);
    return h("article", { class: "card geo-card" },
      h("div", { class: "card-head" }, h("h3", null, siteName(d)), h("span", { class: "meta" }, g.updated ? "updated " + fmtDay(g.updated) : "date not recorded")),
      h("div", { class: "tiles" }, tile("Query fan-out gaps", n(g.fan_out_gaps), "not reported"), tile("Entity conflicts", n(g.entity_conflicts), "not reported"),
        tile("Pages lacking first-hand evidence", n(g.first_hand_missing), "not reported")),
      h("h4", { class: "mini-h" }, "Top actions"),
      acts.length ? h("ul", { class: "gap-list" }, acts.map(geoAction)) : h("p", { class: "note" }, "No GEO action listed."),
      h("h4", { class: "mini-h" }, "Pages AI assistants send visits to"),
      pages.length ? h("ul", { class: "gap-list" }, pages.map((p) => h("li", null, link(p.url, pagePath(p.url), "url"),
        h("div", { class: "meta" }, badge(isNum(p.sessions) ? plural(p.sessions, "session") : "sessions not recorded", "muted"),
          (p.sources || []).map((s) => badge(s, "info")))))) : h("p", { class: "note" }, "No citation evidence listed."));
  }
  function intelGeo(only, limit) {
    const I = intel();
    if (!I) return noIntel();
    const Gm = I.geo || {};
    const sites = only ? [only] : intelSites();
    const has = (d) => Gm[d] && Gm[d].status !== "missing";
    const have = sites.filter(has), none = sites.filter((d) => !has(d));
    if (!have.length) {
      return missingBox(`No GEO intelligence yet for ${sites.length === 1 ? siteName(sites[0]) : "any site"} (data/geo/<site>.json): ` +
        "pages AI assistants cite, query fan-out gaps, entity conflicts and pages lacking first-hand evidence.", "geo");
    }
    return [h("div", { class: "cards" }, have.map((d) => geoCard(d, Gm[d], limit))),
      none.length ? h("p", { class: "note" }, `No GEO data yet for ${none.map(siteName).join(", ")}. `, fillHint("geo")) : null];
  }

  /* Sibling engines (intel.coord, from data/coord/report/<site>.json written by aeo/coord.py): what the other
     engines on a site did that this one also does. Counts missing from a report stay "—", never 0. */
  const COORD_KIND = { bing: "Bing URL Submission", indexnow: "IndexNow", inspect: "URL Inspection", edit: "WordPress saves" };
  const COORD_STATE = { ok: ["read", "good"], none: ["no per-URL record", "muted"], unknown: ["not readable", "warn"] };
  const shortRepo = (r) => String(r || "").split("/").pop();
  const kindList = (ks) => (ks || []).map((k) => COORD_KIND[k] || k).join(", ");
  function coordSiblings(r) {
    const sib = Object.entries(r.siblings || {});
    if (!sib.length) return h("span", { class: "muted-text" }, "none listed");
    return sib.map(([repo, s]) => {
      const [word, tone] = COORD_STATE[s.state] || COORD_STATE.unknown;
      return h("div", null, h("strong", null, shortRepo(repo)), " ", h("span", { class: "badge b-" + tone, title: s.note || word }, word),
        h("div", { class: "cell-sub" }, [isNum(s.claims) ? plural(s.claims, "claim") : "claims not reported",
          (s.covers || []).length ? "publishes " + kindList(s.covers) : null, (s.acts || []).length ? "does " + kindList(s.acts) : null].filter(Boolean).join(" · ")),
        s.note ? h("div", { class: "cell-sub" }, s.note) : null);
    });
  }
  function coordRoom(t) {
    if (!t || !isNum(t.left)) return h("span", { class: "muted-text" }, "not reported");
    const used = Object.entries(t.used || {}).map(([r, n]) => `${r === repo() ? "this engine" : shortRepo(r)} ${num(n)}`);
    return [h("div", null, `${num(t.left)} est.`), used.length ? h("div", { class: "cell-sub" }, "used today: " + used.join(" · ")) : null,
      (t.unknown || []).length ? h("div", { class: "cell-sub" }, "not counted: " + t.unknown.map(shortRepo).join(", ")) : null];
  }
  function coordUnknown(u) {
    const kinds = Object.keys(COORD_KIND).filter((k) => ((u || {})[k] || []).length);
    return kinds.length ? kinds.map((k) => h("div", { class: "cell-sub" }, `${COORD_KIND[k]}: ${u[k].map(shortRepo).join(", ")}`))
      : h("span", { class: "muted-text" }, "every record read");
  }
  function intelCoord() {
    const I = intel();
    const sub = "What the other engines on these sites did that this engine also does, from their public records (the coord step). " +
      "Counts are URLs or posts both acted on in the report's window, each counted once; an engine whose record could not be read is named, " +
      "never counted as 0. URL Inspection calls left today on the property's 2,000 are est. (Google counts the day in Pacific time).";
    if (!I) return block({ id: "intel-coord", title: "Sibling engines", sub }, noIntel());
    const Cm = I.coord || {};
    const sites = intelSites();
    const has = (d) => Cm[d] && Cm[d].status === "ok";
    const rows = sites.filter(has).map((d) => ({ ...Cm[d], site: d }));
    const none = sites.filter((d) => !has(d));
    if (!rows.length) {
      return block({ id: "intel-coord", title: "Sibling engines", sub },
        missingBox(`No sibling-engine report yet for ${sites.length === 1 ? siteName(sites[0]) : "any site"} (data/coord/report/<site>.json).`, "coord"));
    }
    const ov = (k) => (r) => (r.overlaps || {})[k];
    // v17: who acted first on the shared addresses ("after a sibling" = this engine duplicated the sibling's work)
    const dir = (r, key) => ((r.direction || {})[key]) || null;
    const dirNote = (r, key) => {
      const d = dir(r, key);
      return d ? h("div", { class: "cell-sub" }, `${num(d.we_duplicated_them || 0)} after a sibling · ${num(d.they_duplicated_us || 0)} before · ${num(d.same_day || 0)} same day`) : null;
    };
    const count = (key, label) => ({ key, label, num: true, sort: ov(key), render: (r) => [num(ov(key)(r)), dirNote(r, key)] });
    return block({ id: "intel-coord", title: "Sibling engines", sub },
      table([
        { key: "site", label: "Site", render: (r) => [siteName(r.site), h("div", { class: "cell-sub" },
          `report of ${fmtDay(r.day)}` + (isNum(ov("window_days")(r)) ? ` · last ${ov("window_days")(r)} days` : ""))] },
        count("submitted_by_both", "Sent to Bing by both"),
        count("inspected_by_both_7d", "Inspected by both within 7 days"),
        count("posts_edited_by_both", "Posts saved by both"),
        count("posts_edited_by_both_3d", "Posts saved by both within 3 days"),
        { key: "inspect_today", label: "URL Inspection left today", num: true, sort: (r) => (r.inspect_today || {}).left, render: (r) => coordRoom(r.inspect_today) },
        { key: "siblings", label: "Engines", nosort: true, render: coordSiblings },
        { key: "unknown", label: "Not readable, not accounted for", nosort: true, render: (r) => coordUnknown(r.unknown) },
      ], rows, state.intel, ["osort", "odir", "opage"], null, { id: "t-intel-coord", stack: true, caption: "Sibling engines by site" }),
      none.length ? h("p", { class: "note" }, `No sibling-engine report yet for ${none.map(siteName).join(", ")}. `, fillHint("coord")) : null);
  }

  function intelView() {
    if (!DATA.sites.length) return [empty("No sites configured yet. Add them to sites.yaml, then", "python -m aeo daily")];
    if (!intel()) return [noIntel()];
    return [
      h("p", { class: "lead" }, "Revenue, channels, data freshness, tracking gaps, sibling engines and GEO actions in one place. Money stays in its own currency; clicks, sessions, " +
        "AI visibility and money are never added together. Missing data is shown as missing, with the command or secret that fills it."),
      intelPriorities(),
      intelRevenue(),
      intelChannels(),
      intelGaps(),
      intelFreshness(),
      intelCoord(),
      block({ id: "intel-geo", title: "Site intelligence", sub: "GEO actions and the pages AI assistants already send visits to (data/geo). Estimates say est. and carry their confidence; first-hand evidence over volume." },
        intelGeo(state.site || "")),
    ];
  }
  function intelSummaryCard(one) {
    const I = intel();
    const head = h("div", { class: "card-head" }, h("div", null, h("h2", { id: "gi-h" }, "Growth intelligence"),
      h("p", { class: "meta" }, "Revenue, channel coverage, source freshness and tracking gaps. Missing data is shown as missing.")),
      h("a", { href: "#/intel", class: "small-link" }, "Open"));
    if (!I) return h("section", { class: "card section", "aria-labelledby": "gi-h" }, head, h("p", { class: "note" }, "Not in this build. ", fillHint("site")));
    const sites = one ? [one.domain] : intelSites();
    const c = intelCounts(sites);
    const P = I.priorities || {};
    const pri = P.status === "ok" ? (DATA.plan_revenue_top || []).filter((r) => sites.includes(r.site)).length : null;
    return h("section", { class: "card section", "aria-labelledby": "gi-h" }, head,
      h("div", { class: "tiles intel-tiles" },
        tile("Stale sources", c.stale), tile("Missing sources", c.missing),
        tile(`Tracking gaps (${plural(c.gapSites, "site")})`, c.gaps),
        tileText("Revenue measured", `${num(c.measured)} of ${num(c.sites)}`),
        tile("Revenue priorities", pri, "missing")));
  }
  function intelSiteSection(domain) {
    const I = intel();
    if (!I) return null;
    const rev = ((I.revenue || {}).sites || {})[domain] || { status: "missing" };
    const ch = (I.channels || {})[domain] || {};
    const fr = (I.freshness || {})[domain] || {};
    const gaps = (I.tracking_gaps || {})[domain] || [];
    const ga = ch.ga4 && ch.ga4.status === "ok" ? ch.ga4 : null;
    return block({ title: "Growth intelligence", sub: "Revenue, channels, freshness and tracking gaps for this site.", actions: h("a", { href: "#/intel", class: "small-link" }, "All sites") },
      h("div", { class: "grid-even" },
        h("section", { class: "card" }, h("h3", null, "Revenue per organic visit"), h("div", { class: "pill-list" }, revBadge(rev.status)),
          h("div", { class: "lines" }, line("Per organic visit", rpvCell(rev)), line("Organic revenue", money(rev.organic_revenue, rev.currency, 2)),
            line("Organic sessions", num(rev.organic_sessions)), line("Currency", rev.currency || "—"),
            line("Period", rev.period ? `${fmtDay(rev.period.start)} to ${fmtDay(rev.period.end)}` : "—"), line("Attribution", rev.attribution || "—")),
          rev.status === "missing" ? h("p", { class: "note" }, fillHint("revenue")) : null),
        h("section", { class: "card" }, h("h3", null, "Channels"),
          h("div", { class: "lines" }, CHANNEL_SRC.map((k) => line(SRC_LABEL[k], srcBadge((ch.sources || {})[k], k)))),
          h("h4", { class: "mini-h" }, ga ? `GA4 sessions, ${fmtDay(ga.start)} to ${fmtDay(ga.end)}` : "GA4 sessions"),
          ga ? h("div", { class: "lines" }, GA4_CHANNELS.map((name) => line(name, num((ga.by_channel || {})[name] || 0))),
            line("AI assistants, any source", num(ga.ai_sessions))) : ch.ga4 && ch.ga4.status === "empty"
            ? h("p", { class: "note" }, "GA4 is connected but recorded no sessions: see Tracking gaps.") : h("p", { class: "note" }, "GA4 missing. ", fillHint("ga4"))),
        h("section", { class: "card" }, h("h3", null, "Source freshness"),
          h("div", { class: "lines" }, FRESH_KEYS.map((k) => line(`${SRC_LABEL[k]} (${isNum((fr[k] || {}).cadence_days) ? fr[k].cadence_days + "d" : "?"})`, freshCell(fr[k], k))))),
        h("section", { class: "card" }, h("h3", null, "Tracking gaps"), gaps.length ? gapList(gaps) : h("p", { class: "note" }, "No tracking gap found in the data this build read."))),
      h("div", { class: "gap" }),
      intelGeo(domain, 3));
  }

  /* ---------------- Optimization Lab (v16): Edge 410 Bloat, PageRank Hubs, Evidence Vault, Autonomy ---------------- */
  function labDomains(one) {
    return one ? [one.domain] : (state.site ? [state.site] : DATA.sites.map((s) => s.domain));
  }
  function bloatRows(domains) {
    const out = [];
    const B = DATA.bloat || {};
    for (const d of domains) {
      const doc = B[d] || {};
      for (const p of doc.patterns || []) out.push(Object.assign({ site: d }, p));
    }
    return out;
  }
  function hubRows(domains) {
    const out = [];
    const H = DATA.links_hubs || {};
    for (const d of domains) {
      for (const row of H[d] || []) out.push(Object.assign({ site: d }, row));
    }
    return out;
  }
  function vaultRows(domains) {
    const out = [];
    const V = DATA.evidence_vault || {};
    for (const d of domains) {
      for (const e of V[d] || []) out.push(Object.assign({ site: d }, e));
    }
    return out;
  }
  function exposedRows(domains) {
    const out = [];
    const Q = DATA.quality || {};
    for (const d of domains) {
      const q = Q[d] || {};
      for (const e of q.exposed || []) out.push(Object.assign({ site: d }, e));
    }
    return out;
  }
  function autonomyFor(one) {
    const A = DATA.autonomy_stats || {};
    const dom = one ? one.domain : state.site;
    const raw = dom ? ((A.sites || {})[dom] || null) : (A.portfolio || null);
    return raw || { total: 0, engine: 0, watched: 0, grouped: 0, owner: 0 };
  }
  function autonomyBarEl(a) {
    const t = Math.max(1, a.total || 0);
    const seg = (n, cls, label) => n > 0 ? h("span", { class: "ab-seg " + cls, css: { width: ((n / t) * 100).toFixed(1) + "%" }, title: `${label}: ${num(n)}` }) : null;
    return h("div", { class: "autonomy-bar", role: "img", "aria-label": `Engine ${a.engine}, watched ${a.watched}, grouped ${a.grouped}, owner ${a.owner}` },
      seg(a.engine, "ab-engine", "Engine auto"),
      seg(a.watched, "ab-watched", "Watched"),
      seg(a.grouped, "ab-grouped", "Grouped"),
      seg(a.owner, "ab-owner", "Owner required"));
  }
  function labStrip(one) {
    const domains = labDomains(one);
    const patterns = domains.flatMap(d=>DATA.bloat?.[d]?.patterns||[]);
    const safeRules = patterns.filter((p) => p.candidate);
    const safeUrls = safeRules.reduce((s, p) => s + (p.count || 0), 0);
    const totalBloat = domains.reduce((s, d) => s + (((DATA.bloat || {})[d] || {}).total_issues || 0), 0);
    const hubs = domains.flatMap(d=>DATA.links_hubs?.[d]||[]);
    const topHub = hubs.slice().sort((a, b) => (b.pagerank || 0) - (a.pagerank || 0))[0];
    const proofs = vaultRows(domains);
    const exposed = {length:domains.reduce((n,d)=>n+(DATA.quality?.[d]?.exposed?.length||0),0)};
    const aut = autonomyFor(one);
    const autoPct = aut.total ? Math.round(((aut.engine + aut.watched + aut.grouped) / aut.total) * 100) : 0;
    return h("section", { class: "card section lab-card", "aria-labelledby": "lab-h" },
      h("div", { class: "card-head" },
        h("div", null,
          h("div", { class: "lab-title-row" },
            h("h2", { id: "lab-h" }, "Optimization Lab"),
            badge("v17", "info")),
          h("p", { class: "meta" }, "Engine outcomes (C26.H), execution handlers, index-bloat report (report only), Internal PageRank hubs and First-Hand Evidence Vault.")),
        h("div", { class: "head-actions" },
          h("a", { href: "#/outcomes", class: "small-link" }, "Engine outcomes"),
          h("a", { href: "#/bloat", class: "small-link" }, "Bloat & PageRank"),
          h("a", { href: "#/vault", class: "small-link" }, "Evidence Vault"))),
      h("div", { class: "lab-grid" },
        h("a", { href: "#/bloat", class: "lab-tile" },
          h("div", { class: "lab-top" }, h("span", { class: "lab-k" }, "Index-bloat report"), safeRules.length ? badge(`${num(safeRules.length)} to review`, "info") : badge("Report only", "muted")),
          h("div", { class: "lab-v" }, safeUrls ? `${num(safeUrls)} URLs` : `${num(totalBloat)} issues`),
          h("div", { class: "lab-sub" }, safeRules.length ? `${plural(safeRules.length, "404/410 pattern")} with 0 sitemap matches (report only)` : `${plural(patterns.length, "404/410 pattern")} from Bing crawl issues (report only)`)),
        h("a", { href: "#/bloat", class: "lab-tile" },
          h("div", { class: "lab-top" }, h("span", { class: "lab-k" }, "Internal PageRank Hubs"), badge(`${num(hubs.length)} hubs`, "info")),
          h("div", { class: "lab-v" }, topHub ? `PR ${Number(topHub.pagerank || 0).toFixed(2)}` : "Run links"),
          h("div", { class: "lab-sub" }, topHub ? `Top hub: ${pagePath(topHub.url)} (${num(topHub.inlinks)} inlinks)` : "Run python -m aeo links to score internal link equity")),
        h("a", { href: "#/vault", class: "lab-tile" },
          h("div", { class: "lab-top" }, h("span", { class: "lab-k" }, "First-Hand Evidence Vault"), proofs.length ? badge(`${num(proofs.length)} verified`, "good") : badge(`${num(exposed.length)} exposed`, "warn")),
          h("div", { class: "lab-v" }, proofs.length ? `${num(proofs.length)} proofs` : `${num(exposed.length)} pages`),
          h("div", { class: "lab-sub" }, proofs.length ? "Auto-injected into matching refresh drafts" : "High-ROI pages ready for verified owner observations")),
        h("a", { href: "#/bloat", class: "lab-tile" },
          h("div", { class: "lab-top" }, h("span", { class: "lab-k" }, "Queue Autonomy"), badge(`${autoPct}% non-owner`, autoPct >= 50 ? "good" : "warn")),
          h("div", { class: "lab-v" }, `${num(aut.engine)} engine · ${num(aut.owner)} owner`),
          autonomyBarEl(aut),
          h("div", { class: "lab-sub" }, `${num(aut.watched)} watched · ${num(aut.grouped)} grouped of ${num(aut.total)} open`)),
        outcomesTile(one)));
  }
  // v17 (C26.H): what the engine's own work came to. Text nodes only; a window the data does not cover says missing.
  function outcomesFor(one) {
    const O = DATA.outcomes || {};
    const dom = one ? one.domain : state.site;
    if (!dom) return { v: O.verification || {}, f: O.failures || {}, c: O.closures_28d || {}, i: O.intervention || {}, t: null };
    const S = (O.sites || {})[dom] || {};
    const fl = Object.values(S.failures || {}).reduce((a, m) => ({ failed: a.failed + (m.failed || 0), rolled_back: a.rolled_back + (m.rolled_back || 0) }), { failed: 0, rolled_back: 0 });
    return { v: (S.verification || {}).total || {}, f: fl, c: S.closures_28d || {}, i: S.intervention || {}, t: S.trends || null };
  }
  function pctText(x) { return x === null || x === undefined ? "n/a" : `${Math.round(x * 100)}%`; }
  function windowText(rec) {
    if (!rec) return "missing";
    if (rec.missing) return `missing (${rec.missing})`;
    const ch = rec.change === null || rec.change === undefined ? "" : (rec.total === undefined ? ` (${rec.change >= 0 ? "+" : ""}${Math.round(rec.change * 100)}%)` : ` (${rec.change >= 0 ? "+" : ""}${num(rec.change)})`);
    return `${num(rec.last)} vs ${num(rec.prior)}${ch}${rec.held ? " · " + rec.held : ""}`;
  }
  function outcomesTile(one) {
    const o = outcomesFor(one);
    const v = o.v, c = o.c, i = o.i;
    return h("a", { href: "#/outcomes", class: "lab-tile" },
      h("div", { class: "lab-top" }, h("span", { class: "lab-k" }, "Engine outcomes"), badge(`${pctText(v.rate)} seen live`, (v.rate || 0) >= 0.8 ? "good" : "warn")),
      h("div", { class: "lab-v" }, `${num(v.live || 0)} live · ${num(v.saved || 0)} saved`),
      h("div", { class: "lab-sub" }, `Failed ${num(o.f.failed || 0)} · rolled back ${num(o.f.rolled_back || 0)} · 28d closed: ${num(c.engine || 0)} engine, ${num(c.owner || 0)} owner (${pctText(c.autonomous_rate)} of attributed), ${num(c.unknown || 0)} no known closer (attribution ${pctText(c.attribution_coverage)})`),
      h("div", { class: "lab-sub" }, `Owner rows open: ${num(i.owner || 0)} of ${num(i.open || 0)} (${pctText(i.rate)}) · open full trends →`));
  }

  /* ---------------- v17 Helper diagnostics, Prepared patches drawer, and Engine Outcomes view ---------------- */
  function helperStatuses(only) {
    const H = DATA.helper_status || {};
    return Object.values(H).filter((x) => x && (!only || x.domain === only));
  }
  // v25 (C36): what the engine may write on the site now, as the doctor and the standup say it
  function writesKv(w) {
    if (!w) return [];
    const b = w.budget || {};
    const l = w.links_to_noindexed;
    return [
      ...kv("Write slots", b.free ? `${num(b.free)} free now` : `0 free until ${b.frees_on || "unknown"} (${b.code || "budget"})`),
      ...kv("Other writers", w.churn_line || "—"),
      ...kv("Links to noindexed pages", l ? `${num(l.links)} links to ${num(l.pages)} pages (report only, never unlinked)` : "—"),
    ];
  }
  function openHelperPanel(hs) {
    if (!hs) return;
    const cmd = `python -m aeo helper inspect --site ${hs.domain}`;
    openPanel(`WordPress helper diagnostics: ${siteName(hs.domain)}`, h("div", { class: "panel-body" },
      h("div", { class: "callout " + (hs.helper_answers ? "" : "bad") },
        h("strong", null, hs.helper_answers ? "Helper active: " : "Confirmed blocker: "),
        hs.root_cause || "No root cause recorded."),
      h("dl", { class: "kv" },
        ...kv("Updated", fmtDay(hs.updated)),
        ...kv("Ping status", hs.ping !== null && hs.ping !== undefined ? `HTTP ${hs.ping}` : "—"),
        ...kv("aeo/v1 namespace", hs.aeo_v1 || "—"),
        ...kv("Code Snippets", hs.snippets ? `${num(hs.snippets.active)} active of ${num(hs.snippets.total)} total` : "—"),
        ...kv("Probe verdict", hs.probe ? `${hs.probe.result || "—"} (${fmtDay(hs.probe.day)})` : "—"),
        ...writesKv((DATA.writes || {})[hs.domain])),
      (hs.site_snippets_not_running || []).length ? [
        h("h3", null, "Site snippets confirmed not executing"),
        h("div", { class: "pill-list" }, hs.site_snippets_not_running.map((x) => badge(x, "warn"))),
      ] : null,
      (hs.plugins_flagged || []).length ? [
        h("h3", null, "Flagged plugins to inspect"),
        h("ul", { class: "plain" }, hs.plugins_flagged.map((p) => h("li", null, p))),
      ] : null,
      h("h3", null, "Re-verify after fixing wp-config.php or plugins"),
      codeBlock(cmd, "Copy helper inspect command")));
  }
  function helperDiagnosticBanner(one) {
    const blocked = helperStatuses(one ? one.domain : state.site).filter((x) => !x.helper_answers && x.root_cause);
    if (!blocked.length) return null;
    return h("section", { class: "banner helper-banner", "aria-labelledby": "hb-h" },
      h("div", { class: "banner-head" }, icon("alert"), h("h2", { id: "hb-h" }, blocked.length === 1 ? `Helper blocked on ${siteName(blocked[0].domain)}` : `Helper blocked on ${blocked.length} sites`)),
      blocked.map((hs) => h("div", { class: "hb-row" },
        h("p", { class: "flush" }, h("strong", null, siteName(hs.domain), ": "), hs.root_cause),
        h("div", { class: "row-actions" },
          h("button", { type: "button", class: "btn small", onclick: () => openHelperPanel(hs) }, "Inspect flagged plugins"),
          h("a", { href: "#/outcomes", class: "btn small ghost" }, "Engine outcomes")))));
  }
  function helperDiagnosticsBlock(only) {
    const rows = helperStatuses(only);
    if (!rows.length) return null;
    return block({ id: "helper-diag", title: "WordPress helper diagnostics", sub: "Read-only inspection records (data/helper/<domain>-status.json). Shows confirmed causes when the helper does not answer." },
      h("div", { class: "cards" }, rows.map((hs) => h("article", { class: "card" },
        h("div", { class: "card-head" },
          h("h3", null, siteName(hs.domain)),
          badge(hs.helper_answers ? "helper active" : "blocked", hs.helper_answers ? "good" : "bad")),
        h("p", { class: "note flush" }, hs.root_cause || "No root cause recorded."),
        (hs.site_snippets_not_running || []).length ? h("div", { class: "pill-list lab-aut-tiles" }, hs.site_snippets_not_running.map((x) => badge(x, "warn"))) : null,
        h("div", { class: "row-actions" },
          h("button", { type: "button", class: "btn small", onclick: () => openHelperPanel(hs) }, "Inspect details"),
          copyBtn(`python -m aeo helper inspect --site ${hs.domain}`, "Copy inspect command"))))));
  }
  function preparedApproval(p, item) {
    if (!p.approval_id) return null;
    const pending = pendingMap().get("prepared|" + p.approval_id);
    if (pending) return sentBadge(pending);
    return h("button", {type:"button",class:"btn small primary",onclick:()=>decide({
      kind:"prepared",target:p.approval_id,decision:"approve",
      title:"Approve "+item.kind+" for "+pagePath(p.url),cta:"Approve repair",
      what:"Apply this exact proposal only after fresh validation, enforced shared locks and a backup. A changed proposal is refused."
    })},"Approve repair");
  }
  function openPreparedPanel(item) {
    if (!item) return;
    const body = [
      h("p", { class: "meta" }, `${siteName(item.site)} · ${item.path} · updated ${fmtDay(item.updated)}`),
      item.note ? h("p", { class: "note" }, item.note) : null,
    ];
    if (item.kind === "seo-title" && Array.isArray(item.items)) {
      body.push(h("div", { class: "stack" }, item.items.map((p) => h("div", { class: "card" },
        h("div", { class: "card-head" }, link(p.url, pagePath(p.url), "url"),
          p.title ? badge("grounded", "good") : badge("manual", "muted")),
        p.current ? h("div", { class: "note flush" }, "Current: ", p.current) : null,
        p.title ? h("div", null, h("strong", null, "Proposed: "), p.title, p.how ? ` (${p.how})` : "") : h("div", { class: "note" }, p.why || "No grounded title fit 60 chars."),
        p.title && p.decision ? h("div", { class: "row-actions" },
          h("button", { type: "button", class: "btn small primary", onclick: () => decide({
            kind: "seo_meta", target: p.url, decision: "set", note: JSON.stringify({ title: p.title }),
            title: `Approve SEO title for ${pagePath(p.url)}`, cta: "Approve title",
            what: `Set the SEO title on ${short(p.url)} to "${p.title}" (checked against the page's own words).`,
          }) }, "Approve title"),
          p.command ? copyBtn(p.command, "Copy decide command") : null) : null))));
    } else if (item.kind === "sitemap-drops" && Array.isArray(item.items)) {
      if (item.causes) {
        body.push(h("div", { class: "pill-list" }, Object.entries(item.causes).map(([k, v]) => badge(`${v} · ${k}`, "muted"))));
      }
      body.push(h("ul", { class: "gap-list" }, item.items.slice(0, 20).map((u) => h("li", null,
        h("div", { class: "gap-text" }, link(u.url, pagePath(u.url), "url")),
        h("div", { class: "meta" }, badge(u.cause || "unknown", u.walled ? "warn" : "muted"),
          u.wp_status ? badge(`WP: ${u.wp_status}`, "info") : null,
          u.http ? badge(`HTTP ${u.http}`, u.http === 200 ? "good" : "warn") : null)))));
    } else if (item.kind === "noindex-lift" && Array.isArray(item.items)) {
      body.push(h("ul", { class: "gap-list" }, item.items.map((p) => h("li", null,
        h("div", { class: "gap-text" }, link(p.url, pagePath(p.url), "url")),
        h("div", { class: "meta" },
          badge(p.noindex_served === true ? "noindex served" : p.noindex_served === false ? "not served" : "not judged", p.noindex_served ? "warn" : "muted"),
          badge(`field: ${p.seo_plugin_field || "?"}`, "muted")),
        h("div", { class: "note flush" }, `Set by: ${p.set_by || "unknown"} · Proposal: ${p.proposal || "—"}`), preparedApproval(p,item)))));
    } else if (item.kind === "recovery-redirect" || item.kind === "repair-receipts") {
      body.push(h("div",{class:"stack"},(item.items||[]).map(p=>h("div",{class:"card"},
        link(p.url,pagePath(p.url),"url"),p.to?h("div",null,"Target: ",link(p.to,pagePath(p.to),"url")):null,
        h("p",{class:"note"},p.status ? p.status+": "+p.detail : "Confirmed missing URL only; target rechecked before apply."),
        item.kind==="recovery-redirect"?preparedApproval(p,item):
          ["verified","unverified"].includes(p.status)?h("button",{type:"button",class:"btn small",onclick:()=>decide({
            kind:"prepared",target:p.id,decision:"revert",title:"Revert repair for "+pagePath(p.url),cta:"Revert repair",
            what:"Restore the backed-up value only if it still matches this repair."
          })},"Revert repair"):null))));
    } else if (item.kind === "cannibalization") {
      if (item.verdict) body.push(h("div", { class: "callout" }, item.verdict));
      if ((item.redirect_map || []).length) {
        body.push(h("h3", null, "Proposed 301 redirect map (proposal only)"),
          h("ul", { class: "plain" }, item.redirect_map.map((m) => h("li", null, `${pagePath(m.from)} → ${pagePath(m.to)} (${m.type || 301})`))));
      }
    } else if (item.kind === "entity-facts") {
      const pe = item.proposed_entity || {};
      body.push(h("h3", null, "Facts found on the site"),
        Object.keys(pe).length ? h("dl", { class: "kv" }, Object.entries(pe).flatMap(([k, v]) => kv(k, Array.isArray(v) ? v.join(", ") : String(v))))
          : h("p", { class: "note" }, "No Organization JSON-LD facts found on homepage."),
        (item.missing || []).length ? h("p", { class: "note" }, "Still missing: ", item.missing.join(", ")) : null);
    } else if (Array.isArray(item.items) && item.items.length) {
      body.push(h("ul", { class: "gap-list" }, item.items.slice(0, 15).map((p) => h("li", null,
        h("div", { class: "gap-text" }, p.url ? link(p.url, pagePath(p.url), "url") : "Item"),
        h("div", { class: "note flush" }, p.why || p.proposed_og_image || (p.demote ? `${p.demote.length} extra H1(s) to demote` : p.jsonld ? "Article JSON-LD prepared" : "—")), preparedApproval(p,item)))));
    } else if (Array.isArray(item.good) || Array.isArray(item.bad)) {
      body.push(h("div", { class: "pill-list" },
        badge(`${(item.good || []).length} verified`, "good"),
        badge(`${(item.bad || []).length} still wrong`, (item.bad || []).length ? "bad" : "muted"),
        badge(`${(item.not_judged || []).length} not judged`, (item.not_judged || []).length ? "warn" : "muted")),
      (item.bad || []).length ? h("ul", { class: "plain" }, item.bad.map((b) => h("li", null, String(b)))) : null);
    }
    openPanel(`Prepared ${item.kind}: ${siteName(item.site)}`, h("div", { class: "panel-body" }, body));
  }

  function outcomesView() {
    if (!DATA.sites.length) return [empty("No sites configured yet. Add them to sites.yaml, then", "python -m aeo daily")];
    const domains = labDomains(null);
    const o = outcomesFor(null);
    const v = o.v || {}, c = o.c || {}, i = o.i || {};
    const aut = autonomyFor(null);
    const byEx = aut.by_execution || {};
    const O = DATA.outcomes || {};
    const siteRows = domains.map((d) => {
      const s = (O.sites || {})[d] || {};
      const sv = (s.verification || {}).total || {};
      const sf = Object.values(s.failures || {}).reduce((a, m) => ({ failed: a.failed + (m.failed || 0), rolled_back: a.rolled_back + (m.rolled_back || 0) }), { failed: 0, rolled_back: 0 });
      const sc = s.closures_28d || {};
      const st = s.trends || {};
      return {
        site: d,
        live: sv.live || 0,
        writes: sv.writes || 0,
        rate: sv.rate,
        failed: sf.failed,
        rolled_back: sf.rolled_back,
        eng28: sc.engine || 0,
        own28: sc.owner || 0,
        auto_rate: sc.autonomous_rate,
        g28: (st.google_clicks || {})["28"],
        b28: (st.bing_clicks || {})["28"],
        ix28: (st.indexed || {})["28"],
        ai28: (st.ai_referrals || {})["28"],
        safety: s.write_safety,
      };
    });
    const prepRows = (DATA.prepared_items || []).filter((p) => domains.includes(p.site));
    const execStates = [
      ["AUTO_EXECUTE", "Auto-execute", "good"],
      ["AUTO_RESEARCH", "Auto-research", "info"],
      ["AUTO_PREPARE", "Auto-prepare", "info"],
      ["AUTO_VALIDATE", "Auto-validate", "info"],
      ["BLOCKED_DEPENDENCY", "Blocked dependency", "bad"],
      ["MONITOR", "Monitor", "muted"],
      ["HUMAN_APPROVAL_REQUIRED", "Owner approval", "accent"],
    ];

    const siteCols = [
      { key: "site", label: "Site", render: (r) => h("a", { href: "#/site/" + encodeURIComponent(r.site) }, siteName(r.site)) },
      { key: "rate", label: "Fixes seen live", num: true, sort: (r) => (r.rate === null || r.rate === undefined ? -1 : r.rate),
        render: (r) => r.writes ? [badge(`${pctText(r.rate)}`, (r.rate || 0) >= 0.8 ? "good" : "warn"), h("div", { class: "cell-sub" }, `${num(r.live)} / ${num(r.writes)} writes`)] : h("span", { class: "muted-text" }, "no writes") },
      { key: "failed", label: "Failed / Rolled back", num: true, render: (r) => `${num(r.failed)} / ${num(r.rolled_back)}` },
      { key: "safety", label: "7d write safety", render: (r) => {
        if (r.safety?.coverage !== "available") return h("span", { class: "muted-text" },
          r.safety?.coverage === "unavailable" ? "Journal unavailable" : "Unmeasured");
        const holds = Object.entries(r.safety.holds_7d || {});
        return [h("div", {}, num(r.safety.attempts_7d) + " sent / " + num(holds.reduce((n, [, v]) => n + v, 0)) + " held"),
          ...(holds.length ? [h("div", { class: "cell-sub" }, holds.map(([why, n]) => why.replaceAll("_", " ") + ": " + num(n)).join(" · "))] : [])];
      } },
      { key: "auto_rate", label: "28d Closures", num: true, sort: (r) => (r.auto_rate === null || r.auto_rate === undefined ? -1 : r.auto_rate),
        render: (r) => `${num(r.eng28)} eng · ${num(r.own28)} own (${pctText(r.auto_rate)})` },
      { key: "g28", label: "Google clicks (28d)", nosort: true, render: (r) => h("span", { class: "cell-sub" }, windowText(r.g28)) },
      { key: "b28", label: "Bing clicks (28d)", nosort: true, render: (r) => h("span", { class: "cell-sub" }, windowText(r.b28)) },
      { key: "ix28", label: "Indexed (28d)", nosort: true, render: (r) => h("span", { class: "cell-sub" }, windowText(r.ix28)) },
      { key: "ai28", label: "AI referrals (28d)", nosort: true, render: (r) => h("span", { class: "cell-sub" }, windowText(r.ai28)) },
    ];
    const prepCols = [
      { key: "updated", label: "Updated", render: (r) => fmtDay(r.updated) },
      { key: "site", label: "Site", render: (r) => siteName(r.site) },
      { key: "kind", label: "Prepared / Research", render: (r) => [badge(r.kind, r.folder === "prepared" ? "info" : "muted"), h("div", { class: "cell-sub" }, r.path)] },
      { key: "count", label: "Items", num: true },
      { key: "act", label: "Review", nosort: true, render: (r) => h("button", { type: "button", class: "btn small primary", onclick: () => openPreparedPanel(r) }, r.kind === "seo-title" ? "Inspect & Approve" : "Inspect") },
    ];

    return [
      h("p", { class: "lead" }, "Measured outcomes of the engine's own work (contract C26.H): live verification rate, failures and rollbacks, autonomous vs owner closures, execution states, and prepared patches ready for one-click approval. Google update windows are marked not judged."),
      h("div", { class: "kpis" },
        h("div", { class: "card kpi" }, h("div", { class: "k-label" }, "Changes confirmed live"), h("div", { class: "k-val" }, pctText(v.rate)), h("div", { class: "k-sub" }, `${num(v.live || 0)} live · ${num(v.saved || 0)} saved · ${num(v.unverified || 0)} unverified`)),
        h("div", { class: "card kpi" }, h("div", { class: "k-label" }, "Failed & rolled back"), h("div", { class: "k-val" }, `${num(o.f.failed || 0)} / ${num(o.f.rolled_back || 0)}`), h("div", { class: "k-sub" }, "Across fixer, prune, consolidate and refresh")),
        h("div", { class: "card kpi" }, h("div", { class: "k-label" }, "28d autonomous rate (attributed closes only)"), h("div", { class: "k-val" }, pctText(c.autonomous_rate)), h("div", { class: "k-sub" }, `${num(c.engine || 0)} engine · ${num(c.owner || 0)} owner · ${num(c.unknown || 0)} no known closer (attribution ${pctText(c.attribution_coverage)}) · ${num(c.housekeeping || 0)} housekeeping`)),
        h("div", { class: "card kpi" }, h("div", { class: "k-label" }, "Owner queue share"), h("div", { class: "k-val" }, pctText(i.rate)), h("div", { class: "k-sub" }, `${num(i.owner || 0)} owner-visible of ${num(i.open || 0)} open`))),
      block({ title: "Execution model distribution (C26.A)", sub: "Every ungrouped open row carries one of the 7 execution states and a registered handler where automatic." },
        card(h("div", { class: "tiles intel-tiles" },
          execStates.map(([k, label, tone]) => h("div", { class: "tile" },
            h("div", { class: "t-label" }, badge(label, tone)),
            h("div", { class: "t-val" }, num(byEx[k] || 0))))))),
      helperDiagnosticsBlock(state.site || ""),
      undoBlock(domains),
      block({ title: "Per-site outcomes & 28-day comparisons", sub: "Each metric stands in its own unit (never added). Windows overlapping a Google core or spam update say not judged; uncovered windows say missing." },
        table(siteCols, siteRows, state.outcomes, ["sort", "dir", "page"], null, { pageSize: 20, stack: true })),
      block({ title: `Prepared patches & research reports (${num(prepRows.length)})`, sub: "Read-only research and prepared proposals written by `python -m aeo execute`. Grounded SEO title proposals include one-click approval; nothing writes live without your decision." },
        prepRows.length ? table(prepCols, prepRows, state.outcomes, ["psort", "pdir", "ppage"], null, { pageSize: 20, stack: true })
          : empty("No prepared patches or research reports written yet. The next morning run (or `python -m aeo execute`) writes them here.")),
    ];
  }

  // v18 (C27.C): measured vs measuring changes, and how each recent write is undone (text nodes only)
  function undoBlock(domains) {
    const sites = ((DATA.outcomes || {}).sites) || {};
    const m = { measured: 0, measuring: 0, not_judged: 0 };
    const rows = [];
    for (const d of domains) {
      const S = sites[d] || {};
      for (const k of Object.keys(m)) m[k] += ((S.measured || {})[k]) || 0;
      for (const r of S.rollbacks || []) rows.push(Object.assign({ site: d }, r));
    }
    const cols = [
      { key: "date", label: "Date" },
      { key: "site", label: "Site", render: (r) => siteName(r.site) },
      { key: "fix", label: "Kind" },
      { key: "url", label: "Page", cls: "title-cell", render: (r) => pagePath(r.url || "") },
      { key: "result", label: "State", render: (r) => badge(r.result === "live" ? "live (verified)" : r.result, r.result === "live" ? "good" : "warn") },
      { key: "command", label: "Undo", nosort: true, render: (r) => r.command ? h("code", null, String(r.command)) : h("span", { class: "muted-text" }, "no backup recorded") },
    ];
    return block({ title: `Writes and how to undo them (${num(rows.length)})`,
      sub: `Saved, live (seen on a cache-bypassing fetch) and unverified writes of the last 28 days. Impact: ${num(m.measured)} changes measured, ${num(m.measuring)} still measuring, ${num(m.not_judged)} not judged.` },
      rows.length ? table(cols, rows, state.outcomes, ["usort", "udir", "upage"], null, { pageSize: 20, stack: true })
        : empty("No engine write in the last 28 days."));
  }

  function bloatView() {
    if (!DATA.sites.length) return [empty("No sites configured yet. Add them to sites.yaml, then", "python -m aeo daily")];
    const domains = labDomains(null);
    const patterns = bloatRows(domains);
    const safeRules = patterns.filter((p) => p.candidate);
    const safeUrls = safeRules.reduce((s, p) => s + (p.count || 0), 0);
    const totalIssues = domains.reduce((s, d) => s + (((DATA.bloat || {})[d] || {}).total_issues || 0), 0);
    const hubs = hubRows(domains);
    const aut = autonomyFor(null);
    const autoPct = aut.total ? Math.round(((aut.engine + aut.watched + aut.grouped) / aut.total) * 100) : 0;

    const bloatCols = [
      { key: "site", label: "Site", render: (r) => siteName(r.site) },
      { key: "pattern", label: "URL pattern", cls: "title-cell", render: (r) => [h("code", null, r.pattern), r.samples && r.samples.length ? h("div", { class: "cell-sub" }, pagePath(r.samples[0])) : null] },
      { key: "count", label: "404/410 URLs", num: true },
      { key: "candidate", label: "Review", sort: (r) => (r.candidate ? 0 : 1), render: (r) => [r.candidate ? badge("0 sitemap matches", "info") : badge(r.sitemap_overlap ? `${num(r.sitemap_overlap)} in sitemap` : "not a candidate", "warn"), r.why ? h("div", { class: "cell-sub" }, r.why) : null] },
      { key: "expression", label: "Expression (text only)", nosort: true, render: (r) => r.expression
          ? h("code", null, r.expression)
          : h("span", { class: "muted-text" }, "slug-level: never a wildcard rule") },
    ];
    const hubCols = [
      { key: "site", label: "Site", render: (r) => siteName(r.site) },
      { key: "url", label: "Authority hub page", cls: "title-cell", render: (r) => link(r.url, pagePath(r.url)) },
      { key: "pagerank", label: "Internal PageRank", num: true, render: (r) => h("div", { class: "pr-cell" }, h("strong", null, Number(r.pagerank || 0).toFixed(3)), bar(Number(r.pagerank || 0))) },
      { key: "inlinks", label: "Body inlinks", num: true },
    ];

    return [
      h("p", { class: "lead" }, "Review the 404/410 URLs Bing keeps crawling (report only) and concentrate internal link equity from your strongest Internal PageRank hubs (editorial body links only)."),
      h("div", { class: "kpis" },
        h("div", { class: "card kpi" }, h("div", { class: "k-label" }, "404/410 URLs to review"), h("div", { class: "k-val" }, num(safeUrls)), h("div", { class: "k-sub" }, `Of ${num(totalIssues)} Bing crawl-issue URLs (301, 200 and 5xx left out)`)),
        h("div", { class: "card kpi" }, h("div", { class: "k-label" }, "Patterns to review"), h("div", { class: "k-val" }, num(safeRules.length)), h("div", { class: "k-sub" }, "0 sitemap matches; report only, never applied")),
        h("div", { class: "card kpi" }, h("div", { class: "k-label" }, "PageRank hubs mapped"), h("div", { class: "k-val" }, num(hubs.length)), h("div", { class: "k-sub" }, "Normalized 0–1 from body content links")),
        h("div", { class: "card kpi" }, h("div", { class: "k-label" }, "Queue non-owner share"), h("div", { class: "k-val" }, `${autoPct}%`), h("div", { class: "k-sub" }, `${num(aut.engine)} engine · ${num(aut.watched)} watched · ${num(aut.owner)} owner`))),
      block({ title: "Index-bloat report (report only)", sub: "404/410 URLs Bing crawls outside the sitemap, by pattern. Static files and WordPress folders (/wp-content/, /wp-includes/, /wp-json/) are never a pattern; query patterns match the exact parameter name. The engine never writes a Cloudflare rule: review the URLs before adding one by hand." },
        patterns.length ? table(bloatCols, patterns, state.bloat, ["sort", "dir", "page"], null, { pageSize: 20, stack: true })
          : empty("No Bing crawl-issue CSV data found for this scope yet.", "python -m aeo pull")),
      block({ title: "Internal PageRank Top Authority Hubs", sub: "Computed iteratively across crawled editorial body links (never related-post plugin chrome) and used by the internal-link planner to prioritize high-authority link sources." },
        hubs.length ? table(hubCols, hubs, state.bloat, ["hsort", "hdir", "hpage"], null, { pageSize: 20, stack: true })
          : empty("No Internal PageRank hub scores built yet.", "python -m aeo links --no-post")),
      block({ title: "Action Autonomy & Queue Routing", sub: "Open actions split by who handles them. Engine actions run automatically when enabled in Settings; watched findings wait for movement; grouped actions collapse cross-site templates." },
        card(
          autonomyBarEl(aut),
          h("div", { class: "tiles intel-tiles lab-aut-tiles" },
            tile("Engine auto", aut.engine),
            tile("Watched (monitor)", aut.watched),
            tile("Grouped templates", aut.grouped),
            tile("Owner decisions", aut.owner)))),
    ];
  }

  function vaultView() {
    if (!DATA.sites.length) return [empty("No sites configured yet. Add them to sites.yaml, then", "python -m aeo daily")];
    const domains = labDomains(null);
    const proofs = vaultRows(domains);
    const exposed = exposedRows(domains);
    const sampleSite = state.site || (DATA.sites[0] && DATA.sites[0].domain) || "example.com";
    const starterCmd = `python -m aeo evidence add --site ${sampleSite} "topic,keyword" "Exact first-hand test result or measurement you observed." measurement`;

    const exposedCols = [
      { key: "site", label: "Site", render: (r) => siteName(r.site) },
      { key: "url", label: "Exposed page", cls: "title-cell", render: (r) => [link(r.url, r.title || pagePath(r.url)), h("div", { class: "cell-sub" }, pagePath(r.url))] },
      { key: "clicks", label: "28d clicks", num: true },
      { key: "affiliate_links", label: "Affiliate links", num: true },
      { key: "cmd", label: "Add proof to vault", nosort: true, render: (r) => {
        const slug = pagePath(r.url).replace(/^\/|\/$/g, "").split("/").pop() || "topic";
        const topics = slug.split("-").filter((w) => w.length > 2).slice(0, 4).join(",") || slug;
        const cmd = `python -m aeo evidence add --site ${r.site} "${topics}" "Your verified first-hand observation for this page." experience`;
        return copyBtn(cmd, `Copy evidence add command for ${pagePath(r.url)}`);
      } },
    ];

    return [
      h("p", { class: "lead" }, "Store verified first-hand owner observations, measurements and test results once. Every matching future content refresh automatically weaves them in verbatim without asking twice or inventing claims."),
      block({ title: "Add verified first-hand evidence", sub: "Run from the repository root (or approve any refresh with owner evidence — published refreshes automatically archive their owner proofs into this vault)." },
        card(codeBlock(starterCmd, "Copy evidence add command"))),
      block({ title: `Stored Evidence Vault (${num(proofs.length)})`, sub: "Verified owner entries persisted in data/evidence/<domain>.json and matched by topic keywords during refresh drafting." },
        proofs.length ? h("div", { class: "cards" }, proofs.map((e) =>
          h("article", { class: "card vault-item" },
            h("div", { class: "card-head" },
              h("strong", null, siteName(e.site)),
              badge(e.kind || "experience", "good")),
            h("p", { class: "vault-text" }, e.text || ""),
            h("div", { class: "pill-list" }, (e.topics || []).map((t) => badge(t, "muted"))),
            h("div", { class: "meta" }, [e.id, e.added ? `added ${fmtDay(e.added)}` : "", e.source_url ? pagePath(e.source_url) : ""].filter(Boolean).join(" · ")))))
          : empty("No first-hand owner evidence stored in the vault yet. Add one with the command above or approve a content refresh with owner evidence.")),
      block({ title: `Highest-ROI Pages Missing First-Hand Evidence (${num(exposed.length)})`, sub: "Review and comparison pages carrying affiliate links without first-hand proof markers. Click Copy to generate a pre-filled evidence command for that page." },
        exposed.length ? table(exposedCols, exposed, state.vault, ["sort", "dir", "page"], null, { pageSize: 20, stack: true })
          : empty("No exposed pages flagged in the latest quality check for this scope.")),
    ];
  }

  /* ---------------- navigation and routing ---------------- */
  const os = window.growthOS({h,sv,state,data:()=>DATA,api,remote,render,runNow,decide,pauseButton,actionButtons,num,
    fmtDay,badge,siteName,siteRow,inbox,inboxList,failureBanner,pendingMap,link,available:v=>available(v),
    operations,need,lazyNote,openPanel,closePanel,announce,deltaChip,editText});
  const NAV = [{items:os.groups}];
  const TITLES = { today: "Today", outcomes: "Engine outcomes", bloat: "Bloat & PageRank Hubs", vault: "Evidence Vault", decisions: "Decisions", refresh: "Content refreshes", plan: "90-day plan", actions: "Actions", indexation: "Indexation",
    opportunities: "Search opportunities", answers: "AI answers", citations: "Citation targets", brand: "Brand & competitors", crawlers: "Crawlers", pages: "Pages",
    monetization: "Monetization", autopilot: "Runs & schedule", reports: "Reports", settings: "Settings & connections", site: "Site",
    google: "Google updates", quality: "Quality signals", ...Object.fromEntries([["intel", "Growth intelligence"], ["ai", "AI visibility"]]) };
  Object.assign(TITLES,Object.fromEntries(os.groups.map(([k,t])=>[k,t])),{website:"Website"});
  const VIEWS = { ...os.views, today: todayView, outcomes: outcomesView, bloat: bloatView, vault: vaultView, decisions: decisionsView, refresh: () => (state.param ? refreshDetailView(state.param) : refreshListView()),
    site: () => siteView(state.param), plan: planView, actions: actionsView, indexation: indexationView, opportunities: opportunitiesView,
    answers: answersView, citations: citationsView, brand: brandView, crawlers: crawlersView, pages: pagesView, monetization: monetizationView,
    autopilot: autopilotView, reports: reportsView, settings: settingsView, google: googleView, quality: qualityView, intel: intelView, ai: aiView };
  // views fed only by AI answers: absent from the menu (and sent to AI visibility) while no answer data exists, and
  // under the owner's no-AI decision (sites.yaml ai.provider none), so the AI group leads with what is measured without AI
  const hasAnswers = () => !aiOff() && Object.keys(DATA.answers || {}).length > 0;
  const AVAILABLE = { answers: hasAnswers, citations: () => !aiOff() && DATA.targets.length > 0 };
  const available = (view) => !DATA || !AVAILABLE[view] || AVAILABLE[view]();
  const ALIAS = { overview: "today" };
  const navLinks = [];
  function buildNav() {
    const nav = document.getElementById("nav");
    nav.replaceChildren(...NAV.map((g) => h("div", { class: "nav-group" }, g.label ? h("div", { class: "nav-label", id: "ng-" + g.label.replace(/\W/g, "") }, g.label) : null,
      h("ul", { class: "nav-list", "aria-labelledby": g.label ? "ng-" + g.label.replace(/\W/g, "") : null }, g.items.map(([view, label, ic]) => {
        const count = h("span", { class: "nav-count", hidden: true });
        const a = h("a", { href: "#/" + view, "data-view": view }, icon(ic), h("span", null, label), count);
        a.addEventListener("click", () => closeDrawer());
        navLinks.push({ a, view, count });
        return h("li", null, a);
      })))));
  }
  function paintNav() {
    const counts = {review: inbox(state.site,true,0).filter(i=>i.group==="decision"&&!i.sent).length};
    const partial = MORE_TOUCHED && !moreReady(false);   // a count from part of the data is never shown
    for (const { a, view, count } of navLinks) {
      a.parentNode.hidden = !available(view);
      if (view === "brand") a.querySelector("span").textContent = Object.keys(DATA.comparison).length ? "Brand & competitors" : "Brand consistency";
      if (view === os.parent(state.view)) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
      const n = partial ? 0 : counts[view] || 0;
      count.hidden = !n;
      count.textContent = n ? String(n) : "";
      if (n) count.setAttribute("aria-label", `${n} waiting`);
    }
  }
  function debounce(fn, ms) { let t; return (e) => { clearTimeout(t); t = setTimeout(() => fn(e), ms || 180); }; }
  function render(keepFocus) {
    if (!DATA) return;
    const active = document.activeElement;
    const restore = keepFocus && active && active.tagName === "INPUT" && main.contains(active) ? { label: active.getAttribute("aria-label"), pos: active.selectionStart } : null;
    const view = VIEWS[state.view] ? state.view : "today";
    const title = view === "site" ? siteName(state.param) : view === "refresh" && state.param ? "Refresh review"
      : view === "brand" && !Object.keys(DATA.comparison).length ? "Brand consistency" : TITLES[view];
    document.getElementById("view-title").textContent = title;
    document.title = `${title} · AEO Command Center`;
    RENDERING = true;
    MORE_TOUCHED = false;
    let content;
    try {
      paintNav();
      MORE_TOUCHED = false;
      try { content = VIEWS[view](); } catch (err) { content = empty("This view could not be drawn: " + err.message); console.error(err); }
    } finally { RENDERING = false; }
    if (MORE_TOUCHED && !moreReady(false)) content = lazyNote("more");   // never drawn from the first-paint slice
    fill(main, content, os.contextual(view,TITLES));
    if (restore) {
      const el = [...main.querySelectorAll("input")].find((x) => x.getAttribute("aria-label") === restore.label);
      if (el) { el.focus(); try { el.setSelectionRange(restore.pos, restore.pos); } catch (e) { /* ignore */ } }
    }
  }
  let firstRoute = true;
  function route() {
    const m = location.hash.match(/^#\/([a-z-]+)(?:\/([^?]*))?(?:\?(.*))?$/);
    let view = m ? m[1] : "command";
    view = ALIAS[view] || view;
    const param = m && m[2] ? decodeURIComponent(m[2]) : "";
    const query = new URLSearchParams(m && m[3] ? m[3] : "");
    state.tab=query.get("tab")||"overview";
    if ((view === "site" || view === "website") && param && siteRow(param)) setSite(param);
    else if (query.get("site") !== null) setSite(siteRow(query.get("site")) ? query.get("site") : "");
    const section = view === "settings" ? param : "";
    state.view = VIEWS[view] ? (available(view) ? view : "ai") : "today";
    state.param = view === "settings" ? "" : param;
    if (!panel.hidden) closePanel();
    LAZY.more.then = null;      // a click still waiting for more.json belonged to the view being left
    render();
    if (section) { const el = document.getElementById(section); if (el) el.scrollIntoView(); }
    else if (!firstRoute) window.scrollTo(0, 0);
    if (!firstRoute) main.focus({ preventScroll: true });
    firstRoute = false;
  }
  function setSite(d) {
    state.site = d || "";
    const s = document.getElementById("site-filter");
    s.value = state.site;
    try { localStorage.setItem("aeo-site", state.site); } catch (e) { /* ignore */ }
  }

  /* ---------------- drawer, run menu, theme ---------------- */
  const sidebar = document.getElementById("sidebar"), scrim = document.getElementById("scrim"), menuBtn = document.getElementById("menu");
  menuBtn.appendChild(icon("menu"));
  function openDrawer() {
    sidebar.classList.add("open"); scrim.hidden = false; menuBtn.setAttribute("aria-expanded", "true"); menuBtn.setAttribute("aria-label", "Close menu");
    const cur = sidebar.querySelector("a[aria-current]") || sidebar.querySelector("a");
    if (cur) setTimeout(() => cur.focus(), 50);
  }
  function closeDrawer(refocus) {
    if (!sidebar.classList.contains("open")) return;
    sidebar.classList.remove("open"); scrim.hidden = true; menuBtn.setAttribute("aria-expanded", "false"); menuBtn.setAttribute("aria-label", "Open menu");
    if (refocus) menuBtn.focus();
  }
  menuBtn.addEventListener("click", () => (sidebar.classList.contains("open") ? closeDrawer(true) : openDrawer()));
  scrim.addEventListener("click", () => closeDrawer(true));

  const runBtn = document.getElementById("run-btn"), runMenu = document.getElementById("run-menu");
  runBtn.prepend(icon("play"));
  let runReturn = runBtn;
  function openRunMenu(from) {
    runReturn = from || runBtn;
    fill(runMenu, h("div", { class: "menu-head" }, `Start a run for ${state.site ? siteName(state.site) : "every site"}${remote.write ? "" : " (shows how, since this page is read-only)"}`),
      RUNS.map((r) => h("button", { type: "button", role: "menuitem", onclick: () => { closeRunMenu(); runNow(r); } }, h("strong", null, r.label), h("span", null, r.desc))));
    runMenu.setAttribute("role", "menu");
    runMenu.hidden = false;
    runBtn.setAttribute("aria-expanded", "true");
    if (from && from !== runBtn) runBtn.scrollIntoView({ block: "nearest" });
    const first = runMenu.querySelector("button");
    if (first) first.focus();
  }
  function closeRunMenu(refocus) {
    if (runMenu.hidden) return;
    runMenu.hidden = true;
    runBtn.setAttribute("aria-expanded", "false");
    if (refocus && runReturn) runReturn.focus();
  }
  runBtn.addEventListener("click", () => (viaGitHub() ? runOnGitHub() : runMenu.hidden ? openRunMenu(runBtn) : closeRunMenu(true)));
  runMenu.addEventListener("keydown", (e) => {
    const items = [...runMenu.querySelectorAll("button")];
    const i = items.indexOf(document.activeElement);
    if (e.key === "ArrowDown") { e.preventDefault(); items[(i + 1) % items.length].focus(); }
    else if (e.key === "ArrowUp") { e.preventDefault(); items[(i - 1 + items.length) % items.length].focus(); }
    else if (e.key === "Tab") closeRunMenu(false);
  });
  document.addEventListener("click", (e) => {
    if (runMenu.hidden || runMenu.contains(e.target) || runBtn.contains(e.target) || (runReturn && runReturn.contains(e.target))) return;
    closeRunMenu(false);
  });
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    if (!runMenu.hidden) { closeRunMenu(true); return; }
    if (!panel.hidden) { closePanel(); return; }
    closeDrawer(true);
  });

  const themeBtn = document.getElementById("theme");
  const currentTheme = () => document.documentElement.getAttribute("data-theme") || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
  function paintTheme() {
    const dark = currentTheme() === "dark";
    themeBtn.replaceChildren(icon(dark ? "sun" : "moon"));
    themeBtn.setAttribute("aria-label", dark ? "Switch to light theme" : "Switch to dark theme");
    themeBtn.setAttribute("title", dark ? "Light theme" : "Dark theme");
  }
  function setTheme(t) {
    if (t) document.documentElement.setAttribute("data-theme", t); else document.documentElement.removeAttribute("data-theme");
    try { if (t) localStorage.setItem("aeo-theme", t); else localStorage.removeItem("aeo-theme"); } catch (e) { /* storage blocked */ }
    paintTheme();
  }
  try { const t = localStorage.getItem("aeo-theme"); if (t === "light" || t === "dark") document.documentElement.setAttribute("data-theme", t); } catch (e) { /* storage blocked */ }
  paintTheme();
  themeBtn.addEventListener("click", () => setTheme(currentTheme() === "dark" ? "light" : "dark"));
  try { matchMedia("(prefers-color-scheme: dark)").addEventListener("change", paintTheme); } catch (e) { /* old browsers */ }

  /* ---------------- boot ---------------- */
  function paintUpdated() {
    const lr = DATA.last_run, fr = runFreshness();
    fill(document.getElementById("updated"), `Data as of ${fmtDay(DATA.today)}`, lr && lr.finished ? ` · last run ${rel(lr.finished)}` : "",
      fr.tone !== "good" ? [" ", h("span", { class: "badge b-" + fr.tone, title: fr.text }, fr.short)] : null, ` · times in ${city()}`);
  }
  const siteSel = document.getElementById("site-filter");
  siteSel.addEventListener("change", () => {
    setSite(siteSel.value);
    if(state.view==="website"){location.hash=state.site?"#/website/"+encodeURIComponent(state.site):"#/websites";return;}
    if (state.view === "site") { location.hash = state.site ? "#/site/" + encodeURIComponent(state.site) : "#/today"; return; }
    for (const st of Object.values(state)) if (st && typeof st === "object") for (const k of Object.keys(st)) if (/page$/.test(k)) st[k] = 0;
    render();
  });
  window.addEventListener("hashchange", route);
  buildNav();
  paintRemote();

  // revalidated on every open (a 304 when unchanged), never served stale
  const getJson = (u) => fetch(u, { cache: "no-cache" }).then((r) => { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); });
  // v18 (C27.D): a public summary means the detail is private: it loads through /api/detail after an Access login
  fetch("data.json", { cache: "no-cache" }).then((r) => { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); }).then((d) => !(d && d.public_summary) ? d
    : getJson("api/detail?file=data.json").then((full) => {
      DETAIL = true;
      for (const L of Object.values(LAZY)) L.file = "api/detail?file=" + L.file;   // the lazy files are private too
      return full;
    }, () => ({ __summary: d }))).then((d) => {
    if (d && d.__summary) {
      const s = d.__summary;
      main.replaceChildren(h("section", { class: "card" }, h("h2", null, "AEO engine"),
        h("p", null, `${s.sites} sites · ${s.open_actions} open actions · built ${fmtWhen(s.generated)}`),
        h("p", { class: "note" }, s.note || ""),
        h("p", { class: "note" }, "To see everything, sign in: open this dashboard at its Cloudflare Access address and log in with the owner account (set up by infra/setup_remote.py).")));
      document.getElementById("updated").textContent = "Summary";
      return;
    }
    DATA = d;
    DATA.lazy = DATA.lazy && typeof DATA.lazy === "object" ? DATA.lazy : {};
    const later = DATA.lazy.more && Array.isArray(DATA.lazy.more.keys) ? DATA.lazy.more.keys : [];
    TYPES = DATA.issue_types && typeof DATA.issue_types === "object" ? DATA.issue_types : {};
    for (const k of [...ARRAY_KEYS, ...OBJECT_KEYS]) if (!later.includes(k)) normalize(k);
    const slices = DATA.lazy.more && DATA.lazy.more.slices && typeof DATA.lazy.more.slices === "object" ? DATA.lazy.more.slices : {};
    for (const [k, spec] of Object.entries(slices)) DATA[k] = guard(DATA[k], spec, [k]);
    if (later.length || Object.keys(slices).length) deferKeys(later); else LAZY.more.state = "ready";
    // an older build put the page audit and index verdicts in data.json itself
    if (DATA.pages.length || !DATA.lazy.pages) { LAZY.pages.state = "ready"; DATA.pages.forEach((p) => { p.issues = (p.issues || []).map((i) => expandIssue(i)); }); }
    if (DATA.index_pages.length || !DATA.lazy.index) LAZY.index.state = "ready";
    DATA.decisions = Object.assign({ pending: [], applied: [] }, DATA.decisions || {});
    DATA.control = Object.assign({ paused: [], fixes: {} }, DATA.control || {});
    DATA.setup = Object.assign({ items: [], wordpress: [], missing: [], problems: [] }, DATA.setup || {});
    if (remote.write && !ledger.length && !ledgerError) refreshOperations().then(()=>render(true));
    DATA.sites.forEach((s) => { s.answers7 = s.answers7 || {}; s.search = s.search || {}; siteSel.appendChild(h("option", { value: s.domain }, s.name)); });
    try { const saved = localStorage.getItem("aeo-site"); if (saved && siteRow(saved)) setSite(saved); } catch (e) { /* ignore */ }
    paintUpdated();
    setInterval(paintUpdated, 5 * 60e3);   // the run's age keeps growing while the page stays open
    document.getElementById("brand-sub").textContent = `${DATA.sites.length} sites · ${repo() || "local build"}`;
    paintRemote();   // the header label depends on the repository too, and the session check may have answered first
    fill(document.getElementById("sidebar-foot"), h("div", null, `Built ${fmtWhen(DATA.generated)}`),
      DATA.privacy && DATA.privacy.note ? h("div", { class: "note" }, String(DATA.privacy.note)) : null, repo() ? link(`https://github.com/${repo()}`, "Repository") : null);
    BOOTED = true;
    route();
    // Deferred evidence is requested by the existing guarded reads, not by opening Today.
  }).catch((err) => {
    main.replaceChildren(empty("Could not load data.json (" + err.message + "). Build it with", "python -m aeo site"));
    document.getElementById("updated").textContent = "No data";
  });
  checkSession();
})();
