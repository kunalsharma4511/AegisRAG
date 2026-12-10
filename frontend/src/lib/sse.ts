import { errorFrom, sessionExpired } from "./api";

export type ChatEventHandler = (event: string, data: any) => void;

/** POST /chat/stream and parse the Server-Sent Events from the response body. */
export async function streamChat(
  body: { message: string; session_id?: string },
  onEvent: ChatEventHandler,
  signal?: AbortSignal,
): Promise<void> {
  const res = await fetch("/api/backend/chat/stream", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
    signal,
  });
  if (res.status === 401) await sessionExpired();
  if (!res.ok || !res.body) throw await errorFrom(res);

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let sep: number;
    while ((sep = buffer.indexOf("\n\n")) >= 0) {
      const raw = buffer.slice(0, sep);
      buffer = buffer.slice(sep + 2);
      let event = "message";
      const dataLines: string[] = [];
      for (const line of raw.split("\n")) {
        if (line.startsWith("event:")) event = line.slice(6).trim();
        else if (line.startsWith("data:")) dataLines.push(line.slice(5).trimStart());
      }
      if (dataLines.length) {
        try {
          onEvent(event, JSON.parse(dataLines.join("\n")));
        } catch {
          /* ignore a malformed event */
        }
      }
    }
  }
}
