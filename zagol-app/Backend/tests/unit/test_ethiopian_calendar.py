"""S2: Gregorian <-> Ethiopian conversion, table-driven, ICU-checked and property-tested."""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.core.ethiopian_calendar import EthiopianDate, is_leap, to_ethiopian, to_gregorian

# (gregorian, (eth year, month, day)); cross-checked with ICU 78.3 (see module docstring).
TABLE = [
    (date(2026, 9, 11), (2019, 1, 1)),   # known pair: Enkutatash 2019
    (date(2026, 9, 10), (2018, 13, 5)),  # 2018 is not leap: Pagume has 5 days
    (date(2023, 9, 11), (2015, 13, 6)),  # 2015 is leap: Pagume 6
    (date(2023, 9, 12), (2016, 1, 1)),   # new year after a leap year falls on Sept 12
    (date(2024, 9, 11), (2017, 1, 1)),
    (date(2027, 9, 11), (2019, 13, 6)),  # 2019 is leap
    (date(2027, 9, 12), (2020, 1, 1)),
    (date(2024, 2, 29), (2016, 6, 21)),  # Gregorian leap day
    (date(2025, 1, 7), (2017, 4, 29)),   # Genna (Ethiopian Christmas)
    (date(2025, 1, 19), (2017, 5, 11)),  # Timket
    (date(2000, 1, 1), (1992, 4, 22)),
    (date(1900, 3, 1), (1892, 6, 22)),
    (date(2100, 12, 31), (2093, 4, 21)),
]  # fmt: skip


@pytest.mark.parametrize(("greg", "eth"), TABLE)
def test_table(greg: date, eth: tuple[int, int, int]) -> None:
    e = to_ethiopian(greg)
    assert (e.year, e.month, e.day) == eth
    assert to_gregorian(*eth) == greg


def test_icu_sample() -> None:
    data = json.loads((Path(__file__).parent / "data" / "ethiopic_icu.json").read_text())
    assert "ICU" in data["source"]
    for g, y, m, d in data["rows"]:
        assert to_ethiopian(date.fromisoformat(g)) == EthiopianDate(y, m, d), g


@pytest.mark.parametrize(("year", "leap"), [(2011, True), (2015, True), (2016, False),
                                            (2018, False), (2019, True), (2023, True)])  # fmt: skip
def test_leap_years(year: int, leap: bool) -> None:
    assert is_leap(year) is leap


@pytest.mark.parametrize("bad", [(2018, 13, 6), (2019, 14, 1), (2019, 1, 31), (2019, 0, 1),
                                 (2019, 1, 0), (0, 1, 1)])  # fmt: skip
def test_invalid_dates_rejected(bad: tuple[int, int, int]) -> None:
    with pytest.raises(ValueError, match="out of range"):
        EthiopianDate(*bad)


def test_pagume_6_valid_in_leap_year() -> None:
    assert EthiopianDate(2019, 13, 6).to_gregorian() == date(2027, 9, 11)


@given(st.dates(min_value=date(100, 1, 1), max_value=date(9000, 12, 31)))
def test_round_trip_and_consecutive(d: date) -> None:
    e = to_ethiopian(d)
    assert e.to_gregorian() == d
    nxt = to_ethiopian(d + timedelta(days=1))
    assert nxt.jdn == e.jdn + 1
    assert nxt > e


def test_isoformat() -> None:
    assert EthiopianDate(2019, 1, 1).isoformat() == "2019-01-01"
