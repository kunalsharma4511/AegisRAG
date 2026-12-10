"use client";

import { useCallback, useEffect, useState } from "react";
import type { User } from "./types";

export function useUser() {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const res = await fetch("/api/auth/me");
        if (res.status === 401) {
          await fetch("/api/auth/logout", { method: "POST" });
          window.location.href = "/login";
          return;
        }
        if (res.ok && !cancelled) setUser((await res.json()) as User);
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  const logout = useCallback(async () => {
    await fetch("/api/auth/logout", { method: "POST" });
    window.location.href = "/login";
  }, []);

  return { user, loading, logout };
}

export const canManageDocuments = (user: User | null) =>
  !!user && (user.roles.includes("admin") || user.roles.includes("hr"));
