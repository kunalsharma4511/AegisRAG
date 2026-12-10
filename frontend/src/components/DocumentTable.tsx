"use client";

import RoleBadge from "./RoleBadge";
import type { DocStatus, DocumentRow, User } from "@/lib/types";

const STATUS_STYLE: Record<DocStatus, string> = {
  pending: "bg-neutral-200 text-neutral-800 dark:bg-neutral-800 dark:text-neutral-200",
  processing: "bg-sky-100 text-sky-800 dark:bg-sky-950 dark:text-sky-200",
  ready: "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-200",
  failed: "bg-rose-100 text-rose-800 dark:bg-rose-950 dark:text-rose-200",
};

export default function DocumentTable({
  docs,
  user,
  busyId,
  onReindex,
  onDelete,
}: {
  docs: DocumentRow[];
  user: User;
  busyId: string | null;
  onReindex: (d: DocumentRow) => void;
  onDelete: (d: DocumentRow) => void;
}) {
  if (docs.length === 0) {
    return <p className="rounded-2xl border border-dashed border-neutral-300 p-8 text-center text-sm text-neutral-500 dark:border-neutral-700">No documents yet.</p>;
  }
  const canModify = (d: DocumentRow) => user.roles.includes("admin") || d.uploaded_by === user.id;
  const inFlight = (d: DocumentRow) => d.status === "pending" || d.status === "processing";

  return (
    <div className="overflow-x-auto rounded-2xl border border-neutral-200 bg-white dark:border-neutral-800 dark:bg-neutral-900">
      <table className="w-full text-left text-sm">
        <thead className="border-b border-neutral-200 text-xs uppercase tracking-wide text-neutral-500 dark:border-neutral-800">
          <tr>
            <th className="px-4 py-3">Document</th>
            <th className="px-4 py-3">Department</th>
            <th className="px-4 py-3">Readable by</th>
            <th className="px-4 py-3">Status</th>
            <th className="px-4 py-3">Chunks</th>
            <th className="px-4 py-3">Personal data</th>
            <th className="px-4 py-3" />
          </tr>
        </thead>
        <tbody className="divide-y divide-neutral-100 dark:divide-neutral-800">
          {docs.map((d) => (
            <tr key={d.id} className="align-top">
              <td className="px-4 py-3">
                <div className="font-medium">{d.filename}</div>
                <div className="text-xs text-neutral-500">{new Date(d.updated_at).toLocaleString()}</div>
              </td>
              <td className="px-4 py-3">{d.department}</td>
              <td className="px-4 py-3">
                <div className="flex flex-wrap gap-1">
                  {d.allowed_roles.map((r) => (
                    <RoleBadge key={r} role={r} />
                  ))}
                </div>
              </td>
              <td className="px-4 py-3">
                <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${STATUS_STYLE[d.status]}`}>{d.status}</span>
                {d.error && <div className="mt-1 max-w-xs text-xs text-rose-700 dark:text-rose-300">{d.error}</div>}
              </td>
              <td className="px-4 py-3">{d.chunk_count ?? "–"}</td>
              <td className="px-4 py-3 text-xs">{d.pii_entity_types.length ? d.pii_entity_types.join(", ") : "–"}</td>
              <td className="whitespace-nowrap px-4 py-3 text-right">
                {canModify(d) && (
                  <>
                    <button
                      onClick={() => onReindex(d)}
                      disabled={busyId === d.id || inFlight(d)}
                      className="mr-2 rounded-md border border-neutral-300 px-2 py-1 text-xs hover:bg-neutral-100 disabled:opacity-50 dark:border-neutral-700 dark:hover:bg-neutral-800"
                    >
                      Re-index
                    </button>
                    <button
                      onClick={() => onDelete(d)}
                      disabled={busyId === d.id}
                      className="rounded-md border border-rose-300 px-2 py-1 text-xs text-rose-700 hover:bg-rose-50 disabled:opacity-50 dark:border-rose-800 dark:text-rose-300 dark:hover:bg-rose-950/40"
                    >
                      Delete
                    </button>
                  </>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
