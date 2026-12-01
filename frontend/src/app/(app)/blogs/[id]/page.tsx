"use client";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { Alert, Badge, Spinner, StatusBadge, Tabs } from "@/components/ui";
import { EditorPanel } from "@/features/workspace/EditorPanel";
import { LiveResearch } from "@/features/workspace/LiveResearch";
import { OutlineReview } from "@/features/workspace/OutlineReview";
import { PreviewPanel } from "@/features/workspace/PreviewPanel";
import { PublishPanel } from "@/features/workspace/PublishPanel";
import { SeoPanel } from "@/features/workspace/SeoPanel";
import { SourcesPanel } from "@/features/workspace/SourcesPanel";
import { ApiError, get } from "@/lib/api";
import type { Blog, ResearchStatus } from "@/types/api";

type Tab = "research" | "sources" | "outline" | "editor" | "seo" | "preview" | "publish";

export default function Workspace() {
  const { id } = useParams<{ id: string }>();
  const [blog, setBlog] = useState<Blog | null>(null); const [status, setStatus] = useState<ResearchStatus | null>(null); const [err, setErr] = useState<string | null>(null);
  const [tab, setTab] = useState<Tab>("research"); const picked = useRef(new Set<string>());
  const refresh = useCallback(async () => {
    try { const [b, s] = await Promise.all([get<Blog>(`/blogs/${id}`), get<ResearchStatus>(`/blogs/${id}/research`)]); setBlog(b); setStatus(s); }
    catch (e) { setErr(e instanceof ApiError ? e.message : "Could not load this blog"); }
  }, [id]);
  // eslint-disable-next-line react-hooks/set-state-in-effect -- load-on-mount; state is set after awaiting the requests
  useEffect(() => { void refresh(); }, [refresh]);
  useEffect(() => { const active = ["queued", "running"].includes(status?.job?.status ?? ""); if (!active) return; const t = setInterval(refresh, 5000); return () => clearInterval(t); }, [status?.job?.status, refresh]);
  // Move the user to the tab that needs them, once per milestone (outline needs review -> article is ready).
  useEffect(() => {
    if (!blog) return;
    const hint = blog.workflow_stage === "awaiting_outline_approval" ? ("outline" as const) : blog.workflow_stage === "ready_for_review" ? ("editor" as const) : null;
    if (!hint || picked.current.has(hint)) return;
    picked.current.add(hint);
    setTab(hint);
  }, [blog]);
  if (err) return <Alert tone="danger">{err}</Alert>;
  if (!blog) return <div className="py-16 text-center"><Spinner size={22} /></div>;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div><h1 className="text-2xl font-semibold text-ink">{blog.title || "Untitled"}</h1><p className="mt-1 text-sm text-ink-soft">{blog.topic?.topic}</p></div>
        <div className="flex items-center gap-2"><StatusBadge status={blog.status} />{blog.category && <Badge>{blog.category}</Badge>}</div>
      </div>
      <Tabs<Tab> value={tab} onChange={setTab} tabs={[{ id: "research", label: "Research" }, { id: "sources", label: "Sources" }, { id: "outline", label: "Outline" }, { id: "editor", label: "Editor" },
        { id: "seo", label: "SEO" }, { id: "preview", label: "Preview" }, { id: "publish", label: "Publish" }]} />
      <div role="tabpanel">
        {tab === "research" && <LiveResearch blog={blog} status={status} onChange={refresh} />}
        {tab === "sources" && <SourcesPanel blogId={blog.id} onChange={refresh} canRerun={!["queued", "running"].includes(status?.job?.status ?? "") && !["created", "planning", "awaiting_plan_approval"].includes(blog.workflow_stage)} />}
        {tab === "outline" && <OutlineReview blog={blog} onChange={refresh} />}
        {tab === "editor" && <EditorPanel blog={blog} onChange={refresh} />}
        {tab === "seo" && <SeoPanel blog={blog} onChange={refresh} />}
        {tab === "preview" && <PreviewPanel blog={blog} />}
        {tab === "publish" && <PublishPanel blog={blog} onChange={refresh} />}
      </div>
    </div>
  );
}
