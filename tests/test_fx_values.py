import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "py"))
from fx_values import calculate

LATEST = {"base_date": "2023-01-02", "spot": 1000, "change": -200, "change_pct": -16.667}


def rates(day, usd, jpy100, cny, twd):
    return [{"date": day, "item": item, "value": str(value)}
            for item, value in zip(("0000001", "0000002", "0000053", "0000031"),
                                   (usd, jpy100, cny, twd))]


def test_rollover_uses_last_publication_and_competition_ranks():
    rows = (rates("2022-12-30", 1200, 900, 200, 40)
            + rates("2023-01-02", 1000, 900, 190, 30)
            + rates("2022-12-29", 1250, 850, 210, 45))
    assert calculate(LATEST, rows) == {
        "spot": 1000, "change": -200, "change_pct": -16.667, "jpy100": 900,
        "ytd_KRW": 20, "rank_KRW": 1, "ytd_JPY": 20, "rank_JPY": 1,
        "ytd_CNY": 14, "rank_CNY": 3, "ytd_TWD": -10, "rank_TWD": 4,
    }


def test_round_half_up_both_signs_and_rank_before_rounding():
    rows = (rates("2022-12-30", 1000, 1000, 200, 40)
            + rates("2023-01-02", 1000, 1000.05, 199.99, 40.0016))
    out = calculate(dict(LATEST, change=0, change_pct=0), rows)
    assert (out["ytd_JPY"], out["ytd_CNY"]) == (0.01, -0.01)
    assert out["ytd_TWD"] == out["ytd_KRW"] == 0
    assert out["rank_TWD"] == 2 and out["rank_KRW"] == 3


def test_never_fill_missing_currency_from_another_day():
    rows = (rates("2022-12-29", 1250, 850, 210, 45)
            + rates("2022-12-30", 1200, 900, 200, 40)[:-1]
            + rates("2023-01-02", 1000, 900, 190, 30))
    with pytest.raises(ValueError, match="2022-12-30"):
        calculate(LATEST, rows)


@pytest.mark.parametrize("bad", ["0", "-1", "NaN", "Infinity", "", None])
def test_invalid_rates(bad):
    rows = rates("2022-12-30", 1200, 900, 200, 40) + rates("2023-01-02", 1000, 900, 190, 30)
    rows[-1]["value"] = bad
    with pytest.raises(ValueError):
        calculate(LATEST, rows)
