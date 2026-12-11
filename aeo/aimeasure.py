"""What kind of number each AI-visibility figure is (engine v18, docs/engine-contracts.md C27.H).

Every AI number the engine shows is one of three kinds, and is labelled so:

  sampled citation  an answer engine was asked (a provider call) and cited the site; it carries its provenance:
                    provider, model, prompt, locale and time (aeo/modules/answers.py rows, C20.A)
  referral          GA4 sessions whose source is an AI assistant (searchdata.ai_stream; aivis citation_evidence)
  proxy             what makes a citation possible or what a third party reports about it: index and crawler
                    eligibility, AI crawler access, Bing's AI Performance export

With `ai.provider: none` (owner decision 2026-12-09) nothing samples answers, so direct citation measurement is
unavailable and is said so (DIRECT_OFF); a referral or a proxy is never presented as a citation.

Opt-in sampling (`sites.yaml ai.sampling`, off by default): a fixed prompt set, locale, schedule, sample size and a
monthly cost cap, so samples compare over time. benchmark_plan() is a dry run: it says what would be asked and what it
would cost and never calls the network; sampling runs only when the provider is not none, sampling is enabled and the
cap is above 0. Standard library only.
"""
from __future__ import annotations

from datetime import date

SAMPLED, REFERRAL, PROXY = "sampled citation", "referral", "proxy"
KINDS = (SAMPLED, REFERRAL, PROXY)
DIRECT_OFF = "direct AI citation measurement: unavailable (owner decision 2026-12-09)"
PROVENANCE = ("provider", "model", "prompt", "locale", "time")

# the AI figures the engine reports, by name, and their kind
METRICS = {
    "answers.cited": SAMPLED, "answer_intel.share_of_voice": SAMPLED, "answer_intel.accuracy": SAMPLED,
    "aivis.citation_evidence": REFERRAL, "ga4.ai_sessions": REFERRAL, "outcomes.ai_referrals": REFERRAL,
    "impact.ai_referrals": REFERRAL, "geo.ai_visibility.sessions": REFERRAL,
    "bing_ai.citations": PROXY, "aivis.eligibility": PROXY, "crawler.ai_bots": PROXY, "geo.answer_extraction": PROXY,
    "impact.ai_citations": SAMPLED,
}
# v20 (C29.G): the measurement category of each figure, kept apart in every report and never added together. Crawl
# access and index eligibility are separate facts (a page can be open to AI crawlers and not indexed); the on-page
# heuristic is the engine's own reading, not something Google asks for.
CRAWL, INDEX, ANSWERS, REFERRALS, REVENUE = "crawl access", "index eligibility", "sampled answers", "referrals", "revenue"
THIRD_PARTY, ON_PAGE = "third-party report", "on-page heuristic"
CATEGORIES = (CRAWL, INDEX, ANSWERS, REFERRALS, REVENUE, THIRD_PARTY, ON_PAGE)
CATEGORY = {
    "answers.cited": ANSWERS, "answer_intel.share_of_voice": ANSWERS, "answer_intel.accuracy": ANSWERS,
    "impact.ai_citations": ANSWERS,
    "aivis.citation_evidence": REFERRALS, "ga4.ai_sessions": REFERRALS, "outcomes.ai_referrals": REFERRALS,
    "impact.ai_referrals": REFERRALS, "geo.ai_visibility.sessions": REFERRALS,
    "crawler.ai_bots": CRAWL, "aivis.eligibility": INDEX, "geo.ai_visibility.index_and_crawl": INDEX,
    "bing_ai.citations": THIRD_PARTY, "geo.answer_extraction": ON_PAGE, "geo.ai_visibility.answer_first": ON_PAGE,
    "revenue.per_visit": REVENUE, "revenue.affiliate_clicks": REVENUE,
}
# Google Search (docs/google-2026.md): AI features need no llms.txt, no special AI markup or schema and no chunking or
# rewriting for AI. The engine still writes llms.txt for other consumers; it is never a Google lever in any report.
GOOGLE_NOT_NEEDED = ("llms.txt", "special AI markup or schema", "chunking or rewriting content for AI")
GOOGLE_NOTE = ("not Google ranking levers (Google: AI features need none of them): " + ", ".join(GOOGLE_NOT_NEEDED)
               + "; llms.txt is still written for other answer engines")
SCHEDULES = ("weekly", "monthly")
DEFAULT_SAMPLING = {"enabled": False, "monthly_cost_cap_usd": 0.0, "sample_size": 0, "prompts": [], "locale": "en-US",
                    "schedule": "monthly", "est_cost_per_call_usd": 0.02}


def category_of(metric: str) -> str:
    """The measurement category of a named figure; an unknown name is an on-page heuristic (never a measurement)."""
    return CATEGORY.get(metric, ON_PAGE)


def kind_of(metric: str) -> str:
    """The kind of a named AI figure; an unknown name is a proxy (never assumed to be a citation)."""
    return METRICS.get(metric, PROXY)


def sampling(cfg) -> dict:
    """sites.yaml ai.sampling merged over DEFAULT_SAMPLING and checked. `active` only when the provider is not none,
    sampling is enabled, the cap is above 0 and there is at least one prompt and a sample size above 0."""
    raw = ((getattr(cfg, "raw", {}) or {}).get("ai") or {}).get("sampling") or {}
    if not isinstance(raw, dict):
        raise ValueError("ai.sampling in sites.yaml must be a mapping")
    s = {**DEFAULT_SAMPLING, **{k: v for k, v in raw.items() if k in DEFAULT_SAMPLING}}
    s["enabled"] = bool(s["enabled"])
    s["monthly_cost_cap_usd"] = max(0.0, float(s["monthly_cost_cap_usd"] or 0))
    s["sample_size"] = max(0, int(s["sample_size"] or 0))
    s["prompts"] = [str(p).strip() for p in s["prompts"] or [] if str(p).strip()]
    if s["schedule"] not in SCHEDULES:
        raise ValueError(f"ai.sampling.schedule must be one of {', '.join(SCHEDULES)}")
    off = getattr(cfg, "ai_off", True)
    why = ("AI provider none (owner decision 2026-12-09)" if off else "sampling not enabled" if not s["enabled"]
           else "no monthly cost cap" if s["monthly_cost_cap_usd"] <= 0 else "no prompts" if not s["prompts"]
           else "sample size 0" if not s["sample_size"] else "")
    return {**s, "active": not why, "why_not": why}


def direct_status(cfg) -> str:
    """One line on direct (sampled) citation measurement for reports and the dashboard."""
    s = sampling(cfg)
    if getattr(cfg, "ai_off", True):
        return DIRECT_OFF
    return "direct AI citation measurement: sampled (ai.sampling)" if s["active"] else \
        f"direct AI citation measurement: unavailable ({s['why_not']})"


def benchmark_plan(cfg, day: date) -> dict:
    """The repeatable competitor benchmark as a dry run: the fixed prompt set, locale, schedule and sample size, the
    calls a month and their est. cost against the cap. Never calls a provider or the network."""
    s = sampling(cfg)
    runs = 4 if s["schedule"] == "weekly" else 1
    calls = len(s["prompts"]) * s["sample_size"] * runs
    est = round(calls * float(s["est_cost_per_call_usd"]), 2)
    over = s["monthly_cost_cap_usd"] > 0 and est > s["monthly_cost_cap_usd"]
    return {"day": str(day), "would_run": s["active"] and not over, "why_not": s["why_not"] or ("over the monthly cost cap" if over else ""),
            "prompts": s["prompts"], "locale": s["locale"], "schedule": s["schedule"], "sample_size": s["sample_size"],
            "calls_per_month": calls, "est_cost_usd": est, "cap_usd": s["monthly_cost_cap_usd"],
            "provenance": list(PROVENANCE), "network": False}


def section(cfg) -> dict:
    """The `measurement` block geo writes on every site: the direct status and the kind of each figure it shows."""
    return {"direct_citations": direct_status(cfg), "kinds": {m: k for m, k in sorted(METRICS.items())},
            "categories": {m: c for m, c in sorted(CATEGORY.items())}, "google": GOOGLE_NOTE,
            "rule": "a referral or a proxy is never a citation; sampled citations carry provider, model, prompt, locale and time"}
