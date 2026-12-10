// Server-side only: where the Next.js server reaches the FastAPI backend (never sent to the browser).
export const API_URL = process.env.API_URL ?? "http://localhost:8000";
