import Link from "next/link";
import type { ElementType } from "react";
import { ChevronRight } from "lucide-react";

export type ListLinkTone = "pink" | "emerald" | "cream" | "danger";

export interface ListLinkProps {
  href?: string;
  onClick?: () => void;
  icon?: ElementType;
  title: string;
  subtitle?: string;
  tone?: ListLinkTone;
  badge?: string;
}

export function ListLink({
  href,
  onClick,
  title,
  subtitle,
  badge,
}: ListLinkProps) {
  const inner = (
    <>
      <span className="min-w-0 flex-1 text-left">
        <span className="flex items-center gap-2">
          <span className="truncate text-sm font-semibold text-ink-strong">
            {title}
          </span>
          {badge && (
            <span className="rounded-full bg-cream/70 px-2 py-0.5 text-[11px] font-medium text-ink-strong">
              {badge}
            </span>
          )}
        </span>
        {subtitle && (
          <span className="mt-0.5 block truncate text-xs text-ink-muted">
            {subtitle}
          </span>
        )}
      </span>
      <ChevronRight
        size={17}
        aria-hidden="true"
        className="shrink-0 text-ink-faint transition-transform group-hover:translate-x-0.5 group-hover:text-emerald"
      />
    </>
  );

  const classes =
    "group flex min-h-[56px] w-full cursor-pointer items-center justify-between gap-3 rounded-xl border border-line bg-white px-4 py-3 transition-colors duration-150 hover:border-line-strong hover:bg-cream-subtle";

  if (href) {
    return (
      <Link href={href} className={classes}>
        {inner}
      </Link>
    );
  }

  return (
    <button type="button" onClick={onClick} className={classes}>
      {inner}
    </button>
  );
}
