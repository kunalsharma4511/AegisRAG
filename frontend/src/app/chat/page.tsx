"use client";

import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import AppShell from "@/components/AppShell";
import CitationDrawer from "@/components/CitationDrawer";
import MessageView from "@/components/MessageView";
import Sidebar from "@/components/Sidebar";
import { api, describeError } from "@/lib/api";
import { useUser } from "@/lib/auth";
import { streamChat } from "@/lib/sse";
import type { ChatMessage, Citation, SessionSummary } from "@/lib/types";

const uid = () =>
  typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
    ? crypto.randomUUID()
    : `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;

const EXAMPLES = [
  "How many days of annual leave do employees get?",
  "What are the rules for working remotely?",
  "What is the process for a database failover?",
];

function ChatApp() {
  const { user, loading, logout } = useUser();
  const router = useRouter();
  const sParam = useSearchParams().get("s");

  const [sessions, setSessions] = useState<SessionSummary[]>([]);
  const [activeId, setActiveId] = useState<string | null>(sParam);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [drawer, setDrawer] = useState<{ citations: Citation[]; activeId: string } | null>(null);
  const [sidebarOpen, setSidebarOpen] = useState(false);

  const abortRef = useRef<AbortController | null>(null);
  const skipLoadRef = useRef<string | null>(null); // the session we just created while streaming
  const bottomRef = useRef<HTMLDivElement | null>(null);

  const loadSessions = useCallback(() => {
    api<SessionSummary[]>("chat/sessions?limit=50").then(setSessions).catch(() => undefined);
  }, []);

  useEffect(() => {
    if (user) loadSessions();
  }, [user, loadSessions]);

  // Load a conversation when the URL points at one (but not the one we are currently streaming).
  useEffect(() => {
    if (!user) return;
    if (skipLoadRef.current !== null && sParam === skipLoadRef.current) return;
    skipLoadRef.current = null;
    setActiveId(sParam);
    setDrawer(null);
    setError(null);
    if (!sParam) {
      setMessages([]);
      return;
    }
    let cancelled = false;
    api<{ id: string; title: string; messages: any[] }>(`chat/sessions/${sParam}`)
      .then((d) => {
        if (cancelled) return;
        setMessages(
          d.messages.map((m) => ({
            id: String(m.id),
            role: m.role,
            content: m.content,
            citations: m.citations ?? [],
            outcome: m.outcome,
            redacted: !!m.redacted,
          })),
        );
      })
      .catch((e) => {
        if (cancelled) return;
        setMessages([]);
        setError(describeError(e));
      });
    return () => {
      cancelled = true;
    };
  }, [sParam, user]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages]);

  const newChat = () => {
    abortRef.current?.abort();
    skipLoadRef.current = null;
    setActiveId(null);
    setMessages([]);
    setDrawer(null);
    setError(null);
    setSidebarOpen(false);
    router.replace("/chat");
  };

  const selectSession = (id: string) => {
    if (busy) return;
    skipLoadRef.current = null;
    setSidebarOpen(false);
    router.replace(`/chat?s=${id}`);
  };

  const deleteSession = async (id: string) => {
    if (!window.confirm("Delete this conversation?")) return;
    try {
      await api(`chat/sessions/${id}`, { method: "DELETE" });
      if (id === activeId) newChat();
      loadSessions();
    } catch (e) {
      setError(describeError(e));
    }
  };

  const deleteAll = async () => {
    if (!window.confirm("Delete ALL your conversations? This cannot be undone.")) return;
    try {
      await api("chat/sessions", { method: "DELETE" });
      newChat();
      loadSessions();
    } catch (e) {
      setError(describeError(e));
    }
  };

  const send = async (text: string) => {
    const question = text.trim();
    if (!question || busy) return;
    setError(null);
    setInput("");
    setBusy(true);

    const botId = uid();
    const patchBot = (fn: (m: ChatMessage) => ChatMessage) =>
      setMessages((ms) => ms.map((m) => (m.id === botId ? fn(m) : m)));
    setMessages((ms) => [
      ...ms,
      { id: uid(), role: "user", content: question, citations: [] },
      { id: botId, role: "assistant", content: "", citations: [], steps: [], streaming: true },
    ]);

    const ctrl = new AbortController();
    abortRef.current = ctrl;
    const existingSession = activeId;
    try {
      await streamChat(
        { message: question, session_id: existingSession ?? undefined },
        (event, data) => {
          if (event === "meta") {
            if (!existingSession) {
              skipLoadRef.current = data.session_id;
              setActiveId(data.session_id);
              router.replace(`/chat?s=${data.session_id}`);
            }
          } else if (event === "step") {
            patchBot((m) => {
              const steps = [...(m.steps ?? [])];
              const next = { step: data.step, label: data.label, status: data.status, ms: data.ms };
              const i = steps.findIndex((s) => s.step === data.step);
              if (i >= 0) steps[i] = next;
              else steps.push(next);
              return { ...m, steps };
            });
          } else if (event === "citations") {
            patchBot((m) => ({ ...m, citations: data.citations }));
          } else if (event === "token") {
            patchBot((m) => ({ ...m, content: m.content + data.text }));
          } else if (event === "done") {
            patchBot((m) => ({ ...m, streaming: false, outcome: data.outcome }));
          } else if (event === "error") {
            setError(data.message);
          }
        },
        ctrl.signal,
      );
    } catch (e) {
      if (!(e instanceof DOMException && e.name === "AbortError")) setError(describeError(e));
    } finally {
      patchBot((m) => ({ ...m, streaming: false }));
      setBusy(false);
      loadSessions();
    }
  };

  const openCitation = (messageCitations: Citation[]) => (c: Citation) =>
    setDrawer({ citations: messageCitations, activeId: c.chunk_id });

  const title = sessions.find((s) => s.id === activeId)?.title ?? "New chat";

  if (loading) return <div className="p-8 text-sm text-neutral-500">Loading…</div>;

  return (
    <AppShell user={user} onLogout={logout}>
      <div className="flex h-full">
        <aside
          className={`${sidebarOpen ? "block" : "hidden"} absolute inset-y-14 left-0 z-20 w-72 border-r border-neutral-200 bg-white dark:border-neutral-800 dark:bg-neutral-900 md:static md:block md:shrink-0`}
        >
          <Sidebar
            sessions={sessions}
            activeId={activeId}
            busy={busy}
            onSelect={selectSession}
            onNew={newChat}
            onDelete={deleteSession}
            onDeleteAll={deleteAll}
          />
        </aside>

        <section className="flex min-w-0 flex-1 flex-col">
          <div className="flex h-11 shrink-0 items-center gap-2 border-b border-neutral-200 px-4 dark:border-neutral-800">
            <button
              onClick={() => setSidebarOpen((o) => !o)}
              className="rounded px-2 py-1 text-sm hover:bg-neutral-100 dark:hover:bg-neutral-800 md:hidden"
              aria-label="Toggle history"
            >
              ☰
            </button>
            <h1 className="truncate text-sm font-medium">{title}</h1>
          </div>

          <div className="min-h-0 flex-1 overflow-y-auto px-4 py-6">
            <div className="mx-auto max-w-3xl space-y-5">
              {messages.length === 0 && (
                <div className="py-16 text-center">
                  <h2 className="text-xl font-semibold">How can I help?</h2>
                  <p className="mx-auto mt-2 max-w-md text-sm text-neutral-500">
                    Ask about company policies, HR, engineering or IT. Answers only use documents your roles
                    allow, and always cite their sources.
                  </p>
                  <div className="mt-6 flex flex-wrap justify-center gap-2">
                    {EXAMPLES.map((q) => (
                      <button
                        key={q}
                        onClick={() => send(q)}
                        className="rounded-full border border-neutral-300 px-3 py-1.5 text-sm hover:bg-neutral-100 dark:border-neutral-700 dark:hover:bg-neutral-900"
                      >
                        {q}
                      </button>
                    ))}
                  </div>
                </div>
              )}
              {messages.map((m) => (
                <MessageView key={m.id} message={m} onOpenCitation={openCitation(m.citations)} />
              ))}
              <div ref={bottomRef} />
            </div>
          </div>

          <div className="shrink-0 border-t border-neutral-200 bg-white p-3 dark:border-neutral-800 dark:bg-neutral-900">
            <div className="mx-auto max-w-3xl">
              {error && (
                <div role="alert" className="mb-2 rounded-md bg-rose-50 px-3 py-2 text-sm text-rose-800 dark:bg-rose-950/40 dark:text-rose-200">
                  {error}
                </div>
              )}
              <form
                className="flex items-end gap-2"
                onSubmit={(e) => {
                  e.preventDefault();
                  send(input);
                }}
              >
                <textarea
                  value={input}
                  onChange={(e) => setInput(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && !e.shiftKey) {
                      e.preventDefault();
                      send(input);
                    }
                  }}
                  rows={Math.min(6, Math.max(1, input.split("\n").length))}
                  maxLength={2000}
                  placeholder="Ask a question…  (Enter to send, Shift+Enter for a new line)"
                  className="min-h-[2.5rem] flex-1 resize-none rounded-lg border border-neutral-300 bg-white px-3 py-2 text-sm outline-none focus:border-indigo-500 dark:border-neutral-700 dark:bg-neutral-950"
                />
                {busy ? (
                  <button
                    type="button"
                    onClick={() => abortRef.current?.abort()}
                    className="rounded-lg border border-neutral-300 px-4 py-2 text-sm font-medium hover:bg-neutral-100 dark:border-neutral-700 dark:hover:bg-neutral-800"
                  >
                    Stop
                  </button>
                ) : (
                  <button
                    type="submit"
                    disabled={!input.trim()}
                    className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
                  >
                    Send
                  </button>
                )}
              </form>
            </div>
          </div>
        </section>

        {drawer && (
          <CitationDrawer
            citations={drawer.citations}
            activeId={drawer.activeId}
            onSelect={(id) => setDrawer({ ...drawer, activeId: id })}
            onClose={() => setDrawer(null)}
          />
        )}
      </div>
    </AppShell>
  );
}

export default function ChatPage() {
  return (
    <Suspense fallback={<div className="p-8 text-sm text-neutral-500">Loading…</div>}>
      <ChatApp />
    </Suspense>
  );
}
