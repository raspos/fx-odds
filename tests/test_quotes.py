import sys
from pathlib import Path
from datetime import datetime, timedelta
from unittest.mock import Mock
import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "py"))
import quote as q

NOW = datetime(2026, 12, 14, 11, 5, tzinfo=q.KST)


def response(code=200, **kwargs):
    meta = dict(symbol="KRW=X", currency="KRW", regularMarketPrice=1300, regularMarketTime=int(NOW.timestamp()))
    meta.update(kwargs)
    r = Mock(status_code=code, headers={})
    r.json.return_value = {"chart": {"result": [{"meta": meta}]}}
    return r


@pytest.fixture
def get(monkeypatch):
    mock = Mock(return_value=response())
    monkeypatch.setattr(q.requests, "get", mock)
    monkeypatch.setattr(q.time, "sleep", lambda _: None)
    return mock


def test_schedule_and_reuse(tmp_path, get):
    path = tmp_path / "quote.json"
    for now in [NOW.replace(hour=8), NOW.replace(hour=17), NOW.replace(day=13)]:
        assert q.collect(path, now) == "OUTSIDE_COLLECTION_WINDOW"
    get.assert_not_called()
    assert q.collect(path, NOW) == "UPDATED"
    saved = path.read_bytes()
    assert q.collect(path, NOW + timedelta(minutes=5)) == "ALREADY_CHECKED"
    assert get.call_count == 1
    assert q.collect(path, NOW + timedelta(minutes=20)) == "NO_NEW_QUOTE"
    get.return_value = response(regularMarketTime=int(NOW.timestamp()) + 60)
    assert q.collect(path, NOW + timedelta(hours=1)) == "NO_NEW_QUOTE"
    assert path.read_bytes() == saved


def test_extreme_valid_quote_is_not_clipped(tmp_path, get):
    get.return_value = response(regularMarketPrice=2650.5)
    path = tmp_path / "quote.json"
    assert q.collect(path, NOW) == "UPDATED"
    assert q.read_json(path)["price"] == 2650.5


@pytest.mark.parametrize("code", [401, 403, 429])
def test_persistent_provider_lock(code, tmp_path, get):
    path = tmp_path / "quote.json"
    get.return_value = response(code)
    assert q.collect(path, NOW) == "ACCESS_RESTRICTED"
    assert q.collect(path, NOW + timedelta(days=1)) == "SOURCE_BLOCKED"
    assert not path.exists() and get.call_count == 1
    get.return_value = response()
    assert q.collect(path, NOW, resume=True) == "UPDATED"
    assert not q.read_json(tmp_path / "quote-status.json")["blocked"]


@pytest.mark.parametrize("bad", [
    {"currency": "USD"}, {"regularMarketPrice": float("nan")}, {"symbol": "other"},
    {"regularMarketTime": int(NOW.timestamp()) + 1000}, {"regularMarketPrice": 0}
])
def test_reject_invalid_quotes_without_retry(tmp_path, get, bad):
    get.return_value = response(**bad)
    path = tmp_path / "quote.json"
    with pytest.raises(ValueError):
        q.collect(path, NOW)
    assert not path.exists() and get.call_count == 1


def test_limited_transport_retry(get):
    get.side_effect = [requests.Timeout(), response()]
    assert q.fetch()[0] == 1300 and get.call_count == 2


def test_malformed_lock_and_string_input_fail_closed(tmp_path, get):
    path = tmp_path / "quote.json"
    status = tmp_path / "quote-status.json"
    q.write(status, {})
    with pytest.raises(ValueError):
        q.collect(path, NOW)
    q.write(status, {"blocked": True})
    assert q.collect(path, NOW, resume="false") == "SOURCE_BLOCKED"
    get.assert_not_called()

def test_unchanged_delayed_quote_consumes_slot_without_touching_hold(tmp_path, get):
    path = tmp_path / "quote.json"
    lock = tmp_path / "quote-status.json"
    assert q.collect(path, NOW) == "UPDATED"
    snapshot = path.read_bytes()
    assert q.collect(path, NOW + timedelta(minutes=20)) == "NO_NEW_QUOTE"
    assert q.collect(path, NOW + timedelta(minutes=25)) == "ALREADY_CHECKED"
    assert get.call_count == 2
    assert path.read_bytes() == snapshot and not lock.exists()
    q.write(lock, {"blocked": True})
    assert q.collect(path, NOW + timedelta(minutes=26)) == "SOURCE_BLOCKED"
    assert get.call_count == 2
