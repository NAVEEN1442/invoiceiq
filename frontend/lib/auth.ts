export const AUTH_MODE = (process.env.NEXT_PUBLIC_AUTH_MODE ?? "").trim().toLowerCase();

export const API_BASE = (
  process.env.NEXT_PUBLIC_API_URL === undefined
    ? "http://127.0.0.1:8000"
    : process.env.NEXT_PUBLIC_API_URL
)
  .trim()
  .replace(/\/$/, "");

export const AUTH_CHANGED_EVENT = "invoiceiq-auth-changed";

export interface AuthUserState {
  signedIn: boolean;
  email: string | null;
  tenantId: string | null;
}

export type BffLoginResult =
  | { status: "SUCCESS"; email: string | null }
  | { status: "NEW_PASSWORD_REQUIRED"; email: string; challengeId: string };

// Strictly in-memory UI state (zero JWTs, refresh tokens, or secrets in Web Storage)
let currentState: AuthUserState = {
  signedIn: false,
  email: null,
  tenantId: null,
};
let memoryCsrfToken: string | null = null;

function isBrowser(): boolean {
  return typeof window !== "undefined";
}

function notifyAuthChanged(): void {
  if (!isBrowser()) return;
  window.dispatchEvent(new Event(AUTH_CHANGED_EVENT));
}

export function isCognitoEnabled(): boolean {
  return AUTH_MODE === "cognito" || AUTH_MODE === "bff";
}

function readCookie(name: string): string | null {
  if (typeof document === "undefined") return null;
  const parts = document.cookie ? document.cookie.split(";") : [];
  for (const part of parts) {
    const idx = part.indexOf("=");
    if (idx === -1) continue;
    if (part.slice(0, idx).trim() === name) {
      return decodeURIComponent(part.slice(idx + 1).trim());
    }
  }
  return null;
}

export function getCsrfToken(): string | null {
  return (
    memoryCsrfToken ||
    readCookie("__Host-invoiceiq_csrf") ||
    readCookie("invoiceiq_csrf")
  );
}

export function getAuthUserState(): AuthUserState {
  return currentState;
}

export function clearClientAuthState(): void {
  currentState = { signedIn: false, email: null, tenantId: null };
  memoryCsrfToken = null;
  notifyAuthChanged();
}

function applyAuthenticatedState(data: {
  email?: string | null;
  tenant_id?: string | null;
  csrf_token?: string | null;
}): void {
  currentState = {
    signedIn: true,
    email: data.email ?? null,
    tenantId: data.tenant_id ?? null,
  };
  memoryCsrfToken = data.csrf_token ?? null;
  notifyAuthChanged();
}

/**
 * Queries the BFF `/auth/me` endpoint using the browser's HttpOnly session cookie.
 * If the underlying Cognito ID token is near expiry, the server refreshes it transparently.
 */
export async function checkAuthSession(): Promise<AuthUserState> {
  if (!isCognitoEnabled()) {
    currentState = { signedIn: true, email: null, tenantId: "TENANT#LOCAL" };
    return currentState;
  }

  try {
    const res = await fetch(`${API_BASE}/auth/me`, {
      method: "GET",
      credentials: "include",
      cache: "no-store",
    });
    if (!res.ok) {
      clearClientAuthState();
      return currentState;
    }
    const data = (await res.json()) as {
      signed_in?: boolean;
      email?: string | null;
      tenant_id?: string | null;
      csrf_token?: string | null;
    };
    if (data.signed_in) {
      applyAuthenticatedState(data);
    } else {
      clearClientAuthState();
    }
  } catch {
    clearClientAuthState();
  }
  return currentState;
}

/**
 * Authenticates via BFF `POST /auth/login`. Tokens stay exclusively in server DynamoDB;
 * the browser receives only an HttpOnly Secure `__Host-invoiceiq_sid` cookie + CSRF token.
 */
export async function signInWithBff(
  email: string,
  password: string,
): Promise<BffLoginResult> {
  const cleanEmail = email.trim();
  const res = await fetch(`${API_BASE}/auth/login`, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email: cleanEmail, password }),
  });

  const data = (await res.json().catch(() => ({}))) as {
    status?: string;
    email?: string | null;
    tenant_id?: string | null;
    csrf_token?: string | null;
    challenge_id?: string;
    error?: string;
  };

  if (!res.ok) {
    throw new Error(data.error || "Sign-in failed.");
  }

  if (data.status === "NEW_PASSWORD_REQUIRED" && data.challenge_id) {
    return {
      status: "NEW_PASSWORD_REQUIRED",
      email: data.email || cleanEmail,
      challengeId: data.challenge_id,
    };
  }

  applyAuthenticatedState(data);
  return { status: "SUCCESS", email: data.email ?? cleanEmail };
}

/**
 * Completes Cognito's temporary-password `NEW_PASSWORD_REQUIRED` challenge via BFF.
 */
export async function completeNewPasswordBff(
  challengeId: string,
  newPassword: string,
): Promise<{ email: string | null }> {
  const res = await fetch(`${API_BASE}/auth/new-password`, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ challenge_id: challengeId, new_password: newPassword }),
  });

  const data = (await res.json().catch(() => ({}))) as {
    email?: string | null;
    tenant_id?: string | null;
    csrf_token?: string | null;
    error?: string;
  };

  if (!res.ok) {
    throw new Error(data.error || "Could not update password.");
  }

  applyAuthenticatedState(data);
  return { email: data.email ?? null };
}

export async function signOutSession(): Promise<void> {
  const csrf = getCsrfToken();
  try {
    await fetch(`${API_BASE}/auth/logout`, {
      method: "POST",
      credentials: "include",
      headers: csrf ? { "X-CSRF-Token": csrf } : {},
    });
  } catch {
    // Clear UI state even if network call fails
  }
  clearClientAuthState();
}

export function subscribeAuthChange(callback: () => void): () => void {
  if (!isBrowser()) return () => {};
  window.addEventListener(AUTH_CHANGED_EVENT, callback);
  return () => {
    window.removeEventListener(AUTH_CHANGED_EVENT, callback);
  };
}
