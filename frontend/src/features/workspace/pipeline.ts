import type { WorkflowEvent } from "@/types/api";

export const AGENTS: { id: string; label: string }[] = [
  { id: "planner", label: "Topic understanding & planning" }, { id: "web_research", label: "Web research" }, { id: "extraction", label: "Article extraction" },
  { id: "source_quality", label: "Source quality assessment" }, { id: "synthesis", label: "Research synthesis" }, { id: "verification", label: "Fact verification" },
  { id: "strategy", label: "Blog outline" }, { id: "writer", label: "Blog writing" }, { id: "editorial", label: "Editorial review" }, { id: "seo", label: "SEO optimization" },
  { id: "cover_image", label: "Cover image" }, { id: "final_validation", label: "Final validation" },
];
export type AgentState = "pending" | "running" | "done" | "failed";

/** Derived ONLY from real backend events: an agent is done iff an agent_completed event for it exists. No percentages are invented. */
export function agentStates(events: WorkflowEvent[]): Record<string, { state: AgentState; runs: number }> {
  const out: Record<string, { state: AgentState; runs: number }> = Object.fromEntries(AGENTS.map((a) => [a.id, { state: "pending" as AgentState, runs: 0 }]));
  for (const e of events) {
    if (!e.agent || !out[e.agent]) continue;
    if (e.type === "agent_started") { out[e.agent].state = "running"; out[e.agent].runs += 1; }
    else if (e.type === "agent_completed") out[e.agent].state = "done";
    else if (e.type === "agent_failed") out[e.agent].state = "failed";
  }
  return out;
}

export function currentAgent(events: WorkflowEvent[]): string | null {
  const s = agentStates(events);
  return Object.entries(s).find(([, v]) => v.state === "running")?.[0] ?? null;
}

export function lastUsage(events: WorkflowEvent[]) {
  const u = [...events].reverse().find((e) => e.type === "usage");
  return u ? (u.data as { input_tokens: number; output_tokens: number; estimated_cost_usd: number; calls_with_unknown_pricing: number }) : null;
}

export const isTerminal = (events: WorkflowEvent[]) => events.some((e, i) => ["workflow_completed", "workflow_failed", "workflow_cancelled"].includes(e.type) && !events.slice(i + 1).some((x) => x.type === "workflow_started"));
