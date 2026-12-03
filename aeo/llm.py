"""Claude, through the official Anthropic SDK: drafting (answer-first intros, FAQs, outlines, titles,
Reddit replies) and the "claude" answer engine of the AI-answer tracker.

Credentials: ANTHROPIC_API_KEY (or any credential the SDK resolves on its own). Without one every
drafting call returns None and modules fall back to deterministic output, so nothing breaks.

Requests opt in to server-side refusal fallbacks ("fallbacks": "default"); if an account or
platform rejects that beta, the call is retried once without it.
"""
from __future__ import annotations

import json
import os
import threading
import time

FALLBACK_BETA = "server-side-fallback-2026-07-01"
WEB_SEARCH_TOOL = {"type": "web_search_20260209", "name": "web_search", "max_uses": 3}


def has_credentials() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN") or os.environ.get("ANTHROPIC_PROFILE"))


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


class Drafter:
    """Rate- and budget-limited drafting. `budget` caps calls per run (cost control)."""

    def __init__(self, model: str = "claude-opus-5-5", effort: str = "medium", budget: int = 40, log=print):
        self.model, self.effort, self.budget, self.log = model, effort, budget, log
        self.used = 0
        self.failures = 0
        self._lock = threading.Lock()

    @property
    def available(self) -> bool:
        return has_credentials() and self.used < self.budget and self.failures < 3

    def _take(self) -> bool:
        with self._lock:
            if not self.available:
                return False
            self.used += 1
            return True

    def json(self, system: str, prompt: str, schema: dict, max_tokens: int = 8000) -> dict | None:
        """One structured-output call. Returns the parsed object, or None (no key, budget spent, refusal, error)."""
        if not self._take():
            return None
        import anthropic
        try:
            resp = _create(
                model=self.model, max_tokens=max_tokens, system=system,
                output_config={"effort": self.effort, "format": {"type": "json_schema", "schema": schema}},
                messages=[{"role": "user", "content": prompt}],
            )
        except (anthropic.APIStatusError, anthropic.APIConnectionError) as exc:
            self.failures += 1
            self.log(f"  Claude draft failed: {type(exc).__name__}: {str(exc)[:160]}")
            return None
        if resp.stop_reason == "refusal":
            return None
        try:
            return json.loads(_text_of(resp))
        except ValueError:
            return None

    def text(self, system: str, prompt: str, max_tokens: int = 4000) -> str | None:
        if not self._take():
            return None
        import anthropic
        try:
            resp = _create(model=self.model, max_tokens=max_tokens, system=system,
                           output_config={"effort": self.effort},
                           messages=[{"role": "user", "content": prompt}])
        except (anthropic.APIStatusError, anthropic.APIConnectionError) as exc:
            self.failures += 1
            self.log(f"  Claude draft failed: {type(exc).__name__}: {str(exc)[:160]}")
            return None
        return None if resp.stop_reason == "refusal" else _text_of(resp)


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
