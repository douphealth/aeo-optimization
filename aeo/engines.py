"""AI answer engines: ask a buyer question with live web search on, record the answer and the
pages it cites. This is the engine's own AI-answer tracker (no Promptwatch subscription needed).

Each engine runs only when its key is set:
  chatgpt     OPENAI_API_KEY      Responses API + web_search tool
  perplexity  PERPLEXITY_API_KEY  Agent API (effort "fast"), falling back to the Sonar endpoint
  gemini      GEMINI_API_KEY      generateContent + google_search grounding
  claude      ANTHROPIC_API_KEY   Messages API + web search (see aeo/llm.py)

API shapes verified against the providers' documentation on 2026-11-28.

Provider health (used by aeo/modules/answers.py):
  probe()   one free, authenticated metadata request per engine and day: is the key accepted and the configured
            model served? (OpenAI GET /v1/models/{model}, Gemini GET /v1beta/models/{model}, Anthropic
            GET /v1/models/{model}.) Perplexity has no model-metadata endpoint: its probe is the free, authenticated
            GET /async/chat/completions (the account's async requests), which checks the key only; the first
            question checks the model. There only a 401 (or a 403 that names the key), a 429 or a 5xx count; any
            other answer says nothing about the key or the model and is "unverified", never a failure.
  Health    per-engine circuit breaker: open after `threshold` consecutive failures (invalid_key and
            model_unavailable at once), skipped while open, half-open after the cooldown, closed on a success.
            A failed probe, or a bad key or missing model, restarts the cooldown of a breaker that is already open.
  Retries   only 408/429/5xx, timeouts and connection errors, at most MAX_RETRIES times with exponential
            backoff and jitter; a Retry-After is honoured up to BACKOFF_CAP (longer: no retry). 400/401/403/404 never.
"""
from __future__ import annotations

import os
import random
import re
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import quote

import requests

from .config import Engine
from .http import BROWSER

TIMEOUT = 120
PROBE_TIMEOUT = 20
MAX_RETRIES = 2          # retries after the first attempt, transient failures only
BACKOFF_BASE = 1.0       # seconds; doubled per retry, plus up to BACKOFF_BASE of jitter
BACKOFF_CAP = 30.0       # the longest wait before a retry, Retry-After included

# Failure kinds. A provider answer that is not one of these is recorded as provider_error.
KINDS = ("ok", "invalid_key", "model_unavailable", "rate_limited", "provider_error", "bad_request")
TRANSIENT = ("rate_limited", "provider_error")      # worth a retry, if the cause is a status or the network
OPEN_NOW = ("invalid_key", "model_unavailable")     # open the breaker at once: retrying cannot help
PROBED = ("openai", "gemini", "anthropic")   # providers with a free authenticated probe
# Perplexity has none: its documented models list needs no key, and its async listing is a deprecated Sonar route
# whose 401/404 would say nothing reliable about an Agent API key (a false invalid_key would lock a working key
# out every day). Its first question of the day is the check; the breaker handles a bad key from there.
KEY_ONLY = ("perplexity",)                          # probes that check the key, not the model
KEY_ONLY_KINDS = ("invalid_key", "rate_limited", "provider_error")   # what a key-only probe can tell
KEY_ENVS = ("OPENAI_API_KEY", "PERPLEXITY_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "ANTHROPIC_API_KEY")


class ProviderError(RuntimeError):
    """An HTTP or network failure, classified. str() keeps the old "HTTP <status>: <body>" form."""

    def __init__(self, kind: str, message: str, status: int | None = None, retry_after: float | None = None,
                 network: bool = False):
        super().__init__(message)
        self.kind, self.status, self.retry_after, self.network = kind, status, retry_after, network


# a 400 that says the model itself is missing (not one that merely mentions the model, e.g. "exceeds the model's limit")
_MODEL_GONE = re.compile(r"model_not_found|(?:unknown|invalid|unsupported) model\b|\bmodel\b[^.]{0,80}?\b(?:not found|"
                         r"does not exist|is not supported|not available|unavailable|no longer|decommissioned)", re.I)
# a 403 from a metadata endpoint for a key that may still generate (OpenAI restricted keys without the models scope)
_SCOPE = re.compile(r"missing scope|insufficient permissions|api\.model\.read", re.I)
# a 403 that is about the key itself; on a key-only probe any other 403 (a firewall, an endpoint the plan lacks) is
# no evidence against a key that may still generate
_KEY_REFUSED = re.compile(r"api[ _-]?key|unauthori[sz]ed|authenticat|invalid[ _-]?(?:key|token)|revoked|expired", re.I)


def classify(status: int | None, body: str = "") -> str:
    """The failure kind of an HTTP status (None: timeout or connection error)."""
    if status is None or status == 408 or status >= 500:
        return "provider_error"
    if status in (401, 403):
        return "invalid_key"
    if status == 404:
        return "model_unavailable"
    if status == 429:
        return "rate_limited"
    low = (body or "").lower()
    if status == 400 and ("api key" in low or "api_key" in low):
        return "invalid_key"            # Gemini answers a bad key with 400 API_KEY_INVALID
    if status == 400 and _MODEL_GONE.search(body or ""):
        return "model_unavailable"
    return "bad_request"


def _status_of(exc: BaseException) -> int | None:
    for attr in ("status", "status_code"):     # ProviderError, anthropic.APIStatusError
        v = getattr(exc, attr, None)
        if isinstance(v, int):
            return v
    m = re.match(r"HTTP (\d{3})\b", str(exc))  # a plain RuntimeError("HTTP 500: ...")
    return int(m.group(1)) if m else None


def _network(exc: BaseException) -> bool:
    if getattr(exc, "network", False) or isinstance(exc, (requests.Timeout, requests.ConnectionError)):
        return True
    return any(c.__name__ in ("APIConnectionError", "APITimeoutError") for c in type(exc).__mro__)


def error_kind(exc: BaseException) -> str:
    if isinstance(exc, ProviderError):
        return exc.kind
    status = _status_of(exc)
    if status is not None:
        return classify(status, str(exc))
    return "provider_error"     # network errors and anything unexpected


def transient(exc: BaseException) -> bool:
    """Worth a retry: 408/429/5xx or a timeout/connection error. Never a 400/401/403/404, never a parsing bug."""
    status = _status_of(exc)
    if status is not None:
        return status in (408, 429) or status >= 500
    return _network(exc)


def _parse_retry_after(headers) -> float | None:
    if not headers:
        return None
    value = None
    for k in ("retry-after", "Retry-After"):
        try:
            value = headers.get(k)
        except AttributeError:
            return None
        if value:
            break
    if not value:
        return None
    try:
        return max(float(value), 0.0)
    except (TypeError, ValueError):
        pass
    try:
        when = parsedate_to_datetime(str(value))
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        return max((when - datetime.now(timezone.utc)).total_seconds(), 0.0)
    except (TypeError, ValueError, IndexError):
        return None


def retry_after_of(exc: BaseException) -> float | None:
    ra = getattr(exc, "retry_after", None)
    if isinstance(ra, (int, float)):
        return float(ra)
    return _parse_retry_after(getattr(getattr(exc, "response", None), "headers", None))


def backoff(attempt: int, retry_after: float | None = None) -> float:
    """Seconds to wait before retry number attempt+1: the provider's Retry-After when it sent one, else
    BACKOFF_BASE * 2^attempt plus jitter; never more than BACKOFF_CAP."""
    if retry_after is not None:
        return min(max(retry_after, 0.0), BACKOFF_CAP)
    return min(BACKOFF_BASE * 2 ** attempt + random.uniform(0, BACKOFF_BASE), BACKOFF_CAP)


def _sleep(seconds: float) -> None:     # tests replace it
    time.sleep(seconds)


def with_retries(fn, retries: int = MAX_RETRIES):
    """fn() with selective retries (see the module docstring). The last error is raised unchanged."""
    for attempt in range(retries + 1):
        try:
            return fn()
        except Exception as exc:
            ra = retry_after_of(exc)
            if attempt >= retries or not transient(exc) or (ra is not None and ra > BACKOFF_CAP):
                raise
            _sleep(backoff(attempt, ra))


_SECRET = re.compile(r"\b(?:sk-[A-Za-z0-9_\-*.]{4,}|pplx-[A-Za-z0-9_\-*]{4,}|AIza[0-9A-Za-z_\-*]{8,})")


def redact(text: str) -> str:
    """Error text without API keys: providers echo a masked key on 401 (OpenAI: "sk-proj-****abcd"), and the
    text is stored in data/ and committed."""
    text = str(text or "")
    for env in KEY_ENVS:
        v = os.environ.get(env, "").strip()
        if len(v) >= 8:
            text = text.replace(v, "***")
    return _SECRET.sub("***", text)


def _request(method: str, url: str, headers: dict, body: dict | None = None, timeout: float = TIMEOUT) -> dict:
    """One JSON request with selective retries. Raises ProviderError (classified) on failure."""
    def once():
        try:
            r = requests.request(method, url, headers=headers, json=body, timeout=timeout)
        except (requests.Timeout, requests.ConnectionError) as exc:
            raise ProviderError("provider_error", redact(f"{type(exc).__name__}: {str(exc)[:200]}"), network=True) from None
        if r.status_code >= 400:
            text = redact((r.text or "")[:300])
            raise ProviderError(classify(r.status_code, text), f"HTTP {r.status_code}: {text}", r.status_code,
                                _parse_retry_after(r.headers))
        try:
            return r.json()
        except ValueError:
            raise ProviderError("provider_error", f"HTTP {r.status_code}: response is not JSON", r.status_code) from None
    return with_retries(once)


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
    error_kind: str = ""     # one of KINDS (besides ok) when the call failed; "empty" for an empty answer
    cached: bool = False     # True: reused from an earlier call, never a fresh observation
    fetched: str = ""        # when the engine produced this answer (== created unless cached)

    def to_dict(self) -> dict:
        return asdict(self)


def _post(url: str, headers: dict, body: dict) -> dict:
    return _request("POST", url, {"Content-Type": "application/json", **headers}, body)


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
            used = {int(n) for n in re.findall(r"\[(\d{1,2})\]", text)}
            cites = [{"url": r["url"], "title": r["title"]} for r in results if r.get("id") in used] or \
                    [{"url": r["url"], "title": r["title"]} for i, r in enumerate(results, 1) if i in used]
        return {"text": text, "citations": cites, "sources": [{"url": r["url"], "title": r["title"]} for r in results]}
    except RuntimeError as exc:
        # only a request the Agent endpoint does not accept (400/404/405/410/422) goes to Sonar; a bad key (401/403)
        # or a rate limit (429) would fail there too and cost a second call
        if _status_of(exc) not in (400, 404, 405, 410, 422):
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


# ---------------- probe: is the key accepted and the model served? ----------------

def _probe_request(engine: Engine) -> tuple[str, dict] | None:
    model = quote(engine.model.removeprefix("models/"), safe="-._~")
    if engine.provider == "openai":
        return f"https://api.openai.com/v1/models/{model}", {"Authorization": f"Bearer {os.environ.get('OPENAI_API_KEY', '').strip()}"}
    if engine.provider == "gemini":
        key = (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY", "")).strip()
        return f"https://generativelanguage.googleapis.com/v1beta/models/{model}", {"x-goog-api-key": key}
    if engine.provider == "anthropic":
        return (f"https://api.anthropic.com/v1/models/{model}",
                {"x-api-key": os.environ.get("ANTHROPIC_API_KEY", "").strip(), "anthropic-version": "2023-06-01"})
    return None


def probe(engine: Engine) -> dict | None:
    """One free, authenticated request: the provider's model-metadata endpoint, or for a provider without one
    (KEY_ONLY) a read-only listing that checks the key alone. Returns {result, status, message, at, ms, method,
    model_checked}, result one of KINDS or "unverified" (a 403 for a missing model-read scope: the key may still
    generate; or, on a key-only probe, an answer that says nothing about the key: the first real call decides);
    None when the provider has no probe (or the key is missing: no request is made without one)."""
    req = _probe_request(engine) if engine.available else None
    if req is None:
        return None
    url, headers = req
    key_only = engine.provider in KEY_ONLY
    started = time.monotonic()
    out = {"result": "ok", "status": 200, "message": "", "method": "async.list" if key_only else "models.get",
           "model_checked": not key_only}
    try:
        _request("GET", url, headers, timeout=PROBE_TIMEOUT)
    except Exception as exc:   # classified, never raised: a probe must not stop the run
        status, message = _status_of(exc), redact(str(exc))[:200]
        kind = "unverified" if status == 403 and _SCOPE.search(str(exc)) else error_kind(exc)
        if key_only and (kind not in KEY_ONLY_KINDS or status == 403 and not _KEY_REFUSED.search(str(exc))):
            kind = "unverified"         # e.g. a 404 for the listing endpoint: no model was asked about
        out.update(result=kind, status=status, message=message)
    out["at"] = _iso(_utcnow())
    out["ms"] = int((time.monotonic() - started) * 1000)
    return out


# ---------------- health and the circuit breaker ----------------

def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).isoformat(timespec="seconds")


def _parse_iso(s) -> datetime | None:
    try:
        t = datetime.fromisoformat(str(s))
    except (TypeError, ValueError):
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


class Health:
    """Provider health per engine with a circuit breaker; the state is a plain dict (data/answers/health.json):
    {engines: {name: {provider, model, state: closed|open|half_open, consecutive_failures, last_ok, last_error:
    {kind, status, message, at}, opened_at, probe: {day, result, status, message, at, ms, method}}}}.
    Thread-safe; `changed` tells the caller whether there is anything to save."""

    def __init__(self, state: dict | None = None, threshold: int = 3, cooldown: timedelta = timedelta(days=1)):
        engines = (state or {}).get("engines") if isinstance(state, dict) else None
        self.engines = {k: dict(v) for k, v in (engines or {}).items() if isinstance(v, dict)}
        self.threshold, self.cooldown = max(int(threshold), 1), cooldown
        self.changed = False
        self._lock = threading.RLock()

    def _entry(self, name: str) -> dict:
        h = self.engines.get(name)
        if h is None:
            h = self.engines[name] = {"state": "closed", "consecutive_failures": 0, "last_ok": None,
                                      "last_error": None, "opened_at": None, "probe": None}
            self.changed = True
        return h

    def track(self, engine: Engine) -> None:
        """Record the engine's provider and model; a different model (or provider) than last time starts a
        fresh breaker, so fixing sites.yaml takes effect at once."""
        with self._lock:
            h = self._entry(engine.name)
            if (h.get("model"), h.get("provider")) != (engine.model, engine.provider):
                if h.get("model") is not None:
                    h.update(state="closed", consecutive_failures=0, opened_at=None, probe=None)
                h.update(provider=engine.provider, model=engine.model)
                self.changed = True

    def state(self, name: str) -> str:
        with self._lock:
            return (self.engines.get(name) or {}).get("state", "closed")

    def allow(self, name: str, now: datetime | None = None) -> bool:
        """May the engine be called now? An open breaker whose cooldown has passed turns half-open (one trial)."""
        now = now or _utcnow()
        with self._lock:
            h = self._entry(name)
            if h.get("state") != "open":
                return True
            opened = _parse_iso(h.get("opened_at"))
            if opened is None or now - opened >= self.cooldown:
                h["state"] = "half_open"
                self.changed = True
                return True
            return False

    def success(self, name: str, now: datetime | None = None) -> None:
        with self._lock:
            h = self._entry(name)
            h.update(state="closed", consecutive_failures=0, opened_at=None, last_ok=_iso(now or _utcnow()))
            self.changed = True

    def failure(self, name: str, kind: str, message: str = "", status: int | None = None,
                now: datetime | None = None, probe: bool = False) -> None:
        """Count a failure; open the breaker at `threshold`, at once for a bad key or a missing model, or when a
        half-open trial fails. On a breaker that is already open, a bad key, a missing model or a failed probe (the
        day's check) restarts the cooldown, so no trial call follows on the old clock; a straggler call that fails
        otherwise does not."""
        now = now or _utcnow()
        kind = kind if kind in KINDS and kind != "ok" else "provider_error"
        with self._lock:
            h = self._entry(name)
            h["consecutive_failures"] = int(h.get("consecutive_failures") or 0) + 1
            h["last_error"] = {"kind": kind, "status": status, "message": redact(message)[:200], "at": _iso(now)}
            was_open = h.get("state") == "open"
            if was_open or kind in OPEN_NOW or h.get("state") == "half_open" or h["consecutive_failures"] >= self.threshold:
                if not was_open or kind in OPEN_NOW or probe:
                    h["opened_at"] = _iso(now)
                h["state"] = "open"
            self.changed = True

    def probe_due(self, name: str, day) -> bool:
        with self._lock:
            return ((self.engines.get(name) or {}).get("probe") or {}).get("day") != str(day)

    def probe_failed(self, name: str, day) -> bool:
        """Today's probe found a bad key or a missing model: no call can succeed until the owner fixes it, so the
        engine gets no half-open trial today, whatever the cooldown (a passing probe on a later day, or a model
        change in sites.yaml, clears it)."""
        with self._lock:
            p = (self.engines.get(name) or {}).get("probe") or {}
            return p.get("day") == str(day) and p.get("result") in OPEN_NOW

    def record_probe(self, name: str, result: dict, day, now: datetime | None = None) -> None:
        """A passing probe closes a breaker opened by a bad key or a missing model (the owner fixed it); it does
        not close one opened by outages or rate limits, which the cooldown governs. A key-only probe
        (model_checked false) closes only a bad-key breaker."""
        now = now or _utcnow()
        with self._lock:
            h = self._entry(name)
            h["probe"] = {"day": str(day), **result}
            self.changed = True
            if result.get("result") == "ok":
                h["last_ok"] = result.get("at") or _iso(now)
                fixed = ("invalid_key", "model_unavailable") if result.get("model_checked", True) else ("invalid_key",)
                if h.get("state") != "closed" and (h.get("last_error") or {}).get("kind") in fixed:
                    h.update(state="closed", consecutive_failures=0, opened_at=None)
            elif result.get("result") != "unverified":      # unverified: neither a pass nor a failure
                self.failure(name, result.get("result", "provider_error"), result.get("message", ""),
                             result.get("status"), now, probe=True)

    def summary(self, names=None) -> dict:
        """{engine: {state, consecutive_failures, last_error_kind, last_ok, probe}} for run summaries."""
        with self._lock:
            out = {}
            for name, h in self.engines.items():
                if names is not None and name not in names:
                    continue
                out[name] = {"state": h.get("state", "closed"), "consecutive_failures": h.get("consecutive_failures", 0),
                             "last_error_kind": (h.get("last_error") or {}).get("kind"), "last_ok": h.get("last_ok"),
                             "probe": (h.get("probe") or {}).get("result")}
            return out

    def to_dict(self) -> dict:
        with self._lock:
            return {"updated": _iso(_utcnow()), "engines": {k: dict(v) for k, v in sorted(self.engines.items())}}


# ---------------- one question ----------------

def ask(engine: Engine, question: str, site: str = "", qid: str = "", monitor: str = "") -> Answer:
    started = time.monotonic()
    created = datetime.now(timezone.utc).isoformat(timespec="seconds")
    ans = Answer(site=site, engine=engine.name, model=engine.model, qid=qid, question=question, monitor=monitor,
                 created=created, fetched=created)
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
            ans.error, ans.error_kind = "empty answer", "empty"
    except Exception as exc:  # one engine failing must never stop the run
        ans.error = redact(f"{type(exc).__name__}: {str(exc)[:300]}")
        ans.error_kind = error_kind(exc)
    ans.ms = int((time.monotonic() - started) * 1000)
    return ans
