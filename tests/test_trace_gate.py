"""Regression tests against ECOS and publication failure paths. No network access."""
import json
import sqlite3
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "py"))
import publish_trace as gate
from data_trace import TraceError, encode, validate_schema
from trace_status import record


@pytest.fixture
def release():
    raw = gate.read(ROOT / "tests/fixtures/ecos-20261215.json")
    usd = raw["series"][0]["rows"]
    series = {"dates": [d for d, _, _ in usd], "usdkrw": [float(v) for _, v, _ in usd]}
    latest = {"base_date": "2026-12-15", "spot": 1321.5, "change": -10.0, "change_pct": -0.751,
              "prev_date": "2026-12-14", "prev_close": 1331.5, "definition": "ECOS 731Y001 매매기준율",
              "source": "한국은행 ECOS"}
    return latest, series, raw


def run(release):
    return gate.build_document(*release, [], "test", "2026-12-15T15:10:00+00:00")[0]


@pytest.mark.parametrize("n,reason", [(4, "RELEASE_DATE"), (1, "MISSING_SESSION")])
def test_new_session_must_still_block_and_can_only_request_fresh_data(release, n, reason):
    previous = run(release)
    raw = release[2]
    today = "2026-12-16"
    raw.update(base_date="2026-12-15", as_of=today)
    for item in raw["series"][:n]:
        item["rows"].append([today, "1335.7", "2026-12-16T03:30:00+00:00"])
    with pytest.raises(TraceError, match=reason):
        run(release)
    original = encode(raw)
    assert gate.new_session_during_collection(raw, previous, today)
    assert encode(raw) == original
    assert not gate.new_session_during_collection(raw, None, today)
    raw["series"][0]["rows"][-2][1] = "1"
    assert not gate.new_session_during_collection(raw, previous, today)
    raw["series"][0]["rows"].pop(-2)
    assert not gate.new_session_during_collection(raw, previous, today)


def test_prior_hold_cannot_be_downgraded_to_calendar_wait(tmp_path):
    for prior, expected in [("verified", "ECOS_PENDING"), ("delayed", "TRACE_BLOCKED")]:
        state = dict(status=prior, base_date="2026-12-15", last_success_at="2026-12-15T13:00:00Z")
        (tmp_path / "status.json").write_bytes(encode(state))
        result = record(tmp_path, tmp_path, "ECOS_PENDING")
        assert result["status"] == "delayed" and result["error_code"] == expected
        assert result["base_date"] == state["base_date"]
        assert result["last_success_at"] == state["last_success_at"]


@pytest.mark.parametrize("bad", [
    {"spot": 1322.3}, {"prev_close": 1322.3}, {"change": 10}, {"change_pct": 0.751},
    {"prev_date": "2026-12-13"}, {"prev_date": "2026-12-11"}, {"base_date": "2026-12-16"},
    {"source": "Yahoo Finance"}, {"definition": "ECOS 731Y003 15:30 종가"},
])
def test_reject_headline_errors(release, bad):
    release[0].update(bad)
    with pytest.raises(TraceError):
        run(release)


def test_calendar_and_large_move(release):
    latest, series, raw = release
    # Friday -> Monday, with a deliberately extreme but internally consistent quote.
    for item in raw["series"]:
        item["rows"].pop()
    series["dates"].pop()
    series["usdkrw"].pop()
    raw["series"][0]["rows"][-1][1] = "3100"
    series["usdkrw"][-1] = 3100
    latest.update(base_date="2026-12-14", prev_date="2026-12-11", prev_close=1319.6,
                  spot=3100, change=1780.4, change_pct=round(1780.4 / 1319.6 * 100, 3))
    assert run(release)["records"][0]["value"] == 3100


def test_chart_cannot_diverge(release):
    release[1]["usdkrw"][-1] = 1322.3
    with pytest.raises(TraceError, match="SERIES_PRICE"):
        run(release)


def test_gap_in_one_currency_is_not_a_holiday(release):
    release[2]["series"][1]["rows"].pop()
    with pytest.raises(TraceError, match="MISSING_SESSION"):
        run(release)


def test_ledger_cross_check(tmp_path, release):
    from fetch import ECOS_ITEMS
    rows = gate.observations(release[2])
    db = tmp_path / "ledger.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE obs(series,observed_date,value,source,available_at)")
    con.executemany("INSERT INTO obs VALUES(?,?,?,?,?)", [
        (ECOS_ITEMS[o["item"]][0], o["date"], float(o["value"]), "ecos", o["date"])
        for o in rows if o["item"] == gate.USD or o["date"] < "2026-12-15"])
    con.commit()
    gate.check_ledger(db, rows, "2026-12-15")
    # An all-series gap on a known publication date cannot be disguised as a holiday.
    with pytest.raises(TraceError, match="EXTRA_SESSION"):
        gate.check_ledger(db, [r for r in rows if r["date"] != "2025-12-31"], "2026-12-15")
    for mutation, error in [("source='yahoo'", "LEDGER_BASIS"), ("value=value/100", "LEDGER_MISMATCH")]:
        con.execute(f"UPDATE obs SET {mutation} WHERE observed_date='2026-12-14'")
        con.commit()
        with pytest.raises(TraceError, match=error):
            gate.check_ledger(db, rows, "2026-12-15")
        con.execute("UPDATE obs SET source='ecos'")
        con.commit()
    con.close()


def test_previous_release_covers_cross_rates_outside_sqlite(release):
    previous = run(release)
    current = run(release)
    row = next(o for o in current["observations"] if o["item"] == "0000002" and o["date"] == "2026-12-15")
    row["value"] = "816.58"
    with pytest.raises(TraceError, match="UNRECORDED_REVISION"):
        gate.check_previous(previous, current)
    current["corrections"].append({"id": row["id"], "before": "816.57", "after": "816.58",
                                   "date": "2026-12-16", "reason": "test"})
    gate.check_previous(previous, current)
    with pytest.raises(TraceError, match="CORRECTION_REWRITE"):
        gate.check_previous(current, previous)
    with pytest.raises(TraceError, match="RELEASE_ROLLBACK"):
        gate.check_previous(current, dict(current, base_date="2026-12-14"))


def test_historical_rates_require_a_matching_correction():
    old, new = sqlite3.connect(":memory:"), sqlite3.connect(":memory:")
    for con in (old, new):
        con.execute("CREATE TABLE obs(series,observed_date,value)")
    old.execute("INSERT INTO obs VALUES('ecos:KRW_per_USD','2026-01-02',1434.9)")
    with pytest.raises(TraceError, match="HISTORY_REMOVED"):
        gate.check_existing_rates(old, new, [])
    new.execute("INSERT INTO obs VALUES('ecos:KRW_per_USD','2026-01-02',1435.1)")
    with pytest.raises(TraceError, match="UNRECORDED_REVISION"):
        gate.check_existing_rates(old, new, [])
    gate.check_existing_rates(old, new, [{"id": "ECOS:731Y001:0000001:2026-01-02",
                                        "before": "1434.9", "after": "1435.1"}])
    old.close()
    new.close()


def test_failed_deploy_preserves_last_success(tmp_path, release):
    dest, source = tmp_path / "status", tmp_path / "candidate"
    dest.mkdir()
    source.mkdir()
    first = record(dest, source, "UPDATE_FAILED")
    validate_schema("trace-status", first)
    assert first["base_date"] is None
    report = run(release)
    checked = report["checked_at"]
    status = dict(schema_version="1.0", project_id="fx-odds", service_type="watch", status="verified",
                  base_date=report["base_date"], checked_at=checked, last_success_at=checked, error_code=None,
                  report_url="https://fx.databrew.co.kr/data/trace.json")
    for name, value in [("trace.json", report), ("trace-raw.json", release[2]), ("trace-status.json", status)]:
        (source / name).write_bytes(encode(value))
    validate_schema("trace-status", record(dest, source))
    (source / "trace.json").write_text("invalid")
    for error in ["TRACE_BLOCKED", "DEPLOY_FAILED"]:
        failed = record(dest, source, error)
        validate_schema("trace-status", failed)
        assert failed["status"] == "delayed" and failed["last_success_at"] == checked
        assert failed["base_date"] == report["base_date"] and failed["error_code"] == error
        assert json.loads((dest / "trace.json").read_bytes()) == report
        assert (dest / "trace-raw.json").read_bytes() == encode(release[2])


def test_workflow_orders_verification_before_mutations():
    jobs = yaml.safe_load((ROOT / ".github/workflows/daily.yml").read_bytes())["jobs"]
    steps = jobs["update"]["steps"]
    guard = next(i for i, s in enumerate(steps) if s.get("id") == "trace")
    assert "--evidence" not in steps[guard]["run"]
    replay = next(i for i, s in enumerate(steps) if "py/verify_fx.py" in s.get("run", ""))
    assert guard < replay
    for i, step in enumerate(steps):
        if "git push" in step.get("run", "") or "upload-pages" in step.get("uses", ""):
            assert i > replay and "continue-on-error" not in step
    assert jobs["deploy"]["needs"] == "update"
    assert "always()" in jobs["trace-status"]["if"]
