"""Telegram Mini App sign-in: initData signature checks and session tokens.

MOCK: no Telegram servers. initData is built and signed here with a test bot
token, exactly as Telegram does, so the verifier is tested against the real
algorithm. No network, no MongoDB.
"""

import hashlib
import hmac
import json
from urllib.parse import urlencode

import pytest

from animedl.webapp import auth
from animedl.webapp import webapp_url

TOKEN = "123456:TEST-BOT-TOKEN"
NOW = 1_800_000_000.0


def _signed_init_data(token=TOKEN, *, auth_date=None, user=None, extra=None):
    fields = {
        "auth_date": str(int(NOW) if auth_date is None else auth_date),
        "query_id": "AAH",
        "user": json.dumps(user or {"id": 42, "first_name": "Ana", "username": "ana"},
                           separators=(",", ":")),
    }
    fields.update(extra or {})
    data_check = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    fields["hash"] = hmac.new(secret, data_check.encode(), hashlib.sha256).hexdigest()
    return urlencode(fields)


def test_valid_init_data_returns_the_user():
    user = auth.verify_init_data(_signed_init_data(), TOKEN, now=NOW)
    assert user["id"] == 42
    assert user["first_name"] == "Ana"


def test_tampered_user_is_rejected():
    good = _signed_init_data()
    tampered = good.replace("%22id%22%3A42", "%22id%22%3A43")
    assert tampered != good
    with pytest.raises(auth.AuthError):
        auth.verify_init_data(tampered, TOKEN, now=NOW)


def test_wrong_bot_token_is_rejected():
    with pytest.raises(auth.AuthError):
        auth.verify_init_data(_signed_init_data(), "999:OTHER", now=NOW)


def test_old_init_data_is_rejected():
    stale = _signed_init_data(auth_date=int(NOW) - auth.INIT_DATA_MAX_AGE - 5)
    with pytest.raises(auth.AuthError, match="expired"):
        auth.verify_init_data(stale, TOKEN, now=NOW)


def test_init_data_from_the_future_is_rejected():
    future = _signed_init_data(auth_date=int(NOW) + 3600)
    with pytest.raises(auth.AuthError):
        auth.verify_init_data(future, TOKEN, now=NOW)


def test_missing_hash_or_user_is_rejected():
    with pytest.raises(auth.AuthError, match="hash"):
        auth.verify_init_data("auth_date=1&user=%7B%7D", TOKEN, now=NOW)
    no_user = _signed_init_data(user={"first_name": "NoId"})
    with pytest.raises(auth.AuthError, match="user"):
        auth.verify_init_data(no_user, TOKEN, now=NOW)


def test_session_round_trip_and_expiry():
    token = auth.issue_session(42, TOKEN, now=NOW, ttl=100)
    assert auth.read_session(token, TOKEN, now=NOW + 10) == 42
    assert auth.read_session(token, TOKEN, now=NOW + 100) is None


def test_forged_or_foreign_session_is_refused():
    token = auth.issue_session(42, TOKEN, now=NOW)
    forged = "43." + token[len("42."):]          # same signature, different user
    assert forged != token
    assert auth.read_session(forged, TOKEN, now=NOW) is None
    assert auth.read_session(token, "999:OTHER", now=NOW) is None
    assert auth.read_session("garbage", TOKEN, now=NOW) is None
    assert auth.read_session("", TOKEN, now=NOW) is None


def test_session_needs_a_bot_token():
    with pytest.raises(auth.AuthError):
        auth.issue_session(42, "", now=NOW)


def test_webapp_url_requires_https_and_adds_the_app_path(monkeypatch):
    for var in ("WEB_APP_URL", "WEB_URL", "RENDER_EXTERNAL_URL"):
        monkeypatch.delenv(var, raising=False)
    assert webapp_url() == ""
    monkeypatch.setenv("WEB_URL", "http://plain.example")
    assert webapp_url() == ""
    monkeypatch.setenv("WEB_URL", "https://bot.example/")
    assert webapp_url() == "https://bot.example/app"
    monkeypatch.setenv("WEB_APP_URL", "https://app.example")
    assert webapp_url() == "https://app.example/app"
