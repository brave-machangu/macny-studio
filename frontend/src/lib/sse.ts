/** Minimal Server-Sent Events parser (WHATWG event-stream format).
 *
 * The browser's EventSource only delivers named events you subscribe to by name, and the
 * backend emits ~40 event types. This parser reads the stream through fetch(), so every named
 * event, its `id` (the ledger sequence number) and `retry` hint arrive in order. */

export interface SseMessage {
  id: string | null;
  event: string;
  data: string;
}

export interface SseParser {
  push(chunk: string): SseMessage[];
  retryMs: number | null;
}

export function createSseParser(): SseParser {
  let buffer = "";
  let id: string | null = null;
  let event = "";
  let data: string[] = [];
  const parser: SseParser = {
    retryMs: null,
    push(chunk: string): SseMessage[] {
      buffer += chunk.replace(/\r\n?/g, "\n");
      const out: SseMessage[] = [];
      let nl: number;
      while ((nl = buffer.indexOf("\n")) >= 0) {
        const line = buffer.slice(0, nl);
        buffer = buffer.slice(nl + 1);
        if (line === "") {
          if (data.length) out.push({ id, event: event || "message", data: data.join("\n") });
          event = "";
          data = [];
          continue;
        }
        if (line.startsWith(":")) continue; // comment / heartbeat
        const colon = line.indexOf(":");
        const field = colon < 0 ? line : line.slice(0, colon);
        let value = colon < 0 ? "" : line.slice(colon + 1);
        if (value.startsWith(" ")) value = value.slice(1);
        if (field === "data") data.push(value);
        else if (field === "event") event = value;
        else if (field === "id") id = value;
        else if (field === "retry" && /^\d+$/.test(value)) parser.retryMs = Number(value);
      }
      return out;
    },
  };
  return parser;
}
