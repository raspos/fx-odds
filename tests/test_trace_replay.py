"""Replay the ECOS sample as a reader would, starting from the two downloads."""
import json
import sys
from datetime import date, datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "py"))
import ecos_evidence as ecos
import fetch
import fx_values
from data_trace import TraceError, encode, sha256
from publish_trace import build_document
from verify_fx import replay

SAMPLE = Path(__file__).parent / "fixtures/ecos-20261215.json"
DAY = date(2026, 12, 15)


@pytest.fixture(scope="module")
def downloads():
    evidence = json.loads(SAMPLE.read_bytes())
    usd = evidence["series"][0]["rows"]
    series = {"dates": [r[0] for r in usd], "usdkrw": [float(r[1]) for r in usd]}
    latest = dict(base_date="2026-12-15", prev_date="2026-12-14", prev_close=1331.5,
                  spot=1321.5, change=-10, change_pct=-0.751,
                  source="한국은행 ECOS", definition="731Y001 원/미국달러 매매기준율")
    doc, raw = build_document(latest, series, evidence, [], "a" * 40, "2026-12-15T15:00:00Z")
    return encode(doc), raw


def test_replay_without_production_calculator(downloads, monkeypatch):
    doc, raw = downloads
    monkeypatch.setattr(fx_values, "calculate", lambda *_: pytest.fail("production calculator called"))
    report = json.loads(doc)
    replay(report, raw)
    assert len(report["observations"]) == 48
    assert {r["key"]: r["value"] for r in report["records"]} == {
        "spot": 1321.5, "change": -10, "change_pct": -0.751, "jpy100": 816.57,
        "ytd_KRW": 8.58, "rank_KRW": 1, "ytd_CNY": 4.77, "rank_CNY": 2,
        "ytd_JPY": -3.38, "rank_JPY": 3, "ytd_TWD": -5.49, "rank_TWD": 4,
    }
    with pytest.raises(TraceError, match="RAW_HASH"):
        replay(report, raw + b" ")


@pytest.mark.parametrize("key,changes,code", [
    ("spot", {"id": "forged"}, "REPLAY_MISMATCH"),
    ("spot", {"inputs": ["missing"]}, "MISSING_INPUT"),
    ("spot", {"inputs": ["ECOS:731Y001:0000002:2026-12-15"]}, "REPLAY_MISMATCH"),
    ("jpy100", {"unit": "원/엔"}, "REPLAY_MISMATCH"),
    ("change", {"value": 10}, "CALC_MISMATCH"),
    ("change", {"comparison_date": "2026-12-11"}, "REPLAY_MISMATCH"),
    ("ytd_KRW", {"formula": "당일 ÷ 전년 말"}, "REPLAY_MISMATCH"),
    ("ytd_KRW", {"value": -7.9, "recalculated": -7.9}, "REPLAY_MISMATCH"),
    ("rank_KRW", {"value": 4, "recalculated": 4}, "REPLAY_MISMATCH"),
])
def test_result_tampering(downloads, key, changes, code):
    doc, raw = downloads
    report = json.loads(doc)
    next(r for r in report["records"] if r["key"] == key).update(changes)
    with pytest.raises(TraceError, match=code):
        replay(report, raw)


@pytest.mark.parametrize("mutate,code", [
    (lambda d: d["records"].pop(), "REPLAY_MISMATCH"),
    (lambda d: d["records"].append(dict(d["records"][0], id="extra", key="extra")), "REPLAY_MISMATCH"),
    (lambda d: d["records"].append(d["records"][0]), "DUPLICATE_RESULT"),
    (lambda d: d["observations"].append(d["observations"][0]), "DUPLICATE_INPUT"),
    (lambda d: d["source"].update(dataset="731Y003"), "RAW_MISMATCH"),
    (lambda d: d["observations"][0].update(value="99"), "RAW_MISMATCH"),
])
def test_report_tampering(downloads, mutate, code):
    doc, raw = downloads
    report = json.loads(doc)
    mutate(report)
    with pytest.raises(TraceError, match=code):
        replay(report, raw)


@pytest.mark.parametrize("mutate,code", [
    (lambda e: e.update(dataset="731Y003"), "WRONG_BASIS"),
    (lambda e: e["series"].pop(), "MISSING_SERIES"),
    (lambda e: e["series"][1]["rows"].pop(), "MISSING_SESSION"),
    (lambda e: e["series"][1].update(unit="엔"), "WRONG_UNIT"),
    (lambda e: e["series"][0]["rows"][-1].__setitem__(1, "0"), "INVALID_RATE"),
    (lambda e: e["series"][0]["rows"][-1].__setitem__(1, "999"), "RAW_MISMATCH"),
])
def test_rehashed_evidence(downloads, mutate, code):
    doc, raw = downloads
    report, evidence = json.loads(doc), json.loads(raw)
    mutate(evidence)
    raw = encode(evidence)
    report["raw_sha256"] = sha256(raw)
    with pytest.raises(TraceError, match=code):
        replay(report, raw)


@pytest.fixture
def api(monkeypatch):
    fixture = json.loads(SAMPLE.read_bytes())
    responses = {}
    for s in fixture["series"]:
        rows = [dict(STAT_CODE=fixture["dataset"], ITEM_CODE1=s["item"], ITEM_NAME1=s["name"],
                     UNIT_NAME=s["unit"], TIME=d.replace("-", ""), DATA_VALUE=v)
                for d, v, _ in s["rows"]]
        responses[s["item"]] = {"row": rows, "list_total_count": len(rows)}

    def get(url):
        assert "/731Y001/D/20251222/20261215/" in url
        return {"StatisticSearch": responses[url.rsplit("/", 1)[-1]]}

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 15, 15, tzinfo=tz)

    monkeypatch.setenv("ECOS_API_KEY", "offline-key")
    monkeypatch.setattr(fetch, "_ecos_json_try", get)
    monkeypatch.setattr(ecos, "datetime", Clock)
    return responses


def test_collector_matches_fixture_without_exposing_key(api):
    payload = ecos.collect(DAY, DAY)
    assert b"offline-key" not in encode(payload)
    expected = ecos.observations(json.loads(SAMPLE.read_bytes()))
    assert [(r["id"], r["value"]) for r in ecos.observations(payload)] == [
        (r["id"], r["value"]) for r in expected]
    api[ecos.TWD]["row"].pop()
    with pytest.raises(TraceError, match="INCOMPLETE_ECOS"):
        ecos.collect(DAY, DAY)


@pytest.mark.parametrize("bad", [dict(STAT_CODE="731Y003"), dict(ITEM_CODE1="0000001"),
                                 dict(ITEM_NAME1="원/일본엔(1엔)"), dict(ITEM_CODE2="other"),
                                 dict(UNIT_NAME="달러")])
def test_collector_rejects_wrong_metadata(api, bad):
    api[ecos.JPY]["row"][-1].update(bad)
    with pytest.raises(TraceError, match="ECOS_METADATA"):
        ecos.collect(DAY, DAY)
