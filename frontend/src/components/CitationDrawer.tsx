"use client";

import type { Citation } from "@/lib/types";

export default function CitationDrawer({
  citations,
  activeId,
  onSelect,
  onClose,
}: {
  citations: Citation[];
  activeId: string;
  onSelect: (chunkId: string) => void;
  onClose: () => void;
}) {
  return (
    <aside
      className="fixed inset-y-0 right-0 z-30 flex w-full max-w-md flex-col border-l border-neutral-200 bg-white shadow-xl dark:border-neutral-800 dark:bg-neutral-900"
      aria-label="Sources"
    >
      <div className="flex h-14 shrink-0 items-center justify-between border-b border-neutral-200 px-4 dark:border-neutral-800">
        <h2 className="text-sm font-semibold">Sources ({citations.length})</h2>
        <button
          onClick={onClose}
          className="rounded-md px-2 py-1 text-sm hover:bg-neutral-100 dark:hover:bg-neutral-800"
          aria-label="Close sources"
        >
          ✕
        </button>
      </div>
      <div className="min-h-0 flex-1 space-y-3 overflow-y-auto p-4">
        {citations.map((c) => {
          const active = c.chunk_id === activeId;
          return (
            <div
              key={c.chunk_id}
              className={`rounded-lg border p-3 text-sm ${
                active
                  ? "border-indigo-400 bg-indigo-50 dark:border-indigo-500 dark:bg-indigo-950/40"
                  : "border-neutral-200 dark:border-neutral-800"
              }`}
            >
              <button onClick={() => onSelect(c.chunk_id)} className="w-full text-left">
                <div className="font-medium">
                  {c.filename}, p. {c.page_number}
                </div>
                <div className="mt-0.5 text-xs text-neutral-500">
                  {[c.department, c.location, c.heading_path.join(" › ")].filter(Boolean).join(" · ")}
                </div>
              </button>
              {active && (
                <p className="mt-2 max-h-80 overflow-y-auto whitespace-pre-wrap rounded bg-white/60 p-2 text-xs leading-relaxed dark:bg-black/20">
                  {c.snippet}
                </p>
              )}
            </div>
          );
        })}
      </div>
      <p className="border-t border-neutral-200 p-3 text-xs text-neutral-500 dark:border-neutral-800">
        Personal data in snippets is masked.
      </p>
    </aside>
  );
}
