"""Standalone replay: no build, pandas, production calculation or SQLite dependency."""
from __future__ import annotations

import json
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from data_trace import require, verify_document
from ecos_evidence import CNY, JPY, SOURCE, TWD, USD, observations

CURRENCIES = {"KRW": (USD, "원화"), "JPY": (JPY, "엔화"), "CNY": (CNY, "위안화"), "TWD": (TWD, "대만달러")}


def recalculate(rows):
    quotes = {(r["item"], r["date"]): r for r in rows}
    days = sorted(day for item, day in quotes if item == USD)
    require(len(days) >= 2, "NO_PREVIOUS")
    previous, current = days[-2:]
    year = date.fromisoformat(current).year
    anchors = [d for d in days if d.startswith(f"{year - 1}-12-")]
    require(anchors, "NO_YEAR_END")
    anchor = anchors[-1]

    def price(item, day):
        return Decimal(quotes[item, day]["value"])

    def ids(item, *dates):
        return [quotes[item, d]["id"] for d in dates]

    def row(key, label, unit, number, formula, inputs, comparison=None, decimals=2):
        rounded = number.quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP)
        return {"id": f"fx-odds:{current}:{key}", "key": key, "label": label, "unit": unit,
                "comparison_date": comparison, "formula": formula, "inputs": inputs,
                "decimals": decimals, "recalculated": float(rounded) if decimals else int(rounded)}

    today, prev, start = (price(USD, d) for d in (current, previous, anchor))
    change = today - prev
    pair = ids(USD, previous, current)
    records = [
        row("spot", "ECOS 원·달러 매매기준율", "원/달러", today,
            "한국은행 ECOS 731Y001 · 0000001 직접 공표값. 서울 외환시장 15시 30분 종가(731Y003 · 0000003)와 장중 참고 시세는 제외",
            ids(USD, current)),
        row("change", "전일 대비", "원/달러", change, "당일 매매기준율 − 직전 공표일 매매기준율", pair, previous),
        row("change_pct", "환율 변동률", "%", change * 100 / prev,
            "전일 대비 증감액 ÷ 직전 공표일 매매기준율 × 100", pair, previous, 3),
        row("jpy100", "원·엔 재정환율", "원/100엔", price(JPY, current),
            "ECOS 731Y001 · 0000002 직접 공표값 (100엔 기준, FX워치 자체 교차 계산 없음)", ids(JPY, current)),
    ]
    # Compare cross products. The common USD factor cancels in ranking, as does
    # the 100 JPY lot size. Never rank a rounded display value.
    ratios, inputs = {}, {}
    for code, (item, _) in CURRENCIES.items():
        ratios[code] = (Decimal(1), Decimal(1)) if code == "KRW" else (
            price(item, current), price(item, anchor))
        inputs[code] = ids(USD, anchor, current)
        if code != "KRW":
            inputs[code] += ids(item, anchor, current)
    all_ids = list(dict.fromkeys(i for group in inputs.values() for i in group))
    for code, (_, label) in CURRENCIES.items():
        end, begin = ratios[code]
        pct = (end * start - begin * today) * 100 / (begin * today)
        formula = ("원화 1원의 달러 가치(매매기준율의 역수) 변동률 = (전년 말 원/달러 ÷ 당일 원/달러 − 1) × 100" if code == "KRW" else
                   "(당일 원화 표시 가격 ÷ 전년 말 원화 표시 가격 × 전년 말 원/달러 ÷ 당일 원/달러 − 1) × 100")
        rank = 1 + sum(a * begin > end * b for a, b in ratios.values())
        records.append(row(f"ytd_{code}", f"{label} 가치 변동률", "%", pct, formula, inputs[code], anchor))
        records.append(row(f"rank_{code}", f"{label} 순위", "위", Decimal(rank),
                           "1 + 달러 대비 연초 이후 가치 변동률이 더 높은 통화 수 (반올림 전, 공동 순위)",
                           all_ids, anchor, 0))
    return current, records


def replay(document, raw):
    """Validate downloaded files, including formula, units and exact input references."""
    verify_document(document, raw)
    rows = observations(json.loads(raw))
    require(document["source"] == SOURCE and document["observations"] == rows, "RAW_MISMATCH")
    current, records = recalculate(rows)
    require(document["project_id"] == "fx-odds" and document["base_date"] == current, "WRONG_DATE")
    expected = {r["id"]: r for r in records}
    actual = {r["id"]: {k: v for k, v in r.items() if k not in ("value", "status")}
              for r in document["records"]}
    require(actual == expected, "REPLAY_MISMATCH")


if __name__ == "__main__":
    import sys
    from pathlib import Path
    report, evidence = map(Path, sys.argv[1:])
    doc = json.loads(report.read_bytes())
    replay(doc, evidence.read_bytes())
    print("verified", doc["base_date"], len(doc["records"]))
