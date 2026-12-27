import { describe, expect, it } from "vitest";
import { createSseParser } from "./sse";

describe("createSseParser", () => {
  it("parses named events with ids across arbitrary chunk boundaries", () => {
    const p = createSseParser();
    const raw = 'retry: 3000\n\nid: 11\nevent: campaign.created\ndata: {"id": 11}\n\n: heartbeat 1\n\nid: 12\nevent: render.started\ndata: {"id": 12}\n\n';
    const out = [];
    for (let i = 0; i < raw.length; i += 7) out.push(...p.push(raw.slice(i, i + 7)));
    expect(out.map((m) => [m.id, m.event, JSON.parse(m.data).id])).toEqual([
      ["11", "campaign.created", 11],
      ["12", "render.started", 12],
    ]);
    expect(p.retryMs).toBe(3000);
  });

  it("handles CRLF, multi-line data and the stream.end event", () => {
    const p = createSseParser();
    const out = p.push('event: stream.end\r\ndata: {"last_event_id": 66,\r\ndata: "reason": "idle"}\r\n\r\n');
    expect(out).toHaveLength(1);
    expect(out[0]!.event).toBe("stream.end");
    expect(JSON.parse(out[0]!.data)).toEqual({ last_event_id: 66, reason: "idle" });
  });

  it("ignores comments and keeps an incomplete frame buffered", () => {
    const p = createSseParser();
    expect(p.push(": only a comment\n\nid: 1\ndata: {}")).toEqual([]);
    expect(p.push("\n\n")).toEqual([{ id: "1", event: "message", data: "{}" }]);
  });
});
