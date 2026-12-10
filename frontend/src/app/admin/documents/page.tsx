"use client";

import { useCallback, useEffect, useState } from "react";
import AppShell from "@/components/AppShell";
import DocumentTable from "@/components/DocumentTable";
import UploadForm from "@/components/UploadForm";
import { api, describeError } from "@/lib/api";
import { canManageDocuments, useUser } from "@/lib/auth";
import type { DocumentRow } from "@/lib/types";

export default function DocumentsPage() {
  const { user, loading, logout } = useUser();
  const [docs, setDocs] = useState<DocumentRow[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setDocs(await api<DocumentRow[]>("documents"));
    } catch (e) {
      setError(describeError(e));
    }
  }, []);

  const allowed = canManageDocuments(user);
  useEffect(() => {
    if (allowed) load();
  }, [allowed, load]);

  // Poll while anything is still being indexed.
  const working = docs.some((d) => d.status === "pending" || d.status === "processing");
  useEffect(() => {
    if (!working) return;
    const t = setInterval(load, 3000);
    return () => clearInterval(t);
  }, [working, load]);

  const reindex = async (d: DocumentRow) => {
    setBusyId(d.id);
    setError(null);
    try {
      await api(`documents/${d.id}/reindex`, { method: "POST" });
      await load();
    } catch (e) {
      setError(describeError(e));
    } finally {
      setBusyId(null);
    }
  };

  const remove = async (d: DocumentRow) => {
    if (!window.confirm(`Delete "${d.filename}"? Its text is removed from search immediately.`)) return;
    setBusyId(d.id);
    setError(null);
    try {
      await api(`documents/${d.id}`, { method: "DELETE" });
      await load();
    } catch (e) {
      setError(describeError(e));
    } finally {
      setBusyId(null);
    }
  };

  if (loading) return <div className="p-8 text-sm text-neutral-500">Loading…</div>;

  return (
    <AppShell user={user} onLogout={logout}>
      <div className="h-full overflow-y-auto px-4 py-6">
        <div className="mx-auto max-w-5xl space-y-6">
          <div>
            <h1 className="text-xl font-semibold">Documents</h1>
            <p className="text-sm text-neutral-500">
              Upload files and choose which roles may read them. Access is enforced inside the search itself.
            </p>
          </div>
          {!allowed || !user ? (
            <div className="rounded-2xl border border-neutral-200 p-8 text-center text-sm dark:border-neutral-800">
              Only HR and admins can manage documents.
            </div>
          ) : (
            <>
              <UploadForm onDone={load} />
              {error && (
                <div role="alert" className="rounded-md bg-rose-50 px-3 py-2 text-sm text-rose-800 dark:bg-rose-950/40 dark:text-rose-200">
                  {error}
                </div>
              )}
              <DocumentTable docs={docs} user={user} busyId={busyId} onReindex={reindex} onDelete={remove} />
            </>
          )}
        </div>
      </div>
    </AppShell>
  );
}
