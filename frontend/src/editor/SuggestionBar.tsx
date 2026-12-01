"use client";
import { diffWords } from "diff";
import { Alert, Button } from "@/components/ui";

/** Shows an AI suggestion as a word-level diff. The document is NOT modified until the user clicks Accept. */
export function SuggestionBar({ original, suggestion, warnings, onAccept, onReject }: { original: string; suggestion: string; warnings: string[]; onAccept: () => void; onReject: () => void }) {
  const parts = diffWords(original, suggestion);
  return (
    <section aria-label="AI suggestion" className="rounded-lg border border-accent/40 bg-accent-soft/40 p-3">
      <p className="mb-2 text-sm font-medium text-ink">Suggested change <span className="font-normal text-ink-soft">— review before applying</span></p>
      {warnings.map((w) => <Alert key={w} tone="warn">{w}</Alert>)}
      <p data-testid="diff" className="mt-2 whitespace-pre-wrap rounded-md bg-surface p-3 text-sm leading-relaxed">
        {parts.map((p, i) => p.added ? <ins key={i} className="bg-ok-soft text-ok no-underline">{p.value}</ins> : p.removed ? <del key={i} className="bg-danger-soft text-danger">{p.value}</del> : <span key={i}>{p.value}</span>)}
      </p>
      <div className="mt-3 flex gap-2"><Button variant="primary" onClick={onAccept}>Accept change</Button><Button onClick={onReject}>Reject</Button></div>
    </section>
  );
}
