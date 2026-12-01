export interface SseFrame { id?: string; event: string; data: string }

/** Incremental Server-Sent-Events parser. Feed it text chunks; it returns complete frames and keeps the remainder. */
export function createSseParser() {
  let buf = "";
  return (chunk: string): SseFrame[] => {
    buf += chunk.replace(/\r\n/g, "\n");
    const frames: SseFrame[] = [];
    let i: number;
    while ((i = buf.indexOf("\n\n")) >= 0) {
      const raw = buf.slice(0, i); buf = buf.slice(i + 2);
      let id: string | undefined; let event = "message"; const data: string[] = [];
      for (const line of raw.split("\n")) {
        if (line.startsWith(":")) continue; // comment / keep-alive
        const [k, ...rest] = line.split(":"); const v = rest.join(":").replace(/^ /, "");
        if (k === "id") id = v; else if (k === "event") event = v; else if (k === "data") data.push(v);
      }
      if (data.length) frames.push({ id, event, data: data.join("\n") });
    }
    return frames;
  };
}
