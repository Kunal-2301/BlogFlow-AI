export function Logo({ size = 22 }: { size?: number }) {
  return (
    <span className="inline-flex items-center gap-2 font-semibold tracking-tight text-ink">
      <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden><rect width="24" height="24" rx="6" fill="#1F5F4A" /><path d="M7 7h6a3 3 0 0 1 0 6H7zm0 6h7a3 3 0 0 1 0 6H7z" fill="none" stroke="#fff" strokeWidth="1.8" strokeLinejoin="round" /></svg>
      BlogFlow AI
    </span>
  );
}
