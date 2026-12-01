import DOMPurify from "dompurify";
import { marked } from "marked";
import TurndownService from "turndown";
// @ts-expect-error no types shipped
import { gfm, tables } from "turndown-plugin-gfm";

/** Citation markers like [S3] are rendered as atomic <span data-cite> inside the editor and written back as [S3]. */
const CITE = /\[(S\d+)\]/g;

export function markdownToHtml(md: string): string {
  const withCites = md.replace(CITE, (_m, k) => `<span data-cite="${k}" class="cite">[${k}]</span>`);
  const html = marked.parse(withCites, { async: false, gfm: true }) as string;
  return DOMPurify.sanitize(html, { ADD_ATTR: ["data-cite"], ALLOWED_URI_REGEXP: /^(?:https?:|mailto:|\/api\/v1\/media\/|#)/i });
}

const td = new TurndownService({ headingStyle: "atx", bulletListMarker: "-", codeBlockStyle: "fenced", emDelimiter: "*" });
td.use([gfm, tables]);
td.addRule("citation", { filter: (n) => n.nodeName === "SPAN" && (n as HTMLElement).hasAttribute("data-cite"), replacement: (_c, n) => `[${(n as HTMLElement).getAttribute("data-cite")}]` });

export function htmlToMarkdown(html: string): string { return td.turndown(html).replace(/\n{3,}/g, "\n\n").trim(); }

export const countWords = (md: string) => (md.replace(/[#>*`|_-]/g, " ").match(/[\p{L}\p{N}'’-]+/gu) ?? []).length;
export const readingMinutes = (words: number) => Math.max(1, Math.round(words / 220));
export const citationKeys = (md: string) => Array.from(new Set(Array.from(md.matchAll(CITE), (m) => m[1])));
