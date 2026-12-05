import type { HTMLAttributes } from "react";

export type BadgeTone =
  | "neutral"
  | "info"
  | "success"
  | "warning"
  | "danger"
  | "pink"
  | "emerald"
  | "cream";

const TONE_CLASSES: Record<BadgeTone, string> = {
  neutral: "bg-cream-subtle text-ink-muted",
  cream: "bg-cream text-ink-strong",
  pink: "bg-pink-soft text-pink-strong",
  emerald: "bg-emerald-soft text-emerald-strong",
  info: "bg-emerald-soft text-emerald-strong",
  success: "bg-emerald-soft text-emerald-strong",
  warning: "bg-amber-50 text-amber-900",
  danger: "bg-danger-soft text-danger",
};

export interface BadgeProps extends HTMLAttributes<HTMLSpanElement> {
  tone?: BadgeTone;
}

export function Badge({
  tone = "neutral",
  className = "",
  ...props
}: BadgeProps) {
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-semibold ${TONE_CLASSES[tone]} ${className}`}
      {...props}
    />
  );
}
