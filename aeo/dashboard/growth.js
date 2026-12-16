/* Growth OS views. Data is text, never markup. Backend order is authoritative. */
window.growthOS = function ({h, sv, state, data, api, remote, render, runNow, decide, pauseButton, actionButtons,
    num, fmtDay, badge, siteName, siteRow, inbox, inboxList, failureBanner, pendingMap, link, available,
    operations, need, lazyNote, openPanel, closePanel, announce, deltaChip, editText}) {
  const groups = [
    ["command","Command Center","home",["today","google"]],
    ["websites","Websites","globe",["website","site","pages","quality","indexation","crawlers"]],
    ["growth","Growth Engine","trend",["actions","opportunities","plan","intel","ai","answers","citations","brand","monetization","bloat"]],
    ["review","Decisions","inbox",["decisions","refresh","vault"]],
    ["results","Autopilot & Results","pulse",["outcomes","autopilot","reports","settings"]]
  ];
  const parent = v => (groups.find(([k,,,a])=>v===k || a.includes(v)) || groups[0])[0];
  const a = (url,t,cls) => h("a",{href:"#/"+url,class:cls},t);
  const btn = (t,fn,primary=false) => h("button",{type:"button",class:"btn small"+(primary?" primary":""),onclick:fn},t);
  const note = (...x) => h("p",{class:"note"},...x);
  const row = (...x) => h("div",{class:"os-row"},x);
  const box = (title,action,...body) => h("section",{class:"card os-box"},row(h("h2",null,title),action),body);
  const detail = (title,...body) => h("details",{class:"os-entry"},h("summary",null,title),body);
  const path = (d,tab="overview") => "website/"+encodeURIComponent(d)+"?tab="+tab;
  const sum = (xs,key) => xs.length && xs.every(x=>Number.isFinite(key(x))) ? xs.reduce((v,x)=>v+key(x),0) : null;
  const domains = () => data().sites.filter(s=>!state.site || s.domain===state.site);
  const rate = i => i?.total && Number.isFinite(i.indexed) ? num(i.indexed*100/i.total)+"%" : "—";
  const issue = s => s.index?.rate != null && s.index.rate < .5;
  let previous, ordered, byId, byDomain;
  function rows(d) {
    if (previous!==data().actions) {
      previous=data().actions;
      ordered=previous.filter(r=>r.status!=="done" && !r.held && !r.grouped_into && r.executor!=="info" &&
        !["MONITOR","BLOCKED_DEPENDENCY"].includes(r.execution)).sort((x,y)=>(x.rank??Infinity)-(y.rank??Infinity));
      byId=new Map(previous.filter(r=>r.status!=="done").map(r=>[r.id,r]));
      byDomain=new Map();
      for (const r of ordered) {
        if (!byDomain.has(r.site)) byDomain.set(r.site,[]);
        byDomain.get(r.site).push(r);
      }
    }
    const pm=pendingMap();
    return (d ? byDomain.get(d)||[] : ordered).filter(r=>!pm.has("action|"+r.id));
  }
  // the newest snapshots whose URL inventory is within 5% of the last one: across a changed inventory neither the share
  // nor the count says whether pages were gained or lost
  function comparable(s) {
    const points=(s.index_history||[]).filter(p=>Number.isFinite(p[1])&&p[2]>0), last=points.at(-1);
    let from=points.length;
    while (from && Math.abs(points[from-1][2]-last[2])<=last[2]*.05) from--;
    return points.slice(from);
  }
  const indexChange = s => { const p=comparable(s); return p.length>1 ? p.at(-1)[1]-p[0][1] : null; };
  function spark(s) {
    const points=comparable(s), d=indexChange(s);
    if (d==null) return h("span",{title:"No earlier snapshot with a similar URL inventory to compare with"},"—");
    const ys=points.map(p=>p[1]), min=Math.min(...ys), range=Math.max(...ys)-min;
    const label=points[0][1]+" → "+points.at(-1)[1]+" indexed URLs, "+points[0][0]+" to "+points.at(-1)[0]+", inventory "+points[0][2]+" → "+points.at(-1)[2];
    return h("span",{title:label},(d>0?"+":"")+num(d)+" since "+fmtDay(points[0][0])+" ",sv("svg",{width:78,height:22,viewBox:"0 0 78 22",role:"img","aria-label":label},
      sv("polyline",{fill:"none",stroke:"currentColor","stroke-width":2,points:ys.map((y,i)=>[2+74*i/(ys.length-1),range?19-16*(y-min)/range:11].join(",")).join(" ")})));
  }
  function metrics(ss) {
    const one=ss.length===1 ? ss[0] : null, p=data().portfolio;
    const stat=(label,value,extra)=>h("div",null,h("span",null,label),h("strong",null,value),note(extra));
    const traffic=(key,label)=>{
      const windows=ss.map(s=>s.search?.[key]).filter(x=>x!=null);
      const field=key==="ai"?"sessions":"clicks";
      const aligned = new Set(windows.map(w=>w.end)).size===1;
      const x=(one?one.search?.[key]:p[key])||{}, v=aligned?sum(windows,w=>w[field]):null;
      if (!aligned && windows.length) return stat(label,"—","Different source dates");
      return stat(label,num(v),[v!=null && x.prior!=null ? deltaChip(v,x.prior):null,
        x.end ? " to "+fmtDay(x.end)+(!one && x.sites && x.sites<ss.length?" · "+x.sites+" sites":"") : "No window"]);
    };
    const ix=one?one.index:{indexed:p.indexed,total:p.index_total};
    const money=ss.filter(s=>s.metrics?.revenue!=null);
    const periods=new Set(money.map(s=>JSON.stringify([s.metrics.currency,s.metrics.period])));
    return h("div",{class:"os-stats"},traffic("google","Google clicks"),traffic("bing","Bing clicks"),
      stat("Indexed",rate(ix),num(ix?.indexed)+" of "+num(ix?.total)+" URLs"),traffic("ai","AI sessions"),
      stat("Organic revenue",periods.size===1?num(sum(money,s=>s.metrics.revenue))+" "+money[0].metrics.currency:"—",
        periods.size>1?"See site currencies / dates":money.length+" of "+ss.length+" reporting"),
      stat("Verified fixes",num(sum(ss,s=>s.metrics?.verified)),"Live checks · 28 days"));
  }
  const run = (command,label,desc,record) => btn(label,()=>runNow({command,label,desc,record}),true);
  function work(r) {
    return detail([badge(r.priority || "Review",r.critical?"bad":"info")," ",siteName(r.site)," · ",r.action],
      note(r.evidence||r.basis||"No evidence recorded"),
      row(note(r.executor==="owner"?"Owner":r.execution==="AUTO_EXECUTE"?"Policy execution":"Research", " · ",r.risk||"unknown"," risk",
        r.value!=null?" · "+(r.critical?"at risk ":"estimate ")+num(r.value)+" "+r.unit:""),a("growth/"+r.id+"?site="+encodeURIComponent(r.site),"Inspect mission")));
  }
  function command() {
    const ss=domains(), urgent=ss.filter(issue).sort((a,b)=>a.index.rate-b.index.rate);
    const todo=rows(state.site).slice(0,3), decisions=inbox(state.site,true,0).filter(i=>i.group==="decision"&&!i.sent);
    return [failureBanner(),urgent.length?h("section",{class:"os-alert"},row(h("strong",null,urgent.length+(urgent.length===1?" site":" sites")+" below 50% indexed"),a("websites?site=","All websites →")),
      h("div",{class:"os-links"},urgent.slice(0,3).map(s=>a(path(s.domain,"recovery"),s.name+" · "+s.index.indexed+"/"+s.index.total)))):null,
      metrics(ss),
      h("div",{class:"os-columns"},box("Next missions",a("growth","All missions →"),todo.length?todo.map(work):note("No eligible work in this snapshot.")),
        box("Owner decisions",a("review",decisions.length+" waiting →"),inboxList(decisions.slice(0,2)))),
      row(note("Observed 28-day traffic vs prior period. Source dates differ. Missing values appear as —."),a("results","Check outcomes →"))];
  }
  let sort=3, dir=1;
  function matrix() {
    const columns=[
      ["Website",s=>s.name,s=>a(path(s.domain),s.name)],["Google",s=>s.search.google?.clicks],["Bing",s=>s.search.bing?.clicks],
      ["Index",s=>s.index?.rate,s=>rate(s.index)],["Indexed URLs, change",indexChange,spark],
      ["AI sessions",s=>s.search.ai?.sessions],["Citations",s=>s.metrics?.citations,s=>s.metrics?.citations==null?"Unmeasured":num(s.metrics.citations)],
      ["Revenue",s=>s.metrics?.revenue==null?null:s.metrics.currency+" "+num(s.metrics.revenue),s=>s.metrics?.revenue==null?"—":num(s.metrics.revenue)+" "+s.metrics.currency],
      ["Blockers",s=>rows(s.domain).filter(r=>r.critical).length+(issue(s)?1:0)],
      ["Auto verified",s=>s.metrics?.autonomous],["Next action",s=>rows(s.domain)[0]?.rank,s=>a(path(s.domain,issue(s)?"recovery":"opportunities"),issue(s)?"Recovery":rows(s.domain)[0]?"Review":"Overview")]];
    const selected=columns[sort][1], ss=domains().sort((x,y)=>{
      const u=selected(x),v=selected(y);
      return u==null||v==null?Number(u==null)-Number(v==null):dir*(typeof u==="string"?u.localeCompare(v,undefined,{numeric:true}):u-v);
    });
    return box("Portfolio",a("results","Execution history →"),note("28-day clicks and verified autonomous closures. Index change: indexed URLs gained or lost since the oldest snapshot with a similar inventory (within 5%), — without one."),
      h("div",{class:"os-scroll",tabindex:0,role:"region","aria-label":"Portfolio metrics"},
        h("table",{class:"os-table"},h("thead",null,h("tr",null,columns.map(([label],i)=>h("th",{scope:"col","aria-sort":sort===i?(dir===1?"ascending":"descending"):null},
          btn(label+(sort===i?(dir===1?" ↑":" ↓"):""),()=>{dir=sort===i?-dir:1;sort=i;render();document.querySelector(".os-table th[aria-sort] button")?.focus();}))))),
        h("tbody",null,ss.map(s=>h("tr",null,columns.map(([label,get,draw],i)=>h(i?"td":"th",{"data-label":label,scope:i?null:"row"},draw?draw(s):num(get(s))))))))));
  }
  const cache=new Map();
  function privateData(s,draw) {
    const key=s.domain, ref=cache.get(key);
    if (!ref) {
      cache.set(key,{loading:true});
      api("/api/detail?file=growth-"+encodeURIComponent(key)+".json").then(doc=>{
        if (doc.generated!==data().generated) throw Error("Build changed. Reload the page.");
        cache.set(key,{doc});
      }).catch(e=>cache.set(key,{error:e.message})).finally(()=>{if(state.site===key || key==="batch" && ["results","website"].includes(state.view))render();});
    }
    if (!ref || ref.loading) return note("Loading protected evidence…");
    if (ref.error) return box("Protected evidence",btn("Retry",()=>{cache.delete(key);render();}),note(ref.error),a("settings/remote","Access settings"));
    return draw(ref.doc);
  }
  const pages=new Map();
  function paged(key,items,draw) {
    const page=Math.min(pages.get(key)||0,Math.max(0,Math.ceil(items.length/15)-1));
    const jump=n=>{pages.set(key,n);render();document.getElementById("main").focus();};
    return [items.slice(page*15,page*15+15).map(draw),items.length>15?row(page?btn("Previous",()=>jump(page-1)):null,
      note(page*15+1+"–"+Math.min(items.length,page*15+15)+" of "+items.length),
      (page+1)*15<items.length?btn("Next",()=>jump(page+1)):null):null];
  }
  function recovery(s) {
    return [row(h("h2",null,"Index recovery"),run("recovery","Check priority URLs","Recheck up to six due URLs. HTTP evidence only, no redirects or edits")),
      note("Index report ",s.metrics?.index_date||"unavailable"," · ",num(s.index?.indexed)," of ",num(s.index?.total)," indexed"),
      privateData(s,doc=>{
        const c=doc.recovery;
        if(!c) return note("No recovery cohort available. ",a("indexation","Inspect indexation"));
        return box("Valuable URLs",badge(c.counts.cohort+" in cohort","info"),note(c.rank_basis),
          paged(s.domain,c.rows,r=>detail(r.url,note(r.observed.join(" · ")),note("Hypothesis · ",r.hypotheses.join(" · ")||"Cause not established"),
            h("strong",null,r.mission.change),note(r.proposal?.why||r.proposal?.basis),note("Google clicks (16 months) ",num(r.value.gsc_clicks_16m)," · Bing ",num(r.value.bing_clicks)," · inbound links ",num(r.value.inbound_links)),
            note("ACE commercial status · ",r.value.commercial==null?"unknown":r.value.commercial?"protected":"not marked"," · Content owner · ",r.owner||"unconfirmed"),
            note("HTTP before → after · ",num(r.mission.verification?.before)," → ",num(r.mission.verification?.http)," · next check due ",r.mission.next_attempt),
            note("URL Inspection · ",r.diagnosis.inspected||"unavailable"," · ",r.diagnosis.verdict||"no verdict"," · eligible from ",r.inspection_due||"not scheduled"," (subject to quota and sibling claims)"),link(r.url,"View page"))));
      })];
  }
  function missions() {
    if (!need("more")) return lazyNote("more");
    rows(state.site);
    const direct=state.view==="growth" && state.param;
    const items=(data().missions||[]).filter(m=>(!state.site||m.site===state.site) && (!direct || String(m.action_id)===direct));

    return box("Growth missions",run("execute","Prepare evidence","Run the registered research and validation handlers"),
      note("Blockers first, then priority, index evidence and estimated value. Handler cost only breaks ties, and different units are never compared."),
      direct?a("growth","All missions →"):null,
      items.length?paged("missions"+state.site+direct,items,m=>{const el=detail([badge(m.priority||"Review","info")," ",siteName(m.site)," · ",m.change],
        note(m.diagnosis," · ",m.evidence," · last seen ",m.freshness||"unknown"),note(m.execution," · ",m.state," · ",m.risk," risk · ",m.confidence," confidence"),
        note(m.critical?"At risk ":"Expected ",num(m.critical?m.at_risk:m.expected_benefit)," ",m.unit||""," · last handler cost (s/row) ",num(m.cost_seconds),m.cost_basis?" · "+m.cost_basis:""),
        note("Validation · ",m.validation," · measurement 28 days before and after"),note("Rollback · ",m.rollback),
        note("Dependencies · ",m.dependencies.join(", ")||"none",m.hold?" · "+m.hold:""),
        m.urls.length?detail(m.urls.length+" referenced URLs",m.urls.map(u=>note(u))):note("No specific URL recorded"),note(m.operation_id),byId.has(m.action_id)&&m.executor==="owner"?actionButtons(byId.get(m.action_id)):null);el.open=!!direct;return el;}):note("No open missions."));
  }
  function changes(s) {
    if (!need("more")) return lazyNote("more");
    const edits=data().content_edits.filter(e=>e.site===s.domain);
    const outcomes=data().impact_rows.filter(e=>e.site===s.domain);
    return [box("Reversible content edits",null,edits.length?paged("edits"+s.domain,edits,e=>detail(e.url+" · "+e.result,
      note(e.date," · ",e.detail),e.edits?.map(x=>[note(editText(x)),x.type==="claim_removed"?[note("Paragraph before · ",x.paragraph_before||"not recorded"),
        note("Paragraph after · ",x.paragraph_removed?"removed":x.paragraph_after||"not recorded")]:null]),
      e.undo?run("revert-content","Restore backup","Restore "+e.id+" from "+e.backup+" for "+e.url+" after checking the live copy",e.id):note(e.undone?"Rolled back":"No eligible rollback"))):note("No recent Tier A edits.")),
      box("Interventions",a("outcomes","Verification →"),outcomes.length?paged("history"+s.domain,outcomes,r=>detail(r.type+" · "+r.url,note(r.date," · ",r.status),note(r.from||"—"," → ",r.to||"—"))):note("No intervention records."))];
  }
  function evidence(s) {
    const o=data().outcomes?.sites?.[s.domain]||{}, m=s.metrics||{};
    const hist=s.index_history||[], last=hist.at(-1), prior=hist.at(-2);
    return [box("Observed results",a("outcomes","All windows →"),
      note("Index snapshots · ",prior?prior.join(" / "):"—"," → ",last?last.join(" / "):"—"," (date / indexed / inventory)"),
      note("28 days · ",num(m.verified)," verified live of ",num(m.writes)," writes · ",num(m.autonomous)," verified autonomous closures"),
      ...Object.values(o.measurement_coverage||{}).map(r=>note(r.source," / ",r.unit,": ",
        r.status==="available"?num(r.value):r.status,
        r.inventory!=null?" ("+num(r.inventory)+" in sitemap inventory)":"",
        r.end?" / "+(r.start&&r.start!==r.end?r.start+" to ":"")+r.end:"",
        r.checked?" / checked "+r.checked:"",
        r.comparison_28d?" / 28-day comparison "+r.comparison_28d:"")),
      note("Closure attribution · ",o.closures_28d?.attribution_label||"unavailable"),
      note("Organic key events · ",num(m.events)," · ",m.period?.end||"no period"," · Bing AI citations · ",num(m.citations)," · ",m.citation_period?.end||"no period"),
      note("Interventions measured · ",num(o.measured?.measured)," · awaiting window · ",num(o.measured?.measuring)),
      Object.entries(o.failures||{}).map(([k,v])=>note(k," · failed ",num(v?.failed)," · rolled back ",num(v?.rolled_back)))),
      privateData(s,doc=>box("Matched comparisons",null,
        detail("Observed index transitions · 28 days",note(num(doc.movement?.gains)," gains · ",num(doc.movement?.losses)," losses · ",num(doc.movement?.compared)," comparable URLs"),
        (doc.movement?.changes||[]).map(x=>note(x.url," · ",x.before," → ",x.after," · ",x.inspected))),
        note("28 days before and after. Separate from observed changes. Unknown sibling edits prevent attribution."),
        doc.works?Object.entries(doc.works).map(([kind,w])=>detail(kind+" · "+w.verdict,note(w.why),["clicks","bing_clicks","ai_referrals","ai_citations"].map(k=>{
          const x=w[k];
          return note(k," · ",x?.ci95_pct&&["helps","hurts","no effect"].includes(w.verdict)&&w.primary===k?
            num(x.effect_pct*100)+"% (95% interval "+x.ci95_pct.map(v=>num(v*100)+"%").join(" to ")+")":"unjudged"," · n ",num(x?.n));
        }))):note("No matched estimates in this build.")))];
  }
  function limits(scope) {
    if (!remote.write) return note("Request budgets and exclusions require Access. ",a("settings/remote","Connect remote control"));
    return privateData({domain:"batch"},doc=>{
      const rule=doc.policy?.[scope]||{}, cap=h("input",{type:"number",min:0,max:1000,value:rule.limit??"",placeholder:"Inherit limits","aria-label":"Daily WP requests"});
      const paths=h("textarea",{"aria-label":"Excluded path prefixes",placeholder:"One path prefix per line",rows:3});
      paths.value=(rule.exclude||[]).join("\n");
      const plans=domains().filter(s=>!s.paused).flatMap(s=>doc.plans[s.domain]||[]);
      return [detail("Preview safe batch · "+plans.length+" candidates",note("Live checks and policy may reduce this list. Sources are suggestions."),plans.map(p=>detail(p.url,note(p.change),p.sources?.map(u=>note(u))))),detail("Request limits and exclusions",note("Daily UTC cap on WordPress requests that change data. Portfolio and site rules both apply. Empty removes this cap. Restores are exempt. Paths are committed publicly."),
        h("label",null,"Requests per day",cap),h("label",null,"Exclude paths",paths),btn("Review limits",()=>{
          if (!cap.checkValidity()) return cap.reportValidity();
          const v={limit:cap.value===""?null:Number(cap.value),exclude:paths.value.split("\n").map(v=>v.trim()).filter(Boolean)};
          decide({kind:"policy",target:scope,decision:"set",title:"Apply limits to "+scope,what:JSON.stringify(v),fixed:JSON.stringify(v)});
        }))];
    });
  }
  function controls(s) {
    const paused=data().portfolio_paused, action=paused?"resume":"pause";
    return box("Execution policy",a("settings","Advanced settings →"),row(
      s?(paused?note("Portfolio paused"):pauseButton(s)):remote.write?btn((paused?"Resume":"Pause")+" portfolio",()=>decide({
        kind:"portfolio",target:"*",decision:action,title:action+" portfolio",what:"Scope · "+data().sites.map(x=>x.domain).join(", ")})):null,
      !paused&&!s?.paused?run("safe","Run safe batch","Apply enabled internal link and meta trim fixes after policy checks"):null,
      a("autopilot","Runs & schedule")),limits(s?.domain||"*"));
  }
  function website() {
    const s=siteRow(state.param);
    if (!s) return a("websites","Choose website");
    const tab=state.tab||"overview";
    const tabs={overview:"Overview",recovery:"Recovery",opportunities:"Opportunities",changes:"Changes",results:"Results"};
    return [row(h("h2",null,s.name),a("websites?site=","All websites")),h("nav",{class:"os-links","aria-label":"Site workspace"},
      Object.entries(tabs).map(([id,t])=>a(path(s.domain,id),t,id===tab?"active":""))),
      tab==="recovery"?recovery(s):tab==="opportunities"?missions():tab==="changes"?changes(s):tab==="results"?need("more")?evidence(s):lazyNote("more"):
      [metrics([s]),controls(s),box("Next actions",a("site/"+s.domain,"Full site report →"),rows(s.domain).slice(0,3).map(work))]];
  }
  function review() {
    const xs=inbox(state.site,true,0).filter(i=>!i.sent);
    return [box("Awaiting authorization",a("decisions","Decision history →"),inboxList(xs.filter(i=>i.group==="decision"))),
      box("Access and data gaps",a("settings","Connections →"),inboxList(xs.filter(i=>i.group==="setup"),"No setup requests."))];
  }
  function results() {
    const ss=domains();
    return [controls(siteRow(state.site)),operations(),metrics(ss),box("Measurement",a("outcomes","Verification & failures →"),
      note("Observed traffic is descriptive. Select a website for matched estimates and confidence intervals. Execution expense and owner time saved are unavailable without cost and time records."),
      ss.map(s=>row(a(path(s.domain,"results"),s.name),note(num(s.metrics?.autonomous)," autonomous closures · ",num(s.metrics?.events)," organic key events · ",num(s.metrics?.citations)," citations"))))];
  }
  function contextual(view,titles) {
    const group=groups.find(g=>g[0]===parent(view));
    const links=group[3].filter(v=>available(v)&&v!=="site"&&v!=="website"&&v!==view);
    return h("details",{class:"os-more"},h("summary",null,"More in "+group[1]),h("div",{class:"os-links"},links.map(v=>a(v,titles[v]))));
  }
  return {groups,parent,contextual,views:{command,websites:matrix,growth:missions,website,review,results}};
};
