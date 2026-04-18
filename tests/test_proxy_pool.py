from __future__ import annotations

from bankruptcy_parser.parsers.proxy_pool import ProxyPool


def test_empty_pool_is_noop():
    pool = ProxyPool([])
    assert pool.is_empty
    assert pool.current == ""

    assert pool.rotate() == ""
    assert pool.current == ""


def test_single_proxy_stays_the_same():
    pool = ProxyPool(["http://only"])
    assert not pool.is_empty
    assert pool.current == "http://only"

    assert pool.rotate() == "http://only"


def test_multi_proxy_rotation_is_cyclic():
    pool = ProxyPool(["http://a", "http://b", "http://c"])
    assert pool.current == "http://a"
    assert pool.rotate() == "http://b"
    assert pool.rotate() == "http://c"
    assert pool.rotate() == "http://a"
    assert pool.current == "http://a"
