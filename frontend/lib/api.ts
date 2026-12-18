import type { components } from "./api-schema";

export type Model<Name extends keyof components["schemas"]> = components["schemas"][Name];
export const apiRoot = "/api/v1";

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string) {
    super(message);
    this.name = "ApiError";
  }
}

export function explain(error: unknown) {
  if (error instanceof ApiError) return error.message;
  return "Something went wrong. Please try again.";
}

function csrfToken() {
  return document.cookie.split("; ").find((item) => item.startsWith("__Host-mm_csrf="))?.split("=")[1];
}

let refreshing: Promise<boolean> | undefined;

function refreshSession() {
  if (!refreshing) {
    const token = csrfToken();
    if (!token) return Promise.resolve(false);
    refreshing = fetch(`${apiRoot}/auth/sessions/current`, {
      method: "POST", headers: { "X-CSRF-Token": token }, cache: "no-store",
    }).then((reply) => reply.ok, () => false).finally(() => { refreshing = undefined; });
  }
  return refreshing;
}

type Options = Omit<RequestInit, "body"> & { json?: object; body?: FormData; key?: string; onResponse?: (headers: Headers) => void };

export async function api<T>(path: string, options: Options = {}): Promise<T> {
  const { json, key, body, onResponse, ...init } = options;
  const makeRequest = () => {
    const headers = new Headers(init.headers);
    const token = csrfToken();
    if (token && init.method && !["GET", "HEAD"].includes(init.method)) headers.set("X-CSRF-Token", token);
    if (key) headers.set("Idempotency-Key", key);
    if (json) headers.set("Content-Type", "application/json");
    return fetch(apiRoot + path, { ...init, body: json ? JSON.stringify(json) : body, headers, cache: "no-store" });
  };
  let reply: Response;
  try {
    reply = await makeRequest();
    if (reply.status === 401 && !path.startsWith("/auth/") && await refreshSession()) {
      reply = await makeRequest();
    }
  } catch (error) {
    if (init.signal?.aborted) throw error;
    throw new ApiError(503, "connection", "MediMatch could not reach the server. Please try again.");
  }
  if (!reply.ok) {
    const problem: Partial<Model<"Problem">> | null = await reply.json().catch(() => null);
    throw new ApiError(reply.status, problem?.code ?? "request_failed",
      problem?.detail ?? "The service could not complete the request. Please try again.");
  }
  onResponse?.(reply.headers);
  if (reply.status === 204) return undefined as T;
  return reply.json();
}

export function query(path: string, fields: Record<string, string | undefined>) {
  const params = new URLSearchParams();
  for (const [name, value] of Object.entries(fields)) if (value) params.set(name, value);
  return params.size ? `${path}?${params}` : path;
}

export function dateLabel(value: string) {
  const date = new Date(value);
  return new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short", year: "numeric", timeZone: "Asia/Kolkata" }).format(date);
}

export function safeLink(value?: string | null) {
  if (value?.startsWith("https://")) return value;
}

export async function assessmentDetails(id: string, signal: AbortSignal,
  onEvent: (event: {section: string; value: unknown}) => void) {
  const send = () => fetch(`${apiRoot}/assessments/${encodeURIComponent(id)}/details`, {
    method: "POST", headers: {"X-CSRF-Token": csrfToken() ?? ""}, cache: "no-store", signal,
  });
  let response = await send();
  if (response.status === 401 && await refreshSession()) response = await send();
  if (!response.ok || !response.body) throw new Error("Details unavailable");
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let pending = "";
  try {
    while (true) {
      const {value, done} = await reader.read();
      if (done) break;
      pending += decoder.decode(value, {stream: true});
      const frames = pending.split("\n\n");
      pending = frames.pop() ?? "";
      for (const frame of frames) {
        if (frame.startsWith("data: ")) onEvent(JSON.parse(frame.slice(6)));
      }
    }
  } finally { reader.releaseLock(); }
}
