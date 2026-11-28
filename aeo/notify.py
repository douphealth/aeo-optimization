"""Deliver posts to the report channel and DMs to the one owner.

Every post is always written to reports/<date>/<module>.md first. Delivery is optional and only to
destinations configured by environment variables (repository secrets):

  report channel   SLACK_WEBHOOK_URL | DISCORD_WEBHOOK_URL | TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID
  owner DM         SLACK_OWNER_WEBHOOK_URL | DISCORD_OWNER_WEBHOOK_URL | TELEGRAM_BOT_TOKEN + TELEGRAM_OWNER_CHAT_ID

A post counts as delivered only on an HTTP 2xx receipt. Nothing here can message anyone else, and
no message ever @-mentions anyone.
"""
from __future__ import annotations

import os
import re

import requests

DISABLED = {"value": False}


def disable() -> None:
    DISABLED["value"] = True


def _clean(lines: list[str]) -> str:
    text = "\n".join(lines)
    return re.sub(r"(?<![\w`])@(?=[A-Za-z])", "", text)   # never @-mention anyone


def _send(slack: str, discord: str, tg_chat: str, text: str) -> list[str]:
    receipts = []
    if DISABLED["value"]:
        return receipts
    slack_url, discord_url = os.environ.get(slack, ""), os.environ.get(discord, "")
    token, chat = os.environ.get("TELEGRAM_BOT_TOKEN", ""), os.environ.get(tg_chat, "")
    try:
        if slack_url:
            r = requests.post(slack_url, json={"text": text, "unfurl_links": False, "link_names": False}, timeout=30)
            receipts.append(f"slack:{r.status_code}") if r.ok else None
        if discord_url:
            r = requests.post(discord_url, json={"content": text[:1990], "allowed_mentions": {"parse": []}}, timeout=30)
            receipts.append(f"discord:{r.status_code}") if r.ok else None
        if token and chat:
            r = requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                              json={"chat_id": chat, "text": text[:4000], "disable_web_page_preview": True}, timeout=30)
            receipts.append(f"telegram:{r.status_code}") if r.ok else None
    except requests.RequestException:
        pass
    return receipts


def post(lines: list[str]) -> list[str]:
    """Post to the report channel. Returns delivery receipts (empty = not delivered)."""
    return _send("SLACK_WEBHOOK_URL", "DISCORD_WEBHOOK_URL", "TELEGRAM_CHAT_ID", _clean(lines))


def dm_owner(lines: list[str]) -> list[str]:
    """Private message to the configured owner only."""
    return _send("SLACK_OWNER_WEBHOOK_URL", "DISCORD_OWNER_WEBHOOK_URL", "TELEGRAM_OWNER_CHAT_ID", _clean(lines))


def configured() -> dict[str, bool]:
    return {
        "report": any(os.environ.get(k) for k in ("SLACK_WEBHOOK_URL", "DISCORD_WEBHOOK_URL")) or bool(os.environ.get("TELEGRAM_BOT_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID")),
        "owner": any(os.environ.get(k) for k in ("SLACK_OWNER_WEBHOOK_URL", "DISCORD_OWNER_WEBHOOK_URL")) or bool(os.environ.get("TELEGRAM_BOT_TOKEN") and os.environ.get("TELEGRAM_OWNER_CHAT_ID")),
    }
