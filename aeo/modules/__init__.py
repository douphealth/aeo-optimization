"""The AEO skills as runnable modules. Every module takes a Ctx and one Site, and:

- reads and writes only its own records (see aeo/store.py),
- writes its post to reports/<date>/<module>.md, "Do next" first, within the skill's line cap,
- delivers the post (and at most one owner DM where the skill allows one) when a destination is set.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Callable

from .. import notify, store
from ..config import Config, Site
from ..llm import Drafter


@dataclass
class Ctx:
    cfg: Config
    day: date
    drafter: Drafter
    log: Callable = print
    deliver: bool = True
    results: dict = field(default_factory=dict)

    @property
    def owner(self) -> str:
        return self.cfg.owner

    def link(self, rel: str) -> str:
        """A link to a file in the repository on GitHub (or the relative path without a repository)."""
        if self.cfg.repository:
            return f"https://github.com/{self.cfg.repository}/blob/main/{rel}"
        return rel

    def master_link(self, site: Site, section: str = "") -> str:
        anchor = ("#" + section.lower().replace(" ", "-")) if section else ""
        return self.link(f"master/{site.domain}.md") + anchor


def publish(ctx: Ctx, module: str, site: Site, lines: list[str], limit: int = 12) -> dict:
    lines = store.cap(lines, limit)
    path = store.write_post(ctx.day, module, site.domain, lines)
    receipts = notify.post([f"[{site.name}]"] + lines) if ctx.deliver else []
    return {"path": str(path), "receipts": receipts, "lines": lines}


def owner_dm(ctx: Ctx, module: str, site: Site, lines: list[str], limit: int = 4) -> dict:
    lines = store.cap(lines, limit)
    path = store.write_post(ctx.day, f"{module}-dm", site.domain, lines)
    receipts = notify.dm_owner([f"[{site.name}]"] + lines, source=f"reports/{ctx.day}/{module}-dm.md") if ctx.deliver else []
    return {"path": str(path), "receipts": receipts, "lines": lines}
