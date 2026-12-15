import json
from datetime import datetime
from pathlib import Path
import sqlite3
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "py"))
import official_rate as fx


@pytest.fixture
def local(monkeypatch, tmp_path):
    monkeypatch.setenv("ECOS_API_KEY", "offline")
    monkeypatch.setattr(fx, "DATA", tmp_path)
    monkeypatch.setattr(fx.fetch, "DB", tmp_path / "fx.sqlite")
    monkeypatch.setattr(fx, "now_kst", lambda: datetime(2026, 12, 15, 14))
    with sqlite3.connect(fx.fetch.DB) as db:
        db.execute("CREATE TABLE obs(series,observed_date,value,source,fetched_at,available_at,PRIMARY KEY(series,observed_date))")
        db.execute("INSERT INTO obs VALUES(?, '2026-12-14', 1000, 'ecos','old','2026-12-14')", (fx.SERIES,))
    (tmp_path / "fetch_status.json").write_text(json.dumps({"at":"prior","ecos":{fx.SERIES:1},"naver":{"ok":True}}))
    rows = [dict(STAT_CODE="731Y001", ITEM_CODE1=fx.ITEM, TIME=str(d), DATA_VALUE=v)
            for d, v in [(20261214, 1000), (20261215, 1001)]]
    def payload(url, once):
        assert once and url.endswith("/731Y001/D/20261214/20261215/0000001")
        return {"StatisticSearch":{"list_total_count":2, "row":rows}}
    monkeypatch.setattr(fx.fetch, "_ecos_json_try", payload)
    return rows


def test_append_only_once(local):
    assert fx.collect()
    status = json.loads((fx.DATA / "fetch_status.json").read_bytes())
    assert status["full_at"] == "prior" and status["ecos"][fx.SERIES] == 2
    assert status["naver"] == {"ok":True}
    assert not fx.collect()
    with sqlite3.connect(fx.fetch.DB) as db:
        assert db.execute("SELECT fetched_at FROM obs ORDER BY observed_date").fetchone() == ("old",)


@pytest.mark.parametrize("bad", [dict(TIME="20261214"),dict(TIME="20261216"),dict(ITEM_CODE1="USD"),dict(DATA_VALUE="NaN")])
def test_bad_response_preserves_prior(local, bad):
    before = fx.fetch.DB.read_bytes()
    local[-1].update(bad)
    with pytest.raises(ValueError):
        fx.collect()
    assert fx.fetch.DB.read_bytes() == before


def test_key_required(local, monkeypatch):
    monkeypatch.delenv("ECOS_API_KEY")
    with pytest.raises(RuntimeError):
        fx.collect()
