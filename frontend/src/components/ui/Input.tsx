import { useId, type InputHTMLAttributes } from "react";

export interface InputProps extends InputHTMLAttributes<HTMLInputElement> {
  label?: string;
  hint?: string;
}

/** 16px text: iOS zooms the page when a focused input is smaller. */
export function Input({
  label,
  hint,
  id,
  className = "",
  "aria-describedby": ariaDescribedBy,
  ...props
}: InputProps) {
  const generatedId = useId();
  const inputId = id ?? generatedId;
  const hintId = hint ? `${inputId}-hint` : undefined;
  const describedBy =
    [ariaDescribedBy, hintId].filter(Boolean).join(" ") || undefined;

  return (
    <label htmlFor={inputId} className="block space-y-1.5">
      {label && <span className="block text-sm font-semibold text-ink-strong">{label}</span>}
      <input
        id={inputId}
        aria-describedby={describedBy}
        className={`h-12 w-full rounded-xl border border-line-strong bg-white px-4 text-base text-ink-strong placeholder:text-ink-faint focus:border-emerald focus:outline-none focus:ring-2 focus:ring-emerald/20 ${className}`}
        {...props}
      />
      {hint && (
        <span id={hintId} className="block text-sm text-ink-muted">
          {hint}
        </span>
      )}
    </label>
  );
}
