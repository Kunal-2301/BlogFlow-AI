"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Alert, Button, Card, EmptyState, Input, Select, Spinner, StatusBadge, fmtDate, useToast } from "@/components/ui";
import { useAsync } from "@/hooks/useAsync";
import { ApiError, del, get, post } from "@/lib/api";
import type { Blog, Page } from "@/types/api";

const STATUSES = ["draft", "researching", "writing", "review_required", "approved", "scheduled", "published", "failed", "archived"];

export default function Library() {
  const router = useRouter(); const toast = useToast();
  const [q, setQ] = useState(""); const [dq, setDq] = useState(""); const [status, setStatus] = useState(""); const [page, setPage] = useState(1);
  useEffect(() => { const t = setTimeout(() => { setDq(q); setPage(1); }, 300); return () => clearTimeout(t); }, [q]);
  const list = useAsync(() => get<Page<Blog>>(`/blogs?page=${page}&page_size=15${dq ? `&q=${encodeURIComponent(dq)}` : ""}${status ? `&status=${status}` : ""}`), [dq, status, page]);
  async function act(fn: () => Promise<unknown>, ok: string) { try { await fn(); toast("ok", ok); await list.reload(); } catch (e) { toast("danger", e instanceof ApiError ? e.message : "Failed"); } }
  const pages = list.data ? Math.max(1, Math.ceil(list.data.total / list.data.page_size)) : 1;
  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-semibold">Library</h1>
      <div className="flex flex-wrap gap-2"><Input aria-label="Search blogs" className="max-w-sm" placeholder="Search title or topic…" value={q} onChange={(e) => setQ(e.target.value)} />
        <Select aria-label="Filter by status" className="w-48" value={status} onChange={(e) => { setStatus(e.target.value); setPage(1); }}><option value="">All (except archived)</option>{STATUSES.map((s) => <option key={s} value={s}>{s.replace(/_/g, " ")}</option>)}</Select></div>
      {list.error && <Alert tone="danger">{list.error}</Alert>}
      {list.loading && !list.data ? <div className="py-10 text-center"><Spinner /></div> : list.data?.items.length ? (
        <Card className="p-0"><ul className="divide-y divide-line">{list.data.items.map((b) => (
          <li key={b.id} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3">
            <div className="min-w-0"><Link href={`/blogs/${b.id}`} className="font-medium hover:underline">{b.title || "Untitled"}</Link><p className="truncate text-xs text-ink-faint">{b.category ?? "Uncategorised"} · updated {fmtDate(b.updated_at)}</p></div>
            <div className="flex flex-wrap items-center gap-1.5"><StatusBadge status={b.status} />
              <Button variant="ghost" onClick={() => router.push(`/blogs/${b.id}`)}>Open</Button>
              <Button variant="ghost" onClick={() => act(() => post(`/blogs/${b.id}/duplicate`), "Duplicated (fresh research needed)")}>Duplicate</Button>
              {b.status !== "archived" && <Button variant="ghost" onClick={() => act(() => post(`/blogs/${b.id}/archive`), "Archived")}>Archive</Button>}
              <Button variant="ghost" className="text-danger" onClick={() => { if (confirm(`Permanently delete “${b.title}” and all its research, versions and images?`)) void act(() => del(`/blogs/${b.id}`), "Deleted"); }}>Delete</Button></div>
          </li>))}</ul></Card>
      ) : <EmptyState title="No blogs found">{dq || status ? "Try a different search or filter." : <Link className="text-accent underline" href="/blogs/new">Create your first blog</Link>}</EmptyState>}
      {pages > 1 && <div className="flex items-center justify-center gap-3 text-sm"><Button disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous</Button><span>Page {page} of {pages}</span><Button disabled={page >= pages} onClick={() => setPage(page + 1)}>Next</Button></div>}
    </div>
  );
}
