import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";
import {
  canAccessAdmin,
  canAccessDashboard,
  parseAuthCookies,
} from "@/lib/auth/session";

export function middleware(request: NextRequest) {
  const { pathname } = request.nextUrl;
  const auth = parseAuthCookies((name) => request.cookies.get(name)?.value);

  if (pathname.startsWith("/dashboard")) {
    if (!canAccessDashboard(auth)) {
      const loginUrl = new URL("/login", request.url);
      loginUrl.searchParams.set("next", pathname);
      return NextResponse.redirect(loginUrl);
    }
  }

  if (pathname.startsWith("/admin")) {
    if (!canAccessAdmin(auth)) {
      const loginUrl = new URL("/login", request.url);
      loginUrl.searchParams.set("next", pathname);
      return NextResponse.redirect(loginUrl);
    }
  }

  return NextResponse.next();
}

export const config = {
  matcher: ["/dashboard/:path*", "/admin/:path*"],
};
