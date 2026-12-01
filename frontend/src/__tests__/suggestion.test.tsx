import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { SuggestionBar } from "@/editor/SuggestionBar";

describe("AI suggestion bar", () => {
  it("shows the diff and does nothing until the user decides", async () => {
    const accept = vi.fn(); const reject = vi.fn();
    render(<SuggestionBar original="The cat sat on the mat." suggestion="The cat rested on the mat." warnings={["Citation keys not in your sources: ['S9']"]} onAccept={accept} onReject={reject} />);
    expect(accept).not.toHaveBeenCalled();
    expect(screen.getByTestId("diff").querySelector("del")?.textContent).toContain("sat");
    expect(screen.getByTestId("diff").querySelector("ins")?.textContent).toContain("rested");
    expect(screen.getByText(/Citation keys not in your sources/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Reject" }));
    expect(reject).toHaveBeenCalledTimes(1); expect(accept).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Accept change" }));
    expect(accept).toHaveBeenCalledTimes(1);
  });
});
