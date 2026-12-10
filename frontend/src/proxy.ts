import { NextRequest, NextResponse } from "next/server";
import { TOKEN_COOKIE } from "@/lib/session";

// (Next.js 16 calls this file `proxy`; it used to be `middleware`.)
// Cheap gate only: it checks that a cookie EXISTS. The backend validates the token on every call.
export function proxy(req: NextRequest) {
  const hasToken = req.cookies.has(TOKEN_COOKIE);
  const { pathname } = req.nextUrl;
  if (!hasToken && (pathname.startsWith("/chat") || pathname.startsWith("/admin"))) {
    const url = req.nextUrl.clone();
    url.pathname = "/login";
    url.search = `?next=${encodeURIComponent(pathname + req.nextUrl.search)}`;
    return NextResponse.redirect(url);
  }
  if (hasToken && pathname === "/login") {
    const url = req.nextUrl.clone();
    url.pathname = "/chat";
    url.search = "";
    return NextResponse.redirect(url);
  }
  return NextResponse.next();
}

export const config = { matcher: ["/chat/:path*", "/admin/:path*", "/login"] };
