"""AI answer engines: ask a buyer question with live web search on, record the answer and the
pages it cites. This is the engine's own AI-answer tracker (no Promptwatch subscription needed).

Each engine runs only when its key is set:
  chatgpt     OPENAI_API_KEY      Responses API + web_search tool
  perplexity  PERPLEXITY_API_KEY  Agent API (effort "fast"), falling back to the Sonar endpoint
  gemini      GEMINI_API_KEY      generateContent + google_search grounding
  claude      ANTHROPIC_API_KEY   Messages API + web search (see aeo/llm.py)

API shapes verified against the providers' documentation on 2026-11-28.
"""
from __future__ import annotations

import os
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone

import requests

from .config import Engine
from .http import BROWSER

TIMEOUT = 120


@dataclass
class Answer:
    site: str
    engine: str
    model: str
    qid: str
    question: str
    monitor: str
    created: str
    text: str = ""
    citations: list[dict] = field(default_factory=list)   # pages the answer cites [{url, title}]
    sources: list[dict] = field(default_factory=list)     # pages retrieved (may be uncited)
    error: str = ""
    ms: int = 0

    def to_dict(self) -> dict:
        return asdict(self)


def _post(url: str, headers: dict, body: dict) -> dict:
    r = requests.post(url, headers={"Content-Type": "application/json", **headers}, json=body, timeout=TIMEOUT)
    if r.status_code >= 400:
        raise RuntimeError(f"HTTP {r.status_code}: {r.text[:300]}")
    return r.json()


def _message_parts(output: list) -> tuple[str, list[dict]]:
    """Text and url_citation annotations from Responses-style `output` arrays (OpenAI, Perplexity Agent)."""
    text, cites = [], []
    for item in output or []:
        if item.get("type") != "message":
            continue
        for c in item.get("content", []) or []:
            if c.get("type") in ("output_text", "text"):
                text.append(c.get("text", ""))
                for a in c.get("annotations", []) or []:
                    if a.get("type") == "url_citation" and a.get("url"):
                        cites.append({"url": a["url"], "title": a.get("title", "")})
    return "".join(text).strip(), cites


def ask_openai(question: str, model: str) -> dict:
    data = _post("https://api.openai.com/v1/responses",
                 {"Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}"},
                 {"model": model, "input": question, "tools": [{"type": "web_search"}],
                  "tool_choice": "auto", "include": ["web_search_call.action.sources"]})
    text, cites = _message_parts(data.get("output", []))
    sources = []
    for item in data.get("output", []) or []:
        if item.get("type") == "web_search_call":
            for s in ((item.get("action") or {}).get("sources") or []):
                if s.get("url"):
                    sources.append({"url": s["url"], "title": s.get("title", "")})
    return {"text": text, "citations": cites, "sources": sources}


def ask_perplexity(question: str, model: str) -> dict:
    key = os.environ["PERPLEXITY_API_KEY"]
    auth = {"Authorization": f"Bearer {key}"}
    try:
        body = {"input": question, "tools": [{"type": "web_search"}]}
        if model in ("", "fast", "agent"):
            body["effort"] = "fast"
        else:
            body["model"] = model if "/" in model else f"perplexity/{model}"
        data = _post("https://api.perplexity.ai/v1/agent", auth, body)
        text, cites = _message_parts(data.get("output", []))
        results = []
        for item in data.get("output", []) or []:
            if item.get("type") == "search_results":
                results += [{"url": r["url"], "title": r.get("title", ""), "id": r.get("id")} for r in item.get("results", []) if r.get("url")]
        if not cites:  # inline [n] markers map to search result ids
            import re
            used = {int(n) for n in re.findall(r"\[(\d{1,2})\]", text)}
            cites = [{"url": r["url"], "title": r["title"]} for r in results if r.get("id") in used] or \
                    [{"url": r["url"], "title": r["title"]} for i, r in enumerate(results, 1) if i in used]
        return {"text": text, "citations": cites, "sources": [{"url": r["url"], "title": r["title"]} for r in results]}
    except RuntimeError as exc:
        if "HTTP 4" not in str(exc):
            raise
    # Legacy Sonar endpoint (still served while Perplexity converts requests to the Agent API)
    data = _post("https://api.perplexity.ai/chat/completions", auth,
                 {"model": "sonar", "messages": [{"role": "user", "content": question}]})
    text = ((data.get("choices") or [{}])[0].get("message") or {}).get("content", "")
    results = [{"url": r["url"], "title": r.get("title", "")} for r in data.get("search_results", []) or [] if r.get("url")]
    if not results:
        results = [{"url": u, "title": ""} for u in data.get("citations", []) or [] if isinstance(u, str)]
    return {"text": text, "citations": results, "sources": results}


_redirects: dict[str, str] = {}


def _resolve(uri: str) -> str:
    """Gemini grounding URIs are vertexaisearch redirects: follow them to the real page."""
    if "vertexaisearch.cloud.google.com" not in uri:
        return uri
    if uri in _redirects:
        return _redirects[uri]
    final = uri
    try:
        r = requests.get(uri, allow_redirects=False, timeout=15, headers={"User-Agent": BROWSER})
        final = r.headers.get("location") or uri
    except requests.RequestException:
        pass
    _redirects[uri] = final
    return final


def ask_gemini(question: str, model: str) -> dict:
    key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY", "")
    data = _post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                 {"x-goog-api-key": key},
                 {"contents": [{"parts": [{"text": question}]}], "tools": [{"google_search": {}}]})
    cand = (data.get("candidates") or [{}])[0]
    text = "".join(p.get("text", "") for p in (cand.get("content") or {}).get("parts", []) if not p.get("thought")).strip()
    meta = cand.get("groundingMetadata") or {}
    chunks = meta.get("groundingChunks") or []
    cited_idx = {i for s in meta.get("groundingSupports") or [] for i in s.get("groundingChunkIndices") or []}
    all_sources, cites = [], []
    for i, ch in enumerate(chunks):
        web = ch.get("web") or {}
        if not web.get("uri"):
            continue
        row = {"url": _resolve(web["uri"]), "title": web.get("title", "")}
        all_sources.append(row)
        if not cited_idx or i in cited_idx:
            cites.append(row)
    return {"text": text, "citations": cites, "sources": all_sources}


def ask(engine: Engine, question: str, site: str = "", qid: str = "", monitor: str = "") -> Answer:
    started = time.monotonic()
    ans = Answer(site=site, engine=engine.name, model=engine.model, qid=qid, question=question, monitor=monitor,
                 created=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    try:
        if engine.provider == "openai":
            out = ask_openai(question, engine.model)
        elif engine.provider == "perplexity":
            out = ask_perplexity(question, engine.model)
        elif engine.provider == "gemini":
            out = ask_gemini(question, engine.model)
        elif engine.provider == "anthropic":
            from .llm import ask_with_search
            out = ask_with_search(question, engine.model)
        else:
            raise ValueError(f"unknown provider {engine.provider}")
        ans.text, ans.citations, ans.sources = out["text"], out["citations"], out.get("sources", [])
        if not ans.text:
            ans.error = "empty answer"
    except Exception as exc:  # one engine failing must never stop the run
        ans.error = f"{type(exc).__name__}: {str(exc)[:300]}"
    ans.ms = int((time.monotonic() - started) * 1000)
    return ans
