"""ECOS 731Y001 공표일 기준 원·엔 재정환율과 달러 대비 통화 가치."""
from datetime import date
from decimal import Decimal, InvalidOperation
from fractions import Fraction

USD, JPY100, CNY, TWD = "0000001", "0000002", "0000053", "0000031"


def _display(percent: Fraction) -> float:
    # 정확한 분수에서 소수 둘째 자리로 반올림한다. 음수도 절댓값 기준 사사오입.
    cents = int(abs(percent) * 100 + Fraction(1, 2))
    return (-cents if percent < 0 else cents) / 100


def calculate(latest: dict, observations: list[dict]) -> dict[str, float | int]:
    """기존 전망의 호가·변동은 그대로 두고 전년 마지막 공표일과 비교한다."""
    base = date.fromisoformat(latest["base_date"])
    rates = {}
    for row in observations:
        day = date.fromisoformat(row["date"])
        key = day, row["item"]
        try:
            value = Decimal(str(row.get("value")))
        except InvalidOperation as exc:
            raise ValueError(f"환율 누락 또는 형식 오류 {key}") from exc
        if not value.is_finite() or value <= 0 or key in rates:
            raise ValueError(f"환율 값 또는 중복 확인 필요 {key}")
        rates[key] = Fraction(value)

    anchor = max((d for d, item in rates if item == USD and d.year == base.year - 1), default=None)
    if anchor is None:
        raise ValueError("전년 원/달러 공표값 누락")

    def dollar_values(day):
        # 1단위 통화의 원화 가격을 달러로 환산. 결측일에 다른 날의 값을 대입하지 않는다.
        try:
            dollar = rates[day, USD]
            return {
                "KRW": 1 / dollar,
                "JPY": rates[day, JPY100] / 100 / dollar,
                "CNY": rates[day, CNY] / dollar,
                "TWD": rates[day, TWD] / dollar,
            }
        except KeyError as exc:
            raise ValueError(f"동일 공표일 환율 누락 {day}") from exc

    start, end = dollar_values(anchor), dollar_values(base)
    returns = {ccy: (price / start[ccy] - 1) * 100 for ccy, price in end.items()}
    result = {k: latest[k] for k in ("spot", "change", "change_pct")}
    result["jpy100"] = float(rates[base, JPY100])
    for ccy, pct in returns.items():
        result[f"ytd_{ccy}"] = _display(pct)
        result[f"rank_{ccy}"] = 1 + sum(other > pct for other in returns.values())
    return result
