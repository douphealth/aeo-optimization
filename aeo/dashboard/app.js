/* AEO Command Center: a read-only view of data.json. No network calls besides data.json. */
(function () {
  "use strict";

  let DATA = null;
  const state = {
    site: "",
    view: "overview",
    pages: { q: "", kind: "", code: "", sort: "demand", dir: -1 },
    actions: { q: "", owner: "", source: "", auto: false, sort: "impact", dir: -1, qsort: "impact", qdir: -1 },
    opps: { sort: "impact", dir: -1, msort: "impact", mdir: -1 },
    targets: { sort: "priority", dir: 1, q: "" },
    plan: { sort: "score", dir: -1, isort: "date", idir: -1 },
    idx: { sort: "bucket", dir: 1, q: "", bucket: "", fsort: "est_clicks", fdir: -1, bsort: "site", bdir: 1, tsort: "risk", tdir: 1, csort: "site", cdir: 1 },
    gsc: { sort: "est_clicks", dir: -1 },
  };
  const main = document.getElementById("main");

  /* ---------------- tiny DOM helpers ---------------- */
  function h(tag, props, ...kids) {
    const el = document.createElement(tag);
    if (props) {
      for (const [k, v] of Object.entries(props)) {
        if (v === null || v === undefined || v === false) continue;
        if (k === "class") el.className = v;
        else if (k === "text") el.textContent = v;
        else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), v);
        else el.setAttribute(k, v === true ? "" : String(v));
      }
    }
    for (const kid of kids.flat(Infinity)) {
      if (kid === null || kid === undefined || kid === false) continue;
      el.appendChild(kid instanceof Node ? kid : document.createTextNode(String(kid)));
    }
    return el;
  }
  const safeHref = (u) => (typeof u === "string" && /^https?:\/\//i.test(u) ? u : null);
  function link(u, label, cls) {
    const href = safeHref(u);
    if (!href) return h("span", { class: cls }, label || u || "");
    return h("a", { href, target: "_blank", rel: "noopener noreferrer", class: cls }, label || u);
  }
  const num = (v) => (v === null || v === undefined || v === "" || isNaN(v) ? "—" : Number(v).toLocaleString("en-US", { maximumFractionDigits: 1 }));
  const pct = (r) => (r === null || r === undefined ? "—" : Math.round(r * 100) + "%");
  const short = (u) => String(u || "").replace(/^https?:\/\/(www\.)?/, "").replace(/\/$/, "");
  const path = (u) => { try { const p = new URL(u).pathname; return p === "/" ? "/ (home)" : p; } catch (e) { return u; } };
  function badge(text, tone) { return h("span", { class: "badge b-" + (tone || "muted") }, text); }
  function scoreBadge(s) {
    if (s === null || s === undefined) return badge("—", "muted");
    const tone = s >= 80 ? "good" : s >= 55 ? "warn" : "bad";
    return h("span", { class: "badge score b-" + tone, title: "AEO score " + s + "/100" }, String(Math.round(s)));
  }
  function empty(msg, cmd) {
    return h("div", { class: "empty" }, msg, cmd ? [" Run ", h("code", null, cmd), "."] : null);
  }
  function section(title, sub, ...body) {
    return h("section", { class: "section" }, h("div", { class: "section-head" }, h("div", null, h("h2", null, title), sub ? h("p", null, sub) : null)), body);
  }
  const bySite = (rows) => (state.site ? rows.filter((r) => r.site === state.site) : rows);
  const siteName = (d) => ((DATA.sites.find((s) => s.domain === d) || {}).name || d);

  function sparkline(points) {
    if (!points || points.length < 2) return null;
    const w = 300, hgt = 34, vals = points.map((p) => +p[1] || 0), max = Math.max(...vals, 1);
    const xy = vals.map((v, i) => [(i / (vals.length - 1)) * w, hgt - 2 - (v / max) * (hgt - 4)]);
    const d = "M" + xy.map((p) => p[0].toFixed(1) + " " + p[1].toFixed(1)).join(" L");
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("viewBox", `0 0 ${w} ${hgt}`);
    svg.setAttribute("preserveAspectRatio", "none");
    svg.setAttribute("class", "spark");
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", `Search clicks per day, ${points[0][0]} to ${points[points.length - 1][0]}, peak ${max}`);
    const area = document.createElementNS(ns, "path");
    area.setAttribute("d", d + ` L${w} ${hgt} L0 ${hgt} Z`);
    area.setAttribute("class", "area");
    const line = document.createElementNS(ns, "path");
    line.setAttribute("d", d);
    svg.append(area, line);
    return svg;
  }
  function bar(rate) {
    const v = rate === null || rate === undefined ? 0 : Math.max(0, Math.min(1, rate));
    return h("div", { class: "bar", role: "img", "aria-label": pct(rate) }, h("span", { style: `width:${(v * 100).toFixed(1)}%` }));
  }

  /* ---------------- sortable table ---------------- */
  function table(cols, rows, st, keys, onRow, limit) {
    const [sk, dk] = keys || ["sort", "dir"];
    const col = cols.find((c) => c.key === st[sk]) || cols[0];
    const val = col.sort || ((r) => r[col.key]);
    const sorted = rows.slice().sort((a, b) => {
      const x = val(a), y = val(b);
      if (x === y) return 0;
      if (x === null || x === undefined || x === "") return 1;
      if (y === null || y === undefined || y === "") return -1;
      return (x > y ? 1 : -1) * st[dk];
    });
    const head = h("tr", null, cols.map((c) => {
      const sort = st[sk] === c.key ? (st[dk] > 0 ? "ascending" : "descending") : null;
      return h("th", { class: c.num ? "num" : null, "aria-sort": sort, scope: "col" },
        c.nosort ? c.label : h("button", { type: "button", onclick: () => { if (st[sk] === c.key) st[dk] *= -1; else { st[sk] = c.key; st[dk] = c.num ? -1 : 1; } render(); } }, c.label));
    }));
    const body = (limit ? sorted.slice(0, limit) : sorted).map((r) => {
      const tr = h("tr", onRow ? { class: "click", tabindex: "0", onclick: () => onRow(r), onkeydown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onRow(r); } } } : null,
        cols.map((c) => h("td", { class: (c.num ? "num " : "") + (c.cls || "") }, c.render ? c.render(r) : (c.num ? num(r[c.key]) : (r[c.key] ?? "")))));
      return tr;
    });
    return h("div", { class: "table-wrap" }, h("table", null, h("thead", null, head), h("tbody", null, body)));
  }

  /* ---------------- detail panel ---------------- */
  const panel = document.getElementById("panel");
  let lastFocus = null;
  function openPanel(title, body) {
    lastFocus = document.activeElement;
    document.getElementById("panel-title").textContent = title;
    const pb = document.getElementById("panel-body");
    pb.replaceChildren(body);
    panel.hidden = false;
    document.getElementById("panel-close").focus();
  }
  function closePanel() {
    panel.hidden = true;
    if (lastFocus && lastFocus.focus) lastFocus.focus();
  }
  document.getElementById("panel-close").addEventListener("click", closePanel);
  panel.addEventListener("click", (e) => { if (e.target === panel) closePanel(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !panel.hidden) closePanel(); });

  function issueBox(i) {
    return h("div", { class: "issue" },
      h("div", { class: "row" }, badge(i.category || "", "info"), h("strong", null, i.code), badge("−" + (i.points || 0), "muted"),
        i.owner ? badge(i.owner, "muted") : null, i.auto ? badge("auto-fix: " + i.auto, "good") : null),
      h("p", { class: "fix" }, i.fix || ""), h("p", { class: "msg" }, i.message || ""));
  }
  function pagePanel(p) {
    const parts = p.parts || {};
    const body = h("div", null,
      h("p", null, link(p.url, short(p.url))),
      h("div", { class: "parts" }, h("div", null, h("div", { class: "n" }, p.score ?? "—"), h("div", { class: "l" }, "score")),
        ["crawl", "answer", "structure", "authority"].map((k) => h("div", null, h("div", { class: "n" }, parts[k] ?? "—"), h("div", { class: "l" }, k)))),
      h("dl", { class: "kv" },
        kv("Site", siteName(p.site)), kv("Kind", p.kind), kv("Question", p.question), kv("Title", p.title),
        kv("Words", num(p.words)), kv("Search demand", num(p.demand)), kv("Clicks / impressions", num(p.clicks) + " / " + num(p.impressions)),
        kv("Position", p.position ? num(p.position) : "—"), kv("Schema", (p.types || []).join(", ") || "none"),
        kv("FAQ pairs", num(p.faq)), kv("Updated", p.modified || p.published || "—"), kv("Author", p.author || "—"),
        kv("Affiliate links", num(p.affiliate_links) + (p.ads ? " · ads" : "") + (p.disclosure ? " · disclosure" : "")),
        kv("Inlinks", num(p.inlinks)), kv("Last checked", p.checked || "—")),
      h("h3", null, `${(p.issues || []).length} fixes`),
      (p.issues || []).length ? p.issues.slice().sort((a, b) => b.points - a.points).map(issueBox) : h("p", { class: "note" }, "No issues found."));
    openPanel(p.title || short(p.url), body);
  }
  function kv(k, v) { return [h("dt", null, k), h("dd", null, v === null || v === undefined || v === "" ? "—" : v)]; }

  /* ---------------- views ---------------- */
  function indexRate(one, p) {
    if (one) return one.index ? pct(one.index.rate) : "—";
    return p.index_total ? pct(p.indexed / p.index_total) : "—";
  }
  function indexSub(one, p) {
    if (one) return one.index ? `${num(one.index.indexed)} of ${num(one.index.total)} sitemap URLs` : "no URL Inspection data";
    return p.index_total ? `${num(p.indexed)} of ${num(p.index_total)} sitemap URLs` : "no URL Inspection data";
  }
  function planClicks(one, p) {
    const v = one ? one.plan_clicks : p.plan_clicks;
    return v === null || v === undefined ? "—" : "+" + num(v);
  }
  function overview() {
    const p = DATA.portfolio, sites = state.site ? DATA.sites.filter((s) => s.domain === state.site) : DATA.sites;
    const kpi = (label, value, sub) => h("div", { class: "kpi" }, h("div", { class: "label" }, label), h("div", { class: "value" }, value), sub ? h("div", { class: "sub" }, sub) : null);
    const one = state.site ? sites[0] : null;
    const kpis = h("div", { class: "kpis" },
      kpi("AEO score", one ? (one.score ?? "—") : (p.score ?? "—"), "average of audited pages"),
      kpi("Pages audited", num(one ? one.pages : p.pages), one ? null : `${p.sites} sites`),
      kpi("Named by AI (7d)", pct(one ? one.answers7.named_rate : p.named_rate7), `${num(one ? one.answers7.answers : p.answers7)} answers`),
      kpi("Cited by AI (7d)", pct(one ? one.answers7.cited_rate : p.cited_rate7), "answers linking to us"),
      kpi("Open actions", num(one ? one.open_actions : p.open_actions), `${num(p.auto_fixable)} page fixes are automatic`),
      kpi("Alerts (7d)", num(one ? Object.values(one.alerts7 || {}).reduce((a, b) => a + b, 0) : p.alerts7), one ? null : `${num(p.lost7)} lost · ${num(p.wins7)} wins`),
      kpi("AI referrals", num(one ? one.search.ai_referrals : p.ai_referrals), one ? one.search.ai_window : "sessions from AI assistants"),
      kpi("Search clicks (28d)", num(one ? one.search.clicks_28 : p.clicks_28), "Google Search Console"),
      kpi("Google index", indexRate(one, p), indexSub(one, p)),
      kpi("90-day plan", planClicks(one, p), "organic clicks/month, est. after haircuts"));
    if (!DATA.sites.length) return [kpis, empty("No sites configured yet. Add them to sites.yaml, then", "python -m aeo daily")];
    const actions = DATA.actions.filter((a) => a.status !== "done");
    const cards = h("div", { class: "cards" }, sites.map((s) => {
      const c = s.crawler || {};
      const blocked = (c.blocked_ai || []).length;
      const crawl = !c.updated ? badge("not checked", "muted") : blocked ? badge(`${blocked} AI bots blocked`, "bad") :
        Object.values(c.shells || {}).some((n) => n > 0) ? badge("empty shells", "warn") : badge("crawlers OK", "good");
      const top = actions.filter((a) => a.site === s.domain).sort((a, b) => (b.impact || 0) - (a.impact || 0)).slice(0, 3);
      const issues = (s.top_issues || []).slice(0, 3);
      return h("article", { class: "card" },
        h("div", { class: "card-head" },
          h("div", null, h("h3", null, s.name), h("p", { class: "meta" }, link("https://" + s.domain + "/", s.domain), s.master ? [" · ", link(s.master, "master doc")] : null)),
          scoreBadge(s.score)),
        h("div", { class: "stats" },
          h("div", { class: "stat" }, h("div", { class: "n" }, num(s.pages)), h("div", { class: "l" }, "pages audited")),
          h("div", { class: "stat" }, h("div", { class: "n" }, pct(s.answers7.named_rate)), h("div", { class: "l" }, `named · ${num(s.answers7.answers)} answers`)),
          h("div", { class: "stat" }, h("div", { class: "n" }, pct(s.answers7.cited_rate)), h("div", { class: "l" }, "cited by AI"))),
        h("div", { class: "pill-list" }, crawl,
          c.llms_status === 200 ? badge("llms.txt " + pct(c.llms_coverage), "info") : c.updated ? badge("no llms.txt", "warn") : null,
          s.search.ai_referrals !== null && s.search.ai_referrals !== undefined ? badge(num(s.search.ai_referrals) + " AI visits", "muted") : null,
          s.proposals && s.proposals.length ? badge("panel proposal waiting", "warn") : null),
        sparkline(s.search.trend),
        top.length ? [h("h3", { style: "margin-top:10px" }, "Do next"), h("ul", null, top.map((a) => h("li", null, a.action, " ", badge(a.owner || "", "muted"))))]
          : issues.length ? [h("h3", { style: "margin-top:10px" }, "Most common fixes"), h("ul", null, issues.map((i) => h("li", null, `${i.code} · ${i.count} pages`)))]
          : h("p", { class: "note" }, "No open actions."));
    }));
    return [kpis, section("Sites", "Score is the average AEO score of audited pages (crawl, answer-first, structure, authority).", cards)];
  }

  function actionsView() {
    const st = state.actions;
    const acts = bySite(DATA.actions.filter((a) => a.status !== "done"));
    const owners = [...new Set(acts.map((a) => a.owner).concat(DATA.queue.map((q) => q.owner)).filter(Boolean))].sort();
    const sources = [...new Set(acts.map((a) => a.source).filter(Boolean))].sort();
    const q = st.q.toLowerCase();
    const match = (txt) => !q || String(txt).toLowerCase().includes(q);
    const tracked = acts.filter((a) => (!st.owner || a.owner === st.owner) && (!st.source || a.source === st.source) && match(a.action + " " + (a.evidence || "")));
    const queue = bySite(DATA.queue).filter((r) => (!st.owner || r.owner === st.owner) && (!st.auto || r.auto) && match(r.fix + " " + r.url + " " + r.code)).slice(0, 300);
    const sel = (value, options, label, on) => h("select", { "aria-label": label, onchange: (e) => { on(e.target.value); render(); } },
      h("option", { value: "" }, label), options.map((o) => h("option", { value: o, selected: o === value }, o)));
    const toolbar = h("div", { class: "toolbar" },
      h("input", { type: "search", placeholder: "Search actions, pages, fixes…", value: st.q, "aria-label": "Search actions", oninput: debounce((e) => { st.q = e.target.value; render(true); }) }),
      sel(st.owner, owners, "All owners", (v) => (st.owner = v)),
      sel(st.source, sources, "All sources", (v) => (st.source = v)),
      h("label", null, h("input", { type: "checkbox", checked: st.auto, onchange: (e) => { st.auto = e.target.checked; render(); } }), " automatic fixes only"));
    const trackedTable = tracked.length ? table([
      { key: "impact", label: "Impact", num: true },
      { key: "action", label: "Action", cls: "title-cell", render: (a) => [h("div", null, a.action), a.evidence ? h("div", { class: "url" }, a.evidence) : null] },
      { key: "site", label: "Site", render: (a) => siteName(a.site) },
      { key: "owner", label: "Owner", render: (a) => badge(a.owner || "—", "muted") },
      { key: "source", label: "Source" },
      { key: "added", label: "Added" },
      { key: "id", label: "#", num: true },
    ], tracked, st) : empty("No open tracked actions. The daily alert, comparison monitor and docs pass add them;", "python -m aeo daily");
    const queueTable = queue.length ? table([
      { key: "impact", label: "Impact", num: true },
      { key: "fix", label: "Fix", cls: "title-cell", render: (r) => [h("div", null, r.fix), h("div", { class: "url" }, r.message)] },
      { key: "url", label: "Page", render: (r) => link(r.url, path(r.url), "url") },
      { key: "code", label: "Check", render: (r) => [badge(r.code, "info"), r.auto ? [" ", badge("auto", "good")] : null] },
      { key: "owner", label: "Owner" },
    ], queue, st, ["qsort", "qdir"], (r) => { const p = DATA.pages.find((x) => x.url === r.url); if (p) pagePanel(p); })
      : empty("No page fixes yet. The crawler audit fills this;", "python -m aeo crawl");
    return [toolbar,
      section("Tracked actions", `${tracked.length} open · from alerts, comparison monitor, weekly report and docs pass`, trackedTable),
      section("Page fixes", `Top ${queue.length} fixes ranked by points × search demand. "auto" fixes are applied by \`python -m aeo fix --apply\` when enabled.`, queueTable)];
  }

  function pagesView() {
    const st = state.pages;
    let rows = bySite(DATA.pages);
    const kinds = [...new Set(rows.map((r) => r.kind).filter(Boolean))].sort();
    const codes = [...new Set(rows.flatMap((r) => (r.issues || []).map((i) => i.code)))].sort();
    const q = st.q.toLowerCase();
    rows = rows.filter((r) => (!st.kind || r.kind === st.kind) && (!st.code || (r.issues || []).some((i) => i.code === st.code)) &&
      (!q || (r.url + " " + (r.title || "") + " " + (r.question || "")).toLowerCase().includes(q)));
    const toolbar = h("div", { class: "toolbar" },
      h("input", { type: "search", placeholder: "Search URL, title or question…", value: st.q, "aria-label": "Search pages", oninput: debounce((e) => { st.q = e.target.value; render(true); }) }),
      h("select", { "aria-label": "Kind", onchange: (e) => { st.kind = e.target.value; render(); } }, h("option", { value: "" }, "All kinds"), kinds.map((k) => h("option", { value: k, selected: k === st.kind }, k))),
      h("select", { "aria-label": "Check", onchange: (e) => { st.code = e.target.value; render(); } }, h("option", { value: "" }, "Any finding"), codes.map((k) => h("option", { value: k, selected: k === st.code }, k))),
      h("span", { class: "count" }, `${rows.length} pages`));
    if (!DATA.pages.length) return [empty("No pages audited yet.", "python -m aeo crawl")];
    return [toolbar, table([
      { key: "score", label: "Score", num: true, render: (r) => scoreBadge(r.score) },
      { key: "title", label: "Page", cls: "title-cell", render: (r) => [h("div", { class: "clip" }, r.title || path(r.url)), h("div", { class: "url" }, short(r.url))] },
      { key: "kind", label: "Kind" },
      { key: "demand", label: "Demand", num: true },
      { key: "clicks", label: "Clicks", num: true },
      { key: "words", label: "Words", num: true },
      { key: "issues", label: "Top fixes", nosort: true, sort: (r) => (r.issues || []).length, render: (r) => h("div", { class: "pill-list" }, (r.issues || []).slice().sort((a, b) => b.points - a.points).slice(0, 3).map((i) => badge(i.code, i.points >= 10 ? "bad" : "warn"))) },
    ], rows.slice(0, 1500), st, null, pagePanel)];
  }

  function answersView() {
    const sites = (state.site ? [state.site] : Object.keys(DATA.answers));
    if (!sites.length || !sites.some((d) => DATA.answers[d])) {
      const live = (DATA.engines || []).filter((e) => e.live).map((e) => e.name);
      return [empty(live.length ? "No answers collected in the last 28 days." : "No answer engine is configured. Set OPENAI_API_KEY, PERPLEXITY_API_KEY, GEMINI_API_KEY or ANTHROPIC_API_KEY, then", "python -m aeo answers")];
    }
    return sites.filter((d) => DATA.answers[d]).map((d) => {
      const a = DATA.answers[d];
      const engines = Object.keys(a.engines).sort();
      const rates = table([
        { key: "engine", label: "Engine" },
        { key: "a7", label: "Answers 7d", num: true },
        { key: "n7", label: "Named 7d", render: (r) => h("div", null, pct(r.n7), bar(r.n7)), sort: (r) => r.n7 },
        { key: "c7", label: "Cited 7d", render: (r) => h("div", null, pct(r.c7), bar(r.c7)), sort: (r) => r.c7 },
        { key: "n28", label: "Named 28d", render: (r) => pct(r.n28), sort: (r) => r.n28 },
        { key: "c28", label: "Cited 28d", render: (r) => pct(r.c28), sort: (r) => r.c28 },
        { key: "err", label: "Errors 7d", num: true },
      ], engines.map((e) => {
        const x = a.engines[e], d7 = x.d7 || {}, d28 = x.d28 || {};
        return { engine: e, a7: d7.answers || 0, n7: d7.named_rate, c7: d7.cited_rate, n28: d28.named_rate, c28: d28.cited_rate, err: d7.errors || 0 };
      }), { sort: "engine", dir: 1 });
      const head = h("tr", null, h("th", { scope: "col" }, "Question"), engines.map((e) => h("th", { scope: "col", class: "cell" }, e)));
      const rows = a.matrix.map((q) => h("tr", null,
        h("td", { class: "title-cell" }, h("div", null, q.question), q.monitor ? badge(q.monitor, q.monitor === "brand" ? "info" : "muted") : null),
        engines.map((e) => {
          const c = q.cells[e];
          if (!c) return h("td", { class: "cell" }, h("span", { class: "note" }, "—"));
          const marks = c.error ? h("span", { class: "dot err", title: c.error }, "!") :
            h("span", { class: "mark" }, h("span", { class: "dot " + (c.named ? "on-n" : "off") }, "N"), h("span", { class: "dot " + (c.cited ? "on-c" : "off") }, "C"));
          return h("td", { class: "cell" }, h("button", { type: "button", class: "ghost", style: "min-height:0;padding:2px 6px", "aria-label": `${e}: ${c.error ? "error" : (c.named ? "named" : "not named") + ", " + (c.cited ? "cited" : "not cited")}`, onclick: () => answerPanel(q, e, c) }, marks));
        })));
      const matrix = h("div", { class: "table-wrap matrix" }, h("table", null, h("thead", null, head), h("tbody", null, rows)));
      const doms = h("div", { class: "pill-list" }, (a.top_domains || []).map((t) => badge(`${t.domain} · ${t.count}`, t.domain.endsWith(d) ? "good" : "muted")));
      return section(siteName(d), "Latest answer per question and engine. N = brand named, C = our page cited.",
        rates, h("div", { class: "legend" }, h("span", null, h("span", { class: "dot on-n" }, "N"), " named"), h("span", null, h("span", { class: "dot on-c" }, "C"), " cited"), h("span", null, h("span", { class: "dot err" }, "!"), " engine error")),
        matrix, h("h3", { style: "margin:14px 0 6px" }, "Most cited domains (28 days)"), doms);
    });
  }
  function answerPanel(q, engine, c) {
    openPanel(`${engine}: ${q.question}`, h("div", null,
      h("p", null, badge(c.named ? "brand named" : "not named", c.named ? "good" : "muted"), " ", badge(c.cited ? "our page cited" : "not cited", c.cited ? "info" : "muted"), " ", h("span", { class: "note" }, `${c.date} · ${c.model || ""}`)),
      c.error ? h("p", { class: "msg" }, c.error) : h("blockquote", null, c.snippet + (c.snippet && c.snippet.length >= 300 ? "…" : "")),
      h("h3", null, "Cited pages"), c.citations && c.citations.length ? h("ul", null, c.citations.map((u) => h("li", null, link(u, short(u))))) : h("p", { class: "note" }, "None.")));
  }

  function opportunitiesView() {
    const st = state.opps, out = [];
    out.push(gscSection());
    const opps = bySite(DATA.opportunities);
    out.push(section("Search opportunities", "Striking-distance queries, low click-through, content gaps and decaying pages (Search Console + Bing).",
      opps.length ? table([
        { key: "impact", label: "Impact", num: true },
        { key: "type", label: "Type", render: (r) => badge(r.type, { striking: "info", ctr: "warn", gap: "good", decay: "bad" }[r.type] || "muted") },
        { key: "action", label: "Action", cls: "title-cell", render: (r) => [h("div", null, r.action), r.query ? h("div", { class: "url" }, `“${r.query}”`) : null] },
        { key: "page", label: "Page", render: (r) => r.page ? link(r.page, path(r.page), "url") : "—" },
        { key: "impressions", label: "Impr.", num: true },
        { key: "position", label: "Pos.", num: true },
        { key: "ctr", label: "CTR", render: (r) => (r.ctr !== undefined && r.ctr !== null ? pct(r.ctr) : "—") + (r.expected_ctr ? ` / ${pct(r.expected_ctr)}` : ""), sort: (r) => r.ctr },
      ], opps.slice(0, 300), st) : empty("No search opportunities yet. They need Search Console data;", "python -m aeo pull && python -m aeo opportunities")));
    const mons = state.site ? (DATA.monetize[state.site] ? { [state.site]: DATA.monetize[state.site] } : {}) : DATA.monetize;
    const items = bySite(DATA.monetize_items);
    out.push(section("Monetization", "Pages with demand but no affiliate links, ads or email capture; affiliate links without rel=sponsored or a disclosure.",
      Object.keys(mons).length ? h("div", { class: "cards" }, Object.entries(mons).map(([d, m]) => {
        const s = m.summary || {};
        return h("div", { class: "card" }, h("h3", null, siteName(d)), h("div", { class: "lines" },
          ["pages", "monetized", "affiliate_pages", "ad_pages", "no_disclosure"].filter((k) => s[k] !== undefined).map((k) => h("div", { class: "line" }, h("span", null, k.replace(/_/g, " ")), h("span", null, num(s[k]))))));
      })) : null,
      items.length ? table([
        { key: "impact", label: "Impact", num: true },
        { key: "issue", label: "Issue", render: (r) => badge(r.issue, "warn") },
        { key: "action", label: "Action", cls: "title-cell" },
        { key: "url", label: "Page", render: (r) => link(r.url, path(r.url), "url") },
      ], items.slice(0, 300), st, ["msort", "mdir"]) : empty("No monetization findings yet.", "python -m aeo monetize")));
    const comps = state.site ? (DATA.comparison[state.site] ? { [state.site]: DATA.comparison[state.site] } : {}) : DATA.comparison;
    if (Object.keys(comps).length) {
      out.push(section("Competitors in AI answers", "Who engines name next to you, and whether you have a page that earns the citation.",
        Object.entries(comps).map(([d, c]) => h("div", { style: "margin-bottom:12px" }, h("h3", { style: "margin-bottom:6px" }, siteName(d)), table([
          { key: "name", label: "Competitor" },
          { key: "named", label: "Named", num: true },
          { key: "absent", label: "We were absent", num: true },
          { key: "status", label: "Status", render: (r) => badge(r.status || "—", /NO PAGE/.test(r.status) ? "bad" : /NOT CITED/.test(r.status) ? "warn" : "good") },
          { key: "page", label: "Our page", render: (r) => r.page ? link(r.page, path(r.page), "url") : "—" },
          { key: "cited30", label: "Cited 30d", num: true },
        ], (c.competitors || []).slice(0, 15), { sort: "named", dir: -1 })))));
    }
    const ents = state.site ? (DATA.entity[state.site] ? { [state.site]: DATA.entity[state.site] } : {}) : DATA.entity;
    const conflicts = Object.entries(ents).flatMap(([d, e]) => (e.conflicts || []).map((c) => ({ ...c, site: d })));
    if (Object.keys(ents).length) {
      out.push(section("Entity consistency", "How your brand is described across your pages and profiles, against the canonical facts.",
        conflicts.length ? table([
          { key: "site", label: "Site", render: (r) => siteName(r.site) },
          { key: "surface", label: "Surface", render: (r) => link(r.surface, short(r.surface), "url") },
          { key: "field", label: "Field" },
          { key: "theirs", label: "Says", cls: "title-cell" },
          { key: "canonical", label: "Should say", cls: "title-cell" },
          { key: "owner", label: "Owner" },
        ], conflicts, { sort: "site", dir: 1 }) : empty("No conflicts found in the last entity audit.")));
    }
    return out;
  }

  function citationsView() {
    const st = state.targets;
    const q = st.q.toLowerCase();
    const rows = bySite(DATA.targets).filter((r) => !q || (r.url + " " + (r.title || "") + " " + (r.domain || "")).toLowerCase().includes(q));
    if (!DATA.targets.length) return [empty("No citation targets yet. The weekly hunt fills this from the pages AI engines cite;", "python -m aeo hunt")];
    return [h("div", { class: "toolbar" }, h("input", { type: "search", placeholder: "Search targets…", value: st.q, "aria-label": "Search targets", oninput: debounce((e) => { st.q = e.target.value; render(true); }) }), h("span", { class: "count" }, `${rows.length} targets`)),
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
        ], rows, st))];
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
        h("div", { class: "card-head" }, h("h3", null, s.name), h("span", { class: "meta" }, "checked " + c.updated)),
        h("div", { class: "lines" },
          h("div", { class: "line" }, h("span", null, "Pages in baseline"), h("span", null, num(c.pages))),
          h("div", { class: "line" }, h("span", null, "Sitemap URLs"), h("span", null, num(c.sitemap_urls))),
          h("div", { class: "line" }, h("span", null, "llms.txt"), h("span", null, c.llms_status === 200 ? `${num(c.llms_urls)} links · covers ${pct(c.llms_coverage)} of sitemap` : `missing (HTTP ${c.llms_status || "—"})`)),
          c.llms_dead ? h("div", { class: "line" }, h("span", null, "Dead llms.txt links"), h("span", null, num(c.llms_dead))) : null,
          h("div", { class: "line" }, h("span", null, "AI bots blocked"), h("span", null, (c.blocked_ai || []).join(", ") || "none"))),
        h("table", { style: "margin-top:10px" }, h("thead", null, h("tr", null, h("th", null, "Crawler"), h("th", { class: "num" }, "Fetches"), h("th", { class: "num" }, "Empty shell"), h("th", { class: "num" }, "Not 200"))),
          h("tbody", null, uas.map((u) => h("tr", null, h("td", null, u), h("td", { class: "num" }, num(c.user_agents[u])),
            h("td", { class: "num" }, (c.shells || {})[u] ? badge(String(c.shells[u]), "warn") : "0"), h("td", { class: "num" }, (c.errors || {})[u] ? badge(String(c.errors[u]), "bad") : "0"))))));
    }));
    return [robots, section("Crawler fetches", "Each page fetched as Googlebot and GPTBot daily; critical and most-cited pages as all six crawlers.", cards)];
  }

  function reportsView() {
    const out = [];
    const repo = DATA.repository;
    out.push(section("Posts by day", "Every post the engine wrote (\"Do next\" first). The same text goes to Slack, Discord or Telegram when configured.",
      DATA.reports.length ? h("div", { class: "reports" }, DATA.reports.map((r) => h("div", { class: "card" }, h("h3", null, r.date),
        h("ul", null, r.files.map((f) => h("li", null, f.url ? link(f.url, f.name) : f.name)))))) : empty("No reports yet.", "python -m aeo daily")));
    out.push(section("Master docs", "One AEO master doc per site: action tracker, alert log, changelog, entity audit, weekly results.",
      h("div", { class: "pill-list" }, DATA.sites.map((s) => s.master ? link(s.master, s.name, "badge b-info") : badge(s.name, "muted")))));
    const log = bySite(DATA.runlog || []).slice(0, 40);
    if (log.length) out.push(section("Run log", "Most recent module runs.", table([
      { key: "date", label: "Date" }, { key: "module", label: "Module" }, { key: "site", label: "Site" }, { key: "summary", label: "Summary", cls: "title-cell" },
    ], log, { sort: "date", dir: -1 })));
    if (repo) out.push(h("p", { class: "note" }, "Repository: ", link(`https://github.com/${repo}`, repo), " · ", link(`https://github.com/${repo}/actions`, "workflow runs")));
    return out;
  }

  function gscSection() {
    const gitems = bySite(DATA.gsc_items || []);
    const gsums = Object.entries(DATA.gsc || {}).filter(([d]) => !state.site || d === state.site);
    const tone = { ctr_opportunity: "warn", page1_opportunity: "info", cannibalization: "bad", declining_page: "bad", rising_query: "good" };
    const change = (a, b) => (b ? ` (${a >= b ? "+" : ""}${Math.round(((a - b) / b) * 100)}%)` : "");
    const cards = gsums.length ? h("div", { class: "cards" }, gsums.map(([d, g]) => {
      const s = g.summary || {};
      return h("div", { class: "card" }, h("h3", null, siteName(d)), h("div", { class: "lines" },
        h("div", { class: "line" }, h("span", null, "Window"), h("span", null, (g.window || []).join(" → "))),
        h("div", { class: "line" }, h("span", null, "Clicks"), h("span", null, num(s.clicks) + change(s.clicks, s.clicks_prior))),
        h("div", { class: "line" }, h("span", null, "Impressions"), h("span", null, num(s.impressions) + change(s.impressions, s.impressions_prior))),
        h("div", { class: "line" }, h("span", null, "Mode"), h("span", null, (g.mode || "") + (g.low_volume ? " · low volume" : "")))));
    })) : null;
    const rows = gitems.length ? table([
      { key: "est_clicks", label: "Est. clicks/28d", num: true },
      { key: "type", label: "Type", render: (r) => badge(r.type.replace(/_/g, " "), tone[r.type] || "muted") },
      { key: "action", label: "Action", cls: "title-cell", render: (r) => [h("div", null, r.action), r.draft ? h("div", { class: "note" }, `Draft title: ${r.draft.title} · ${r.draft.meta_description}`) : null] },
      { key: "query", label: "Query", render: (r) => (r.query ? `“${r.query}”` : "—") },
      { key: "evidence", label: "Evidence", cls: "title-cell" },
      { key: "page", label: "Page", render: (r) => (r.page ? link(r.page, path(r.page), "url") : "—") },
    ], gitems, state.gsc) : empty("No Search Console findings yet.", "python -m aeo pull && python -m aeo gsc");
    return section("Search Console analysis", "search-console-seo: CTR gaps, page-1 pushes, split queries, declining pages and rising queries. Every projection is est.", cards, rows);
  }

  function planView() {
    const out = [];
    const plans = Object.entries(DATA.plans || {}).filter(([d]) => !state.site || d === state.site);
    if (!plans.length) return [empty("No 90-day plan yet. It is built every Monday from the Search Console, indexation and link findings;", "python -m aeo plan")];
    const top = state.site
      ? plans.flatMap(([d, p]) => (p.phases || []).flatMap((ph) => (ph.items || []).map((x) => ({ ...x, site: d }))))
      : (DATA.plan_top || []);
    out.push(section(state.site ? "Highest-value work" : "Where the next week pays most",
      "Ranked by adjusted annual clicks per week of effort, the new-business-pitch-builder way. Estimates against a CTR curve after confidence haircuts, not a forecast.",
      table([
        { key: "score", label: "Score", num: true },
        { key: "site", label: "Site", render: (r) => siteName(r.site) },
        { key: "area", label: "Area", render: (r) => badge(r.area, "info") },
        { key: "title", label: "Work", cls: "title-cell", render: (r) => [h("div", null, r.title), r.evidence ? h("div", { class: "url" }, r.evidence) : null] },
        { key: "adjusted_monthly_clicks", label: "Clicks/mo (adj.)", num: true },
        { key: "raw_monthly_clicks", label: "Raw", num: true },
        { key: "confidence", label: "Conf.", render: (r) => pct(r.confidence), sort: (r) => r.confidence },
        { key: "effort_weeks", label: "Weeks", num: true },
        { key: "owner", label: "Owner" },
      ], top, state.plan)));
    for (const [d, p] of plans) {
      const hd = p.headline || {};
      const sub = `+${num(hd.adjusted_monthly_clicks)} organic clicks a month est. across ${num(hd.pages)} pages (non-overlapping; ${num(hd.site_wide_items)} site-wide items listed, not added)` +
        (p.headline_value ? ` · ≈ ${num(p.headline_value)} a month` : "");
      const phaseCards = h("div", { class: "cards" }, (p.phases || []).map((ph) => h("div", { class: "card" },
        h("h3", null, ph.title), h("p", { class: "note" }, ph.focus),
        h("ul", null, (ph.workstreams || []).map((w) => h("li", null, h("strong", null, w.workstream), h("div", { class: "url" }, "driver: " + w.driver)))),
        (ph.items || []).length ? h("div", { class: "lines" }, ph.items.slice(0, 6).map((x) => h("div", { class: "line" }, h("span", null, x.title), h("span", null, "+" + num(x.adjusted_monthly_clicks))))) : null)));
      const other = p.other || {};
      const streams = [["ai_visibility", "AI visibility (not valued in clicks)"], ["monetization", "Monetization (not valued in clicks)"], ["search_hygiene", "Search hygiene (not valued in clicks)"]]
        .filter(([k]) => (other[k] || []).length)
        .map(([k, label]) => h("div", { class: "card" }, h("h3", null, label), h("ul", null, other[k].map((a) => h("li", null, `#${a.id} ${a.owner}: ${a.action}`)))));
      out.push(section(`${siteName(d)}: 90-day plan`, sub, phaseCards, streams.length ? h("div", { class: "cards", style: "margin-top:12px" }, streams) : null));
    }
    const imp = bySite(DATA.impact_rows || []);
    out.push(section("Impact", "Before/after Search Console clicks for every change, against the rest of the site over the same windows. Correlation, not proof.",
      imp.length ? table([
        { key: "date", label: "Changed" },
        { key: "site", label: "Site", render: (r) => siteName(r.site) },
        { key: "type", label: "Change", render: (r) => badge(r.type, r.source === "fixer" ? "good" : "info") },
        { key: "url", label: "Page", render: (r) => link(r.url, path(r.url), "url") },
        { key: "status", label: "Status", cls: "title-cell" },
        { key: "clicks", label: "Clicks before → after", render: (r) => (r.before && r.after ? `${num(r.before.clicks)} → ${num(r.after.clicks)}` : "—"), sort: (r) => (r.after ? r.after.clicks : null) },
        { key: "click_gain", label: "Gain vs site trend", render: (r) => (r.click_gain === null || r.click_gain === undefined ? "—" : (r.click_gain >= 0 ? "+" : "") + num(r.click_gain)), sort: (r) => r.click_gain },
        { key: "lift", label: "Lift vs site", render: (r) => (r.lift === null || r.lift === undefined ? "—" : (r.lift >= 0 ? "+" : "") + Math.round(r.lift * 100) + "%"), sort: (r) => r.lift },
      ], imp, state.plan, ["isort", "idir"]) : empty("No changes tracked yet. The fixer's saves and the title or description edits the crawler sees are measured here.")));
    return out;
  }

  function indexationView() {
    const st = state.idx, out = [];
    const sites = Object.entries(DATA.indexation || {}).filter(([d]) => !state.site || d === state.site);
    if (!sites.length) out.push(empty("No Google index data yet. It comes from Search Console URL Inspection (API secret or the portfolio repository);", "python -m aeo pull && python -m aeo indexation"));
    const line = (k, v) => h("div", { class: "line" }, h("span", null, k), h("span", null, v));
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
      ], findings, st, ["fsort", "fdir"])));
    }
    const bsites = Object.entries(DATA.bing || {}).filter(([d]) => !state.site || d === state.site);
    if (bsites.length) {
      out.push(section("Bing index (feeds Copilot and ChatGPT search)", "Bing's own crawl and index counts. Far more indexed URLs than the sitemap lists means old, parameter or archive URLs compete for crawl and quality signals.",
        h("div", { class: "cards" }, bsites.map(([d, x]) => {
          const t = x.traffic || {}, ago = x.in_index_28d_ago;
          const errs = Object.entries(x.errors_by_type || {}).map(([k, v]) => `${k} ${v}`).join(", ");
          return h("div", { class: "card" }, h("h3", null, siteName(d)), h("div", { class: "lines" },
            line("In Bing's index", x.in_index == null ? "—" : num(x.in_index) + (ago != null ? ` (${x.in_index - ago >= 0 ? "+" : ""}${num(x.in_index - ago)} in 28d)` : "")),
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
      ], bf, st, ["bsort", "bdir"])));
    }
    const trows = Object.entries(DATA.triage || {}).filter(([d]) => !state.site || d === state.site)
      .flatMap(([d, x]) => (x.review || []).map((r) => ({ ...r, site: d })));
    if (trows.length) {
      out.push(section("URL triage: protect historical value", "Broken, suppressed or canonicalized URLs that earned clicks or impressions (Google + Bing). Provisional: review each one; never an automatic redirect, delete or noindex.", table([
        { key: "risk", label: "Risk", render: (r) => badge(r.risk, r.risk === "critical" ? "bad" : r.risk === "high" ? "warn" : "muted"), sort: (r) => ["critical", "high", "medium", "low"].indexOf(r.risk) },
        { key: "site", label: "Site", render: (r) => siteName(r.site) },
        { key: "url", label: "URL", render: (r) => link(r.url, path(r.url), "url") },
        { key: "class", label: "State" },
        { key: "status_source", label: "Status from" },
        { key: "clicks", label: "Clicks", num: true },
        { key: "impressions", label: "Impr.", num: true },
        { key: "reason", label: "Why", cls: "title-cell" },
      ], trows, st, ["tsort", "tdir"], null, 300)));
    }
    const conn = DATA.connections || {};
    const crow = Object.entries(conn.sites || {}).filter(([d]) => !state.site || d === state.site).flatMap(([d, v]) =>
      Object.entries(v).filter(([k]) => k !== "wordpress").map(([k, e]) => ({ site: d, kind: k, ...e })));
    if (crow.length) {
      out.push(section("Data sources and freshness", `Checked ${conn.checked || "—"}. Stale or missing sources are named in the standup; connect them with infra/setup_secrets.py --search.`, table([
        { key: "site", label: "Site", render: (r) => siteName(r.site) },
        { key: "kind", label: "Source" },
        { key: "status", label: "Status", render: (r) => badge(r.status, r.status === "ok" ? "good" : r.status === "stale" ? "warn" : "bad") },
        { key: "source", label: "From" },
        { key: "end", label: "Data to" },
        { key: "age_days", label: "Age (days)", num: true },
      ], crow, st, ["csort", "cdir"], null, 200)));
    }
    const q = st.q.toLowerCase();
    const buckets = ["technical", "stale", "discovered", "unknown", "crawled", "utility", "other"];
    const tone = { technical: "bad", stale: "warn", discovered: "warn", unknown: "warn", crawled: "info", utility: "muted" };
    const rows = bySite(DATA.index_pages || []).filter((r) => (!st.bucket || r.bucket === st.bucket) &&
      (!q || (r.url + " " + (r.title || "") + " " + (r.reason || "")).toLowerCase().includes(q)));
    const toolbar = h("div", { class: "toolbar" },
      h("input", { type: "search", placeholder: "Search pages…", value: st.q, "aria-label": "Search index pages", oninput: debounce((e) => { st.q = e.target.value; render(true); }) }),
      h("select", { "aria-label": "Index state", onchange: (e) => { st.bucket = e.target.value; render(); } },
        h("option", { value: "" }, "All states"), buckets.map((b) => h("option", { value: b, selected: st.bucket === b }, b))),
      h("span", { class: "count" }, rows.length > 600 ? `showing 600 of ${rows.length} pages (sorted; filter to see the rest)` : `${rows.length} pages`));
    if (sites.length) out.push(section("Pages out of the index", "Why each page is out and what moves it in.", toolbar,
      rows.length ? table([
        { key: "bucket", label: "State", render: (r) => badge(r.bucket, tone[r.bucket] || "muted"), sort: (r) => buckets.indexOf(r.bucket) },
        { key: "url", label: "Page", render: (r) => link(r.url, path(r.url), "url") },
        { key: "reason", label: "Why", cls: "title-cell" },
        { key: "action", label: "Do", cls: "title-cell" },
        { key: "words", label: "Words", num: true },
        { key: "score", label: "AEO", num: true },
        { key: "inlinks", label: "Inlinks", num: true },
        { key: "last_crawl", label: "Last crawl" },
      ], rows, st, null, null, 600) : empty("No pages match.")));
    return out;
  }

  /* ---------------- routing ---------------- */
  const VIEWS = { overview, plan: planView, actions: actionsView, indexation: indexationView, pages: pagesView, answers: answersView, opportunities: opportunitiesView, citations: citationsView, crawlers: crawlersView, reports: reportsView };
  function debounce(fn, ms) { let t; return (e) => { clearTimeout(t); t = setTimeout(() => fn(e), ms || 180); }; }

  function render(keepFocus) {
    if (!DATA) return;
    const active = document.activeElement;
    const restore = keepFocus && active && active.tagName === "INPUT" ? { label: active.getAttribute("aria-label"), pos: active.selectionStart } : null;
    const view = VIEWS[state.view] ? state.view : "overview";
    document.querySelectorAll(".tabs a").forEach((a) => { if (a.dataset.view === view) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current"); });
    let content;
    try { content = VIEWS[view](); } catch (err) { content = empty("This view could not be drawn: " + err.message); console.error(err); }
    main.replaceChildren(...[].concat(content).flat().filter(Boolean));
    if (restore) {
      const el = main.querySelector(`input[aria-label="${restore.label}"]`);
      if (el) { el.focus(); try { el.setSelectionRange(restore.pos, restore.pos); } catch (e) { /* ignore */ } }
    }
  }
  function route() {
    const m = location.hash.match(/^#\/([a-z]+)/);
    state.view = m ? m[1] : "overview";
    render();
    if (!panel.hidden) closePanel();
  }

  /* ---------------- theme ---------------- */
  function applyTheme(t) { if (t) document.documentElement.setAttribute("data-theme", t); else document.documentElement.removeAttribute("data-theme"); }
  try { applyTheme(localStorage.getItem("aeo-theme")); } catch (e) { /* storage blocked */ }
  document.getElementById("theme").addEventListener("click", () => {
    const cur = document.documentElement.getAttribute("data-theme") || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
    const next = cur === "dark" ? "light" : "dark";
    applyTheme(next);
    try { localStorage.setItem("aeo-theme", next); } catch (e) { /* storage blocked */ }
  });

  /* ---------------- boot ---------------- */
  const siteSel = document.getElementById("site-filter");
  siteSel.addEventListener("change", () => {
    state.site = siteSel.value;
    try { localStorage.setItem("aeo-site", state.site); } catch (e) { /* ignore */ }
    render();
  });
  window.addEventListener("hashchange", route);

  fetch("data.json", { cache: "no-store" }).then((r) => { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); }).then((d) => {
    DATA = d;
    for (const k of ["sites", "pages", "actions", "queue", "alerts", "opportunities", "monetize_items", "targets", "reports", "runlog", "gsc_items", "index_pages", "plan_top", "impact_rows"]) DATA[k] = DATA[k] || [];
    for (const k of ["answers", "monetize", "comparison", "entity", "portfolio", "gsc", "indexation", "plans", "impact", "bing", "triage", "connections"]) DATA[k] = DATA[k] || {};
    DATA.sites.forEach((s) => { s.answers7 = s.answers7 || {}; s.search = s.search || {}; siteSel.appendChild(h("option", { value: s.domain }, s.name)); });
    try { const saved = localStorage.getItem("aeo-site"); if (saved && DATA.sites.some((s) => s.domain === saved)) { state.site = saved; siteSel.value = saved; } } catch (e) { /* ignore */ }
    const lr = DATA.last_run;
    document.getElementById("updated").textContent = `Data as of ${DATA.today}` + (lr && lr.finished ? ` · last run ${String(lr.finished).replace("T", " ").replace("Z", " UTC")}` : "") + (DATA.timezone ? ` · ${DATA.timezone}` : "");
    route();
  }).catch((err) => {
    main.replaceChildren(empty("Could not load data.json (" + err.message + "). Build it with", "python -m aeo site"));
    document.getElementById("updated").textContent = "No data";
  });
})();
