"use client";

import { useMemo, useRef, useState, useSyncExternalStore } from "react";
import { useRouter } from "next/navigation";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { useLocale } from "@/hooks/useLocale";
import { InstallAppButton } from "@/components/layout/InstallAppButton";
import {
  ETHIOPIAN_MONTHS,
  ethiopianMonthLength,
  ethiopianToGregorian,
  gregorianToEthiopian,
  isValidEthiopian,
  isValidGregorian,
  type SimpleDate,
} from "@/lib/calendar/ethiopian";

/** Long-press on the month name opens the real app (FR-SAF-2). Deliberately undiscoverable. */
const SECRET_HOLD_MS = 2_000;

const FIELD =
  "h-11 w-full rounded-lg border border-slate-300 bg-white px-3 text-sm text-slate-900 focus:border-blue-600 focus:outline-none focus:ring-2 focus:ring-blue-600/20";

function toJsDate(d: SimpleDate): Date {
  return new Date(d.year, d.month - 1, d.day);
}

const noSubscribe = () => () => {};
const todayKey = () => {
  const d = new Date();
  return `${d.getFullYear()}-${d.getMonth() + 1}-${d.getDate()}`;
};

/** "Today" exists only in the browser: the server render shows an empty shell. */
export default function CalendarPage() {
  const key = useSyncExternalStore(noSubscribe, todayKey, () => null);
  if (!key) return <main className="mx-auto max-w-xl px-4 py-6" />;
  const [year, month, day] = key.split("-").map(Number);
  return <CalendarView todayGregorian={{ year, month, day }} />;
}

function CalendarView({ todayGregorian }: { todayGregorian: SimpleDate }) {
  const { t, locale } = useLocale();
  const router = useRouter();
  const geez = locale === "am" || locale === "ti";
  const monthName = (m: number) => (geez ? ETHIOPIAN_MONTHS[m - 1].am : ETHIOPIAN_MONTHS[m - 1].en);

  const today = useMemo(() => gregorianToEthiopian(todayGregorian), [todayGregorian]);
  const [view, setView] = useState({ year: today.year, month: today.month });

  const weekdayFmt = useMemo(() => new Intl.DateTimeFormat(locale, { weekday: "short" }), [locale]);
  const gregFmt = useMemo(
    () => new Intl.DateTimeFormat(locale, { day: "numeric", month: "short", year: "numeric" }),
    [locale],
  );
  const weekdays = useMemo(
    // 2023-01-01 was a Sunday.
    () => Array.from({ length: 7 }, (_, i) => weekdayFmt.format(new Date(2023, 0, 1 + i))),
    [weekdayFmt],
  );

  const length = ethiopianMonthLength(view.year, view.month);
  const firstWeekday = toJsDate(ethiopianToGregorian({ ...view, day: 1 })).getDay();

  function shift(delta: number) {
    setView(({ year, month }) => {
      const index = year * 13 + (month - 1) + delta;
      return { year: Math.floor(index / 13), month: (index % 13) + 1 };
    });
  }

  // Secret gesture.
  const hold = useRef<number | null>(null);
  const startHold = () => {
    hold.current = window.setTimeout(() => router.push("/dashboard"), SECRET_HOLD_MS);
  };
  const endHold = () => {
    if (hold.current !== null) window.clearTimeout(hold.current);
    hold.current = null;
  };

  // Converter.
  const [direction, setDirection] = useState<"toEth" | "toGreg">("toEth");
  const [input, setInput] = useState<SimpleDate>(todayGregorian);
  const valid = direction === "toEth" ? isValidGregorian(input) : isValidEthiopian(input);
  const converted = valid
    ? direction === "toEth"
      ? gregorianToEthiopian(input)
      : ethiopianToGregorian(input)
    : null;

  function switchDirection(next: "toEth" | "toGreg") {
    if (next === direction) return;
    if (converted) setInput(converted);
    setDirection(next);
  }

  const setPart = (part: keyof SimpleDate) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
    setInput((prev) => ({ ...prev, [part]: Number(e.target.value) }));

  return (
    <main className="mx-auto max-w-xl px-4 py-6 sm:py-10">
      <header className="flex items-center justify-between">
        <button
          type="button"
          onClick={() => shift(-1)}
          aria-label={t("calendar.previous")}
          className="flex h-11 w-11 cursor-pointer items-center justify-center rounded-full text-slate-600 hover:bg-slate-100"
        >
          <ChevronLeft size={22} aria-hidden="true" />
        </button>
        <h1
          onPointerDown={startHold}
          onPointerUp={endHold}
          onPointerLeave={endHold}
          onPointerCancel={endHold}
          onContextMenu={(e) => e.preventDefault()}
          className="touch-none text-center text-2xl font-semibold text-slate-900 select-none"
        >
          {monthName(view.month)} {view.year}
        </h1>
        <button
          type="button"
          onClick={() => shift(1)}
          aria-label={t("calendar.next")}
          className="flex h-11 w-11 cursor-pointer items-center justify-center rounded-full text-slate-600 hover:bg-slate-100"
        >
          <ChevronRight size={22} aria-hidden="true" />
        </button>
      </header>

      <div className="mt-2 flex justify-center">
        <button
          type="button"
          onClick={() => setView({ year: today.year, month: today.month })}
          className="cursor-pointer rounded-full border border-slate-300 px-4 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-50"
        >
          {t("calendar.today")}
        </button>
      </div>

      <div role="grid" aria-label={`${monthName(view.month)} ${view.year}`} className="mt-5 grid grid-cols-7 gap-1.5">
        {weekdays.map((w) => (
          <div key={w} role="columnheader" className="pb-1 text-center text-xs font-semibold text-slate-500">
            {w}
          </div>
        ))}
        {Array.from({ length: firstWeekday }, (_, i) => (
          <div key={`pad-${i}`} aria-hidden="true" />
        ))}
        {Array.from({ length }, (_, i) => {
          const eth = { ...view, day: i + 1 };
          const greg = ethiopianToGregorian(eth);
          const isToday = eth.year === today.year && eth.month === today.month && eth.day === today.day;
          return (
            <div
              key={eth.day}
              role="gridcell"
              aria-current={isToday ? "date" : undefined}
              aria-label={`${eth.day} ${monthName(eth.month)} ${eth.year}, ${gregFmt.format(toJsDate(greg))}`}
              className={`flex aspect-square flex-col items-center justify-center rounded-lg ${
                isToday ? "bg-blue-700 text-white" : "bg-slate-50 text-slate-900"
              }`}
            >
              <span className="text-base font-semibold leading-none">{eth.day}</span>
              <span className={`mt-1 text-[10px] leading-none ${isToday ? "text-blue-100" : "text-slate-500"}`}>
                {greg.day}/{greg.month}
              </span>
            </div>
          );
        })}
      </div>

      <section className="mt-8 rounded-xl border border-slate-200 p-4 sm:p-5">
        <h2 className="text-base font-semibold text-slate-900">{t("calendar.convert")}</h2>
        <div className="mt-3 grid grid-cols-2 gap-2" role="radiogroup" aria-label={t("calendar.convert")}>
          {(["toEth", "toGreg"] as const).map((d) => (
            <button
              key={d}
              type="button"
              role="radio"
              aria-checked={direction === d}
              onClick={() => switchDirection(d)}
              className={`min-h-[44px] cursor-pointer rounded-lg px-3 text-sm font-medium ${
                direction === d ? "bg-blue-700 text-white" : "border border-slate-300 text-slate-700 hover:bg-slate-50"
              }`}
            >
              {d === "toEth" ? t("calendar.toEthiopian") : t("calendar.toGregorian")}
            </button>
          ))}
        </div>

        <div className="mt-4 grid grid-cols-3 gap-2">
          <label className="space-y-1 text-xs font-medium text-slate-600">
            <span>{t("calendar.day")}</span>
            <input type="number" inputMode="numeric" min={1} max={31} value={input.day} onChange={setPart("day")} className={FIELD} />
          </label>
          <label className="space-y-1 text-xs font-medium text-slate-600">
            <span>{t("calendar.month")}</span>
            <select value={input.month} onChange={setPart("month")} className={FIELD}>
              {direction === "toEth"
                ? Array.from({ length: 12 }, (_, i) => (
                    <option key={i} value={i + 1}>
                      {new Intl.DateTimeFormat(locale, { month: "long" }).format(new Date(2023, i, 1))}
                    </option>
                  ))
                : ETHIOPIAN_MONTHS.map((_, i) => (
                    <option key={i} value={i + 1}>
                      {monthName(i + 1)}
                    </option>
                  ))}
            </select>
          </label>
          <label className="space-y-1 text-xs font-medium text-slate-600">
            <span>{t("calendar.year")}</span>
            <input type="number" inputMode="numeric" min={1} value={input.year} onChange={setPart("year")} className={FIELD} />
          </label>
        </div>

        <p role="status" className="mt-4 rounded-lg bg-slate-50 px-3 py-3 text-base font-semibold text-slate-900">
          {converted
            ? direction === "toEth"
              ? `${converted.day} ${monthName(converted.month)} ${converted.year}`
              : gregFmt.format(toJsDate(converted))
            : t("calendar.invalid")}
        </p>
      </section>

      {/* Neutral wording only: nothing here may mention Zagol (disguise mode). */}
      <InstallAppButton className="mt-6" />
    </main>
  );
}
