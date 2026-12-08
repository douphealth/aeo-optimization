"""Before/after previews of content drafts: reports/<day>/previews/<refresh id>.html.

Text only (the page's visible text, one block per paragraph, heading, list item or table row), every character
escaped, no script, no style and no outside resource, so the file is safe to open from the repository and from the
dashboard (aeo/site.py copies the last 14 days to dist/previews/, under the dashboard's own Content-Security-Policy).
Changed blocks are shown side by side with the words that go struck (<del>) and the words that come underlined
(<ins>); one unchanged block of context on each side.
"""
from __future__ import annotations

import difflib
import html as H
import re
from datetime import date

from .. import store

CONTEXT = 1


def _blocks(text: str) -> list[str]:
    return [" ".join(b.split()) for b in re.split(r"\n\s*\n", text or "") if b.strip()]


def _words(a: str, b: str) -> tuple[str, str]:
    """Word-level diff of one changed block: (before html, after html)."""
    aw, bw = a.split(), b.split()
    left, right = [], []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, aw, bw, autojunk=False).get_opcodes():
        x, y = H.escape(" ".join(aw[i1:i2])), H.escape(" ".join(bw[j1:j2]))
        if op == "equal":
            left.append(x)
            right.append(y)
        else:
            if x:
                left.append(f"<del>{x}</del>")
            if y:
                right.append(f"<ins>{y}</ins>")
    return " ".join(left), " ".join(right)


def _cell(text: str) -> str:
    t = text[2:].strip() if text.startswith("## ") else text
    esc = H.escape(t)
    return f"<strong>{esc}</strong>" if text.startswith("## ") else esc


def render(rec: dict, before: str, after: str) -> str:
    """The preview document for one refresh record, from the page text before and after (refresh.page_text)."""
    a, b = _blocks(before), _blocks(after)
    rows: list[str] = []
    n = 0
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        n += 1
        rows.append(f"<tr><th colspan=\"2\">Change {n}</th></tr>")
        for k in range(max(0, i1 - CONTEXT), i1):
            rows.append(f"<tr><td>{_cell(a[k])}</td><td>{_cell(a[k])}</td></tr>")
        old, new = a[i1:i2], b[j1:j2]
        for k in range(max(len(old), len(new))):
            x, y = (old[k] if k < len(old) else ""), (new[k] if k < len(new) else "")
            if x and y:
                l, r = _words(x.removeprefix("## "), y.removeprefix("## "))
            else:
                l = f"<del>{_cell(x)}</del>" if x else ""
                r = f"<ins>{_cell(y)}</ins>" if y else ""
            rows.append(f"<tr><td>{l}</td><td>{r}</td></tr>")
        for k in range(i2, min(len(a), i2 + CONTEXT)):
            rows.append(f"<tr><td>{_cell(a[k])}</td><td>{_cell(a[k])}</td></tr>")
    url = str(rec.get("url") or "")
    head = (f"<!DOCTYPE html>\n<html lang=\"en\"><head><meta charset=\"utf-8\"><meta name=\"robots\" content=\"noindex\">"
            f"<title>Preview {H.escape(str(rec.get('id', '')))}</title></head><body>\n"
            f"<h1>Before and after: {H.escape(url)}</h1>\n"
            f"<p>Draft <code>{H.escape(str(rec.get('id', '')))}</code> ({H.escape(str(rec.get('source', '')))}), "
            f"{H.escape(str(rec.get('created', '')))}. Struck words go, underlined words come. Text only: the page's "
            f"images, links and layout are not shown and do not change unless an edit says so.</p>\n")
    why = f"<p>Why: {H.escape(str(rec.get('why') or ''))}</p>\n" if rec.get("why") else ""
    nums = rec.get("numbers_to_check") or []
    check = (f"<p>Numbers to fact-check: {H.escape(', '.join(map(str, nums)))}</p>\n" if nums else "")
    asks = [e for e in rec.get("evidence_needed") or [] if isinstance(e, dict)]
    ev = ("<p>Evidence asked of you:</p><ul>" + "".join(
        f"<li>{H.escape(str(e.get('id', '')))}: {H.escape(str(e.get('ask', '')))} (under “{H.escape(str(e.get('anchor', '')))}”)</li>"
        for e in asks) + "</ul>\n") if asks else ""
    seo = "".join(f"<p>{label}: {H.escape(str(rec.get(k)))}</p>\n" for k, label in
                  (("seo_title", "SEO title"), ("meta_description", "Meta description")) if rec.get(k))
    table = ("<table>\n<tr><th>Before</th><th>After</th></tr>\n" + "\n".join(rows) + "\n</table>\n") if rows else \
        "<p>No visible text changes.</p>\n"
    return head + why + check + ev + seo + table + "</body></html>\n"


def write(rec: dict, before: str, after: str, day: date) -> str:
    """Write the preview and return its path relative to the store (reports/<day>/previews/<id>.html)."""
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", str(rec.get("id") or "draft"))[:120] + ".html"
    p = store.path("reports", str(day), "previews", name)
    store.write_text(p, render(rec, before, after))
    return f"reports/{day}/previews/{name}"
