"use client";

import type { SessionSummary } from "@/lib/types";

function when(iso: string): string {
  const d = new Date(iso);
  const days = Math.floor((Date.now() - d.getTime()) / 86_400_000);
  if (days <= 0) return "Today";
  if (days === 1) return "Yesterday";
  if (days < 7) return `${days} days ago`;
  return d.toLocaleDateString();
}

export default function Sidebar({
  sessions,
  activeId,
  busy,
  onSelect,
  onNew,
  onDelete,
  onDeleteAll,
}: {
  sessions: SessionSummary[];
  activeId: string | null;
  busy: boolean;
  onSelect: (id: string) => void;
  onNew: () => void;
  onDelete: (id: string) => void;
  onDeleteAll: () => void;
}) {
  return (
    <div className="flex h-full flex-col">
      <div className="p-3">
        <button
          onClick={onNew}
          className="w-full rounded-lg bg-indigo-600 px-3 py-2 text-sm font-medium text-white hover:bg-indigo-700"
        >
          + New chat
        </button>
      </div>
      <nav className="min-h-0 flex-1 space-y-0.5 overflow-y-auto px-2" aria-label="Chat history">
        {sessions.length === 0 && <p className="px-2 py-3 text-xs text-neutral-500">No conversations yet.</p>}
        {sessions.map((s) => (
          <div
            key={s.id}
            className={`group flex items-center rounded-lg ${
              s.id === activeId ? "bg-neutral-200 dark:bg-neutral-800" : "hover:bg-neutral-100 dark:hover:bg-neutral-900"
            }`}
          >
            <button
              onClick={() => onSelect(s.id)}
              disabled={busy}
              className="min-w-0 flex-1 px-3 py-2 text-left disabled:opacity-60"
            >
              <div className="truncate text-sm">{s.title}</div>
              <div className="text-xs text-neutral-500">{when(s.updated_at)}</div>
            </button>
            <button
              onClick={() => onDelete(s.id)}
              disabled={busy}
              className="mr-1 rounded p-1.5 text-neutral-400 opacity-0 hover:text-rose-600 focus:opacity-100 group-hover:opacity-100"
              aria-label={`Delete conversation ${s.title}`}
            >
              🗑
            </button>
          </div>
        ))}
      </nav>
      {sessions.length > 0 && (
        <div className="border-t border-neutral-200 p-3 dark:border-neutral-800">
          <button onClick={onDeleteAll} disabled={busy} className="text-xs text-neutral-500 hover:text-rose-600">
            Delete all history
          </button>
        </div>
      )}
    </div>
  );
}
