import type { Config } from "tailwindcss";

export default {
  content: ["./app/**/*.{ts,tsx}", "./components/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        ink: { DEFAULT: "#14181f", soft: "#4a5361", faint: "#7b8494" },
        line: "#e3e6eb",
        paper: "#f6f7f9",
        brand: { DEFAULT: "#0f5f4c", dark: "#0a4537", tint: "#e6f2ee" },
        warn: { DEFAULT: "#8a5a00", tint: "#fdf3d8" },
        bad: { DEFAULT: "#a12a2a", tint: "#fbe9e9" },
      },
    },
  },
  plugins: [],
} satisfies Config;
