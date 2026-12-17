// Browser-side calls to the FastAPI backend (same origin: /api is routed to it).

export class ApiError extends Error {
  status?: number;
  constructor(message: string, status?: number) {
    super(message);
    this.status = status;
  }
}

// eslint-disable-next-line @typescript-eslint/no-explicit-any
export async function api<T = any>(path: string, body?: unknown, method?: string): Promise<T> {
  const init: RequestInit = { method: method || (body === undefined ? "GET" : "POST"), credentials: "same-origin", headers: {} };
  const h = init.headers as Record<string, string>;
  if (body instanceof Blob) {
    init.body = body;
    h["Content-Type"] = (body.type || "audio/webm").split(";")[0];
  } else if (body !== undefined) {
    init.body = JSON.stringify(body);
    h["Content-Type"] = "application/json";
  }
  let r: Response;
  try {
    r = await fetch(path, init);
  } catch {
    throw new ApiError("Network problem. Check your connection and try again.");
  }
  const j = await r.json().catch(() => ({}));
  if (!r.ok || !j.ok) {
    if (r.status === 401) {
      throw new ApiError("You were signed out. Reload the page to sign in again.", 401);
    }
    throw new ApiError(j.error || `HTTP ${r.status}`, r.status);
  }
  return j as T;
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
export const retryable = (e: unknown) => {
  const s = (e as ApiError)?.status;
  return !s || s >= 500 || s === 429; // network / server hiccup
};

export async function withRetry<T>(fn: () => Promise<T>, tries = 3): Promise<T> {
  for (let i = 1; ; i++) {
    try {
      return await fn();
    } catch (e) {
      if (i >= tries || !retryable(e)) throw e;
      await sleep(800 * i * i);
    }
  }
}

export const countWords = (s: string) => (s.trim().match(/\S+/g) || []).length;
export const reducedMotion = () => typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
