import { NextRequest, NextResponse } from "next/server";
import { API_URL } from "@/lib/backend";
import { TOKEN_COOKIE } from "@/lib/session";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

export async function GET(req: NextRequest) {
  const token = req.cookies.get(TOKEN_COOKIE)?.value;
  if (!token) return NextResponse.json({ detail: "Not authenticated" }, { status: 401 });
  const upstream = await fetch(`${API_URL}/auth/me`, {
    headers: { authorization: `Bearer ${token}` },
    cache: "no-store",
  }).catch(() => null);
  if (!upstream) return NextResponse.json({ detail: "Backend unavailable" }, { status: 502 });
  return NextResponse.json(await upstream.json().catch(() => ({})), { status: upstream.status });
}
