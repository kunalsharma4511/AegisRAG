const COLORS: Record<string, string> = {
  admin: "bg-rose-100 text-rose-800 dark:bg-rose-950 dark:text-rose-200",
  hr: "bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-200",
  engineering: "bg-sky-100 text-sky-800 dark:bg-sky-950 dark:text-sky-200",
  employee: "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-200",
};

export default function RoleBadge({ role }: { role: string }) {
  const color = COLORS[role] ?? "bg-neutral-200 text-neutral-800 dark:bg-neutral-800 dark:text-neutral-200";
  return <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${color}`}>{role}</span>;
}
