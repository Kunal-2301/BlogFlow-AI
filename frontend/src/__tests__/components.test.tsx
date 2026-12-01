import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { Alert, Badge, Field, Input, StatusBadge, Tabs } from "@/components/ui";
import { moveSection } from "@/features/workspace/OutlineReview";
import { validatePassword } from "@/app/(auth)/register/page";
import type { Blog, ResearchStatus, WorkflowEvent } from "@/types/api";

vi.mock("@/hooks/useEventStream", () => ({ useEventStream: () => ({ connected: true, events: mockEvents }) }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn(), replace: vi.fn() }), usePathname: () => "/", useSearchParams: () => new URLSearchParams() }));
let mockEvents: WorkflowEvent[] = [];
const e = (id: number, type: string, agent: string | null, message: string, data: Record<string, unknown> = {}): WorkflowEvent => ({ id, type, agent, message, data, at: new Date().toISOString() });
const blog = { id: "b1", title: "T", status: "researching", workflow_stage: "searching", category: null, created_at: "", updated_at: "", topic: null } as Blog;
const status = { status: "researching", stage: "searching", job: { id: "j", status: "running", attempts: 1, error: null, started_at: null, finished_at: null }, plan: null, queries: [], usage: { input_tokens: 0, output_tokens: 0, estimated_cost_usd: 0, cost_is_estimate: true } } as ResearchStatus;

describe("ui primitives", () => {
  it("StatusBadge labels every status", () => { render(<StatusBadge status="review_required" />); expect(screen.getByText("Review required")).toBeInTheDocument(); });
  it("Field links label, error text and control accessibly", () => {
    render(<Field label="Email" error="Required">{(id, d) => <Input id={id} aria-describedby={d} />}</Field>);
    const input = screen.getByLabelText("Email");
    expect(input).toHaveAttribute("aria-describedby"); expect(screen.getByRole("alert")).toHaveTextContent("Required");
  });
  it("Tabs expose selected state and switch", async () => {
    const on = vi.fn(); render(<Tabs tabs={[{ id: "a", label: "A" }, { id: "b", label: "B" }]} value="a" onChange={on} />);
    expect(screen.getByRole("tab", { name: "A" })).toHaveAttribute("aria-selected", "true");
    await userEvent.click(screen.getByRole("tab", { name: "B" })); expect(on).toHaveBeenCalledWith("b");
  });
  it("Alert/Badge render", () => { render(<><Alert tone="danger" title="Bad" /><Badge>x</Badge></>); expect(screen.getByRole("alert")).toHaveTextContent("Bad"); });
});

describe("logic helpers", () => {
  it("password rules mirror the backend", () => {
    expect(validatePassword("short1A")).toMatch(/10/); expect(validatePassword("alllowercase123")).toMatch(/upper/); expect(validatePassword("NoDigitsHereAtAll")).toMatch(/digit/); expect(validatePassword("Str0ngPassw0rd")).toBeNull();
  });
  it("moveSection swaps neighbours and respects bounds", () => {
    const s = ["a", "b", "c"].map((h) => ({ heading: h, level: 2, key_points: [], source_ids: [], finding_ids: [], wants_table: false }));
    expect(moveSection(s, 1, -1).map((x) => x.heading)).toEqual(["b", "a", "c"]);
    expect(moveSection(s, 0, -1)).toBe(s); expect(moveSection(s, 2, 1)).toBe(s);
  });
});

describe("LiveResearch", () => {
  it("shows ONLY what the backend emitted", async () => {
    const { LiveResearch } = await import("@/features/workspace/LiveResearch");
    mockEvents = [e(1, "workflow_started", null, "Workflow started"), e(2, "agent_started", "planner", "planner started"), e(3, "agent_completed", "planner", "planner completed"),
      e(4, "agent_started", "web_research", "web_research started"), e(5, "search_query", "web_research", "agentic coding adoption", { kind: "news", status: "done", results: 7 }),
      e(6, "source_found", "web_research", "Article 1", { url: "https://a.example/1", domain: "a.example", published_at: null }),
      e(7, "usage", "planner", "u", { input_tokens: 1200, output_tokens: 300, estimated_cost_usd: 0.0004, calls_with_unknown_pricing: 0 })];
    render(<LiveResearch blog={blog} status={status} onChange={() => {}} />);
    const pipeline = screen.getByRole("heading", { name: "Pipeline" }).closest("section")!;
    expect(within(pipeline).getByText("Topic understanding & planning").closest("li")).toHaveTextContent("done");
    expect(within(pipeline).getByText("Web research").closest("li")).toHaveAttribute("aria-current", "step");
    expect(within(pipeline).getByText("Blog writing").closest("li")).toHaveTextContent("pending"); // not started => pending, never faked
    expect(screen.getByText("agentic coding adoption")).toBeInTheDocument();
    expect(screen.getByText(/date unknown/)).toBeInTheDocument(); // missing dates are labelled, not guessed
    expect(screen.getByText("1,500")).toBeInTheDocument(); // tokens from the real usage event
    expect(screen.queryByText(/%/)).not.toBeInTheDocument(); // no fake progress percentage anywhere
  });
});
