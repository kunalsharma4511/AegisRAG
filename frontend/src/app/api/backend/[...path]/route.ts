import { NextRequest } from "next/server";
import { API_URL } from "@/lib/backend";
import { TOKEN_COOKIE } from "@/lib/session";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

const SKIP_REQUEST_HEADERS = new Set(["host", "cookie", "connection", "authorization"]);
const SKIP_RESPONSE_HEADERS = new Set(["content-encoding", "content-length", "transfer-encoding", "connection"]);
// Login must go through /api/auth/login so the token lands in the httpOnly cookie, never in JS.
const BLOCKED = ["auth/login", "auth/demo-login"];

async function handler(req: NextRequest, ctx: { params: Promise<{ path: string[] }> }) {
  const { path: segments } = await ctx.params;
  const path = segments.join("/");
  if (BLOCKED.some((p) => path === p || path.startsWith(`${p}/`))) {
    return new Response("Not found", { status: 404 });
  }

  // CSRF defence in depth (the cookie is also SameSite=Lax): unsafe methods must be same-origin.
  if (req.method !== "GET" && req.method !== "HEAD") {
    const origin = req.headers.get("origin");
    const host = req.headers.get("x-forwarded-host") ?? req.headers.get("host");
    if (origin && host && new URL(origin).host !== host) {
      return new Response("Forbidden", { status: 403 });
    }
  }

  const headers = new Headers();
  req.headers.forEach((value, key) => {
    if (!SKIP_REQUEST_HEADERS.has(key.toLowerCase())) headers.set(key, value);
  });
  const token = req.cookies.get(TOKEN_COOKIE)?.value;
  if (token) headers.set("authorization", `Bearer ${token}`);

  const init: RequestInit & { duplex?: "half" } = { method: req.method, headers, cache: "no-store", redirect: "manual" };
  if (req.method !== "GET" && req.method !== "HEAD") {
    init.body = req.body;
    init.duplex = "half"; // stream uploads and chat bodies straight through
  }

  let upstream: Response;
  try {
    upstream = await fetch(`${API_URL}/${path}${req.nextUrl.search}`, init);
  } catch {
    return Response.json({ detail: "Backend unavailable" }, { status: 502 });
  }

  const out = new Headers();
  upstream.headers.forEach((value, key) => {
    if (!SKIP_RESPONSE_HEADERS.has(key.toLowerCase())) out.set(key, value);
  });
  return new Response(upstream.body, { status: upstream.status, headers: out });
}

export { handler as GET, handler as POST, handler as PUT, handler as PATCH, handler as DELETE };
