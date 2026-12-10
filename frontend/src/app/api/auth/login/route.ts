import { NextRequest, NextResponse } from "next/server";
import { API_URL } from "@/lib/backend";
import { TOKEN_COOKIE } from "@/lib/session";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

/** Logs in against the backend and stores the JWT in an httpOnly cookie: the browser's JavaScript
 *  never sees the token, so an injected script cannot steal it. */
export async function POST(req: NextRequest) {
  let body: { email?: string; password?: string; demo?: boolean };
  try {
    body = await req.json();
  } catch {
    return NextResponse.json({ detail: "Invalid request" }, { status: 400 });
  }
  const demo = body.demo === true;
  const headers: Record<string, string> = { "content-type": "application/json" };
  const xff = req.headers.get("x-forwarded-for");
  if (xff) headers["x-forwarded-for"] = xff;

  const upstream = await fetch(`${API_URL}/auth/${demo ? "demo-login" : "login"}`, {
    method: "POST",
    headers,
    body: JSON.stringify(demo ? { email: body.email } : { email: body.email, password: body.password }),
  }).catch(() => null);
  if (!upstream) return NextResponse.json({ detail: "Backend unavailable" }, { status: 502 });

  const data = await upstream.json().catch(() => ({}));
  if (!upstream.ok) {
    const res = NextResponse.json({ detail: data.detail ?? "Login failed" }, { status: upstream.status });
    const retry = upstream.headers.get("retry-after");
    if (retry) res.headers.set("retry-after", retry);
    return res;
  }

  const res = NextResponse.json({ user: data.user });
  res.cookies.set(TOKEN_COOKIE, data.access_token, {
    httpOnly: true,
    sameSite: "lax",
    secure: process.env.COOKIE_SECURE === "true",
    path: "/",
    maxAge: data.expires_in,
  });
  return res;
}
