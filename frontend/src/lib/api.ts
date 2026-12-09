// API layer: one fetch wrapper (adds the admin "view as role" header), a data hook with loading / error / source,
// and a refresh bus so a write on one panel reloads the others.
import { useCallback, useEffect, useRef, useState } from "react";

export interface Envelope<T> { source: string; data: T; note?: string | null }

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

const VIEW_KEY = "uc13.viewAs";
export function getViewAs(): string | null {
  try { return localStorage.getItem(VIEW_KEY); } catch { return null; }
}
export function setViewAs(role: string | null) {
  try { if (role) localStorage.setItem(VIEW_KEY, role); else localStorage.removeItem(VIEW_KEY); } catch { /* storage unavailable */ }
  window.dispatchEvent(new Event("uc13:refresh"));
}

export async function api<T = unknown>(path: string, init: RequestInit = {}): Promise<Envelope<T>> {
  const headers = new Headers(init.headers);
  const va = getViewAs();
  if (va) headers.set("X-View-As-Role", va);
  if (init.body && typeof init.body === "string") headers.set("Content-Type", "application/json");
  const r = await fetch(path, { ...init, headers });
  const text = await r.text();
  let body: unknown = null;
  try { body = text ? JSON.parse(text) : null; } catch { body = { error: text.slice(0, 300) }; }
  if (!r.ok) {
    const msg = (body && typeof body === "object" && "error" in body ? String((body as { error: unknown }).error) : "") || `HTTP ${r.status}`;
    throw new ApiError(r.status, msg);
  }
  return body as Envelope<T>;
}

export async function post<T = unknown>(path: string, payload: unknown): Promise<Envelope<T>> {
  const res = await api<T>(path, { method: "POST", body: JSON.stringify(payload ?? {}) });
  window.dispatchEvent(new Event("uc13:refresh"));
  return res;
}

export async function upload<T = unknown>(path: string, form: FormData): Promise<Envelope<T>> {
  const res = await api<T>(path, { method: "POST", body: form });
  window.dispatchEvent(new Event("uc13:refresh"));
  return res;
}

export function useApi<T>(path: string | null) {
  const [state, setState] = useState<{ data: T | null; source: string | null; note: string | null; error: string | null; loading: boolean }>(
    { data: null, source: null, note: null, error: null, loading: !!path });
  const seq = useRef(0);
  const load = useCallback(() => {
    if (!path) return;
    const n = ++seq.current;
    setState((s) => ({ ...s, loading: true }));
    api<T>(path)
      .then((r) => { if (n === seq.current) setState({ data: r.data, source: r.source, note: r.note ?? null, error: r.data == null ? r.note ?? "No data" : null, loading: false }); })
      .catch((e: Error) => { if (n === seq.current) setState((s) => ({ ...s, error: e.message, loading: false })); });
  }, [path]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    const h = () => load();
    window.addEventListener("uc13:refresh", h);
    return () => window.removeEventListener("uc13:refresh", h);
  }, [load]);
  return { ...state, reload: load };
}

export function qs(params: Record<string, string | number | boolean | null | undefined>): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== null && v !== undefined && v !== "") p.set(k, String(v));
  const s = p.toString();
  return s ? `?${s}` : "";
}
