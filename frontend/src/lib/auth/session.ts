import { isSupportedLocale } from "@/lib/i18n/config";
import type { MeOut, Role, UserSession } from "@/types";

export const SESSION_COOKIE_NAME = "zagol_session";
export const CSRF_COOKIE_NAME = "zagol_csrf";
export const ROLE_COOKIE_NAME = "zagol_role";
export const VERIFIED_COOKIE_NAME = "zagol_verified";

export interface AuthCookieState {
  hasSession: boolean;
  role: Role;
  isVerifiedWoman: boolean;
}

export function parseAuthCookies(
  getCookie: (name: string) => string | undefined,
): AuthCookieState {
  // Backend sets httpOnly `zagol_session` plus readable `zagol_csrf` on sign-in.
  const session =
    getCookie(SESSION_COOKIE_NAME) || getCookie(CSRF_COOKIE_NAME);
  const rawRole = getCookie(ROLE_COOKIE_NAME) as Role | undefined;
  const hasSession = Boolean(session);

  let role: Role = "anonymous";
  if (hasSession) {
    role =
      rawRole === "advocate" || rawRole === "super_admin" ? rawRole : "user";
  }

  return {
    hasSession,
    role,
    // FR-REG-4: Tier 1+ signed-in users access all safety & dashboard features.
    isVerifiedWoman: hasSession && role === "user",
  };
}

export function canAccessDashboard(state: AuthCookieState): boolean {
  return state.hasSession && state.role === "user";
}

export function canAccessAdmin(state: AuthCookieState): boolean {
  return (
    state.hasSession &&
    (state.role === "advocate" || state.role === "super_admin")
  );
}

export function getDefaultRouteForRole(role: Role): string {
  if (role === "advocate" || role === "super_admin") {
    return "/admin";
  }
  if (role === "user") {
    return "/dashboard";
  }
  return "/";
}

export function meOutToSession(me: MeOut): UserSession {
  const locale = isSupportedLocale(me.language) ? me.language : "en";
  return {
    userId: me.id,
    displayName: me.pseudonym,
    role: "user",
    tier: me.tier,
    verificationStatus: me.tier >= 2 ? "verified" : "unverified",
    locale,
    loginKinds: me.login_kinds,
  };
}

export function clearLegacyAuthCookies(): void {
  if (typeof document === "undefined") return;
  for (const name of [
    SESSION_COOKIE_NAME,
    CSRF_COOKIE_NAME,
    ROLE_COOKIE_NAME,
    VERIFIED_COOKIE_NAME,
  ]) {
    document.cookie = `${name}=; path=/; max-age=0`;
  }
}
