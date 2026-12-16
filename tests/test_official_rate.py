"""Incremental ECOS publication and CONTROL's read-only preflight. No network."""
import json
import sqlite3
import sys
from contextlib import closing
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "py"))
import official_rate as fx

FRIDAY, MONDAY, TUESDAY = "2026-12-11", "2026-12-14", "2026-12-15"
JPY = "0000002"


@pytest.fixture
def local(monkeypatch, tmp_path):
    db = tmp_path / "fx.sqlite"
    status = tmp_path / "fetch_status.json"
    output = tmp_path / "output"
    monkeypatch.setenv("ECOS_API_KEY", "offline")
    monkeypatch.setenv("FX_PUBLISHED_DATE", FRIDAY)
    monkeypatch.delenv("FX_EXPECTED_DATE", raising=False)
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setattr(fx, "DATA", tmp_path)
    monkeypatch.setattr(fx, "OUT", tmp_path)
    monkeypatch.setattr(fx.fetch, "DB", db)
    monkeypatch.setattr(fx, "now_kst", lambda: datetime(2026, 12, 15, 14))
    evidence = json.loads((Path(__file__).parent / "fixtures/ecos-20261215.json").read_bytes())
    quotes, counts, calls = {}, {}, []
    with closing(sqlite3.connect(db)) as con, con:
        con.execute("CREATE TABLE obs(series,observed_date,value,source,fetched_at,available_at,"
                    "PRIMARY KEY(series,observed_date))")
        for s in evidence["series"]:
            item = s["item"]
            name = fx.fetch.ECOS_ITEMS[item][0]
            quotes[item] = [dict(STAT_CODE=evidence["dataset"], ITEM_CODE1=item, ITEM_NAME1=s["name"],
                                 UNIT_NAME=s["unit"], TIME=d.replace("-", ""), DATA_VALUE=v)
                            for d, v, _ in s["rows"] if d >= "2026-12-10"]
            prior = [(name, d, float(v), "ecos", "old", d) for d, v, _ in s["rows"] if d <= FRIDAY]
            con.executemany("INSERT INTO obs VALUES(?,?,?,?,?,?)", prior)
            counts[name] = len(prior)
    status.write_text(json.dumps(dict(at="prior", ecos=counts, naver={"ok": True})), encoding="utf8")

    def respond(url, *, once):
        assert once and "/731Y001/D/" in url
        start, end, code = url.split("/")[-3:]
        calls.append((start, end, code))
        rows = [r for r in quotes[code] if r["TIME"] >= start]
        return {"StatisticSearch": {"list_total_count": len(rows), "row": rows}}

    monkeypatch.setattr(fx.fetch, "_ecos_json_try", respond)
    return SimpleNamespace(db=db, status=status, output=output, quotes=quotes, calls=calls,
                           snapshot=lambda: (db.read_bytes(), status.read_bytes()))


def test_confirmed_release_losing_a_currency_is_not_a_noop(local, monkeypatch):
    monkeypatch.setenv("FX_EXPECTED_DATE", TUESDAY)
    local.quotes[JPY].pop()
    before = local.snapshot()
    with pytest.raises(ValueError, match="필수 ECOS 계열 누락"):
        fx.collect()
    assert local.snapshot() == before


def test_probe_then_collect_and_repeat(local, monkeypatch):
    before = local.snapshot()
    fx.main(["probe"])
    assert local.output.read_text() == "latest=2026-12-15\n"
    assert sorted(local.calls) == [("20261211", "20261215", i) for i in sorted(local.quotes)]
    assert local.snapshot() == before
    monkeypatch.setenv("FX_EXPECTED_DATE", TUESDAY)
    fx.main(["collect"])
    state = json.loads(local.status.read_bytes())
    assert state["full_at"] == "prior" and state["naver"] == {"ok": True}
    assert state["official_only"]["date"] == TUESDAY and state["official_only"]["spot"] == 1321.5
    assert state["official_only"]["added"] == 2
    with closing(sqlite3.connect(local.db)) as con:
        for name, count in state["ecos"].items():
            rows = con.execute("SELECT observed_date,fetched_at,source,available_at FROM obs "
                               "WHERE series=? ORDER BY observed_date", (name,)).fetchall()
            assert len(rows) == count
            assert all(r[1] == "old" for r in rows[:-2])
            assert [r[0] for r in rows[-2:]] == [MONDAY, TUESDAY]
            assert all(r[2:] == ("ecos", r[0]) for r in rows)
    before = local.snapshot()
    fx.main(["collect"])
    assert local.output.read_text().endswith("changed=true\nchanged=false\n")
    assert local.snapshot() == before and len(local.calls) == 8


def test_legacy_usd_only_gap(local):
    jpy = fx.fetch.ECOS_ITEMS[JPY][0]
    with closing(sqlite3.connect(local.db)) as con, con:
        con.execute("DELETE FROM obs WHERE series=? AND observed_date=?", (jpy, FRIDAY))
    before = local.snapshot()
    assert fx.probe() == TUESDAY
    assert local.snapshot() == before
    assert fx.collect()
    assert all(start == "20261210" for start, _, _ in local.calls)
    with closing(sqlite3.connect(local.db)) as con:
        assert con.execute("SELECT value FROM obs WHERE series=? AND observed_date=?",
                           (jpy, FRIDAY)).fetchone() == (816.53,)
    assert json.loads(local.status.read_bytes())["official_only"]["added_by_series"][jpy] == 3


@pytest.mark.parametrize("case", ["holiday", "weekend", "partial-usd", "partial-jpy"])
def test_wait_for_complete_release(local, monkeypatch, case):
    if case == "weekend":
        monkeypatch.setattr(fx, "now_kst", lambda: datetime(2026, 12, 13, 12))
    for item, rows in local.quotes.items():
        if case in ("holiday", "weekend"):
            del rows[-2:]
        elif item == (JPY if case == "partial-jpy" else fx.USD):
            rows.pop()
    before = local.snapshot()
    assert fx.probe() == FRIDAY
    assert not fx.collect()
    assert local.snapshot() == before


@pytest.mark.parametrize("bad", [
    dict(TIME="20261214"), dict(TIME="20261216"), dict(TIME="20261213"),
    dict(ITEM_CODE1="USD"), dict(STAT_CODE="731Y003"), dict(ITEM_CODE2="other"),
    dict(ITEM_NAME1="원/일본엔(1엔)"), dict(UNIT_NAME="엔"),
    dict(DATA_VALUE="NaN"), dict(DATA_VALUE="0"), dict(DATA_VALUE="-1"), dict(DATA_VALUE=None),
])
def test_reject_damaged_response(local, bad):
    local.quotes[JPY][-1].update(bad)
    before = local.snapshot()
    for operation in (fx.probe, fx.collect):
        with pytest.raises(ValueError):
            operation()
    assert local.snapshot() == before


@pytest.mark.parametrize("case", ["revision", "missing-anchor", "missing-middle", "truncated", "source", "availability"])
def test_reject_inconsistent_history(local, monkeypatch, case):
    if case == "revision":
        local.quotes[JPY][1]["DATA_VALUE"] = "816.54"
    elif case == "missing-anchor":
        local.quotes[JPY].pop(1)
    elif case == "missing-middle":
        local.quotes[JPY].pop(2)
    elif case == "truncated":
        monkeypatch.setattr(fx.fetch, "_ecos_json_try",
                            lambda *a, **k: {"StatisticSearch": {"list_total_count": 2, "row": [{}]}})
    else:
        with closing(sqlite3.connect(local.db)) as con, con:
            if case == "source":
                con.execute("UPDATE obs SET source='yahoo' WHERE observed_date=?", (FRIDAY,))
            else:
                con.execute("UPDATE obs SET available_at=? WHERE observed_date=?", (MONDAY, FRIDAY))
    before = local.snapshot()
    for operation in (fx.probe, fx.collect):
        with pytest.raises(ValueError):
            operation()
    assert local.snapshot() == before


@pytest.mark.parametrize("bad", ["20261211", "2026-12-13", "2026-12-16", "2026-12-10", ""])
def test_probe_requires_current_published_date_before_query(local, monkeypatch, bad):
    monkeypatch.setenv("FX_PUBLISHED_DATE", bad)
    with pytest.raises(ValueError):
        fx.main(["probe"])
    assert not local.output.exists() and not local.calls


@pytest.mark.parametrize("expected", ["2026-12-13", "2026-12-16", "2026-12-10", "20261215", MONDAY])
def test_wrong_expected_date(local, monkeypatch, expected):
    monkeypatch.setenv("FX_EXPECTED_DATE", expected)
    before = local.snapshot()
    with pytest.raises(ValueError):
        fx.collect()
    assert local.snapshot() == before


def test_repeat_expected_before_today(local, monkeypatch):
    monkeypatch.setenv("FX_EXPECTED_DATE", FRIDAY)
    before = local.snapshot()
    assert not fx.collect()
    assert local.snapshot() == before and not local.calls


def test_key_required(local, monkeypatch):
    monkeypatch.delenv("ECOS_API_KEY")
    for operation in (fx.probe, fx.collect):
        with pytest.raises(RuntimeError):
            operation()


def test_all_inserts_rollback_on_last_series_failure(local):
    with closing(sqlite3.connect(local.db)) as con, con:
        con.execute("CREATE TRIGGER fail BEFORE INSERT ON obs WHEN NEW.series='ecos:KRW_per_TWD' "
                    "BEGIN SELECT RAISE(ABORT, 'test rollback'); END")
    before = local.snapshot()
    with pytest.raises(sqlite3.IntegrityError):
        fx.collect()
    assert local.snapshot() == before


@pytest.mark.parametrize("when", ["today", "catch-up", "conflict"])
def test_official_analysis_preserves_forecasts(local, tmp_path, monkeypatch, when):
    if when == "catch-up":
        for rows in local.quotes.values():
            rows.pop()
    assert fx.collect()
    state = json.loads(local.status.read_bytes())
    day, value = state["official_only"]["date"], state["official_only"]["spot"]
    live, snap = tmp_path / "live_forecasts.csv", tmp_path / "snapshots.csv"
    previous = day if when == "conflict" else FRIDAY
    live.write_bytes(f"origin,horizon\n{previous},7\n{previous},30\n".encode())
    snap.write_bytes(f"base_date\n{FRIDAY}\n".encode())
    old = live.read_bytes(), snap.read_bytes()

    def build(*, write_live, official_only):
        assert official_only and write_live == (when == "today")
        if write_live:
            live.write_bytes(old[0] + f"{day},7\n{day},30\n".encode())
            snap.write_bytes(old[1] + f"{day}\n".encode())
        (tmp_path / "latest.json").write_text(json.dumps(dict(base_date=day, spot=value)))
        (tmp_path / "meta.json").write_text(json.dumps(dict(latest_obs={fx.SERIES: day}, fetch_status=state)))

    monkeypatch.setitem(sys.modules, "build", SimpleNamespace(main=build))
    if when == "conflict":
        with pytest.raises(ValueError, match="충돌"):
            fx.analyze()
    else:
        fx.analyze()
    if when != "today":
        assert (live.read_bytes(), snap.read_bytes()) == old
    else:
        assert live.read_bytes().startswith(old[0]) and snap.read_bytes().startswith(old[1])
        with pytest.raises(ValueError, match="충돌"):
            fx.analyze()
