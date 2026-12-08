"""Drafting through whichever AI provider is set up, routed by tier, plus the "claude" answer engine.

Drafting (answer-first intros, outlines, titles, Reddit replies, content refreshes) asks for a tier:
  cheap     titles, meta descriptions, anchors, extraction and classification
  standard  intros, outlines, replies
  flagship  full refresh drafts
Each tier goes to the first provider whose key is set, in the order of ROUTES, and falls back to the next one on a
rate limit (429), a server error (5xx), a timeout, a missing model or a refused key. A provider that answers 429
after the engine's own retries (engines.with_retries) is "limit reached" for the rest of the run: the Drafter stops
asking it, and when every provider is spent it stops drafting and says so, it never fails the run.

  anthropic  ANTHROPIC_API_KEY (or ANTHROPIC_AUTH_TOKEN / ANTHROPIC_PROFILE)  Messages API, official SDK
  openai     OPENAI_API_KEY                                                  Responses API
  gemini     GEMINI_API_KEY (or GOOGLE_API_KEY)                              generateContent
Model ids verified against the providers' model pages on 2026-12-08 (MODELS). GitHub Models is not a provider:
GitHub retired it on 2026-07-30 (https://docs.github.com/en/github-models); models.github.ai answers every request,
inference included, with a plain-text "OK" and no model output.

Without any key every drafting call returns None and modules fall back to deterministic output, so nothing breaks.
`Drafter.last` says which provider and model wrote the last result (per thread), for the record of each draft.

Web search (`ask_with_search`, the "claude" answer engine and the citation hunt) is Anthropic only: a model without
search cannot report what AI answers cite, so nothing stands in for it (`has_search`).

Anthropic requests opt in to server-side refusal fallbacks ("fallbacks": "default"); if an account or platform
rejects that beta, the call is retried once without it.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time

FALLBACK_BETA = "server-side-fallback-2026-07-01"
WEB_SEARCH_TOOL = {"type": "web_search_20260209", "name": "web_search", "max_uses": 3}
TIERS = ("cheap", "standard", "flagship")
VERIFIED = "2026-12-08"
# provider -> tier -> model ids, best first (a later id is tried when an earlier one is not served)
MODELS = {
    "anthropic": {"cheap": ["claude-haiku-5-5"], "standard": ["claude-sonnet-5-5"], "flagship": ["claude-opus-5-5"]},
    "openai": {"cheap": ["gpt-6-luna"], "standard": ["gpt-6.1-terra"], "flagship": ["gpt-6.2-astra"]},
    # gemini-4-carbon carries no stability label on Google's model page: the stable Flash model backs it up
    "gemini": {"cheap": ["gemini-3.5-flash-lite"], "standard": ["gemini-3.8-flash"], "flagship": ["gemini-4-carbon", "gemini-3.8-flash"]},
}
ROUTES = ("anthropic", "openai", "gemini")     # provider preference, the same for every tier
OPENAI_URL = "https://api.openai.com/v1/responses"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


def has_anthropic() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN") or os.environ.get("ANTHROPIC_PROFILE"))


def _key(provider: str) -> str:
    if provider == "openai":
        return os.environ.get("OPENAI_API_KEY", "").strip()
    if provider == "gemini":
        return (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip()
    return "set" if has_anthropic() else ""


def providers() -> list[str]:
    """Drafting providers whose credentials are set, in routing order."""
    return [p for p in ROUTES if _key(p)]


def has_credentials() -> bool:
    """Drafting is possible: at least one provider is set up."""
    return bool(providers())


def has_search() -> bool:
    """Web-search answers (ask_with_search) are possible: Anthropic only."""
    return has_anthropic()


def status() -> dict:
    """What drafting can use, for the doctor's record and the dashboard (no secret values, only names)."""
    have = providers()
    return {"available": bool(have), "providers": have,
            "tiers": {t: next((f"{p}:{MODELS[p][t][0]}" for p in have), None) for t in TIERS},
            "search": has_search(), "verified": VERIFIED}


_client = None
_client_lock = threading.Lock()


def client():
    """The SDK's own retries are off: they would wait as long as any Retry-After says. Retries go through
    engines.with_retries instead (429/5xx/timeouts/connection errors only, at most 2, waits capped)."""
    global _client
    with _client_lock:
        if _client is None:
            import anthropic
            _client = anthropic.Anthropic(max_retries=0, timeout=180)
    return _client


def _create(**params):
    """beta.messages.create with refusal fallbacks; retried once without them if rejected. Transient failures
    are retried with the engine's selective retry policy."""
    import anthropic

    from .engines import with_retries
    c = client()
    try:
        return with_retries(lambda: c.beta.messages.create(betas=[FALLBACK_BETA], fallbacks="default", **params))
    except anthropic.BadRequestError as exc:
        if "fallback" not in str(exc).lower():
            raise
        return with_retries(lambda: c.beta.messages.create(**params))


def _text_of(resp) -> str:
    return "".join(getattr(b, "text", "") for b in resp.content if getattr(b, "type", "") == "text").strip()


# ---------------- one call per provider: (text or None for a refusal) ----------------

def _anthropic(model: str, system: str, prompt: str, schema: dict | None, max_tokens: int, effort: str) -> str | None:
    cfg = {"effort": effort}
    if schema is not None:
        cfg["format"] = {"type": "json_schema", "schema": schema}
    resp = _create(model=model, max_tokens=max_tokens, system=system, output_config=cfg,
                   messages=[{"role": "user", "content": prompt}])
    return None if resp.stop_reason == "refusal" else _text_of(resp)


def _openai(model: str, system: str, prompt: str, schema: dict | None, max_tokens: int, effort: str) -> str | None:
    from .engines import _message_parts, _post
    body = {"model": model, "instructions": system, "input": prompt, "max_output_tokens": max_tokens}
    if schema is not None:
        body["text"] = {"format": {"type": "json_schema", "name": "draft", "schema": schema, "strict": False}}
    data = _post(OPENAI_URL, {"Authorization": f"Bearer {_key('openai')}"}, body)
    text, _ = _message_parts(data.get("output", []))
    return text or None


def _gemini(model: str, system: str, prompt: str, schema: dict | None, max_tokens: int, effort: str) -> str | None:
    from .engines import _post
    gen = {"maxOutputTokens": max_tokens}
    if schema is not None:
        gen.update(responseMimeType="application/json", responseJsonSchema=schema)
    data = _post(GEMINI_URL.format(model=model), {"x-goog-api-key": _key("gemini")},
                 {"systemInstruction": {"parts": [{"text": system}]},
                  "contents": [{"role": "user", "parts": [{"text": prompt}]}], "generationConfig": gen})
    cand = (data.get("candidates") or [{}])[0]
    text = "".join(p.get("text", "") for p in (cand.get("content") or {}).get("parts", []) if not p.get("thought")).strip()
    return text or None


CALLS = {"anthropic": _anthropic, "openai": _openai, "gemini": _gemini}
_FENCE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.S)


def _parse(text: str | None) -> dict | None:
    if not text:
        return None
    m = _FENCE.match(text.strip())
    try:
        out = json.loads(m.group(1) if m else text)
    except ValueError:
        return None
    return out if isinstance(out, dict) else None


class Drafter:
    """Rate- and budget-limited drafting. `budget` caps calls per run (cost control); `model` is the Anthropic
    flagship model (sites.yaml drafting.model). A call that every provider refuses or limits returns None."""

    def __init__(self, model: str = "claude-opus-5-5", effort: str = "medium", budget: int = 40, log=print):
        self.model, self.effort, self.budget, self.log = model, effort, budget, log
        self.used = 0
        self.failures = 0
        self.limited: dict[str, str] = {}   # provider -> why it is skipped for the rest of this run
        self.limit_reached = False          # every provider is spent: drafting stopped cleanly
        self.by: dict[str, int] = {}        # "provider:model" -> results it drafted in this run
        self._lock = threading.Lock()
        self._local = threading.local()

    @property
    def last(self) -> dict | None:
        """{"provider", "model", "tier"} of this thread's last successful call, None after a failed one."""
        return getattr(self._local, "last", None)

    @property
    def available(self) -> bool:
        return has_credentials() and self.used < self.budget and self.failures < 3 and not self.limit_reached

    def route(self, tier: str) -> list[tuple[str, str]]:
        tier = tier if tier in TIERS else "standard"
        out = []
        for p in providers():
            if p in self.limited:
                continue
            models = list(MODELS[p][tier])
            if p == "anthropic" and tier == "flagship" and self.model and self.model not in models:
                models.insert(0, self.model)
            out += [(p, m) for m in models]
        return out

    def report(self) -> dict:
        return {"used": self.used, "budget": self.budget, "by": dict(self.by), "limited": dict(self.limited),
                "limit_reached": self.limit_reached}

    def _take(self) -> bool:
        with self._lock:
            if not self.available:
                return False
            self.used += 1
            return True

    def _call(self, tier: str, system: str, prompt: str, schema: dict | None, max_tokens: int):
        from .engines import error_kind, redact
        self._local.last = None
        if not self._take():
            return None
        tier = tier if tier in TIERS else "standard"
        tried = []
        for provider, model in self.route(tier):
            if provider in self.limited:           # another thread spent it meanwhile
                continue
            try:
                text = CALLS[provider](model, system, prompt, schema, max_tokens, self.effort)
            except Exception as exc:   # every provider failure falls through to the next one; none stops the run
                kind = error_kind(exc)
                tried.append(f"{provider}:{model} {kind}")
                self.log(f"  draft ({tier}) via {provider} {model} failed: {kind}: {redact(str(exc))[:160]}")
                if kind in ("rate_limited", "invalid_key"):
                    with self._lock:
                        self.limited[provider] = "limit reached" if kind == "rate_limited" else "key refused"
                continue
            out = _parse(text) if schema is not None else text
            if text is None:           # a refusal: not shopped around to another provider
                return None
            if out is None:            # unparsable structured output: the next provider may do better
                tried.append(f"{provider}:{model} unparsable")
                continue
            self._local.last = {"provider": provider, "model": model, "tier": tier}
            with self._lock:
                self.by[f"{provider}:{model}"] = self.by.get(f"{provider}:{model}", 0) + 1
            return out
        with self._lock:
            self.failures += 1
            spent = bool(self.limited) and not any(p not in self.limited for p in providers())
            if spent and not self.limit_reached:
                self.limit_reached = True
                self.log("  drafting: limit reached on every provider ("
                         + ", ".join(f"{p} {why}" for p, why in self.limited.items()) + "); no more drafts this run")
        if tried:
            self.log(f"  draft ({tier}) not written: {'; '.join(tried)[:300]}")
        return None

    def json(self, system: str, prompt: str, schema: dict, max_tokens: int = 8000, tier: str = "standard") -> dict | None:
        """One structured-output call. Returns the parsed object, or None (no key, budget spent, refusal, error)."""
        return self._call(tier, system, prompt, schema, max_tokens)

    def text(self, system: str, prompt: str, max_tokens: int = 4000, tier: str = "standard") -> str | None:
        return self._call(tier, system, prompt, None, max_tokens)


def drafted_by(drafter) -> dict | None:
    """{"provider", "model", "tier"} of the drafter's last result in this thread (None for stand-ins and failures):
    what a module stores next to a draft. Names only."""
    last = getattr(drafter, "last", None)
    return {k: str(last[k]) for k in ("provider", "model", "tier") if last.get(k)} if isinstance(last, dict) and last.get("provider") else None


def ask_with_search(question: str, model: str = "claude-opus-5-5", effort: str = "low") -> dict:
    """The 'claude' answer engine: answer like claude.ai would, with web search on.

    Returns {text, citations: [{url, title}], sources: [{url, title}]}. Raises on API errors."""
    messages = [{"role": "user", "content": question}]
    citations, sources, text_parts = [], [], []
    for _ in range(4):  # resume pause_turn up to 3 times
        resp = _create(model=model, max_tokens=8000, tools=[WEB_SEARCH_TOOL],
                       output_config={"effort": effort}, messages=messages)
        for block in resp.content:
            kind = getattr(block, "type", "")
            if kind == "text":
                text_parts.append(block.text)
                for c in getattr(block, "citations", None) or []:
                    url = getattr(c, "url", None)
                    if url:
                        citations.append({"url": url, "title": getattr(c, "title", "") or ""})
            elif kind == "web_search_tool_result":
                content = getattr(block, "content", None)
                if isinstance(content, list):
                    for r in content:
                        if getattr(r, "url", None):
                            sources.append({"url": r.url, "title": getattr(r, "title", "") or ""})
        if resp.stop_reason != "pause_turn":
            break
        messages = [messages[0], {"role": "assistant", "content": resp.content}]
        time.sleep(1)
    return {"text": "".join(text_parts).strip(), "citations": _dedupe(citations), "sources": _dedupe(sources)}


def _dedupe(rows: list[dict]) -> list[dict]:
    seen, out = set(), []
    for r in rows:
        if r["url"] not in seen:
            seen.add(r["url"])
            out.append(r)
    return out
