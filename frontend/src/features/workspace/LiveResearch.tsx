"use client";
import { useEffect, useMemo, useState } from "react";
import { Alert, Badge, Button, Card, Spinner, Textarea, cx, fmtDateTime, money, useToast } from "@/components/ui";
import { useEventStream } from "@/hooks/useEventStream";
import { ApiError, post } from "@/lib/api";
import type { Blog, ResearchStatus } from "@/types/api";
import { AGENTS, agentStates, currentAgent, lastUsage } from "./pipeline";

const DOT = { pending: "bg-line", running: "bg-accent animate-pulse", done: "bg-ok", failed: "bg-danger" } as const;

function useElapsed(start: string | undefined, running: boolean) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => { if (!running) return; const t = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(t); }, [running]);
  return start ? Math.max(0, Math.round((now - new Date(start).getTime()) / 1000)) : 0;
}

export function LiveResearch({ blog, status, onChange }: { blog: Blog; status: ResearchStatus | null; onChange: () => void }) {
  const toast = useToast();
  const { events, connected } = useEventStream(blog.id);
  const states = useMemo(() => agentStates(events), [events]);
  const active = currentAgent(events);
  const usage = lastUsage(events);
  const running = ["queued", "running"].includes(status?.job?.status ?? "");
  const elapsed = useElapsed(events[0]?.at, running);
  const [feedback, setFeedback] = useState(""); const [busy, setBusy] = useState(false);
  const queries = events.filter((e) => e.type === "search_query");
  const sources = events.filter((e) => e.type === "source_found");
  const logs = events.filter((e) => !["usage"].includes(e.type)).slice(-80).reverse();
  useEffect(() => { if (events.length) onChange(); /* refresh blog/status on each real event batch */ }, [events.length]); // eslint-disable-line react-hooks/exhaustive-deps

  async function act(fn: () => Promise<unknown>, ok: string) {
    setBusy(true);
    try { await fn(); toast("ok", ok); onChange(); } catch (e) { toast("danger", e instanceof ApiError ? e.message : "Action failed"); } finally { setBusy(false); }
  }
  const waitingPlan = blog.workflow_stage === "awaiting_plan_approval";
  const waitingOutline = blog.workflow_stage === "awaiting_outline_approval";

  return (
    <div className="grid gap-4 lg:grid-cols-[1fr_340px]">
      <div className="space-y-4">
        {blog.status === "failed" && <Alert tone="danger" title="The workflow failed">{status?.job?.error ?? "Unknown error"}</Alert>}
        {blog.workflow_stage === "cancelled" && <Alert tone="neutral" title="Workflow cancelled">Progress is checkpointed. Resume to continue from where it stopped.</Alert>}
        {waitingPlan && status?.plan && (
          <Card title="Review the research plan">
            <p className="text-sm text-ink"><span className="font-medium">Objective:</span> {status.plan.objective}</p>
            <div className="mt-3 grid gap-3 md:grid-cols-2">
              <div><p className="text-xs font-semibold uppercase text-ink-faint">Research questions</p><ul className="mt-1 list-disc pl-5 text-sm">{status.plan.research_questions.map((q) => <li key={q}>{q}</li>)}</ul></div>
              <div><p className="text-xs font-semibold uppercase text-ink-faint">Search queries</p><ul className="mt-1 space-y-1 text-sm">{status.queries.map((q) => <li key={q.query}><Badge>{q.kind}</Badge> {q.query}</li>)}</ul></div>
            </div>
            <Textarea className="mt-3" aria-label="Plan feedback" placeholder="Want changes? Describe them, then request a revised plan." value={feedback} onChange={(e) => setFeedback(e.target.value)} />
            <div className="mt-3 flex gap-2">
              <Button variant="primary" loading={busy} onClick={() => act(() => post(`/blogs/${blog.id}/research/plan/decision`, { decision: "approve" }), "Plan approved. Research started.")}>Approve & start research</Button>
              <Button disabled={!feedback.trim() || busy} onClick={() => act(() => post(`/blogs/${blog.id}/research/plan/decision`, { decision: "revise", feedback }), "Revising the plan…")}>Request changes</Button>
            </div>
          </Card>
        )}
        {waitingOutline && <Alert tone="warn" title="Your outline is ready for review">Open the Outline tab to edit and approve it. The article is written from the outline you approve.</Alert>}
        <Card title="Pipeline" action={<div className="flex items-center gap-2 text-xs text-ink-soft">{connected ? <Badge tone="ok">Live</Badge> : <Badge>Disconnected</Badge>}</div>}>
          <ol className="space-y-2">
            {AGENTS.map((a) => { const s = states[a.id]; return (
              <li key={a.id} className="flex items-center gap-3 text-sm" aria-current={s.state === "running" ? "step" : undefined}>
                <span className={cx("h-2.5 w-2.5 rounded-full", DOT[s.state])} aria-hidden />
                <span className={cx(s.state === "pending" ? "text-ink-faint" : "text-ink")}>{a.label}</span>
                <span className="text-xs text-ink-faint">{s.state}{s.runs > 1 ? ` · ${s.runs} runs` : ""}</span>
                {s.state === "running" && <Spinner size={12} />}
              </li>); })}
          </ol>
        </Card>
        <Card title="Execution log">
          {logs.length === 0 ? <p className="text-sm text-ink-soft">No activity yet. Events appear here as the agents work.</p> : (
            <ul className="max-h-80 space-y-1 overflow-auto font-mono text-xs" aria-live="polite">
              {logs.map((e) => <li key={e.id} className={cx(e.type.includes("failed") ? "text-danger" : e.type === "warning" ? "text-warn" : "text-ink-soft")}><span className="text-ink-faint">{new Date(e.at).toLocaleTimeString()}</span> [{e.agent ?? e.type}] {e.message}</li>)}
            </ul>)}
        </Card>
      </div>
      <aside className="space-y-4">
        <Card title="Run">
          <dl className="space-y-1.5 text-sm">
            <div className="flex justify-between"><dt className="text-ink-soft">Status</dt><dd>{status?.job?.status ?? "not started"}</dd></div>
            <div className="flex justify-between"><dt className="text-ink-soft">Current agent</dt><dd>{AGENTS.find((a) => a.id === active)?.label ?? "—"}</dd></div>
            <div className="flex justify-between"><dt className="text-ink-soft">Elapsed</dt><dd>{running || elapsed ? `${Math.floor(elapsed / 60)}m ${elapsed % 60}s` : "—"}</dd></div>
            <div className="flex justify-between"><dt className="text-ink-soft">Tokens</dt><dd>{usage ? (usage.input_tokens + usage.output_tokens).toLocaleString() : "0"}</dd></div>
            <div className="flex justify-between"><dt className="text-ink-soft">Est. cost</dt><dd title="Estimate from token counts, not a billing value">{money(usage?.estimated_cost_usd ?? 0)}</dd></div>
          </dl>
          {usage && usage.calls_with_unknown_pricing > 0 && <p className="mt-2 text-xs text-warn">{usage.calls_with_unknown_pricing} call(s) used a model with no known price; cost is understated.</p>}
          <div className="mt-3 flex flex-wrap gap-2">
            {running && <Button variant="danger" loading={busy} onClick={() => act(() => post(`/blogs/${blog.id}/research/cancel`), "Cancelling…")}>Cancel</Button>}
            {!running && ["failed", "draft"].includes(blog.status) && ["failed", "cancelled", "created"].includes(blog.status === "failed" ? "failed" : blog.workflow_stage) && (
              <Button variant="primary" loading={busy} onClick={() => act(() => post(`/blogs/${blog.id}/research/${blog.workflow_stage === "created" ? "start" : "retry"}`, blog.workflow_stage === "created" ? { confirm_cost: true } : undefined), "Workflow queued")}>{blog.workflow_stage === "created" ? "Start research" : "Resume"}</Button>)}
          </div>
          <p className="mt-2 text-xs text-ink-faint">Runs continue on the server if you close this tab.</p>
        </Card>
        <Card title={`Searches (${queries.length})`}><ul className="max-h-48 space-y-1.5 overflow-auto text-xs">{queries.map((q) => <li key={q.id}>{q.message} <span className="text-ink-faint">· {String(q.data.results)} results{q.data.error ? ` · ${String(q.data.error)}` : ""}</span></li>)}{!queries.length && <li className="text-ink-faint">None yet</li>}</ul></Card>
        <Card title={`Sources found (${sources.length})`}><ul className="max-h-60 space-y-1.5 overflow-auto text-xs">{sources.map((s) => <li key={s.id}><span className="font-medium text-ink">{String(s.data.domain)}</span> · {s.message.slice(0, 70)} <span className="text-ink-faint">· {s.data.published_at ? fmtDateTime(String(s.data.published_at)) : "date unknown"}</span></li>)}{!sources.length && <li className="text-ink-faint">None yet</li>}</ul></Card>
      </aside>
    </div>
  );
}
