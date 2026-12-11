"""Drafting through whichever AI provider is set up, routed by tier, plus the "claude" answer engine.

Drafting (answer-first intros, outlines, titles, Reddit replies, content refreshes) asks for a tier:
  cheap     titles, meta descriptions, anchors, extraction and classification
  standard  intros, outlines, replies
  flagship  full refresh drafts
Each tier goes to the first provider whose key is set, in the order of ROUTES, and falls back to the next model or
provider on a rate limit (429), a server error (5xx), a missing model, a 403 on one model (only that model is skipped),
a refused key (401: the provider is skipped), an empty answer or unparsable JSON. A drafting call may take GEN_TIMEOUT
(600 s); it is retried (at most twice, waits capped) only on a 429, a 5xx or a connection that never sent the request.
A read timeout is never retried, here or at another provider: the request may still run, and be billed. A provider
that still answers 429 after the retries is "limit reached" for the rest of the run: the Drafter stops asking it, and
when every provider is spent it stops drafting and says so, it never fails the run.

  anthropic  ANTHROPIC_API_KEY (or ANTHROPIC_AUTH_TOKEN / ANTHROPIC_PROFILE)  Messages API, official SDK
  openai     OPENAI_API_KEY                                                  Responses API
  gemini     GEMINI_API_KEY (or GOOGLE_API_KEY)                              generateContent
Model ids verified against the providers' model pages on 2026-12-08 (MODELS). GitHub Models is not a provider:
GitHub retired it on 2026-07-30 (https://docs.github.com/en/github-models); models.github.ai answers every request,
inference included, with a plain-text "OK" and no model output.

Without any key every drafting call returns None and modules fall back to deterministic output, so nothing breaks.
The owner's no-AI decision (sites.yaml `ai: {provider: none}`, set for the run by `set_off`, which modules.Ctx calls) wins
over any key in the environment: no provider, no search, no answer engine, and status() says "not used (owner decision)".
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

import requests
from urllib.parse import urlsplit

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


_OFF = {"off": False, "decision": ""}
_CUSTOM: dict = {}          # v20 (C29.F): sites.yaml ai.custom while ai.provider is custom, else empty


def set_off(off: bool, decision: str = "") -> None:
    """The run's AI setting (sites.yaml ai.provider): True = no provider is used, whatever keys are set."""
    _OFF["off"], _OFF["decision"] = bool(off), str(decision or "")


def ai_off() -> bool:
    return _OFF["off"]


def set_custom(spec: dict | None) -> None:
    """The run's bring-your-own-key endpoint (sites.yaml ai.provider custom), or None: off (the default)."""
    _CUSTOM.clear()
    if spec:
        _CUSTOM.update(spec)


def custom_active() -> bool:
    return bool(_CUSTOM) and not ai_off()


def has_anthropic() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN") or os.environ.get("ANTHROPIC_PROFILE"))


def _key(provider: str) -> str:
    if provider == "openai":
        return os.environ.get("OPENAI_API_KEY", "").strip()
    if provider == "gemini":
        return (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip()
    return "set" if has_anthropic() else ""


def providers() -> list[str]:
    """Drafting providers whose credentials are set, in routing order (none while the owner's no-AI setting holds).
    With ai.provider custom only that endpoint, and only while its key is set and its monthly budget lasts."""
    if ai_off():
        return []
    if _CUSTOM:
        return ["custom"] if _custom_key() and not custom_budget_left()[1] else []
    return [p for p in ROUTES if _key(p)]


def has_credentials() -> bool:
    """Drafting is possible: at least one provider is set up."""
    return bool(providers())


def has_search() -> bool:
    """Web-search answers (ask_with_search) are possible: Anthropic only, and not under the no-AI setting (nor with a
    custom endpoint, which drafts only)."""
    return has_anthropic() and not ai_off() and not _CUSTOM


def status() -> dict:
    """What drafting can use, for the doctor's record and the dashboard (no secret values, only names)."""
    have = providers()
    model = lambda p, t: _CUSTOM.get("model") if p == "custom" else MODELS[p][t][0]   # noqa: E731
    out = {"available": bool(have), "providers": have,
           "tiers": {t: next((f"{p}:{model(p, t)}" for p in have), None) for t in TIERS},
           "search": has_search(), "verified": VERIFIED}
    if _CUSTOM and not ai_off():
        out["custom"] = {"endpoint_host": urlsplit(_CUSTOM.get("endpoint", "")).hostname or "", "key_env": _CUSTOM.get("key_env"),
                         "key_set": bool(_custom_key()), "budget": custom_budget_left()[0]}
    if ai_off():
        out.update(mode="none", not_used="owner decision", decision=_OFF["decision"])
    return out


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
    are retried with the engine's selective retry policy (the answer tracker's web-search calls)."""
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


# ---------------- generation calls: long timeout, never retried after the request may have been processed ----------------

GEN_TIMEOUT = 600          # seconds a drafting call may take to answer (long refresh drafts on reasoning models)
CONNECT_TIMEOUT = 15


class EmptyAnswer(RuntimeError):
    """The provider answered 200 with no text (truncated reasoning, a max-token stop): a failure, not a refusal."""


def _timed_out(exc: BaseException) -> bool:
    """A read timeout: the provider may have processed (and billed) the request."""
    if getattr(exc, "timeout", False):
        return True
    names = {c.__name__ for c in type(exc).__mro__}
    return bool(names & {"ReadTimeout", "APITimeoutError"}) or (isinstance(exc, requests.Timeout)
                                                              and not isinstance(exc, requests.ConnectTimeout))


def _not_sent(exc: BaseException) -> bool:
    """A connection failure before the request reached the provider (connect timeout, refused, DNS)."""
    if getattr(exc, "not_sent", False) or isinstance(exc, requests.ConnectTimeout):
        return True
    if isinstance(exc, requests.ConnectionError):
        text = repr(exc)
        return any(k in text for k in ("NewConnectionError", "NameResolutionError", "Failed to resolve", "Connection refused"))
    return False


def _generation_retryable(exc: BaseException) -> bool:
    """Generation calls retry only a 429, a 5xx, or a connection that never sent the request. A timeout is never
    retried: the request may still be running, and billed, at the provider."""
    from .engines import _status_of
    if _timed_out(exc):
        return False
    status = _status_of(exc)
    if status is not None:
        return status == 429 or status >= 500
    return _not_sent(exc)


def _generation_retries(fn):
    from . import engines
    for attempt in range(engines.MAX_RETRIES + 1):
        try:
            return fn()
        except Exception as exc:
            ra = engines.retry_after_of(exc)
            if attempt >= engines.MAX_RETRIES or not _generation_retryable(exc) or (ra is not None and ra > engines.BACKOFF_CAP):
                raise
            engines._sleep(engines.backoff(attempt, ra))


def _generate_anthropic(**params):
    """A drafting call through the SDK: GEN_TIMEOUT, generation retry policy, refusal fallbacks as in _create."""
    import anthropic
    c = client()
    try:
        return _generation_retries(lambda: c.beta.messages.create(betas=[FALLBACK_BETA], fallbacks="default",
                                                                  timeout=GEN_TIMEOUT, **params))
    except anthropic.BadRequestError as exc:
        if "fallback" not in str(exc).lower():
            raise
        return _generation_retries(lambda: c.beta.messages.create(timeout=GEN_TIMEOUT, **params))


def _generate_post(url: str, headers: dict, body: dict) -> dict:
    """One drafting POST (OpenAI, Gemini): GEN_TIMEOUT to answer, the generation retry policy, errors classified
    and redacted like the answer tracker's (engines.ProviderError)."""
    from .engines import ProviderError, _parse_retry_after, classify, redact

    def once():
        try:
            r = requests.request("POST", url, headers={"Content-Type": "application/json", **headers}, json=body,
                                 timeout=(CONNECT_TIMEOUT, GEN_TIMEOUT))
        except requests.Timeout as exc:
            err = ProviderError("provider_error", redact(f"{type(exc).__name__}: {str(exc)[:200]}"), network=True)
            err.timeout = not isinstance(exc, requests.ConnectTimeout)
            err.not_sent = isinstance(exc, requests.ConnectTimeout)
            raise err from None
        except requests.ConnectionError as exc:
            err = ProviderError("provider_error", redact(f"{type(exc).__name__}: {str(exc)[:200]}"), network=True)
            err.not_sent = _not_sent(exc)
            raise err from None
        if r.status_code >= 400:
            text = redact((r.text or "")[:300])
            raise ProviderError(classify(r.status_code, text), f"HTTP {r.status_code}: {text}", r.status_code,
                                _parse_retry_after(r.headers))
        try:
            return r.json()
        except ValueError:
            raise ProviderError("provider_error", f"HTTP {r.status_code}: response is not JSON", r.status_code) from None
    return _generation_retries(once)


# ---------------- one call per provider: text, None for a refusal, EmptyAnswer for nothing ----------------

def _system_param(system: str):
    """Enable Anthropic prompt caching on large system instructions (>= 1024 chars) to cut repeated input tokens."""
    if len(system or "") >= 1024:
        return [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]
    return system


def _anthropic(model: str, system: str, prompt: str, schema: dict | None, max_tokens: int, effort: str) -> str | None:
    cfg = {"effort": effort}
    if schema is not None:
        cfg["format"] = {"type": "json_schema", "schema": schema}
    resp = _generate_anthropic(model=model, max_tokens=max_tokens, system=_system_param(system), output_config=cfg,
                               messages=[{"role": "user", "content": prompt}])
    if resp.stop_reason == "refusal":
        return None
    text = _text_of(resp)
    if not text:
        raise EmptyAnswer(f"no text (stop_reason {resp.stop_reason})")
    return text


def _openai(model: str, system: str, prompt: str, schema: dict | None, max_tokens: int, effort: str) -> str | None:
    from .engines import _message_parts
    body = {"model": model, "instructions": system, "input": prompt, "max_output_tokens": max_tokens}
    if schema is not None:
        body["text"] = {"format": {"type": "json_schema", "name": "draft", "schema": schema, "strict": False}}
    data = _generate_post(OPENAI_URL, {"Authorization": f"Bearer {_key('openai')}"}, body)
    text, _ = _message_parts(data.get("output", []))
    if text:
        return text
    refused = any(c.get("type") == "refusal" for item in data.get("output", []) or [] if isinstance(item, dict)
                  for c in item.get("content", []) or [] if isinstance(c, dict))
    if refused:
        return None
    raise EmptyAnswer(f"no text (status {data.get('status')}, {(data.get('incomplete_details') or {}).get('reason', 'no reason given')})")


GEMINI_REFUSALS = ("SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "RECITATION", "IMAGE_SAFETY")


def _gemini(model: str, system: str, prompt: str, schema: dict | None, max_tokens: int, effort: str) -> str | None:
    gen = {"maxOutputTokens": max_tokens}
    if schema is not None:
        gen.update(responseMimeType="application/json", responseJsonSchema=schema)
    data = _generate_post(GEMINI_URL.format(model=model), {"x-goog-api-key": _key("gemini")},
                          {"systemInstruction": {"parts": [{"text": system}]},
                           "contents": [{"role": "user", "parts": [{"text": prompt}]}], "generationConfig": gen})
    cand = (data.get("candidates") or [{}])[0]
    text = "".join(p.get("text", "") for p in (cand.get("content") or {}).get("parts", []) if not p.get("thought")).strip()
    if text:
        return text
    if (data.get("promptFeedback") or {}).get("blockReason") or cand.get("finishReason") in GEMINI_REFUSALS:
        return None
    raise EmptyAnswer(f"no text (finishReason {cand.get('finishReason') or 'none'})")


# ---------------- v20 (C29.F): bring your own key, one OpenAI-compatible endpoint ----------------

METADATA_HOSTS = frozenset({"metadata.google.internal", "metadata", "metadata.azure.com", "instance-data",
                            "instance-data.ec2.internal"})
METADATA_IPS = frozenset({"169.254.169.254", "169.254.170.2", "100.100.100.200", "fd00:ec2::254"})
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")


class EndpointRefused(RuntimeError):
    """The custom endpoint is not one the engine may call (SSRF guard), or its budget is spent."""


def _custom_key() -> str:
    return os.environ.get(str(_CUSTOM.get("key_env") or "AEO_AI_KEY"), "").strip()


def validate_endpoint(url: str, local_runner: bool = False, resolve=None) -> str:
    """"" when `url` may be called, else why not. https only, no credentials in the URL, never a metadata service,
    and every address the host resolves to must be public (no private, loopback, link-local, multicast, reserved
    or unspecified address, IPv4-mapped included). Plain http only to localhost, and only with local_runner (a model
    served on the owner's own machine). Checked again right before every request."""
    import ipaddress
    import socket
    try:
        p = urlsplit(str(url or "").strip())
        port = p.port
    except ValueError:
        return "not a valid URL"
    host = (p.hostname or "").lower().rstrip(".")
    if not host:
        return "no host"
    if p.username or p.password:
        return "credentials in the URL"
    if p.scheme == "http":
        return "" if local_runner and host in LOCAL_HOSTS else "plain http is allowed only to localhost with local_runner"
    if p.scheme != "https":
        return "https only"
    if host in METADATA_HOSTS or host in METADATA_IPS:
        return "a cloud metadata service"
    if local_runner and host in LOCAL_HOSTS:
        return ""
    try:
        infos = (resolve or socket.getaddrinfo)(host, port or 443, 0, socket.SOCK_STREAM)
    except (OSError, UnicodeError) as exc:
        return f"the host does not resolve ({type(exc).__name__})"
    if not infos:
        return "the host does not resolve"
    for info in infos:
        try:
            ip = ipaddress.ip_address(str(info[4][0]).split("%", 1)[0])
        except ValueError:
            return "the host resolves to an unreadable address"
        mapped = getattr(ip, "ipv4_mapped", None)
        for a in (ip, mapped) if mapped else (ip,):
            if (str(a) in METADATA_IPS or a.is_private or a.is_loopback or a.is_link_local or a.is_multicast
                    or a.is_reserved or a.is_unspecified or not a.is_global):
                return f"the host resolves to a non-public address ({a})"
    return ""


def _usage_path():
    from . import store
    return store.data("ai", "usage.json")


def custom_budget_left() -> tuple[dict, str]:
    """({"month", "calls", "tokens", "call_budget", "token_budget"}, why spent or "")."""
    from . import store
    from datetime import datetime, timezone
    month = datetime.now(timezone.utc).strftime("%Y-%m")
    doc = store.read_json(_usage_path(), {}) or {}
    cur = doc.get(month) if isinstance(doc.get(month), dict) else {}
    out = {"month": month, "calls": int(cur.get("calls") or 0), "tokens": int(cur.get("tokens") or 0),
           "call_budget": int(_CUSTOM.get("monthly_call_budget") or 0), "token_budget": int(_CUSTOM.get("monthly_token_budget") or 0)}
    if out["calls"] >= out["call_budget"]:
        return out, f"monthly call budget spent ({out['calls']}/{out['call_budget']})"
    if out["tokens"] >= out["token_budget"]:
        return out, f"monthly token budget spent ({out['tokens']}/{out['token_budget']})"
    return out, ""


_usage_lock = threading.Lock()


def _charge(calls: int = 0, tokens: int = 0) -> None:
    from . import store
    from datetime import datetime, timezone
    month = datetime.now(timezone.utc).strftime("%Y-%m")
    with _usage_lock:
        doc = store.read_json(_usage_path(), {}) or {}
        cur = doc.get(month) if isinstance(doc.get(month), dict) else {}
        doc[month] = {"calls": int(cur.get("calls") or 0) + calls, "tokens": int(cur.get("tokens") or 0) + tokens}
        store.write_json(_usage_path(), {k: doc[k] for k in sorted(doc)[-13:]})


def _custom(model: str, system: str, prompt: str, schema: dict | None, max_tokens: int, effort: str) -> str | None:
    """One chat completion at the owner's OpenAI-compatible endpoint. The call is charged to the month before it is
    sent (a failed one included); the endpoint is validated right before; no redirect is followed."""
    import requests
    url = str(_CUSTOM.get("endpoint") or "").rstrip("/")
    why = validate_endpoint(url, bool(_CUSTOM.get("local_runner")))
    if why:
        raise EndpointRefused(f"custom AI endpoint refused: {why}")
    _, spent = custom_budget_left()
    if spent:
        raise EndpointRefused(f"custom AI endpoint not called: {spent}")
    key = _custom_key()
    if not key:
        raise EndpointRefused(f"custom AI endpoint not called: {_CUSTOM.get('key_env')} is not set")
    body = {"model": model or _CUSTOM.get("model"), "max_tokens": int(max_tokens),
            "messages": ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]}
    if schema is not None:
        body["response_format"] = {"type": "json_object"}
    _charge(calls=1)
    r = requests.post(url + "/chat/completions", json=body, timeout=(CONNECT_TIMEOUT, int(_CUSTOM.get("timeout_s") or 120)),
                      headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"}, allow_redirects=False)
    if 300 <= r.status_code < 400:
        raise EndpointRefused(f"custom AI endpoint answered a redirect ({r.status_code}): not followed")
    r.raise_for_status()
    data = r.json() or {}
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    text = (((data.get("choices") or [{}])[0] or {}).get("message") or {}).get("content")
    _charge(tokens=int(usage.get("total_tokens") or (len(prompt) + len(str(text or ""))) // 4))
    if not text:
        raise EmptyAnswer("custom endpoint returned no text")
    return str(text)


def ai_test(log=print) -> dict:
    """`aeo ai-test`: what the AI setting allows, and with ai.provider custom one tiny call to the endpoint. Never
    shows the key. With ai.provider none nothing is called."""
    if ai_off():
        return {"ok": True, "mode": "none", "detail": "AI not used (owner decision); nothing was called"}
    if not _CUSTOM:
        return {"ok": True, "mode": "auto", "detail": "no custom endpoint configured (ai.provider is not custom); nothing was called",
                "providers": providers()}
    host = urlsplit(_CUSTOM.get("endpoint", "")).hostname or ""
    why = validate_endpoint(_CUSTOM.get("endpoint", ""), bool(_CUSTOM.get("local_runner")))
    if why:
        return {"ok": False, "mode": "custom", "host": host, "detail": f"endpoint refused: {why}"}
    if not _custom_key():
        return {"ok": False, "mode": "custom", "host": host, "detail": f"{_CUSTOM.get('key_env')} is not set"}
    try:
        text = _custom(_CUSTOM.get("model", ""), "", "Reply with the single word OK.", None, 5, "low")
    except Exception as exc:
        from .engines import redact
        return {"ok": False, "mode": "custom", "host": host, "detail": f"{type(exc).__name__}: {redact(str(exc))[:200]}"}
    return {"ok": True, "mode": "custom", "host": host, "model": _CUSTOM.get("model"), "detail": f"answered: {str(text)[:40]}",
            "budget": custom_budget_left()[0]}


CALLS = {"anthropic": _anthropic, "openai": _openai, "gemini": _gemini, "custom": _custom}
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


MODEL_LISTS = {"openai": "https://api.openai.com/v1/models",
               "gemini": "https://generativelanguage.googleapis.com/v1beta/models?pageSize=1000"}


def listed_models(provider: str) -> set[str] | None:
    """The model ids the provider's model list serves to this key (one GET, read-only). None when the list cannot be
    read: nothing is concluded then and every configured id is tried."""
    url = MODEL_LISTS.get(provider)
    key = _key(provider) if url else ""
    if not key:
        return None
    headers = {"Authorization": f"Bearer {key}"} if provider == "openai" else {"x-goog-api-key": key}
    try:
        r = requests.get(url, headers=headers, timeout=(CONNECT_TIMEOUT, 30))
        if r.status_code != 200:
            return None
        data = r.json()
    except (requests.RequestException, ValueError):
        return None
    rows = data.get("data") if provider == "openai" else data.get("models")
    if not isinstance(rows, list):
        return None
    ids = {str(m.get("id") if provider == "openai" else str(m.get("name", "")).removeprefix("models/"))
           for m in rows if isinstance(m, dict)}
    ids.discard("")
    return ids or None


class Drafter:
    """Rate- and budget-limited drafting. `budget` caps calls per run (cost control); `model` is the Anthropic
    flagship model (sites.yaml drafting.model). A call that every provider refuses or limits returns None."""

    def __init__(self, model: str = "claude-opus-5-5", effort: str = "medium", budget: int = 40, log=print):
        self.model, self.effort, self.budget, self.log = model, effort, budget, log
        self.used = 0
        self.failures = 0
        self.limited: dict[str, str] = {}   # provider -> why it is skipped for the rest of this run
        self.unusable: dict[str, str] = {}  # "provider:model" -> why that one model is skipped (a 403 on it)
        self.limit_reached = False          # every provider is spent: drafting stopped cleanly
        self.by: dict[str, int] = {}        # "provider:model" -> results it drafted in this run
        self.listed: dict[str, set[str] | None] = {}   # provider -> its model list, read once per run
        self._lock = threading.Lock()
        self._local = threading.local()

    @staticmethod
    def status() -> dict:
        """Module-level status(): which providers can draft (for `aeo status`)."""
        return status()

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
            models = [str(_CUSTOM.get("model") or "")] if p == "custom" else list(MODELS[p][tier])
            if p == "anthropic" and tier == "flagship" and self.model and self.model not in models:
                models.insert(0, self.model)
            served = self._served(p)
            for m in models:
                if served is not None and m not in served and f"{p}:{m}" not in self.unusable:
                    self.unusable[f"{p}:{m}"] = "not in the provider's model list"
                    self.log(f"  drafting: {p} does not list {m}: skipped")
            out += [(p, m) for m in models if f"{p}:{m}" not in self.unusable]
        return out

    def _served(self, provider: str) -> set[str] | None:
        """The provider's model list, read once per run (OpenAI, Gemini); None means unknown: every id is tried."""
        if provider not in MODEL_LISTS:
            return None
        with self._lock:
            if provider not in self.listed:
                self.listed[provider] = listed_models(provider)
            return self.listed[provider]

    def report(self) -> dict:
        return {"used": self.used, "budget": self.budget, "by": dict(self.by), "limited": dict(self.limited),
                "unusable": dict(self.unusable), "limit_reached": self.limit_reached}

    def _take(self) -> bool:
        with self._lock:
            if not self.available:
                return False
            self.used += 1
            return True

    def _call(self, tier: str, system: str, prompt: str, schema: dict | None, max_tokens: int):
        from .engines import _status_of, error_kind, redact
        self._local.last = None
        if not self._take():
            return None
        tier = tier if tier in TIERS else "standard"
        tried = []
        for provider, model in self.route(tier):
            if provider in self.limited or f"{provider}:{model}" in self.unusable:   # spent meanwhile (another thread)
                continue
            try:
                text = CALLS[provider](model, system, prompt, schema, max_tokens, self.effort)
            except EmptyAnswer as exc:      # nothing came back: the next model or provider may do better
                tried.append(f"{provider}:{model} empty")
                self.log(f"  draft ({tier}) via {provider} {model} failed: empty answer: {str(exc)[:160]}")
                continue
            except Exception as exc:   # every provider failure falls through to the next one; none stops the run
                if _timed_out(exc):    # it may still run, and be billed: never sent again, here or elsewhere
                    tried.append(f"{provider}:{model} timeout")
                    self.log(f"  draft ({tier}) via {provider} {model} timed out after {GEN_TIMEOUT}s: not retried "
                             "(the provider may have processed it)")
                    break
                kind, status = error_kind(exc), _status_of(exc)
                tried.append(f"{provider}:{model} {kind}")
                self.log(f"  draft ({tier}) via {provider} {model} failed: {kind}: {redact(str(exc))[:160]}")
                with self._lock:
                    if isinstance(exc, EndpointRefused):   # refused endpoint, spent budget, no key: no-AI for the run
                        self.limited[provider] = str(exc)[:120]
                    elif kind == "rate_limited":
                        self.limited[provider] = "limit reached"
                    elif status == 403:          # this model is not open to the key; the provider's others may be
                        self.unusable[f"{provider}:{model}"] = "refused (403)"
                    elif kind == "invalid_key":
                        self.limited[provider] = "key refused"
                    elif kind == "model_unavailable":
                        self.unusable[f"{provider}:{model}"] = "not served"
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


def ask_with_search(question: str, model: str = "claude-opus-5-5", effort: str = "low", country: str = "") -> dict:
    """The 'claude' answer engine: answer like claude.ai would, with web search on (an API observation, not the
    claude.ai app). `country` (ISO 3166-1 alpha-2) is the web search tool's approximate user_location.

    Returns {text, citations: [{url, title, spans}], sources: [{url, title}], searches: [the web_search queries the
    model ran]}; a citation's spans are where in the text the cited block sits. Raises on API errors, and at once
    under the owner's no-AI setting (no request is made)."""
    if ai_off():
        raise RuntimeError("AI not used (owner decision: sites.yaml ai.provider none)")
    messages = [{"role": "user", "content": question}]
    tool = dict(WEB_SEARCH_TOOL, user_location={"type": "approximate", "country": country}) if country else WEB_SEARCH_TOOL
    citations, sources, text_parts, searches = [], [], [], []
    pos = 0
    for _ in range(4):  # resume pause_turn up to 3 times
        resp = _create(model=model, max_tokens=8000, tools=[tool],
                       output_config={"effort": effort}, messages=messages)
        for block in resp.content:
            kind = getattr(block, "type", "")
            if kind == "text":
                part = block.text or ""
                text_parts.append(part)
                for c in getattr(block, "citations", None) or []:
                    url = getattr(c, "url", None)
                    if url:
                        citations.append({"url": url, "title": getattr(c, "title", "") or "", "spans": [[pos, pos + len(part)]]})
                pos += len(part)
            elif kind in ("server_tool_use", "tool_use") and getattr(block, "name", "") == "web_search":
                q = (getattr(block, "input", None) or {}).get("query") if isinstance(getattr(block, "input", None), dict) else None
                if isinstance(q, str) and q.strip() and " ".join(q.split()) not in searches:
                    searches.append(" ".join(q.split()))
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
    joined = "".join(text_parts)
    lead = len(joined) - len(joined.lstrip())
    for c in citations:
        c["spans"] = [[max(a - lead, 0), max(b - lead, 0)] for a, b in c["spans"]]
    return {"text": joined.strip(), "citations": _dedupe(citations), "sources": _dedupe(sources), "searches": searches,
            "location": "applied" if country else ""}


def _dedupe(rows: list[dict]) -> list[dict]:
    """Each URL once, in first-seen order; the spans of its later copies are kept on the first."""
    seen, out = {}, []
    for r in rows:
        if r["url"] not in seen:
            seen[r["url"]] = dict(r)
            out.append(seen[r["url"]])
        elif r.get("spans"):
            first = seen[r["url"]]
            first["spans"] = (first.get("spans") or []) + [s for s in r["spans"] if s not in (first.get("spans") or [])]
    return out