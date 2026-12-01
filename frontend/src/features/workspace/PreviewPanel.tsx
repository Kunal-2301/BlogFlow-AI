"use client";
import DOMPurify from "dompurify";
import { useEffect, useState } from "react";
import { Button, EmptyState, Spinner, cx, fmtDate } from "@/components/ui";
import { ApiError, get } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import type { Blog, Reference } from "@/types/api";

interface Preview { title: string; html: string; toc: { level: number; id: string; text: string }[]; reading_minutes: number; word_count: number; references: Reference[] }
const WIDTH = { desktop: "max-w-3xl", tablet: "max-w-[768px]", mobile: "max-w-[390px]" } as const;

export function PreviewPanel({ blog }: { blog: Blog }) {
  const { user } = useAuth(); const [p, setP] = useState<Preview | null>(null); const [missing, setMissing] = useState(false); const [device, setDevice] = useState<keyof typeof WIDTH>("desktop");
  useEffect(() => { get<Preview>(`/blogs/${blog.id}/preview`).then((x) => { setP(x); setMissing(false); }).catch((e) => e instanceof ApiError && e.status === 404 && setMissing(true)); }, [blog.id, blog.updated_at]);
  if (missing) return <EmptyState title="Nothing to preview yet" />;
  if (!p) return <div className="py-10 text-center"><Spinner /></div>;
  const [first, ...rest] = [p.html];
  // Defence in depth: the server already sanitises, we sanitise again before injecting.
  const safe = DOMPurify.sanitize(first ?? "", { ADD_ATTR: ["target"] }) + rest.join("");
  return (
    <div className="space-y-3">
      <div className="flex gap-1.5" role="group" aria-label="Preview size">{(["desktop", "tablet", "mobile"] as const).map((d) => <Button key={d} variant={device === d ? "primary" : "secondary"} aria-pressed={device === d} onClick={() => setDevice(d)}>{d[0].toUpperCase() + d.slice(1)}</Button>)}</div>
      <div className="overflow-auto rounded-lg border border-line bg-canvas p-4">
        <article className={cx("mx-auto rounded-lg bg-surface p-6 shadow-card", WIDTH[device])} aria-label="Blog preview">
          <h1 className="font-sans text-3xl font-bold leading-tight text-ink">{p.title}</h1>
          <p className="mt-2 text-sm text-ink-soft">By {user?.display_name || "Author"} · {fmtDate(new Date().toISOString())} · {p.reading_minutes} min read</p>
          {p.toc.length > 0 && <nav aria-label="Table of contents" className="my-5 rounded-md bg-canvas p-3 text-sm"><p className="mb-1 font-semibold">Contents</p><ul className="space-y-0.5">{p.toc.map((t) => <li key={t.id} style={{ paddingLeft: (t.level - 2) * 14 }}><a className="text-accent hover:underline" href={`#${t.id}`}>{t.text}</a></li>)}</ul></nav>}
          <div className="prose-blog mt-4" dangerouslySetInnerHTML={{ __html: safe }} />
        </article>
      </div>
    </div>
  );
}
