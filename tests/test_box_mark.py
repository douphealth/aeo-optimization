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
