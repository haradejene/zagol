import type { Role, UserSession } from "@/types";

export function hasRole(session: UserSession | null, allowed: Role[]): boolean {
  if (!session) return false;
  return allowed.includes(session.role);
}

export function isTier1OrAbove(session: UserSession | null): boolean {
  return session !== null && session.tier >= 1;
}

export function isVerifiedUser(session: UserSession | null): boolean {
  return (
    session !== null &&
    session.role === "user" &&
    (session.tier >= 2 || session.verificationStatus === "verified")
  );
}

export function isAdminOrAdvocate(session: UserSession | null): boolean {
  return hasRole(session, ["advocate", "super_admin"]);
}

export function isSuperAdmin(session: UserSession | null): boolean {
  return hasRole(session, ["super_admin"]);
}
