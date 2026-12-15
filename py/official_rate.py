"""Incremental 731Y001 USD/KRW publication. No cross-asset, news or AI requests."""
import csv
import json
import math
import os
import sqlite3
import sys
from datetime import date, datetime, timezone

import fetch
from common import DATA, OUT, avail_date, now_kst

ITEM = "0000001"
SERIES = fetch.ECOS_ITEMS[ITEM][0]


def official_rows(payload, anchor, spot, today):
    result = payload.get("StatisticSearch") or {}
    rows = result.get("row", [])
    if not rows or int(result.get("list_total_count", -1)) != len(rows):
        raise ValueError("ECOS 731Y001 응답 누락 또는 불완전")
    rates = {}
    for row in rows:
        d = datetime.strptime(row["TIME"], "%Y%m%d").date()
        value = float(row["DATA_VALUE"])
        if (row["STAT_CODE"] != "731Y001" or row["ITEM_CODE1"] != ITEM
                or not anchor <= d <= today or d.weekday() >= 5 or d in rates
                or not math.isfinite(value) or value <= 0):
            raise ValueError("ECOS 항목·날짜·값 확인 필요")
        rates[d] = value
    if rates.pop(anchor, None) != spot:
        raise ValueError("직전 공시 누락 또는 정정 확인 필요")
    return sorted(rates.items())


def collect():
    key = os.getenv("ECOS_API_KEY")
    if not key:
        raise RuntimeError("ECOS_API_KEY 미설정")
    path = DATA / "fetch_status.json"
    status = json.loads(path.read_bytes())
    with sqlite3.connect(fetch.DB.as_uri() + "?mode=rw", uri=True) as con:
        day, spot = con.execute("SELECT observed_date,value FROM obs WHERE series=? ORDER BY observed_date DESC LIMIT 1",
                                (SERIES,)).fetchone()
        anchor, today = date.fromisoformat(day), now_kst().date()
        if anchor > today:
            raise ValueError("기존 원장에 미래 관측값")
        if anchor == today:
            return False
        url = (f"https://ecos.bok.or.kr/api/StatisticSearch/{key}/json/kr/1/100000/"
               f"731Y001/D/{anchor:%Y%m%d}/{today:%Y%m%d}/{ITEM}")
        rates = official_rows(fetch._ecos_json_try(url, once=True), anchor, spot, today)
        if not rates:
            return False
        at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        con.executemany("INSERT INTO obs(series,observed_date,value,source,fetched_at,available_at) VALUES(?,?,?,?,?,?)",
                        [(SERIES, d.isoformat(), v, "ecos", at, avail_date(SERIES, d).date().isoformat())
                         for d, v in rates])
        count = con.execute("SELECT COUNT(*) FROM obs WHERE series=?", (SERIES,)).fetchone()[0]
        latest, value = rates[-1]
        status.setdefault("full_at", status["at"])
        status["at"] = at
        status["ecos"][SERIES] = count
        status["official_only"] = {"series": SERIES, "date": latest.isoformat(), "spot": value,
                                   "added": len(rates), "run_id": os.getenv("GITHUB_RUN_ID")}
        path.write_text(json.dumps(status, ensure_ascii=False, indent=1), encoding="utf-8")
    print("ECOS 731Y001", latest, value, "added", len(rates))
    return True


def analyze():
    import build
    status = json.loads((DATA / "fetch_status.json").read_bytes())
    rec = status["official_only"]
    day = rec["date"]
    live, snapshots = DATA / "live_forecasts.csv", DATA / "snapshots.csv"
    before = [p.read_bytes() for p in (live, snapshots)]
    for p, field in ((live, "origin"), (snapshots, "base_date")):
        with p.open(encoding="utf-8-sig", newline="") as f:
            if any(row[field] >= day for row in csv.DictReader(f)):
                raise ValueError("기존 전망 또는 스냅샷과 충돌")
    current = day == now_kst().date().isoformat()
    build.main(write_live=current, official_only=True)
    latest = json.loads((OUT / "latest.json").read_bytes())
    meta = json.loads((OUT / "meta.json").read_bytes())
    if (latest["base_date"] != day or latest["spot"] != rec["spot"]
            or meta["latest_obs"][SERIES] != day or meta["fetch_status"] != status):
        raise ValueError("공개 산출물과 ECOS 불일치")
    for p, old, expected in zip((live, snapshots), before, (2, 1)):
        data = p.read_bytes()
        if not data.startswith(old) or len(data[len(old):].splitlines()) != (expected if current else 0):
            raise ValueError("기존 예측 원장 변경 또는 중복")


if __name__ == "__main__":
    if sys.argv[1:] == ["collect"]:
        changed = collect()
        if not changed:
            print("NO_NEW_RELEASE: 731Y001")
        with open(os.environ["GITHUB_OUTPUT"], "a") as output:
            print(f"changed={str(changed).lower()}", file=output)
    elif sys.argv[1:] == ["analyze"]:
        analyze()
    else:
        raise SystemExit(2)
