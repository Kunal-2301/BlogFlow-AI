"use client";
import { useEffect, useRef, useState } from "react";
import { refreshSession, tokens } from "@/lib/api";
import { createSseParser } from "@/lib/sse";
import type { WorkflowEvent } from "@/types/api";

/** Streams REAL persisted backend events (replayed from the start, then live) using fetch + the Authorization header,
 *  so no credential is ever placed in a URL. Reconnects with the last seen id after errors or token expiry. */
export function useEventStream(blogId: string, enabled = true) {
  const [events, setEvents] = useState<WorkflowEvent[]>([]);
  const [connected, setConnected] = useState(false);
  const last = useRef(0);

  useEffect(() => {
    if (!enabled) return;
    const ctrl = new AbortController(); let closed = false; let timer: ReturnType<typeof setTimeout>;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- reset the log when switching blogs, before (re)subscribing
    setEvents([]); last.current = 0;
    const run = async () => {
      if (closed) return;
      try {
        if (!tokens.access) await refreshSession();
        const r = await fetch(`/api/v1/blogs/${blogId}/events?after=${last.current}`, { headers: { Authorization: `Bearer ${tokens.access}`, Accept: "text/event-stream" }, signal: ctrl.signal });
        if (r.status === 401) { await refreshSession(); throw new Error("unauthorized"); }
        if (!r.ok || !r.body) throw new Error(`stream ${r.status}`);
        setConnected(true);
        const parse = createSseParser(); const dec = new TextDecoder(); const reader = r.body.getReader();
        for (;;) {
          const { done, value } = await reader.read();
          if (done) break;
          const batch: WorkflowEvent[] = [];
          for (const f of parse(dec.decode(value, { stream: true }))) {
            const e = JSON.parse(f.data) as WorkflowEvent;
            if (e.id > last.current) { last.current = e.id; batch.push(e); }
          }
          if (batch.length) setEvents((x) => [...x, ...batch]);
        }
      } catch { /* aborted or network error: fall through to reconnect */ }
      setConnected(false);
      if (!closed) timer = setTimeout(run, 2000);
    };
    void run();
    return () => { closed = true; clearTimeout(timer); ctrl.abort(); setConnected(false); };
  }, [blogId, enabled]);

  return { events, connected };
}
