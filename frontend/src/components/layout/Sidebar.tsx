"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

export interface SidebarItem {
  href: string;
  label: string;
  description?: string;
}

export function Sidebar({
  title,
  items,
}: {
  title: string;
  items: SidebarItem[];
}) {
  const pathname = usePathname();

  return (
    <aside className="w-full shrink-0 border-b border-line/70 bg-white p-4 md:w-68 md:border-r md:border-b-0">
      <p className="mb-3 px-2.5 text-xs font-bold tracking-wider text-ink-faint uppercase">
        {title}
      </p>
      <nav className="flex flex-wrap gap-1.5 md:flex-col">
        {items.map((item) => {
          const active = pathname === item.href;
          return (
            <Link
              key={item.href}
              href={item.href}
              className={`rounded-xl px-3.5 py-2.5 text-sm font-semibold transition-colors ${
                active
                  ? "bg-pink-soft text-pink-strong"
                  : "text-ink-muted hover:bg-cream/50 hover:text-ink-strong"
              }`}
            >
              {item.label}
            </Link>
          );
        })}
      </nav>
    </aside>
  );
}
