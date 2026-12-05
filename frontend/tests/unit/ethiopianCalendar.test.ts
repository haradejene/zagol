import { describe, expect, it } from "vitest";
import {
  ethiopianMonthLength,
  ethiopianToGregorian,
  ethiopianToJdn,
  gregorianToEthiopian,
  gregorianToJdn,
  isValidEthiopian,
  isValidGregorian,
  jdnToEthiopian,
  jdnToGregorian,
} from "@/lib/calendar/ethiopian";

describe("Ethiopian calendar", () => {
  it.each([
    // Enkutatash (Meskerem 1). It falls on 12 September in the Gregorian year before a leap year.
    [{ year: 2024, month: 9, day: 11 }, { year: 2017, month: 1, day: 1 }],
    [{ year: 2023, month: 9, day: 12 }, { year: 2016, month: 1, day: 1 }],
    [{ year: 2025, month: 9, day: 11 }, { year: 2018, month: 1, day: 1 }],
    [{ year: 2019, month: 9, day: 12 }, { year: 2012, month: 1, day: 1 }],
    // Pagume 6 exists in Ethiopian leap years (year mod 4 == 3).
    [{ year: 2023, month: 9, day: 11 }, { year: 2015, month: 13, day: 6 }],
    // Genna (Ethiopian Christmas) and Timket.
    [{ year: 2025, month: 1, day: 7 }, { year: 2017, month: 4, day: 29 }],
    [{ year: 2025, month: 1, day: 19 }, { year: 2017, month: 5, day: 11 }],
  ])("%o is %o", (gregorian, ethiopian) => {
    expect(gregorianToEthiopian(gregorian)).toEqual(ethiopian);
    expect(ethiopianToGregorian(ethiopian)).toEqual(gregorian);
  });

  it("round-trips every day across a 4-year cycle", () => {
    const start = gregorianToJdn({ year: 2022, month: 1, day: 1 });
    for (let jdn = start; jdn < start + 1461 * 2; jdn += 1) {
      expect(ethiopianToJdn(jdnToEthiopian(jdn))).toBe(jdn);
      expect(gregorianToJdn(jdnToGregorian(jdn))).toBe(jdn);
    }
  });

  it("validates dates", () => {
    expect(ethiopianMonthLength(2015, 13)).toBe(6);
    expect(ethiopianMonthLength(2016, 13)).toBe(5);
    expect(isValidEthiopian({ year: 2016, month: 13, day: 6 })).toBe(false);
    expect(isValidEthiopian({ year: 2017, month: 2, day: 30 })).toBe(true);
    expect(isValidGregorian({ year: 2023, month: 2, day: 29 })).toBe(false);
    expect(isValidGregorian({ year: 2024, month: 2, day: 29 })).toBe(true);
  });
});
