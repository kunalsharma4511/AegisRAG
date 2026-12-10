"use client";

import { ReactNode } from "react";
import StepList from "./StepList";
import type { ChatMessage, Citation } from "@/lib/types";

/** Turns `[Filename, p. N]` markers in an answer into buttons that open the matching source. */
function renderWithCitations(text: string, citations: Citation[], onOpen: (c: Citation) => void): ReactNode[] {
  const re = /\[([^\[\]]+?),\s*p\.?\s*(\d+)\]/g;
  const nodes: ReactNode[] = [];
  let last = 0;
  let m: RegExpExecArray | null;
  while ((m = re.exec(text)) !== null) {
    if (m.index > last) nodes.push(text.slice(last, m.index));
    const file = m[1].trim();
    const page = Number(m[2]);
    const cite = citations.find((c) => c.filename.toLowerCase() === file.toLowerCase() && c.page_number === page);
    nodes.push(
      <button
        key={`${m.index}-${file}-${page}`}
        onClick={() => cite && onOpen(cite)}
        disabled={!cite}
        className="mx-0.5 rounded bg-indigo-100 px-1.5 py-0.5 align-baseline text-xs font-medium text-indigo-800 hover:bg-indigo-200 disabled:cursor-default disabled:opacity-60 dark:bg-indigo-950 dark:text-indigo-200 dark:hover:bg-indigo-900"
      >
        {file}, p. {page}
      </button>,
    );
    last = re.lastIndex;
  }
  if (last < text.length) nodes.push(text.slice(last));
  return nodes;
}

export default function MessageView({
  message,
  onOpenCitation,
}: {
  message: ChatMessage;
  onOpenCitation: (c: Citation) => void;
}) {
  if (message.role === "user") {
    return (
      <div className="flex justify-end">
        <div className="max-w-[85%] whitespace-pre-wrap rounded-2xl rounded-br-sm bg-indigo-600 px-4 py-2.5 text-sm text-white">
          {message.content}
        </div>
      </div>
    );
  }

  const steps = message.steps ?? [];
  const totalMs = steps.reduce((sum, s) => sum + (s.ms ?? 0), 0);

  return (
    <div className="flex">
      <div className="max-w-[92%] space-y-2">
        {steps.length > 0 &&
          (message.streaming ? (
            <div className="rounded-lg border border-neutral-200 bg-white p-3 dark:border-neutral-800 dark:bg-neutral-900">
              <StepList steps={steps} />
            </div>
          ) : (
            <details className="text-xs text-neutral-500">
              <summary className="cursor-pointer select-none">
                {steps.length} steps · {(totalMs / 1000).toFixed(1)}s
              </summary>
              <div className="mt-2 rounded-lg border border-neutral-200 bg-white p-3 dark:border-neutral-800 dark:bg-neutral-900">
                <StepList steps={steps} />
              </div>
            </details>
          ))}

        {message.redacted ? (
          <div className="rounded-2xl rounded-bl-sm border border-dashed border-neutral-300 px-4 py-2.5 text-sm italic text-neutral-500 dark:border-neutral-700">
            🔒 {message.content}
          </div>
        ) : (
          (message.content || !message.streaming) && (
            <div
              className={`whitespace-pre-wrap rounded-2xl rounded-bl-sm border px-4 py-2.5 text-sm leading-relaxed ${
                message.outcome === "blocked" || message.outcome === "error"
                  ? "border-amber-300 bg-amber-50 dark:border-amber-800 dark:bg-amber-950/30"
                  : "border-neutral-200 bg-white dark:border-neutral-800 dark:bg-neutral-900"
              }`}
            >
              {renderWithCitations(message.content, message.citations, onOpenCitation)}
              {message.streaming && <span className="ml-0.5 inline-block h-4 w-1.5 animate-pulse bg-neutral-400 align-middle" />}
            </div>
          )
        )}

        {!message.streaming && message.citations.length > 0 && (
          <button
            onClick={() => onOpenCitation(message.citations[0])}
            className="text-xs font-medium text-indigo-600 hover:underline dark:text-indigo-400"
          >
            View {message.citations.length} source{message.citations.length > 1 ? "s" : ""}
          </button>
        )}
      </div>
    </div>
  );
}
