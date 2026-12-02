"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import type { Tokens } from "./types";

export const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
const ACCESS = "mardana.access";
const REFRESH = "mardana.refresh";

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

// Tokens live in sessionStorage: they end with the browser tab and are
// never written to disk-persistent storage.
export function saveTokens(t: Tokens) {
  sessionStorage.setItem(ACCESS, t.access_token);
  sessionStorage.setItem(REFRESH, t.refresh_token);
}

export function clearTokens() {
  sessionStorage.removeItem(ACCESS);
  sessionStorage.removeItem(REFRESH);
}

export function hasSession() {
  return typeof window !== "undefined" && !!sessionStorage.getItem(REFRESH);
}

function describe(detail: unknown, fallback: string): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail))
    return detail
      .map((d) => `${(d?.loc ?? []).slice(1).join(".")}: ${d?.msg ?? "invalid"}`)
      .join("; ");
  return fallback;
}

async function raw(path: string, init: RequestInit, token: string | null) {
  const headers = new Headers(init.headers);
  if (typeof init.body === "string") headers.set("Content-Type", "application/json"); // file uploads set their own
  if (token) headers.set("Authorization", `Bearer ${token}`);
  try {
    return await fetch(`${API}${path}`, { ...init, headers });
  } catch {
    throw new ApiError(0, `Cannot reach the API at ${API}. Is the backend running?`);
  }
}

let refreshing: Promise<boolean> | null = null;

async function refresh(): Promise<boolean> {
  const token = sessionStorage.getItem(REFRESH);
  if (!token) return false;
  const res = await raw(
    "/v1/auth/refresh",
    { method: "POST", body: JSON.stringify({ refresh_token: token }) },
    null,
  );
  if (!res.ok) {
    clearTokens();
    return false;
  }
  saveTokens(await res.json());
  return true;
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  let res = await raw(path, init, sessionStorage.getItem(ACCESS));
  if (res.status === 401 && !path.startsWith("/v1/auth/")) {
    refreshing ??= refresh().finally(() => (refreshing = null));
    if (await refreshing) res = await raw(path, init, sessionStorage.getItem(ACCESS));
  }
  if (res.status === 204) return undefined as T;
  const body = await res.json().catch(() => null);
  if (!res.ok) throw new ApiError(res.status, describe(body?.detail, `Request failed (${res.status})`));
  return body as T;
}

export const post = <T,>(path: string, body: unknown = {}) =>
  api<T>(path, { method: "POST", body: JSON.stringify(body) });
/** Calls for buyer and supplier pages: no login, the link's token is the credential. */
export async function publicApi<T>(path: string, body?: unknown): Promise<T> {
  const res = await raw(path, body ? { method: "POST", body: JSON.stringify(body) } : {}, null);
  const data = await res.json().catch(() => null);
  if (!res.ok) throw new ApiError(res.status, describe(data?.detail, `Request failed (${res.status})`));
  return data as T;
}

/** Upload one file as multipart form data (signed-in operator). */
export const upload = <T,>(path: string, file: File) => {
  const form = new FormData();
  form.append("file", file);
  return api<T>(path, { method: "POST", body: form });
};

/** Upload one file from a buyer or supplier page; the link's token goes in the form. */
export async function publicUpload<T>(path: string, token: string, file: File): Promise<T> {
  const form = new FormData();
  form.append("token", token);
  form.append("file", file);
  const res = await raw(path, { method: "POST", body: form }, null);
  const data = await res.json().catch(() => null);
  if (!res.ok) throw new ApiError(res.status, describe(data?.detail, `Upload failed (${res.status})`));
  return data as T;
}

/** Download a file that needs the operator's sign-in, then hand it to the browser. */
export async function download(path: string, filename: string) {
  const res = await raw(path, {}, sessionStorage.getItem(ACCESS));
  if (!res.ok) {
    const data = await res.json().catch(() => null);
    throw new ApiError(res.status, describe(data?.detail, `Download failed (${res.status})`));
  }
  const url = URL.createObjectURL(await res.blob());
  const a = Object.assign(document.createElement("a"), { href: url, download: filename });
  a.click();
  URL.revokeObjectURL(url);
}

export const patch = <T,>(path: string, body: unknown) =>
  api<T>(path, { method: "PATCH", body: JSON.stringify(body) });

export async function logout() {
  const token = sessionStorage.getItem(REFRESH);
  if (token) await post("/v1/auth/logout", { refresh_token: token }).catch(() => {});
  clearTokens();
}

/** Loads `path`; pass null to skip. `pollMs` re-fetches on an interval. */
export function useApi<T>(path: string | null, pollMs?: number) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(!!path);
  const current = useRef(path);
  current.current = path;

  const reload = useCallback(async () => {
    if (!path) return;
    try {
      const result = await api<T>(path);
      if (current.current === path) {
        setData(result);
        setError(null);
      }
    } catch (e) {
      if (current.current === path) setError(e instanceof Error ? e.message : "Failed to load");
    } finally {
      if (current.current === path) setLoading(false);
    }
  }, [path]);

  useEffect(() => {
    setData(null);
    setLoading(!!path);
    void reload();
    if (!pollMs || !path) return;
    const id = setInterval(() => void reload(), pollMs);
    return () => clearInterval(id);
  }, [path, pollMs, reload]);

  return { data, error, loading, reload };
}
