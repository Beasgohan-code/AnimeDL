"""One-time download handoff tokens: single use, owner-only, expiry, size limit."""

import pytest

from animedl.webapp import handoff


@pytest.fixture(autouse=True)
def _clean():
    handoff._reset_for_tests()
    yield
    handoff._reset_for_tests()


def test_token_fits_telegram_start_limit_and_is_url_safe():
    token = handoff.create(5, "animepahe:frieren", 3, now=1000)
    assert len(token) <= 64
    assert handoff.TOKEN_RE.match(token)


def test_redeem_once_for_the_same_user():
    token = handoff.create(5, "animepahe:frieren", 3, now=1000)
    assert handoff.redeem(token, 5, now=1001) == {"series_id": "animepahe:frieren", "episode_index": 3}
    assert handoff.redeem(token, 5, now=1002) is None  # single use


def test_another_user_cannot_redeem_and_the_link_is_burned():
    token = handoff.create(5, "animepahe:frieren", 3, now=1000)
    assert handoff.redeem(token, 6, now=1001) is None
    assert handoff.redeem(token, 5, now=1002) is None  # burned by the wrong user


def test_expired_link_is_refused():
    token = handoff.create(5, "animepahe:frieren", 3, now=1000)
    assert handoff.redeem(token, 5, now=1000 + handoff.TTL_SECONDS + 1) is None


def test_malformed_or_unknown_tokens_are_refused():
    assert handoff.redeem("", 5) is None
    assert handoff.redeem("short", 5) is None
    assert handoff.redeem("x" * 40, 5) is None
    assert handoff.redeem(None, 5) is None  # type: ignore[arg-type]


def test_store_is_bounded():
    for i in range(handoff.MAX_ENTRIES + 50):
        handoff.create(1, f"s:{i}", 0, now=1000)
    assert len(handoff._entries) <= handoff.MAX_ENTRIES
