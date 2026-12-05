/**
 * Ethiopian (Amete Mihret) and Gregorian date conversion through the Julian Day Number.
 * 12 months of 30 days plus Pagume (5 days, 6 in the year before a Gregorian leap year,
 * i.e. when the Ethiopian year mod 4 is 3). Used by the disguise calendar (FR-SAF-2).
 */

export interface SimpleDate {
  year: number;
  month: number; // 1-based
  day: number;
}

/** Month names in the common Latin transliteration and in Ge'ez script. */
export const ETHIOPIAN_MONTHS: readonly { en: string; am: string }[] = [
  { en: "Meskerem", am: "መስከረም" },
  { en: "Tikimt", am: "ጥቅምት" },
  { en: "Hidar", am: "ኅዳር" },
  { en: "Tahsas", am: "ታኅሣሥ" },
  { en: "Tir", am: "ጥር" },
  { en: "Yekatit", am: "የካቲት" },
  { en: "Megabit", am: "መጋቢት" },
  { en: "Miyazya", am: "ሚያዝያ" },
  { en: "Ginbot", am: "ግንቦት" },
  { en: "Sene", am: "ሰኔ" },
  { en: "Hamle", am: "ሐምሌ" },
  { en: "Nehase", am: "ነሐሴ" },
  { en: "Pagume", am: "ጳጉሜ" },
];

const ETHIOPIAN_EPOCH_JDN = 1724221; // JDN of Meskerem 1, year 1

export function isEthiopianLeapYear(year: number): boolean {
  return year % 4 === 3;
}

export function ethiopianMonthLength(year: number, month: number): number {
  if (month < 13) return 30;
  return isEthiopianLeapYear(year) ? 6 : 5;
}

export function isValidEthiopian(d: SimpleDate): boolean {
  return (
    Number.isInteger(d.year) && d.year >= 1 &&
    Number.isInteger(d.month) && d.month >= 1 && d.month <= 13 &&
    Number.isInteger(d.day) && d.day >= 1 && d.day <= ethiopianMonthLength(d.year, d.month)
  );
}

export function ethiopianToJdn({ year, month, day }: SimpleDate): number {
  return ETHIOPIAN_EPOCH_JDN - 1 + 365 * (year - 1) + Math.floor(year / 4) + 30 * (month - 1) + day;
}

export function jdnToEthiopian(jdn: number): SimpleDate {
  let year = Math.floor((jdn - ETHIOPIAN_EPOCH_JDN) / 365.25) + 1;
  while (ethiopianToJdn({ year: year + 1, month: 1, day: 1 }) <= jdn) year += 1;
  while (ethiopianToJdn({ year, month: 1, day: 1 }) > jdn) year -= 1;
  const dayOfYear = jdn - ethiopianToJdn({ year, month: 1, day: 1 });
  return { year, month: Math.floor(dayOfYear / 30) + 1, day: (dayOfYear % 30) + 1 };
}

export function gregorianToJdn({ year, month, day }: SimpleDate): number {
  const a = Math.floor((14 - month) / 12);
  const y = year + 4800 - a;
  const m = month + 12 * a - 3;
  return (
    day + Math.floor((153 * m + 2) / 5) + 365 * y +
    Math.floor(y / 4) - Math.floor(y / 100) + Math.floor(y / 400) - 32045
  );
}

export function jdnToGregorian(jdn: number): SimpleDate {
  const a = jdn + 32044;
  const b = Math.floor((4 * a + 3) / 146097);
  const c = a - Math.floor((146097 * b) / 4);
  const d = Math.floor((4 * c + 3) / 1461);
  const e = c - Math.floor((1461 * d) / 4);
  const m = Math.floor((5 * e + 2) / 153);
  return {
    day: e - Math.floor((153 * m + 2) / 5) + 1,
    month: m + 3 - 12 * Math.floor(m / 10),
    year: 100 * b + d - 4800 + Math.floor(m / 10),
  };
}

export function isValidGregorian({ year, month, day }: SimpleDate): boolean {
  if (![year, month, day].every(Number.isInteger) || year < 1 || month < 1 || month > 12 || day < 1) {
    return false;
  }
  const g = jdnToGregorian(gregorianToJdn({ year, month, day }));
  return g.year === year && g.month === month && g.day === day;
}

export function gregorianToEthiopian(d: SimpleDate): SimpleDate {
  return jdnToEthiopian(gregorianToJdn(d));
}

export function ethiopianToGregorian(d: SimpleDate): SimpleDate {
  return jdnToGregorian(ethiopianToJdn(d));
}

export function fromJsDate(date: Date): SimpleDate {
  return { year: date.getFullYear(), month: date.getMonth() + 1, day: date.getDate() };
}
