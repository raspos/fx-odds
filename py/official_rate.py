"""Read or append a complete ECOS 731Y001 release. No news, AI or market quotes."""
import csv
import json
import math
import os
import re
import sqlite3
import sys
from contextlib import closing
from datetime import date, datetime, timezone
from decimal import Decimal

import fetch
from common import DATA, OUT, avail_date, now_kst
from ecos_evidence import ITEMS, USD

SERIES = fetch.ECOS_ITEMS[USD][0]


def _session(value, today):
    d = date.fromisoformat(value)
    if value != d.isoformat() or d > today or d.weekday() >= 5:
        raise ValueError("원장·공표일 형식 또는 날짜 확인 필요")
    return d


def _ledger(con, today):
    """Earlier USD-only updates may have left cross rates several publications behind."""
    ends = {}
    for item in ITEMS:
        name = fetch.ECOS_ITEMS[item][0]
        day, = con.execute("SELECT MAX(observed_date) FROM obs WHERE series=?", (name,)).fetchone()
        if not day:
            raise ValueError("필수 ECOS 원장 누락")
        ends[item] = _session(day, today)
    if max(ends.values()) != ends[USD]:
        raise ValueError("다른 통화가 USD 원장 기준일보다 앞섬")
    return ends


def _official_rates(key, item, start, today):
    url = (f"https://ecos.bok.or.kr/api/StatisticSearch/{key}/json/kr/1/100000/"
           f"731Y001/D/{start:%Y%m%d}/{today:%Y%m%d}/{item}")
    result = fetch._ecos_json_try(url, once=True).get("StatisticSearch") or {}
    rows = result.get("row", [])
    if not rows or int(result.get("list_total_count", -1)) != len(rows):
        raise ValueError("ECOS 731Y001 응답 누락 또는 불완전")
    rates = {}
    for row in rows:
        if (row.get("STAT_CODE") != "731Y001" or row.get("ITEM_CODE1") != item
                or row.get("ITEM_NAME1") != ITEMS[item][0] or row.get("UNIT_NAME") != "원"
                or any(row.get(f"ITEM_CODE{i}") for i in (2, 3, 4))):
            raise ValueError("ECOS 731Y001 통계표·항목·단위 불일치")
        stamp = row.get("TIME", "")
        if not re.fullmatch(r"[0-9]{8}", stamp):
            raise ValueError("ECOS 날짜 형식 오류")
        day = date.fromisoformat(stamp)
        if not start <= day <= today or day.weekday() >= 5 or day in rates:
            raise ValueError("ECOS 날짜 범위·휴장·중복 확인 필요")
        raw = row.get("DATA_VALUE")
        if not isinstance(raw, str) or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", raw):
            raise ValueError("ECOS 환율 누락 또는 형식 오류")
        value = float(raw)
        if not math.isfinite(value) or value <= 0 or Decimal(str(value)) != Decimal(raw):
            raise ValueError("ECOS 환율 값 또는 정밀도 오류")
        rates[day] = value
    return rates


def _check_release(con, ends, today):
    """Validate overlaps and distinguish an unfinished tail from missing sessions."""
    key = os.getenv("ECOS_API_KEY")
    if not key:
        raise RuntimeError("ECOS_API_KEY 미설정")
    start, anchor = min(ends.values()), ends[USD]
    rates = {i: _official_rates(key, i, start, today) for i in ITEMS}
    calendar = sorted(set().union(*rates.values()))
    pending = False
    for item, prices in rates.items():
        name = fetch.ECOS_ITEMS[item][0]
        stored = {}
        for day, value, source, available in con.execute(
                "SELECT observed_date,value,source,available_at FROM obs "
                "WHERE series=? AND observed_date>=?", (name, start.isoformat())):
            if source != "ecos" or available != day:
                raise ValueError("ECOS 원장 출처 또는 이용 가능일 불일치")
            stored[_session(day, today)] = value
        if stored != {d: v for d, v in prices.items() if d <= ends[item]}:
            raise ValueError("기존 환율 누락 또는 정정 확인 필요")
        if anchor not in prices or sorted(prices) != calendar[:len(prices)]:
            raise ValueError("기존 공표일 누락 또는 중간 결측")
        if len(prices) < len(calendar):
            pending = True
    if pending:
        print("PENDING: 731Y001 일부 통화 미공표")
        return anchor, {}
    return calendar[-1], rates


def probe():
    """Report the latest complete release without modifying any local data."""
    today = now_kst().date()
    published = _session(os.environ["FX_PUBLISHED_DATE"], today)
    with closing(sqlite3.connect(fetch.DB.as_uri() + "?mode=ro", uri=True)) as con:
        ends = _ledger(con, today)
        if ends[USD] != published:
            raise ValueError("공개 기준일과 원장 불일치")
        latest, _ = _check_release(con, ends, today)
        return latest.isoformat()


def collect():
    today = now_kst().date()
    expected = os.getenv("FX_EXPECTED_DATE")
    expected = _session(expected, today) if expected else None
    path = DATA / "fetch_status.json"
    with closing(sqlite3.connect(fetch.DB.as_uri() + "?mode=rw", uri=True)) as con, con:
        ends = _ledger(con, today)
        anchor = ends[USD]
        if expected and expected < anchor:
            raise ValueError("예상 공표일이 기존 원장보다 과거")
        if anchor == today or anchor == expected:
            return False
        latest, rates = _check_release(con, ends, today)
        if not rates:
            if expected:
                raise ValueError("공표 확인 이후 필수 ECOS 계열 누락")
            return False
        if expected and expected != latest:
            raise ValueError("예상 공표일과 ECOS 최신 공표일 불일치")
        if latest == anchor:
            return False
        status = json.loads(path.read_bytes())
        at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        added = {}
        for item, prices in rates.items():
            name = fetch.ECOS_ITEMS[item][0]
            new = [(name, d.isoformat(), v, "ecos", at, avail_date(name, d).date().isoformat())
                   for d, v in sorted(prices.items()) if d > ends[item]]
            con.executemany("INSERT INTO obs(series,observed_date,value,source,fetched_at,available_at) "
                            "VALUES(?,?,?,?,?,?)", new)
            added[name] = len(new)
            status["ecos"][name] = con.execute("SELECT COUNT(*) FROM obs WHERE series=?", (name,)).fetchone()[0]
        value = rates[USD][latest]
        status.setdefault("full_at", status["at"])
        status["at"] = at
        status["official_only"] = {"series": SERIES, "date": latest.isoformat(), "spot": value,
                                   "added": added[SERIES], "added_by_series": added,
                                   "run_id": os.getenv("GITHUB_RUN_ID")}
        path.write_text(json.dumps(status, ensure_ascii=False, indent=1), encoding="utf-8")
    print("ECOS 731Y001", latest, value, "added", added)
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


def main(args):
    if args == ["probe"]:
        line = f"latest={probe()}"
    elif args == ["collect"]:
        changed = collect()
        if not changed:
            print("NO_NEW_RELEASE: 731Y001")
        line = f"changed={str(changed).lower()}"
    elif args == ["analyze"]:
        analyze()
        return
    else:
        raise SystemExit(2)
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        print(line, file=output)


if __name__ == "__main__":
    main(sys.argv[1:])
