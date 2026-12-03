"""The fixer's product-box guard: internal links never go into a product box (CLAUDE.md). Its pattern once held
literal backspace characters where word boundaries belong, so data-asin, AAWP and Lasso boxes went unseen."""
from aeo.modules.fixer import BOX_MARK


def test_box_mark_sees_every_product_box_marker():
    for html in ('<div data-asin="B0TEST">', '<div data-asins="B1,B2">', '<div class="aawp aawp-tb">',
                 '<div class="lasso-container">', '<div class="product-box">', '<div class="amazon-box">'):
        assert BOX_MARK.search(html), html


def test_box_mark_has_no_control_characters():
    assert not any(ord(c) < 32 for c in BOX_MARK.pattern)
    assert not BOX_MARK.search('<p class="glasso">')            # a word boundary, not a substring


def test_hand_styled_callouts_are_not_prose():
    """Two live links landed in callouts (a 'budget pick' div with inline styles, a gutg-summary group)."""
    from aeo.modules.fixer import _prose, mask
    import re
    body = "<p>" + "Running text about training plans for a first marathon. " * 40 + "</p>"
    for box in ('<div style="background:linear-gradient(135deg,#fef3c7 0%,#fffbeb 100%);border-left:5px solid #eab308;padding:16px">',
                '<div class="wp-block-group gutg-summary">'):
        raw = body + box + "<p>Our budget pick: the half marathon training plan.</p></div>" + body
        masked = mask(raw)
        ps = list(re.finditer(r"<p\b([^>]*)>(.*?)</p>", raw, re.S))
        assert [_prose(raw, masked, m) for m in ps] == [True, False, True], box
