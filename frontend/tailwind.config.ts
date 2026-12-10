import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./src/**/*.{ts,tsx}"],
  darkMode: "media", // follows the system light/dark setting
  theme: { extend: {} },
  plugins: [],
};

export default config;
