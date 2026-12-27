import { useCallback, useEffect, useRef, useState } from "react";
import { api, urls } from "../api/client";
import type { StreamEnd, TimelineEvent } from "../api/types";
import { lastId, mergeEvents } from "./events";
import { createSseParser } from "./sse";

export type StreamState =
  | "loading" // fetching history from the timeline
  | "live" // SSE connected, events arriving as they are written
  | "idle" // backend says no automated work is pending (stream.end reason=idle)
  | "reconnecting" // connection dropped; resuming after the last sequence id
  | "error";

export interface CampaignStream {
  events: TimelineEvent[];
  state: StreamState;
  error: string | null;
  attempt: number;
  /** Re-read missed events and reopen the stream (after a human action or a new run). */
  resync: () => void;
}

const MAX_BACKOFF_MS = 15_000;

/** History from GET /timeline, then live events from GET /events/stream (named SSE events,
 * `id` = ledger sequence). Reconnects with backoff, resumes after the last id it holds, and
 * dedupes by id, so a refresh or a dropped connection never loses or repeats an event. */
export function useCampaignStream(campaignId: string): CampaignStream {
  const [events, setEvents] = useState<TimelineEvent[]>([]);
  const [state, setState] = useState<StreamState>("loading");
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [generation, setGeneration] = useState(0);
  const eventsRef = useRef<TimelineEvent[]>([]);

  const add = useCallback((batch: TimelineEvent[]) => {
    const merged = mergeEvents(eventsRef.current, batch);
    if (merged !== eventsRef.current) {
      eventsRef.current = merged;
      setEvents(merged);
    }
  }, []);

  useEffect(() => {
    eventsRef.current = [];
    setEvents([]);
    setState("loading");
  }, [campaignId]);

  useEffect(() => {
    const abort = new AbortController();
    let retryMs = 3000;
    let failures = 0;
    let timer: ReturnType<typeof setTimeout> | undefined;

    async function backfill() {
      // Recover anything written while we were not connected (paged, ascending).
      for (;;) {
        const page = await api.timeline(campaignId, lastId(eventsRef.current), 1000);
        add(page.events);
        if (page.count < 1000) return;
      }
    }

    async function connect(): Promise<void> {
      if (abort.signal.aborted) return;
      try {
        await backfill();
        const after = lastId(eventsRef.current);
        const res = await fetch(urls.stream(campaignId, after), {
          headers: { accept: "text/event-stream", "Last-Event-ID": String(after) },
          signal: abort.signal,
        });
        if (!res.ok || !res.body) throw new Error(`stream HTTP ${res.status}`);
        setState("live");
        setError(null);
        failures = 0;
        setAttempt(0);
        const parser = createSseParser();
        const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
        for (;;) {
          const { value, done } = await reader.read();
          if (done) break;
          for (const msg of parser.push(value)) {
            if (msg.event === "stream.end") {
              const end = JSON.parse(msg.data) as StreamEnd;
              setState(end.reason === "idle" ? "idle" : "live");
              return; // closed by the server on purpose; resync() reopens it
            }
            add([JSON.parse(msg.data) as TimelineEvent]);
          }
          if (parser.retryMs) retryMs = parser.retryMs;
        }
        throw new Error("stream closed unexpectedly");
      } catch (err) {
        if (abort.signal.aborted) return;
        failures += 1;
        setAttempt(failures);
        setState("reconnecting");
        setError(err instanceof Error ? err.message : String(err));
        const delay = Math.min(MAX_BACKOFF_MS, retryMs * 2 ** Math.min(failures - 1, 3));
        timer = setTimeout(() => void connect(), delay);
      }
    }

    void connect();
    return () => {
      abort.abort();
      if (timer) clearTimeout(timer);
    };
  }, [campaignId, generation, add]);

  const resync = useCallback(() => setGeneration((g) => g + 1), []);
  return { events, state, error, attempt, resync };
}
