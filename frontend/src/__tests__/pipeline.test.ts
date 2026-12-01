import { describe, expect, it } from "vitest";
import { agentStates, currentAgent, isTerminal, lastUsage } from "@/features/workspace/pipeline";
import type { WorkflowEvent } from "@/types/api";

let n = 0;
const ev = (type: string, agent: string | null = null, data: Record<string, unknown> = {}): WorkflowEvent => ({ id: ++n, type, agent, message: "", data, at: new Date().toISOString() });

describe("pipeline state is derived from real events only", () => {
  it("is all pending with no events (no invented progress)", () => {
    const s = agentStates([]);
    expect(Object.values(s).every((x) => x.state === "pending" && x.runs === 0)).toBe(true);
    expect(currentAgent([])).toBeNull();
  });
  it("tracks running, done, failed and repeated runs", () => {
    const events = [ev("agent_started", "planner"), ev("agent_completed", "planner"), ev("agent_started", "web_research"),
      ev("agent_started", "writer"), ev("agent_failed", "writer"), ev("agent_started", "editorial"), ev("agent_completed", "editorial"), ev("agent_started", "editorial")];
    const s = agentStates(events);
    expect(s.planner.state).toBe("done"); expect(s.web_research.state).toBe("running"); expect(s.writer.state).toBe("failed");
    expect(s.editorial).toEqual({ state: "running", runs: 2 });
    expect(currentAgent(events)).toBe("web_research");
    expect(s.seo.state).toBe("pending");
  });
  it("reads the latest usage event and detects terminal state", () => {
    expect(lastUsage([])).toBeNull();
    expect(lastUsage([ev("usage", "x", { input_tokens: 1 }), ev("usage", "y", { input_tokens: 9 })])?.input_tokens).toBe(9);
    expect(isTerminal([ev("workflow_started"), ev("workflow_completed")])).toBe(true);
    expect(isTerminal([ev("workflow_failed"), ev("workflow_started")])).toBe(false); // resumed after failure
  });
});
