import type { Config } from "tailwindcss";

export default {
  content: ["./app/**/*.{ts,tsx}", "./components/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        pitch: { 950: "#060b09", 900: "#0b1410", 850: "#0f1b16", 800: "#13231c", 700: "#1c3329", 600: "#2a4a3c" },
        turf: { 400: "#4ade80", 500: "#22c55e", 600: "#16a34a" },
        chalk: "#e8f0ec",
      },
      fontFamily: { mono: ["ui-monospace", "SFMono-Regular", "Menlo", "monospace"] },
    },
  },
  plugins: [],
} satisfies Config;
