import type { StepState } from "@/lib/types";

export default function StepList({ steps }: { steps: StepState[] }) {
  return (
    <ul className="space-y-1" aria-live="polite">
      {steps.map((s) => (
        <li key={s.step} className="flex items-center gap-2 text-sm text-neutral-600 dark:text-neutral-400">
          {s.status === "running" ? (
            <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-indigo-500 border-t-transparent" />
          ) : (
            <span className="flex h-3.5 w-3.5 items-center justify-center rounded-full bg-emerald-500 text-[9px] leading-none text-white">
              ✓
            </span>
          )}
          <span>{s.label}</span>
          {s.status === "done" && s.ms !== undefined && (
            <span className="text-xs text-neutral-400">{s.ms} ms</span>
          )}
        </li>
      ))}
    </ul>
  );
}
