"use client";

import { useCallback, useEffect } from "react";
import { clearUnlockedVaultKeys } from "@/lib/crypto";
import { panicWipe } from "@/lib/safety/panic";

const SAFE_REDIRECT_URL = "https://www.google.com/search?q=weather+today";

/** Hide the page at once and leave; replace() keeps this page out of the Back history. */
function leave(redirectUrl: string) {
  document.documentElement.style.visibility = "hidden";
  document.title = "";
  window.location.replace(redirectUrl);
}

export function useQuickExit(redirectUrl: string = SAFE_REDIRECT_URL) {
  const triggerQuickExit = useCallback(() => {
    clearUnlockedVaultKeys();
    try {
      sessionStorage.clear();
    } catch {
      // Ignore storage access restrictions
    }
    leave(redirectUrl);
  }, [redirectUrl]);

  /** Quick exit plus panic wipe (FR-SAF-5): hold the Quick Exit button. */
  const triggerPanicExit = useCallback(async () => {
    clearUnlockedVaultKeys();
    document.documentElement.style.visibility = "hidden";
    await panicWipe();
    leave(redirectUrl);
  }, [redirectUrl]);

  useEffect(() => {
    let lastEscapeAt = 0;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        const now = Date.now();
        if (now - lastEscapeAt < 650) {
          triggerQuickExit();
        }
        lastEscapeAt = now;
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [triggerQuickExit]);

  return { triggerQuickExit, triggerPanicExit };
}
