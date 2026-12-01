import { describe, expect, it } from "vitest";
import { createSseParser } from "@/lib/sse";

describe("SSE parser", () => {
  it("parses frames split across chunks and ignores keep-alives", () => {
    const p = createSseParser();
    expect(p("id: 1\nevent: agent_started\nda")).toEqual([]);
    const f = p('ta: {"id":1}\n\n: keep-alive\n\nid: 2\nevent: usage\ndata: {"id":2}\n\n');
    expect(f).toEqual([{ id: "1", event: "agent_started", data: '{"id":1}' }, { id: "2", event: "usage", data: '{"id":2}' }]);
  });
  it("handles CRLF and multi-line data", () => {
    expect(createSseParser()("event: x\r\ndata: a\r\ndata: b\r\n\r\n")).toEqual([{ id: undefined, event: "x", data: "a\nb" }]);
  });
});
