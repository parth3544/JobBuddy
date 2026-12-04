import type { Config } from "tailwindcss";

// Colors resolve to CSS variables in globals.css, so the whole app can be
// re-themed from one place. Color carries meaning in JobBuddy:
//   fern     = done for you / primary action
//   marigold = needs you (a question to answer, a job to open yourself)
const token = (name: string) => `rgb(var(--${name}) / <alpha-value>)`;

const config: Config = {
  content: ["./src/**/*.{js,ts,jsx,tsx,mdx}"],
  theme: {
    extend: {
      colors: {
        canvas: token("canvas"),
        surface: token("surface"),
        "surface-2": token("surface-2"),
        line: token("line"),
        "line-2": token("line-2"),
        ink: token("ink"),
        "ink-2": token("ink-2"),
        muted: token("muted"),
        fern: {
          DEFAULT: token("fern"),
          hover: token("fern-hover"),
          soft: token("fern-soft"),
        },
        marigold: {
          DEFAULT: token("marigold"),
          soft: token("marigold-soft"),
          ink: token("marigold-ink"),
        },
      },
      fontFamily: {
        sans: ["var(--font-sans)", "ui-sans-serif", "system-ui", "sans-serif"],
        display: ["var(--font-display)", "var(--font-sans)", "ui-sans-serif", "sans-serif"],
      },
      borderRadius: {
        // Two radii only: controls and panels.
        control: "6px",
        panel: "10px",
      },
    },
  },
  plugins: [],
};

export default config;
