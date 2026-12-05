"""Gregorian <-> Ethiopian (Amete Mihret) calendar conversion via Julian Day Numbers.

Ethiopian calendar: 12 months of 30 days plus Pagume (month 13) of 5 days, 6 in leap years.
Year Y is leap when Y % 4 == 3 (the year before a Gregorian leap year ends in Pagume 6).
Epoch: 1 Meskerem 1 = JDN 1724221 (Dershowitz & Reingold, Calendrical Calculations).

Verified day-by-day against ICU's `ethiopic` calendar (Node.js Intl, ICU 78.3 / CLDR 48) for
1900-01-01..2100-12-31; a sample of those pairs is checked in tests/unit/data/ethiopic_icu.json.
Month names are user-facing text and live in data/templates, not here.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

JDN_EPOCH_OFFSET = 1724220  # JDN of the day before 1 Meskerem 1 (Amete Mihret)
_ORDINAL_TO_JDN = 1721425  # date.toordinal() + this = JDN
PAGUME = 13


def is_leap(year: int) -> bool:
    return year % 4 == 3


def days_in_month(year: int, month: int) -> int:
    if not 1 <= month <= PAGUME:
        raise ValueError("month out of range")
    if month < PAGUME:
        return 30
    return 6 if is_leap(year) else 5


@dataclass(frozen=True, order=True, slots=True)
class EthiopianDate:
    year: int
    month: int
    day: int

    def __post_init__(self) -> None:
        if self.year < 1:
            raise ValueError("year out of range")
        if not 1 <= self.day <= days_in_month(self.year, self.month):
            raise ValueError("day out of range")

    @property
    def jdn(self) -> int:
        y, m, d = self.year, self.month, self.day
        return JDN_EPOCH_OFFSET + 365 * (y - 1) + y // 4 + 30 * (m - 1) + d

    @classmethod
    def from_jdn(cls, jdn: int) -> EthiopianDate:
        r = (jdn - 1723856) % 1461
        n = r % 365 + 365 * (r // 1460)
        year = 4 * ((jdn - 1723856) // 1461) + r // 365 - r // 1460
        return cls(year, n // 30 + 1, n % 30 + 1)

    @classmethod
    def from_gregorian(cls, d: date) -> EthiopianDate:
        return cls.from_jdn(d.toordinal() + _ORDINAL_TO_JDN)

    def to_gregorian(self) -> date:
        return date.fromordinal(self.jdn - _ORDINAL_TO_JDN)

    def isoformat(self) -> str:
        """YYYY-MM-DD in the Ethiopian calendar (machine form, not for display)."""
        return f"{self.year:04d}-{self.month:02d}-{self.day:02d}"


def to_ethiopian(d: date) -> EthiopianDate:
    return EthiopianDate.from_gregorian(d)


def to_gregorian(year: int, month: int, day: int) -> date:
    return EthiopianDate(year, month, day).to_gregorian()
