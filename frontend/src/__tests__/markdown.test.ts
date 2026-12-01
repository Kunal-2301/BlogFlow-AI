import { describe, expect, it } from "vitest";
import { citationKeys, countWords, htmlToMarkdown, markdownToHtml, readingMinutes } from "@/editor/markdown";

const MD = `## What the data shows

Agents resolved 45% of issues [S1] while humans kept reviewing [S2].

- first point
- second point

| Tool | Result |
| --- | --- |
| A | 45% |

> A short quoted line.`;

describe("markdown <-> editor HTML", () => {
  it("renders citations as atomic chips and writes them back unchanged", () => {
    const html = markdownToHtml(MD);
    expect(html).toContain('data-cite="S1"');
    const back = htmlToMarkdown(html);
    expect(back).toContain("[S1]");
    expect(back).toContain("[S2]");
    expect(back).toContain("## What the data shows");
    expect(back).toMatch(/\|\s*Tool\s*\|\s*Result\s*\|/);
    expect(back).toContain("> A short quoted line.");
  });
  it("sanitises scripts and unsafe URLs", () => {
    const html = markdownToHtml('Hi <script>alert(1)</script> [x](javascript:alert(1)) <img src=x onerror=alert(1)>');
    expect(html).not.toMatch(/<script|javascript:|onerror/i);
  });
  it("counts words, citations and reading time", () => {
    expect(countWords("one two three")).toBe(3);
    expect(citationKeys("a [S2] b [S1] c [S2]").sort()).toEqual(["S1", "S2"]);
    expect(readingMinutes(0)).toBe(1);
    expect(readingMinutes(2200)).toBe(10);
  });
});
