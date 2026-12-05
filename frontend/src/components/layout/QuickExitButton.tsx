"use client";

import { useId, useRef, useState } from "react";
import { useQuickExit } from "@/hooks/useQuickExit";
import { useLocale } from "@/hooks/useLocale";

export const PANIC_HOLD_MS = 2_000;

/**
 * Tap: quick exit (also Esc twice). Hold for 2 seconds: panic wipe, then exit (FR-SAF-5).
 * The fill bar shows the hold progress.
 */
export function QuickExitButton({ label = "Quick Exit" }: { label?: string }) {
  const { triggerQuickExit, triggerPanicExit } = useQuickExit();
  const { t } = useLocale();
  const [holding, setHolding] = useState(false);
  const timer = useRef<number | null>(null);
  const panicked = useRef(false);
  const hintId = useId();

  function startHold() {
    panicked.current = false;
    setHolding(true);
    timer.current = window.setTimeout(() => {
      panicked.current = true;
      void triggerPanicExit();
    }, PANIC_HOLD_MS);
  }

  function endHold() {
    setHolding(false);
    if (timer.current !== null) {
      window.clearTimeout(timer.current);
      timer.current = null;
    }
  }

  return (
    <button
      type="button"
      onClick={() => {
        if (!panicked.current) triggerQuickExit();
      }}
      onPointerDown={startHold}
      onPointerUp={endHold}
      onPointerLeave={endHold}
      onPointerCancel={endHold}
      onContextMenu={(e) => e.preventDefault()}
      title={t("panic.holdHint")}
      aria-label={label}
      aria-describedby={hintId}
      className="relative inline-flex min-h-[44px] cursor-pointer touch-none items-center overflow-hidden whitespace-nowrap rounded-xl bg-ink-strong px-4 text-sm font-semibold text-white transition-colors duration-150 select-none hover:bg-ink"
    >
      <span
        aria-hidden="true"
        className="absolute inset-y-0 left-0 bg-danger"
        style={{
          width: holding ? "100%" : "0%",
          transition: holding ? `width ${PANIC_HOLD_MS}ms linear` : "none",
        }}
      />
      <span className="relative">{label}</span>
      <span id={hintId} className="sr-only">
        {t("panic.holdHint")}
      </span>
    </button>
  );
}
