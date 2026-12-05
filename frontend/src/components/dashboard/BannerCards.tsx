import Link from "next/link";

export interface BannerMetric {
  label: string;
  value: string | number;
  sublabel: string;
  href: string;
  accent: "pink" | "emerald" | "cream";
}

const DOT_CLASSES: Record<BannerMetric["accent"], string> = {
  pink: "bg-pink",
  emerald: "bg-emerald",
  cream: "bg-cream",
};

export function BannerCards({ metrics }: { metrics: BannerMetric[] }) {
  return (
    <div className="grid grid-cols-2 gap-3.5 sm:gap-4 lg:grid-cols-4">
      {metrics.map((m) => (
        <Link
          key={m.label}
          href={m.href}
          className="group flex flex-col justify-between rounded-2xl border border-line bg-white p-4 transition-colors duration-150 hover:border-line-strong sm:p-5"
        >
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-medium text-ink-muted">
              {m.label}
            </span>
            <span
              aria-hidden="true"
              className={`h-2 w-2 rounded-full ${DOT_CLASSES[m.accent]}`}
            />
          </div>
          <p className="mt-2.5 text-2xl font-bold tracking-tight text-ink-strong sm:text-3xl">
            {m.value}
          </p>
          <p className="mt-1.5 truncate text-xs text-ink-faint group-hover:text-ink-muted">
            {m.sublabel}
          </p>
        </Link>
      ))}
    </div>
  );
}
