"""The conftest guard: a fetch a test forgot to stub fails like an unreachable host instead of reaching the internet."""
from aeo.http import fetch_as


def test_an_unstubbed_fetch_never_reaches_the_network():
    r = fetch_as("https://example.com/how-to-clean-shoes/", "Googlebot", timeout=5, tries=1)
    assert r.status == 0
