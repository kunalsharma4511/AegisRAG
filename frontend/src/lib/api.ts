export class ApiError extends Error {
  status: number;
  retryAfter: number | null;
  constructor(status: number, message: string, retryAfter: string | null = null) {
    super(message);
    this.status = status;
    this.retryAfter = retryAfter ? Number(retryAfter) || null : null;
  }
}

export async function sessionExpired(): Promise<never> {
  await fetch("/api/auth/logout", { method: "POST" });
  window.location.href = "/login";
  throw new ApiError(401, "Session expired");
}

export async function errorFrom(res: Response): Promise<ApiError> {
  let detail = `Request failed (${res.status})`;
  try {
    const j = await res.json();
    if (typeof j.detail === "string") detail = j.detail;
    else if (Array.isArray(j.detail) && j.detail[0]?.msg) detail = String(j.detail[0].msg);
  } catch {
    /* body was not JSON */
  }
  return new ApiError(res.status, detail, res.headers.get("retry-after"));
}

/** Calls the FastAPI backend through the Next.js proxy (which adds the auth cookie's token). */
export async function api<T = unknown>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body && !(init.body instanceof FormData) && !headers.has("content-type")) {
    headers.set("content-type", "application/json");
  }
  const res = await fetch(`/api/backend/${path}`, { ...init, headers });
  if (res.status === 401) return sessionExpired();
  if (!res.ok) throw await errorFrom(res);
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export function describeError(e: unknown): string {
  if (e instanceof ApiError) {
    if (e.status === 429) return `Too many requests. Try again in ${e.retryAfter ?? "a few"} seconds.`;
    return e.message;
  }
  return e instanceof Error ? e.message : "Something went wrong";
}
