// Server-side calls to the FastAPI backend, forwarding the reader's session cookie.
import "server-only";
import { cookies, headers } from "next/headers";
import { notFound, redirect } from "next/navigation";

const BACKEND = process.env.BACKEND_URL || "http://127.0.0.1:8000";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
export async function backend<T = any>(path: string, loginNext: string): Promise<T> {
  const jar = await cookies();
  const h = await headers();
  const fwd: Record<string, string> = { Accept: "application/json" };
  const cookie = jar.toString();
  if (cookie) fwd.Cookie = cookie;
  for (const k of ["cf-connecting-ip", "x-forwarded-for", "x-forwarded-host", "user-agent"]) {
    const v = h.get(k);
    if (v) fwd[k] = v;
  }
  const r = await fetch(`${BACKEND}${path}`, { headers: fwd, cache: "no-store" });
  if (r.status === 401) redirect(`/login?next=${encodeURIComponent(loginNext)}`);
  if (r.status === 404 || r.status === 400) notFound(); // 400: not a valid date
  if (!r.ok) throw new Error(`backend ${r.status} for ${path}`);
  return (await r.json()) as T;
}
