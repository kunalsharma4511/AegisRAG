"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import RoleBadge from "./RoleBadge";
import { canManageDocuments } from "@/lib/auth";
import type { User } from "@/lib/types";

export default function AppShell({
  user,
  onLogout,
  children,
}: {
  user: User | null;
  onLogout: () => void;
  children: React.ReactNode;
}) {
  const pathname = usePathname();
  const link = (href: string, label: string) => (
    <Link
      href={href}
      className={`rounded-md px-3 py-1.5 text-sm font-medium ${
        pathname.startsWith(href)
          ? "bg-neutral-200 dark:bg-neutral-800"
          : "text-neutral-600 hover:bg-neutral-100 dark:text-neutral-400 dark:hover:bg-neutral-900"
      }`}
    >
      {label}
    </Link>
  );

  return (
    <div className="flex h-screen flex-col">
      <header className="flex h-14 shrink-0 items-center justify-between border-b border-neutral-200 bg-white px-4 dark:border-neutral-800 dark:bg-neutral-900">
        <div className="flex items-center gap-4">
          <span className="text-base font-semibold tracking-tight">AegisRAG</span>
          <nav className="flex gap-1">
            {link("/chat", "Chat")}
            {canManageDocuments(user) && link("/admin/documents", "Documents")}
          </nav>
        </div>
        {user && (
          <div className="flex items-center gap-3">
            <div className="hidden items-center gap-1.5 sm:flex">
              {user.roles.map((r) => (
                <RoleBadge key={r} role={r} />
              ))}
            </div>
            <span className="hidden text-sm text-neutral-600 dark:text-neutral-400 md:inline">{user.full_name}</span>
            <button
              onClick={onLogout}
              className="rounded-md border border-neutral-300 px-3 py-1.5 text-sm hover:bg-neutral-100 dark:border-neutral-700 dark:hover:bg-neutral-800"
            >
              Sign out
            </button>
          </div>
        )}
      </header>
      <main className="min-h-0 flex-1">{children}</main>
    </div>
  );
}
