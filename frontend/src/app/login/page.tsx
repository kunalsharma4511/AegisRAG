"use client";

import { FormEvent, Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import RoleBadge from "@/components/RoleBadge";
import type { DemoAccount } from "@/lib/types";

function LoginForm() {
  const router = useRouter();
  const params = useSearchParams();
  const next = params.get("next");
  const destination = next && next.startsWith("/") && !next.startsWith("//") ? next : "/chat";

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [demo, setDemo] = useState<DemoAccount[]>([]);

  // Only exists when the backend runs with APP_ENV=development (it answers 404 otherwise).
  useEffect(() => {
    fetch("/api/backend/auth/demo-accounts")
      .then((r) => (r.ok ? r.json() : []))
      .then((d: DemoAccount[]) => setDemo(Array.isArray(d) ? d : []))
      .catch(() => setDemo([]));
  }, []);

  const login = async (payload: Record<string, unknown>) => {
    setBusy(true);
    setError(null);
    try {
      const res = await fetch("/api/auth/login", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (!res.ok) {
        const j = await res.json().catch(() => ({}));
        const wait = res.headers.get("retry-after");
        setError(
          res.status === 429
            ? `Too many attempts. Try again in ${wait ?? "a few"} seconds.`
            : typeof j.detail === "string"
              ? j.detail
              : "Sign-in failed",
        );
        return;
      }
      router.replace(destination);
      router.refresh();
    } finally {
      setBusy(false);
    }
  };

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    login({ email, password });
  };

  const inputClass =
    "w-full rounded-lg border border-neutral-300 bg-white px-3 py-2 text-sm outline-none focus:border-indigo-500 dark:border-neutral-700 dark:bg-neutral-950";

  return (
    <div className="flex min-h-screen items-center justify-center p-4">
      <div className="w-full max-w-md space-y-6">
        <div className="text-center">
          <h1 className="text-2xl font-semibold tracking-tight">AegisRAG</h1>
          <p className="mt-1 text-sm text-neutral-500">Permission-aware answers from your company documents</p>
        </div>

        <form
          onSubmit={onSubmit}
          className="space-y-4 rounded-2xl border border-neutral-200 bg-white p-6 shadow-sm dark:border-neutral-800 dark:bg-neutral-900"
        >
          <div>
            <label htmlFor="email" className="mb-1 block text-sm font-medium">
              Email
            </label>
            <input
              id="email"
              type="email"
              autoComplete="username"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              className={inputClass}
            />
          </div>
          <div>
            <label htmlFor="password" className="mb-1 block text-sm font-medium">
              Password
            </label>
            <input
              id="password"
              type="password"
              autoComplete="current-password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className={inputClass}
            />
          </div>
          {error && (
            <div role="alert" className="rounded-md bg-rose-50 px-3 py-2 text-sm text-rose-800 dark:bg-rose-950/40 dark:text-rose-200">
              {error}
            </div>
          )}
          <button
            type="submit"
            disabled={busy}
            className="w-full rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-60"
          >
            {busy ? "Signing in…" : "Sign in"}
          </button>
        </form>

        {demo.length > 0 && (
          <div className="rounded-2xl border border-dashed border-neutral-300 p-4 dark:border-neutral-700">
            <p className="mb-3 text-xs font-medium uppercase tracking-wide text-neutral-500">
              Demo accounts (development only)
            </p>
            <div className="grid gap-2 sm:grid-cols-2">
              {demo.map((a) => (
                <button
                  key={a.email}
                  disabled={busy}
                  onClick={() => login({ demo: true, email: a.email })}
                  className="rounded-lg border border-neutral-200 p-3 text-left hover:bg-neutral-100 disabled:opacity-60 dark:border-neutral-800 dark:hover:bg-neutral-900"
                >
                  <div className="text-sm font-medium">{a.full_name}</div>
                  <div className="mt-1 flex flex-wrap gap-1">
                    {a.roles.map((r) => (
                      <RoleBadge key={r} role={r} />
                    ))}
                  </div>
                </button>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

export default function LoginPage() {
  return (
    <Suspense fallback={null}>
      <LoginForm />
    </Suspense>
  );
}
