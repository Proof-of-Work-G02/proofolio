export const RETURN_TO_KEY = "proofolio.auth.returnTo";

export function safeReturnPath(value: unknown): string | null {
  if (typeof value !== "string" || !value.startsWith("/") || value.startsWith("//")) return null;

  const url = new URL(value, window.location.origin);
  if (url.origin !== window.location.origin || url.pathname === "/login") return null;
  return `${url.pathname}${url.search}${url.hash}`;
}

export function saveReturnPath(value: string): void {
  const path = safeReturnPath(value);
  if (path !== null) window.sessionStorage.setItem(RETURN_TO_KEY, path);
}

export function takeReturnPath(): string | null {
  const storedPath = window.sessionStorage.getItem(RETURN_TO_KEY);
  window.sessionStorage.removeItem(RETURN_TO_KEY);
  return safeReturnPath(storedPath);
}
