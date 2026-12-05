"use client";

import { useCallback, useEffect, useState } from "react";
import type { UserSession } from "@/types";
import { getMe, logout as apiLogout, panicLogout } from "@/lib/api/auth";
import { clearLegacyAuthCookies, meOutToSession } from "@/lib/auth/session";
import { clearUnlockedVaultKeys } from "@/lib/crypto";

export function useAuth(initialSession: UserSession | null = null) {
  const [session, setSession] = useState<UserSession | null>(initialSession);
  const [loading, setLoading] = useState(initialSession === null);

  const refreshMe = useCallback(async () => {
    setLoading(true);
    try {
      const me = await getMe();
      const mapped = meOutToSession(me);
      setSession(mapped);
      return mapped;
    } catch {
      setSession(null);
      return null;
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (initialSession !== null) return;
    let active = true;
    getMe()
      .then((me) => {
        if (active) setSession(meOutToSession(me));
      })
      .catch(() => {
        if (active) setSession(null);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [initialSession]);

  const signOut = useCallback(async () => {
    setLoading(true);
    try {
      await apiLogout();
    } catch {
      // Clear local state even if offline
    } finally {
      clearUnlockedVaultKeys();
      clearLegacyAuthCookies();
      setSession(null);
      setLoading(false);
    }
  }, []);

  const triggerPanic = useCallback(async () => {
    setLoading(true);
    try {
      await panicLogout();
    } catch {
      // Best-effort server revoke; local wipe always completes
    } finally {
      clearUnlockedVaultKeys();
      clearLegacyAuthCookies();
      setSession(null);
      setLoading(false);
    }
  }, []);

  return {
    session,
    setSession,
    loading,
    refreshMe,
    signOut,
    triggerPanic,
  };
}
