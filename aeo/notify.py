"""Deliver posts to the report channel and DMs to the one owner.

Every post is always written to reports/<date>/<module>.md first. Delivery is optional and only to
destinations configured by environment variables (repository secrets):

  report channel   SLACK_WEBHOOK_URL | DISCORD_WEBHOOK_URL | TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID
  owner DM         SLACK_OWNER_WEBHOOK_URL | DISCORD_OWNER_WEBHOOK_URL | TELEGRAM_BOT_TOKEN + TELEGRAM_OWNER_CHAT_ID

A post counts as delivered only on an HTTP 2xx receipt. Nothing here can message anyone else, and
no message ever @-mentions anyone.

Owner inbox without a delivery secret: when no owner-DM channel is set and the engine runs in GitHub Actions, the
DM text is held for the run slot instead and `flush_inbox` adds it as ONE comment to the repository's open issue
titled "AEO inbox" (label aeo-inbox; created when missing) with the workflow's own GITHUB_TOKEN. The repository is
public, so the comment carries only the DM lines the engine already commits to reports/<date>/<module>-dm.md,
scrubbed again here: no e-mail address, no line about logins, passwords, tokens or keys (the report file path is
given instead), no value of a secret in this run's environment and no @-mention. Outside Actions nothing is held.
"""
from __future__ import annotations

import os
import re

import requests

DISABLED = {"value": False}
INBOX: list[dict] = []              # owner DMs held for this run slot's inbox comment: {"text", "source"}
INBOX_POSTED: set[str] = set()      # run slots that already have their comment (at most one each)
INBOX_TITLE = "AEO inbox"
INBOX_LABEL = "aeo-inbox"
INBOX_MAX = 60000                   # GitHub's comment limit is 65,536 characters
GITHUB_API = "https://api.github.com"
REPO_SLUG = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PRIVATE = re.compile(r"\bpass(word|wd|phrase|code)|secret|token|api[ _-]?key|credential|\blog ?in\b|\blogins\b|"
                     r"\bsign[ -]?in\b|\b2fa\b|\botp\b|one[- ]time code|webhook|bearer|authori[sz]ation|"
                     r"application password|WP_AUTH", re.I)
SECRET_ENV = re.compile(r"TOKEN|SECRET|KEY|PASSWORD|WEBHOOK|AUTH|CREDENTIAL|SERVICE_ACCOUNT", re.I)
QUERY = re.compile(r"(https?://[^\s?#]+)\?[^\s#]*")
USERINFO = re.compile(r"(https?://)[^/\s@]+@")
MENTION = re.compile(r"(?<![\w`])@(?=[A-Za-z0-9])")   # GitHub logins may start with a digit
ISSUE_REF = re.compile(r"(?<![\w&/#\\])#(?=\d)")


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


def dm_owner(lines: list[str], source: str = "") -> list[str]:
    """Private message to the configured owner only. Without an owner channel, in GitHub Actions, the text is held
    for this run slot's inbox comment (`flush_inbox`); `source` is the committed report file it was written to."""
    text = _clean(lines)
    if DISABLED["value"]:
        return []
    if not configured()["owner"] and inbox_available():
        INBOX.append({"text": text, "source": source})
        return []
    return _send("SLACK_OWNER_WEBHOOK_URL", "DISCORD_OWNER_WEBHOOK_URL", "TELEGRAM_OWNER_CHAT_ID", text)


def configured() -> dict[str, bool]:
    return {
        "report": any(os.environ.get(k) for k in ("SLACK_WEBHOOK_URL", "DISCORD_WEBHOOK_URL")) or bool(os.environ.get("TELEGRAM_BOT_TOKEN") and os.environ.get("TELEGRAM_CHAT_ID")),
        "owner": any(os.environ.get(k) for k in ("SLACK_OWNER_WEBHOOK_URL", "DISCORD_OWNER_WEBHOOK_URL")) or bool(os.environ.get("TELEGRAM_BOT_TOKEN") and os.environ.get("TELEGRAM_OWNER_CHAT_ID")),
    }


# ---------------- owner inbox: one GitHub issue, one comment per run slot ----------------

def inbox_available() -> bool:
    """In GitHub Actions with the workflow's token and repository: the inbox issue can be written."""
    return (os.environ.get("GITHUB_ACTIONS") == "true" and bool(os.environ.get("GITHUB_TOKEN", "").strip())
            and bool(REPO_SLUG.match(os.environ.get("GITHUB_REPOSITORY", ""))))


def inbox_in_use() -> bool:
    """Owner DMs go to the inbox issue: no owner channel is set and the inbox can be written."""
    return not configured()["owner"] and inbox_available()


def public_text(text: str, source: str = "") -> str:
    """`text` as it may appear in the public repository: secret values of this run's environment, e-mail addresses,
    URL query strings and @-mentions taken out, and a line about logins, passwords, tokens or keys replaced by a
    pointer to the committed report file."""
    for k, v in os.environ.items():
        v = (v or "").strip()
        if len(v) >= 6 and SECRET_ENV.search(k) and v in text:
            text = text.replace(v, "[left out]")
    out = []
    where = f" (see {source})" if source else ""
    for line in text.splitlines():
        if PRIVATE.search(line):
            out.append(f"(a line about access is left out of this public issue{where})")
            continue
        line = EMAIL.sub("[e-mail left out]", USERINFO.sub(r"\1", line))
        # `#12` would link (and cross-reference) issue 12 of this repository: shown as text instead
        out.append(ISSUE_REF.sub(r"\\#", MENTION.sub("", QUERY.sub(r"\1", line))))
    return _clean(out)


def _gh(method: str, path: str, **kw):
    headers = {"authorization": f"Bearer {os.environ['GITHUB_TOKEN'].strip()}", "accept": "application/vnd.github+json",
               "x-github-api-version": "2022-11-28", "user-agent": "aeo-engine"}
    return requests.request(method, f"{GITHUB_API}/repos/{os.environ['GITHUB_REPOSITORY']}{path}", headers=headers, timeout=30, **kw)


def _inbox_issue() -> int | None:
    """The open "AEO inbox" issue's number (the oldest when there are several), created with its label when there is
    none. Only an issue that carries the label counts: on a public repository anyone can open an issue with that
    title, but only someone with write access can label it."""
    r = _gh("GET", "/issues", params={"state": "open", "labels": INBOX_LABEL, "per_page": 100, "sort": "created", "direction": "asc"})
    if not r.ok:
        return None
    for it in r.json() or []:
        if isinstance(it, dict) and "pull_request" not in it and it.get("title") == INBOX_TITLE and isinstance(it.get("number"), int):
            return it["number"]
    _gh("POST", "/labels", json={"name": INBOX_LABEL, "color": "2b6a59",
                                 "description": "The AEO engine's messages for the owner (no delivery channel set)"})   # 422 when it exists
    c = _gh("POST", "/issues", json={"title": INBOX_TITLE, "labels": [INBOX_LABEL], "body": (
        "The AEO engine adds one comment here per run when something waits for the owner and no Telegram, Slack or "
        "Discord owner channel is set. Each comment repeats what the engine already commits to reports/<date>/<module>-dm.md. "
        "To decide, comment here (or open a new issue) with one command per line, for example `/done 12` or `/reject r-…`.")})
    if not c.ok:
        return None
    n = (c.json() or {}).get("number")
    return n if isinstance(n, int) else None


def flush_inbox(slot: str, day) -> dict | None:
    """Post this run slot's held owner DMs as one comment on the inbox issue. None when nothing was held or the inbox
    is not available (outside Actions, or a DM channel is set); otherwise {"issue", "status"} or {"error"}."""
    held, INBOX[:] = list(INBOX), []
    key = f"{day}-{slot}"
    if not held or DISABLED["value"] or not inbox_in_use() or key in INBOX_POSTED:
        return None
    INBOX_POSTED.add(key)
    parts = [f"**{day} · {slot}** · {len(held)} message{'s' * (len(held) != 1)} for the owner"]
    for m in held:
        parts.append(public_text(m["text"], m["source"]) + (f"\n\n(from {m['source']})" if m["source"] else ""))
    body = "\n\n---\n\n".join(parts)
    if len(body) > INBOX_MAX:
        body = body[:INBOX_MAX] + f"\n\n(cut at {INBOX_MAX:,} characters: the whole text is in reports/{day}/)"
    try:
        n = _inbox_issue()
        if n is None:
            return {"error": "the inbox issue could not be found or created"}
        r = _gh("POST", f"/issues/{n}/comments", json={"body": body})
        return {"issue": n, "status": r.status_code} if r.ok else {"issue": n, "error": f"HTTP {r.status_code}"}
    except (requests.RequestException, ValueError) as exc:
        return {"error": type(exc).__name__}
