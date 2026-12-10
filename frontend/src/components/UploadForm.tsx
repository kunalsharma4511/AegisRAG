"use client";

import { FormEvent, useRef, useState } from "react";
import { api, describeError } from "@/lib/api";
import type { DocumentRow } from "@/lib/types";

const SELECTABLE = ["hr", "engineering", "employee"] as const;

const ACTION_TEXT: Record<string, string> = {
  create: "Uploaded. Indexing has started.",
  unchanged: "Nothing to do: this exact file with these roles is already registered.",
  roles_only: "Access updated (no re-indexing needed).",
  new_version: "New version uploaded. Re-indexing has started.",
  retry: "Retrying indexing of this file.",
};

export default function UploadForm({ onDone }: { onDone: () => void }) {
  const fileRef = useRef<HTMLInputElement | null>(null);
  const [department, setDepartment] = useState("general");
  const [roles, setRoles] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);

  const toggle = (r: string) => setRoles((cur) => (cur.includes(r) ? cur.filter((x) => x !== r) : [...cur, r]));

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const file = fileRef.current?.files?.[0];
    if (!file) return setMessage({ ok: false, text: "Choose a file first." });
    if (roles.length === 0) return setMessage({ ok: false, text: "Select at least one role that may read it." });

    const fd = new FormData();
    fd.append("file", file);
    fd.append("department", department.trim().toLowerCase() || "general");
    fd.append("allowed_roles", roles.join(","));

    setBusy(true);
    setMessage(null);
    try {
      const res = await api<{ action: string; document: DocumentRow }>("documents", { method: "POST", body: fd });
      setMessage({ ok: true, text: `${res.document.filename}: ${ACTION_TEXT[res.action] ?? res.action}` });
      if (fileRef.current) fileRef.current.value = "";
      onDone();
    } catch (err) {
      setMessage({ ok: false, text: describeError(err) });
    } finally {
      setBusy(false);
    }
  };

  const inputClass =
    "rounded-lg border border-neutral-300 bg-white px-3 py-2 text-sm outline-none focus:border-indigo-500 dark:border-neutral-700 dark:bg-neutral-950";

  return (
    <form
      onSubmit={submit}
      className="space-y-4 rounded-2xl border border-neutral-200 bg-white p-5 dark:border-neutral-800 dark:bg-neutral-900"
    >
      <h2 className="text-sm font-semibold">Upload a document</h2>
      <div className="grid gap-4 md:grid-cols-2">
        <div>
          <label htmlFor="file" className="mb-1 block text-sm font-medium">
            File <span className="font-normal text-neutral-500">(.pdf .docx .xlsx .csv .md .html)</span>
          </label>
          <input
            id="file"
            ref={fileRef}
            type="file"
            accept=".pdf,.docx,.xlsx,.csv,.md,.html"
            className="block w-full text-sm file:mr-3 file:rounded-md file:border-0 file:bg-neutral-200 file:px-3 file:py-2 file:text-sm dark:file:bg-neutral-800"
          />
        </div>
        <div>
          <label htmlFor="dept" className="mb-1 block text-sm font-medium">
            Department
          </label>
          <input
            id="dept"
            value={department}
            onChange={(e) => setDepartment(e.target.value)}
            pattern="[a-z0-9][a-z0-9_-]{0,49}"
            title="lowercase letters, digits, - or _"
            className={`${inputClass} w-full`}
          />
        </div>
      </div>

      <fieldset>
        <legend className="mb-1 text-sm font-medium">Who may read it</legend>
        <div className="flex flex-wrap items-center gap-4">
          {SELECTABLE.map((r) => (
            <label key={r} className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={roles.includes(r)} onChange={() => toggle(r)} />
              {r}
            </label>
          ))}
          <button
            type="button"
            onClick={() => setRoles([...SELECTABLE])}
            className="rounded-md border border-neutral-300 px-2 py-1 text-xs hover:bg-neutral-100 dark:border-neutral-700 dark:hover:bg-neutral-800"
          >
            All employees
          </button>
        </div>
        <p className="mt-1 text-xs text-neutral-500">Admins can always read every document.</p>
      </fieldset>

      {message && (
        <div
          role="status"
          className={`rounded-md px-3 py-2 text-sm ${
            message.ok
              ? "bg-emerald-50 text-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-200"
              : "bg-rose-50 text-rose-800 dark:bg-rose-950/40 dark:text-rose-200"
          }`}
        >
          {message.text}
        </div>
      )}

      <button
        type="submit"
        disabled={busy}
        className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-60"
      >
        {busy ? "Uploading…" : "Upload"}
      </button>
    </form>
  );
}
