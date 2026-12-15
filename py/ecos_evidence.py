"""ECOS publication calendar and unrounded 731Y001 evidence. No market quote fallbacks."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone

from data_trace import require

KST = timezone(timedelta(hours=9))
USD, JPY, CNY, TWD = "0000001", "0000002", "0000053", "0000031"
ITEMS = {
    USD: ("원/미국달러(매매기준율)", "원/달러"),
    JPY: ("원/일본엔(100엔)", "원/100엔"),
    CNY: ("원/위안(매매기준율)", "원/위안"),
    TWD: ("원/대만달러", "원/대만달러"),
}
SOURCE = {"name": "한국은행 ECOS · 주요국 통화의 대원화환율", "dataset": "731Y001",
          "url": "https://ecos.bok.or.kr/#/SearchStat"}
HEADERS = {
    "columns": ["observation_date", "value_raw", "fetched_at"],
    "basis": "원/미국달러 매매기준율과 대원화환율 직접 공표값. 원·엔은 100엔 기준. 서울 외환시장 15시 30분 종가 및 장중 참고 시세 제외",
}


def collect(base: date, today: date):
    """Fetch independently of the daily SQLite import. Never persist the key or request URL."""
    import os
    from fetch import _ecos_json_try

    key = os.environ.get("ECOS_API_KEY")
    require(key, "NO_ECOS_KEY")
    start = date(base.year - 1, 12, 22)
    payload = {"provider": "ECOS", "dataset": "731Y001", "cycle": "D", "base_date": base.isoformat(),
               **HEADERS,
               "as_of": today.isoformat(), "via": "StatisticSearch", "series": []}
    for item, (name, _) in ITEMS.items():
        url = (f"https://ecos.bok.or.kr/api/StatisticSearch/{key}/json/kr/1/100000/"
               f"731Y001/D/{start:%Y%m%d}/{today:%Y%m%d}/{item}")
        result = _ecos_json_try(url).get("StatisticSearch") or {}
        rows = result.get("row", [])
        require(rows and len(rows) == int(result.get("list_total_count", -1)), "INCOMPLETE_ECOS")
        at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        values = []
        for r in rows:
            require(r["STAT_CODE"] == "731Y001" and r["ITEM_CODE1"] == item
                    and r["ITEM_NAME1"] == name and r["UNIT_NAME"] == "원"
                    and not any(r.get(f"ITEM_CODE{i}") for i in (2, 3, 4)), "ECOS_METADATA")
            day = datetime.strptime(r["TIME"], "%Y%m%d").date()
            require(start <= day <= today, "ECOS_RANGE")
            # Retain publication gaps around both boundaries, not the unrelated months.
            if day.year < base.year or day >= base - timedelta(days=14):
                values.append([day.isoformat(), r["DATA_VALUE"], at])
        payload["series"].append({"item": item, "name": name, "unit": "원", "rows": values})
    return payload


def observations(payload):
    require((payload["provider"], payload["dataset"], payload["cycle"]) ==
            ("ECOS", "731Y001", "D"), "WRONG_BASIS")
    as_of = date.fromisoformat(payload["as_of"])
    require(all(payload.get(k, v) == v for k, v in HEADERS.items()), "WRONG_BASIS")
    days, result = {}, []
    for series in payload["series"]:
        item = series["item"]
        require(item in ITEMS and item not in days, "WRONG_ITEM")
        name, unit = ITEMS[item]
        require(series["name"] == name and series["unit"] == "원", "WRONG_UNIT")
        days[item] = set()
        for day, value, at in series["rows"]:
            d = date.fromisoformat(day)
            stamp = datetime.fromisoformat(at)
            require(d.isoformat() == day and d.weekday() < 5 and d <= as_of
                    and stamp.tzinfo and d <= stamp.astimezone(KST).date(), "BAD_SESSION")
            require(day not in days[item], "DUPLICATE_SESSION")
            days[item].add(day)
            require(isinstance(value, str) and re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", value)
                    and any(c in "123456789" for c in value), "INVALID_RATE")
            result.append({"id": f"ECOS:731Y001:{item}:{day}", "item": item, "name": name,
                           "date": day, "unit": unit, "value": value, "fetched_at": at})
    require(days.keys() == ITEMS.keys() and all(days.values()), "MISSING_SERIES")
    # A missing quote is not a holiday. All series must support the same comparison dates.
    require(all(d == days[USD] for d in days.values()), "MISSING_SESSION")
    require(payload.get("base_date", max(days[USD])) == max(days[USD]), "RELEASE_DATE")
    return sorted(result, key=lambda o: (o["date"], o["item"]))
