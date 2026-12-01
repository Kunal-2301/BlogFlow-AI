import type { ReactNode } from "react";
import { Logo } from "@/components/Logo";

export default function AuthLayout({ children }: { children: ReactNode }) {
  return (
    <main className="mx-auto flex min-h-screen max-w-md flex-col justify-center px-4 py-10">
      <div className="mb-8"><Logo size={28} /><p className="mt-2 text-sm text-ink-soft">Research smarter. Write better. Publish confidently.</p></div>
      {children}
    </main>
  );
}
