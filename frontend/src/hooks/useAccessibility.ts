"use client";

import { useSyncExternalStore } from "react";

export type TextScale = "normal" | "large" | "xlarge";

interface AccessibilityState {
  textScale: TextScale;
  simpleMode: boolean;
}

const SCALE_PERCENT: Record<TextScale, string> = {
  normal: "100%",
  large: "115%",
  xlarge: "130%",
};

let state: AccessibilityState = {
  textScale: "normal",
  simpleMode: false,
};

const listeners = new Set<() => void>();

function emit() {
  for (const fn of listeners) fn();
}

function subscribe(fn: () => void) {
  listeners.add(fn);
  return () => {
    listeners.delete(fn);
  };
}

function getSnapshot(): AccessibilityState {
  return state;
}

export function setTextScale(textScale: TextScale): void {
  state = { ...state, textScale };
  if (typeof document !== "undefined") {
    document.documentElement.style.fontSize = SCALE_PERCENT[textScale];
  }
  emit();
}

export function setSimpleMode(simpleMode: boolean): void {
  state = { ...state, simpleMode };
  emit();
}

/** In-memory accessibility preferences (resets on reload; never persisted). */
export function useAccessibility() {
  const snap = useSyncExternalStore(subscribe, getSnapshot, getSnapshot);
  return {
    textScale: snap.textScale,
    simpleMode: snap.simpleMode,
    setTextScale,
    setSimpleMode,
  };
}
