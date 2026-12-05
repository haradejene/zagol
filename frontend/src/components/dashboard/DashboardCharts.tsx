"use client";

import { useState } from "react";
import { useLocale } from "@/hooks/useLocale";

const SERIES = {
  Weekly: [
    { label: "chart.mon", count: 2 },
    { label: "chart.tue", count: 4 },
    { label: "chart.wed", count: 3 },
    { label: "chart.thu", count: 6 },
    { label: "chart.fri", count: 5 },
    { label: "chart.sat", count: 7 },
    { label: "chart.sun", count: 4 },
  ],
  Monthly: [
    { label: "chart.wk1", count: 9 },
    { label: "chart.wk2", count: 14 },
    { label: "chart.wk3", count: 11 },
    { label: "chart.wk4", count: 19 },
  ],
};

export function ProtectionActivityChart() {
  const { t } = useLocale();
  const [period, setPeriod] = useState<"Weekly" | "Monthly">("Weekly");
  const data = SERIES[period];
  const max = Math.max(...data.map((d) => d.count), 1);

  return (
    <div className="rounded-2xl border border-line bg-white p-5 sm:p-6">
      <div className="mb-5 flex items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-ink-strong">
            {t("chart.savedRecords")}
          </h2>
          <p className="mt-0.5 text-xs text-ink-muted">
            {t("chart.savedHint")}
          </p>
        </div>

        <div className="inline-flex rounded-lg border border-line bg-cream-light p-0.5">
          {(["Weekly", "Monthly"] as const).map((tab) => (
            <button
              key={tab}
              type="button"
              onClick={() => setPeriod(tab)}
              className={`cursor-pointer rounded-md px-2.5 py-1 text-xs font-medium transition-colors ${
                period === tab
                  ? "bg-white text-ink-strong shadow-2xs"
                  : "text-ink-muted hover:text-ink-strong"
              }`}
            >
              {t(tab === "Weekly" ? "chart.weekly" : "chart.monthly")}
            </button>
          ))}
        </div>
      </div>

      <div className="flex h-36 items-end gap-2.5 pt-2">
        {data.map((item) => {
          const heightPct = Math.max(Math.round((item.count / max) * 100), 12);
          return (
            <div
              key={item.label}
              className="flex flex-1 flex-col items-center gap-2"
            >
              <div className="flex h-28 w-full items-end rounded-lg bg-cream-subtle/60 p-1">
                <div
                  className="w-full rounded-md bg-pink/85 transition-all duration-200"
                  style={{ height: `${heightPct}%` }}
                  title={`${t(item.label)}: ${t("dh.itemCount", { n: item.count })}`}
                />
              </div>
              <span className="text-[11px] font-medium text-ink-muted">
                {t(item.label)}
              </span>
            </div>
          );
        })}
      </div>
    </div>
  );
}

const SOURCES = [
  { name: "dash.nav.telegram", pct: 45, color: "bg-pink" },
  { name: "chart.photoHashes", pct: 25, color: "bg-emerald" },
  { name: "chart.appShare", pct: 20, color: "bg-cream" },
  { name: "chart.manual", pct: 10, color: "bg-ink-strong" },
];

export function SourcesBreakdownDonut() {
  const { t } = useLocale();
  return (
    <div className="rounded-2xl border border-line bg-white p-5 sm:p-6">
      <h2 className="text-base font-semibold text-ink-strong">
        {t("chart.sources")}
      </h2>
      <p className="mt-0.5 text-xs text-ink-muted">
        {t("chart.sourcesHint")}
      </p>

      <div className="mt-5 space-y-3.5">
        {SOURCES.map((src) => (
          <div key={src.name} className="space-y-1.5">
            <div className="flex items-center justify-between text-xs">
              <span className="font-medium text-ink-strong">{t(src.name)}</span>
              <span className="font-semibold tabular-nums text-ink-muted">
                {src.pct}%
              </span>
            </div>
            <div className="h-2 overflow-hidden rounded-full bg-cream-subtle">
              <div
                className={`h-full rounded-full ${src.color}`}
                style={{ width: `${src.pct}%` }}
              />
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
