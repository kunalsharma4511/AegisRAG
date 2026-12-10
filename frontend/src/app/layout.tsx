import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "AegisRAG",
  description: "Permission-aware enterprise knowledge assistant",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="bg-neutral-50 text-neutral-900 antialiased dark:bg-neutral-950 dark:text-neutral-100">
        {children}
      </body>
    </html>
  );
}
