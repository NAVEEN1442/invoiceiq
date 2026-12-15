/**
 * Environment-driven Cognito PKCE authentication helper.
 * When NEXT_PUBLIC_AUTH_MODE !== "cognito", operates in local dev mode with no login wall.
 */

export const AUTH_MODE =
  (process.env.NEXT_PUBLIC_AUTH_MODE || "local").toLowerCase();

const COGNITO_DOMAIN = process.env.NEXT_PUBLIC_COGNITO_DOMAIN || "";
const COGNITO_CLIENT_ID = process.env.NEXT_PUBLIC_COGNITO_CLIENT_ID || "";
const COGNITO_REDIRECT_URI =
  process.env.NEXT_PUBLIC_COGNITO_REDIRECT_URI ||
  (typeof window !== "undefined" ? `${window.location.origin}/` : "");

const TOKEN_KEY = "invoiceiq_id_token";
const VERIFIER_KEY = "invoiceiq_pkce_verifier";

export function isCognitoEnabled(): boolean {
  return AUTH_MODE === "cognito" && Boolean(COGNITO_DOMAIN && COGNITO_CLIENT_ID);
}

export function getStoredToken(): string | null {
  if (typeof window === "undefined") return null;
  return window.sessionStorage.getItem(TOKEN_KEY);
}

export function clearStoredToken(): void {
  if (typeof window === "undefined") return;
  window.sessionStorage.removeItem(TOKEN_KEY);
}

function base64UrlEncode(bytes: Uint8Array): string {
  let str = "";
  for (let i = 0; i < bytes.length; i += 1) {
    str += String.fromCharCode(bytes[i]);
  }
  return btoa(str).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

export async function signInWithCognito(): Promise<void> {
  if (!isCognitoEnabled() || typeof window === "undefined") return;
  const randomBytes = new Uint8Array(32);
  window.crypto.getRandomValues(randomBytes);
  const verifier = base64UrlEncode(randomBytes);
  window.sessionStorage.setItem(VERIFIER_KEY, verifier);

  const digest = await window.crypto.subtle.digest(
    "SHA-256",
    new TextEncoder().encode(verifier)
  );
  const challenge = base64UrlEncode(new Uint8Array(digest));

  const params = new URLSearchParams({
    client_id: COGNITO_CLIENT_ID,
    response_type: "code",
    scope: "openid email profile",
    redirect_uri: COGNITO_REDIRECT_URI,
    code_challenge_method: "S256",
    code_challenge: challenge,
  });
  window.location.href = `${COGNITO_DOMAIN.replace(/\/$/, "")}/oauth2/authorize?${params.toString()}`;
}

export async function handleCognitoCallbackIfPresent(): Promise<boolean> {
  if (!isCognitoEnabled() || typeof window === "undefined") return false;
  const url = new URL(window.location.href);
  const code = url.searchParams.get("code");
  const verifier = window.sessionStorage.getItem(VERIFIER_KEY);
  if (!code || !verifier) return false;

  const body = new URLSearchParams({
    grant_type: "authorization_code",
    client_id: COGNITO_CLIENT_ID,
    code,
    redirect_uri: COGNITO_REDIRECT_URI,
    code_verifier: verifier,
  });

  const resp = await fetch(
    `${COGNITO_DOMAIN.replace(/\/$/, "")}/oauth2/token`,
    {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: body.toString(),
    }
  );
  if (!resp.ok) return false;

  const data = (await resp.json()) as { id_token?: string; access_token?: string };
  const token = data.id_token || data.access_token;
  if (token) {
    window.sessionStorage.setItem(TOKEN_KEY, token);
    window.sessionStorage.removeItem(VERIFIER_KEY);
    url.searchParams.delete("code");
    window.history.replaceState({}, document.title, url.toString());
    return true;
  }
  return false;
}

export function signOutCognito(): void {
  clearStoredToken();
  if (!isCognitoEnabled() || typeof window === "undefined") return;
  const params = new URLSearchParams({
    client_id: COGNITO_CLIENT_ID,
    logout_uri: COGNITO_REDIRECT_URI,
  });
  window.location.href = `${COGNITO_DOMAIN.replace(/\/$/, "")}/logout?${params.toString()}`;
}
