"""v24: Tier A's weekly section checks (inside `select`) took 166.9 s on gearuptofit on 2026-12-16. Call counters,
never wall time."""
import re

from aeo.modules import fixer, refresh as R, tier_a as TA


class _Spy:
    def __init__(self, pat):
        self.pat, self.spans = pat, []

    def search(self, s, pos=0, endpos=None):
        endpos = len(s) if endpos is None else endpos
        self.spans.append(endpos - pos)
        return self.pat.search(s, pos, endpos)


def _reference(text):
    """origin/main's sentences(): ABBREVIATION searched on the whole prefix."""
    out, n, start = [], len(text), 0
    while start < n and text[start] == " ":
        start += 1
    for m in fixer.SENTENCE_END.finditer(text):
        if m.end() <= start or fixer.ABBREVIATION.search(text[:m.start()]):
            continue
        out.append((start, m.end()))
        start = m.end()
        while start < n and text[start] == " ":
            start += 1
    end = len(text.rstrip())
    if start < end:
        out.append((start, end))
    return out


def test_sentence_split_searches_only_the_end_of_the_text_and_splits_the_same(monkeypatch):
    text = " ".join(f"Sentence {i} costs 5 oz. Then Dr. Smith said e.g. This. A. Lincoln ran in. Next one." for i in range(60))
    spy = _Spy(fixer.ABBREVIATION)
    monkeypatch.setattr(fixer, "ABBREVIATION", spy)
    got = TA.sentences(text)
    assert max(spy.spans) <= 16, "the abbreviation test must not rescan the whole prefix per sentence end"
    monkeypatch.setattr(fixer, "ABBREVIATION", spy.pat)
    assert got == _reference(text)
    for s in ["A. B.", "No. 5 is it. Yes.", "x e.g. Y.", "I.e. It. Ok.", "Hi.", " Mr. X went. Done!"]:
        assert TA.sentences(s) == _reference(s)


def test_section_checks_split_the_text_once_and_test_empty_sections_cheaply(monkeypatch):
    rows = "".join(f"<tr><td>Weight {c}</td><td>{i}.5 lbs</td></tr>" for i, c in enumerate("ABCDEFGH"))
    body = "<div>" + "Plain words go here. " * 2000 + "</div>"          # not a <p>: the table check skips it
    html_ = f"<h2>One</h2>{body}<h2>Two</h2><table>{rows}</table><p>Weight A is 9 lbs here.</p><h2>Two</h2><h2>Three</h2>"
    calls, scanned = [], []
    real_sent, real_vis = TA.sentences, R.visible
    monkeypatch.setattr(TA, "sentences", lambda t: calls.append(1) or real_sent(t))

    def vis(raw, start=0, end=None, masked=None, **kw):
        txt, pos = real_vis(raw, start, end, masked, **kw)
        scanned.append(len(txt))
        return txt, pos
    monkeypatch.setattr(R, "visible", vis)
    found = TA.section_findings(html_)
    assert len(calls) == 1, "one sentence split per post, not one per table row"
    assert max(scanned) < 100, "an emptiness test never builds the visible text of a whole section"
    assert {f["type"] for f in found} == {"empty_section", "duplicate_heading", "contradiction"}
