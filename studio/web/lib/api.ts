// A small client for the Studio API. Every state-changing request carries the CSRF token that the API gave
// this session; the session itself is an httpOnly cookie that scripts can't read.

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

let csrfToken = "";

export function setCsrf(token: string) {
  csrfToken = token;
}

function readCsrfCookie(): string {
  if (typeof document === "undefined") return "";
  const match = document.cookie.match(/(?:^|;\s*)rs_csrf=([^;]+)/);
  return match ? decodeURIComponent(match[1]) : "";
}

export async function api<T = unknown>(path: string, options: RequestInit & { json?: unknown } = {}): Promise<T> {
  const { json, headers, ...rest } = options;
  const method = (rest.method ?? "GET").toUpperCase();
  const finalHeaders: Record<string, string> = { ...(headers as Record<string, string>) };
  if (json !== undefined) finalHeaders["Content-Type"] = "application/json";
  if (method !== "GET" && method !== "HEAD") {
    const token = csrfToken || readCsrfCookie();
    if (token) finalHeaders["X-CSRF-Token"] = token;
  }
  const response = await fetch(path, {
    ...rest,
    method,
    headers: finalHeaders,
    body: json !== undefined ? JSON.stringify(json) : rest.body,
    credentials: "same-origin",
    cache: "no-store",
  });
  if (!response.ok) {
    let message = response.statusText || "request failed";
    try {
      const data = await response.json();
      message = data.error ?? data.detail ?? message;
    } catch {
      /* not JSON */
    }
    throw new ApiError(response.status, typeof message === "string" ? message : JSON.stringify(message));
  }
  const type = response.headers.get("content-type") ?? "";
  if (type.includes("application/json")) return (await response.json()) as T;
  return (await response.text()) as unknown as T;
}

export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  if (error instanceof Error) return error.message;
  return String(error);
}
