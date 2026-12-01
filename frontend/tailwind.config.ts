import type { Config } from "tailwindcss";

// Light-first, warm-neutral palette with one restrained accent (deep green). No gradients, no glow.
export default {
  content: ["./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        canvas: "#FAFAF7", surface: "#FFFFFF", line: "#E7E5DF", ink: { DEFAULT: "#1C1C19", soft: "#55534C", faint: "#8A877E" },
        accent: { DEFAULT: "#1F5F4A", hover: "#184D3C", soft: "#E8F1EC" },
        warn: { DEFAULT: "#8A5A00", soft: "#FBF1DC" }, danger: { DEFAULT: "#A3302A", soft: "#FBE9E7" }, ok: { DEFAULT: "#256B3A", soft: "#E6F2E9" },
      },
      fontFamily: { sans: ["ui-sans-serif", "system-ui", "-apple-system", "Segoe UI", "Roboto", "sans-serif"], serif: ["Georgia", "Cambria", "Times New Roman", "serif"] },
      boxShadow: { card: "0 1px 2px rgba(28,28,25,0.05)" },
    },
  },
  plugins: [],
} satisfies Config;
