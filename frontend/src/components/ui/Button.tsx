"use client";

import type { ButtonHTMLAttributes } from "react";

export type ButtonVariant = "primary" | "secondary" | "accent" | "danger" | "ghost";
export type ButtonSize = "sm" | "md" | "lg";

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
}

// Calm teal is the one main action colour; rose is reserved for brand accents.
const VARIANT_CLASSES: Record<ButtonVariant, string> = {
  primary: "bg-emerald text-white hover:bg-emerald-strong active:bg-emerald-strong",
  accent: "bg-pink text-white hover:bg-pink-strong",
  secondary: "border border-line-strong bg-white text-ink-strong hover:bg-cream-subtle",
  danger: "bg-danger text-white hover:bg-[#912018]",
  ghost: "bg-transparent text-ink-muted hover:bg-cream-subtle hover:text-ink-strong",
};

// Mobile first: 48px targets by default; "sm" is still 40px for dense rows.
const SIZE_CLASSES: Record<ButtonSize, string> = {
  sm: "min-h-[40px] px-3.5 text-sm rounded-lg",
  md: "min-h-[48px] px-5 text-[15px] rounded-xl",
  lg: "min-h-[52px] px-6 text-base rounded-xl",
};

export function Button({
  variant = "primary",
  size = "md",
  className = "",
  type = "button",
  ...props
}: ButtonProps) {
  return (
    <button
      type={type}
      className={`inline-flex cursor-pointer items-center justify-center gap-2 font-semibold transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald focus-visible:ring-offset-2 disabled:pointer-events-none disabled:opacity-50 ${VARIANT_CLASSES[variant]} ${SIZE_CLASSES[size]} ${className}`}
      {...props}
    />
  );
}
