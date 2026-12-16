import {
  CognitoAuth,
  createCognitoAuth,
  decodeJWT,
  sessionStorageAdapter,
  type AuthEvent,
} from "amazon-cognito-identity-js";

export const AUTH_MODE = (process.env.NEXT_PUBLIC_AUTH_MODE ?? "").trim().toLowerCase();

const COGNITO_DOMAIN = (process.env.NEXT_PUBLIC_COGNITO_DOMAIN ?? "")
  .trim()
  .replace(/\/$/, "");
const COGNITO_USER_POOL_ID = (process.env.NEXT_PUBLIC_COGNITO_USER_POOL_ID ?? "").trim();
const COGNITO_CLIENT_ID = (process.env.NEXT_PUBLIC_COGNITO_CLIENT_ID ?? "").trim();
const COGNITO_REGION =
  (process.env.NEXT_PUBLIC_AWS_REGION ?? "").trim() ||
  (COGNITO_USER_POOL_ID.includes("_") ? COGNITO_USER_POOL_ID.split("_")[0] : "us-east-1");

const STORAGE_ID_TOKEN = "invoiceiq.auth.id_token";
const STORAGE_ACCESS_TOKEN = "invoiceiq.auth.access_token";
const STORAGE_REFRESH_TOKEN = "invoiceiq.auth.refresh_token";
const STORAGE_METHOD = "invoiceiq.auth.method";
const STORAGE_PKCE_VERIFIER = "invoiceiq.auth.pkce_verifier";
const STORAGE_OAUTH_STATE = "invoiceiq.auth.oauth_state";

export const AUTH_CHANGED_EVENT = "invoiceiq-auth-changed";

export interface AuthUserState {
  signedIn: boolean;
  email: string | null;
  authMethod: "srp" | "hosted_ui" | null;
}

export type SrpLoginResult =
  | { status: "SUCCESS"; email: string | null }
  | { status: "NEW_PASSWORD_REQUIRED"; email: string };

let cognitoAuthInstance: CognitoAuth | null = null;
let cognitoUnsubscribe: (() => void) | null = null;
let cachedSrpIdToken: string | null = null;
let cachedSrpEmail: string | null = null;
let pendingNewPasswordEmail: string | null = null;
let hostedRefreshInFlight: Promise<string | null> | null = null;

function isBrowser(): boolean {
  return typeof window !== "undefined";
}

function getStorage(): Storage | null {
  if (!isBrowser()) return null;
  try {
    return window.sessionStorage;
  } catch {
    return null;
  }
}

function getRedirectUri(): string {
  if (!isBrowser()) return "";
  return `${window.location.origin}/`;
}

function notifyAuthChanged(): void {
  if (!isBrowser()) return;
  window.dispatchEvent(new Event(AUTH_CHANGED_EVENT));
}

function handleSdkAuthEvent(event: AuthEvent): void {
  if (event.event === "signedOut" || event.event === "tokenRefresh_failure") {
    cachedSrpIdToken = null;
    cachedSrpEmail = null;
    pendingNewPasswordEmail = null;
    notifyAuthChanged();
  } else if (event.event === "signedIn" || event.event === "tokenRefresh") {
    notifyAuthChanged();
  }
}

function getCognitoAuth(): CognitoAuth | null {
  if (!isBrowser() || !COGNITO_USER_POOL_ID || !COGNITO_CLIENT_ID) return null;
  if (!cognitoAuthInstance) {
    cognitoAuthInstance = createCognitoAuth({
      userPoolId: COGNITO_USER_POOL_ID,
      clientId: COGNITO_CLIENT_ID,
      region: COGNITO_REGION,
      // Keep tokens strictly inside browser sessionStorage (clears on tab close)
      tokenStorage: sessionStorageAdapter,
      // Proactively refresh within 60s of expiry via REFRESH_TOKEN_AUTH
      tokenRefreshThreshold: 60,
      refreshStrategy: "strict",
    });
    cognitoUnsubscribe = cognitoAuthInstance.listen(handleSdkAuthEvent);
  }
  return cognitoAuthInstance;
}

export function isCognitoEnabled(): boolean {
  return (
    AUTH_MODE === "cognito" &&
    Boolean(COGNITO_CLIENT_ID) &&
    (Boolean(COGNITO_USER_POOL_ID) || Boolean(COGNITO_DOMAIN))
  );
}

export function isSrpEnabled(): boolean {
  return AUTH_MODE === "cognito" && Boolean(COGNITO_USER_POOL_ID && COGNITO_CLIENT_ID);
}

export function isHostedUiEnabled(): boolean {
  return AUTH_MODE === "cognito" && Boolean(COGNITO_DOMAIN && COGNITO_CLIENT_ID);
}

function safeDecodeJwtPayload(token: string): Record<string, unknown> | null {
  try {
    return decodeJWT(token).payload as Record<string, unknown>;
  } catch {
    return null;
  }
}

function getEmailFromPayload(payload: Record<string, unknown> | null): string | null {
  if (!payload) return null;
  if (typeof payload.email === "string" && payload.email.trim()) {
    return payload.email;
  }
  const username = payload["cognito:username"];
  if (typeof username === "string" && username.trim()) {
    return username;
  }
  return null;
}

function isTokenExpired(token: string, skewSeconds = 60): boolean {
  const payload = safeDecodeJwtPayload(token);
  const exp = typeof payload?.exp === "number" ? payload.exp : 0;
  if (!exp) return true;
  return Date.now() >= (exp - skewSeconds) * 1000;
}

function findSrpIdTokenInSessionStorage(): string | null {
  const store = getStorage();
  if (!store || !COGNITO_CLIENT_ID) return null;
  const prefix = `CognitoIdentityServiceProvider.${COGNITO_CLIENT_ID}.`;
  try {
    const lastUser = store.getItem(`${prefix}LastAuthUser`);
    if (lastUser) {
      const token = store.getItem(`${prefix}${lastUser}.idToken`);
      if (token) return token;
    }
    for (let i = 0; i < store.length; i += 1) {
      const key = store.key(i);
      if (key && key.startsWith(prefix) && key.endsWith(".idToken")) {
        const token = store.getItem(key);
        if (token) return token;
      }
    }
  } catch {
    // Ignore storage inspection issues; async fetchAuthSession remains authoritative
  }
  return null;
}

function clearCognitoSdkKeys(store: Storage): void {
  if (!COGNITO_CLIENT_ID) return;
  const prefix = `CognitoIdentityServiceProvider.${COGNITO_CLIENT_ID}.`;
  const toDelete: string[] = [];
  for (let i = 0; i < store.length; i += 1) {
    const key = store.key(i);
    if (key && key.startsWith(prefix)) {
      toDelete.push(key);
    }
  }
  for (const key of toDelete) {
    store.removeItem(key);
  }
}

export function clearStoredSession(): void {
  cachedSrpIdToken = null;
  cachedSrpEmail = null;
  pendingNewPasswordEmail = null;
  const store = getStorage();
  if (!store) return;
  store.removeItem(STORAGE_ID_TOKEN);
  store.removeItem(STORAGE_ACCESS_TOKEN);
  store.removeItem(STORAGE_REFRESH_TOKEN);
  store.removeItem(STORAGE_METHOD);
  store.removeItem(STORAGE_PKCE_VERIFIER);
  store.removeItem(STORAGE_OAUTH_STATE);
  clearCognitoSdkKeys(store);
  notifyAuthChanged();
}

export function getAuthUserState(): AuthUserState {
  const store = getStorage();
  if (!store || !isCognitoEnabled()) {
    return { signedIn: false, email: null, authMethod: null };
  }

  const method = store.getItem(STORAGE_METHOD);
  const hostedIdToken = store.getItem(STORAGE_ID_TOKEN);
  const hostedRefreshToken = store.getItem(STORAGE_REFRESH_TOKEN);

  if (method === "hosted_ui" || hostedIdToken) {
    if (hostedIdToken && !isTokenExpired(hostedIdToken, 0)) {
      return {
        signedIn: true,
        email: getEmailFromPayload(safeDecodeJwtPayload(hostedIdToken)),
        authMethod: "hosted_ui",
      };
    }
    if (hostedRefreshToken) {
      return {
        signedIn: true,
        email: hostedIdToken
          ? getEmailFromPayload(safeDecodeJwtPayload(hostedIdToken))
          : null,
        authMethod: "hosted_ui",
      };
    }
  }

  const srpToken = cachedSrpIdToken ?? findSrpIdTokenInSessionStorage();
  if (srpToken) {
    return {
      signedIn: true,
      email: cachedSrpEmail ?? getEmailFromPayload(safeDecodeJwtPayload(srpToken)),
      authMethod: "srp",
    };
  }

  return { signedIn: false, email: null, authMethod: null };
}

export function getStoredToken(): string | null {
  const store = getStorage();
  if (!store) return null;

  const hostedToken = store.getItem(STORAGE_ID_TOKEN);
  if (hostedToken && !isTokenExpired(hostedToken, 60)) {
    return hostedToken;
  }

  const srpToken = cachedSrpIdToken ?? findSrpIdTokenInSessionStorage();
  if (srpToken && !isTokenExpired(srpToken, 60)) {
    return srpToken;
  }

  return null;
}

function formatCognitoError(err: unknown): Error {
  if (err instanceof Error) {
    if (err.name === "NotAuthorizedException") {
      return new Error("Incorrect email or password.");
    }
    if (err.name === "UserNotFoundException") {
      return new Error("No account found with that email.");
    }
    if (err.name === "UserNotConfirmedException") {
      return new Error("This account has not been confirmed yet.");
    }
    if (err.name === "PasswordResetRequiredException") {
      return new Error("A password reset is required for this account.");
    }
    if (err.name === "InvalidPasswordException") {
      return new Error(err.message || "Password does not meet Cognito policy requirements.");
    }
    if (err.name === "TooManyRequestsException") {
      return new Error("Too many attempts. Please wait a moment and try again.");
    }
    return new Error(err.message || "Authentication failed.");
  }
  return new Error("Authentication failed.");
}

async function syncSrpSessionCache(auth: CognitoAuth): Promise<{
  idToken: string | null;
  email: string | null;
}> {
  const session = await auth.fetchAuthSession();
  const idJwt = session.tokens?.idToken;
  const idToken = idJwt ? idJwt.toString() : null;
  const email = idJwt
    ? getEmailFromPayload(idJwt.payload as Record<string, unknown>)
    : null;
  cachedSrpIdToken = idToken;
  cachedSrpEmail = email;
  const store = getStorage();
  if (store && idToken) {
    store.setItem(STORAGE_METHOD, "srp");
  }
  return { idToken, email };
}

/**
 * Authenticates directly with Cognito using USER_SRP_AUTH (Secure Remote Password).
 * The plaintext password never leaves the browser. Tokens are stored in sessionStorage.
 */
export async function signInWithSrp(
  email: string,
  password: string,
): Promise<SrpLoginResult> {
  const auth = getCognitoAuth();
  if (!auth) {
    throw new Error(
      "Direct Cognito SRP login is not configured. Missing UserPoolId or ClientId.",
    );
  }

  const cleanEmail = email.trim();
  // Clear any stale Hosted UI tokens before starting SRP auth
  const store = getStorage();
  if (store) {
    store.removeItem(STORAGE_ID_TOKEN);
    store.removeItem(STORAGE_ACCESS_TOKEN);
    store.removeItem(STORAGE_REFRESH_TOKEN);
  }

  let output;
  try {
    output = await auth.signIn({
      username: cleanEmail,
      password,
      options: { authFlowType: "USER_SRP_AUTH" },
    });
  } catch (err) {
    if (err instanceof Error && err.name === "UserAlreadyAuthenticatedException") {
      await auth.signOut().catch(() => {});
      output = await auth.signIn({
        username: cleanEmail,
        password,
        options: { authFlowType: "USER_SRP_AUTH" },
      });
    } else {
      throw formatCognitoError(err);
    }
  }

  if (output.isSignedIn || output.nextStep.signInStep === "DONE") {
    pendingNewPasswordEmail = null;
    const { email: resolvedEmail } = await syncSrpSessionCache(auth);
    notifyAuthChanged();
    return { status: "SUCCESS", email: resolvedEmail ?? cleanEmail };
  }

  if (output.nextStep.signInStep === "CONFIRM_SIGN_IN_WITH_NEW_PASSWORD_REQUIRED") {
    pendingNewPasswordEmail = cleanEmail;
    return { status: "NEW_PASSWORD_REQUIRED", email: cleanEmail };
  }

  throw new Error(
    `Additional sign-in step required (${output.nextStep.signInStep}), which is not enabled in this UI.`,
  );
}

/**
 * Completes Cognito's first-login temporary password challenge.
 */
export async function completeNewPasswordSrp(
  newPassword: string,
): Promise<{ email: string | null }> {
  const auth = getCognitoAuth();
  if (!auth || !pendingNewPasswordEmail) {
    throw new Error("No pending password change session found. Please sign in again.");
  }

  try {
    const output = await auth.confirmSignIn({ challengeResponse: newPassword });
    if (!output.isSignedIn && output.nextStep.signInStep !== "DONE") {
      throw new Error(
        `Unexpected follow-up step: ${output.nextStep.signInStep}. Please contact an administrator.`,
      );
    }
    const fallbackEmail = pendingNewPasswordEmail;
    pendingNewPasswordEmail = null;
    const { email } = await syncSrpSessionCache(auth);
    notifyAuthChanged();
    return { email: email ?? fallbackEmail };
  } catch (err) {
    throw formatCognitoError(err);
  }
}

async function refreshHostedUiSession(): Promise<string | null> {
  if (hostedRefreshInFlight) return hostedRefreshInFlight;
  hostedRefreshInFlight = (async () => {
    const store = getStorage();
    if (!store || !isHostedUiEnabled()) return null;
    const refreshToken = store.getItem(STORAGE_REFRESH_TOKEN);
    if (!refreshToken) {
      clearStoredSession();
      return null;
    }

    const body = new URLSearchParams({
      grant_type: "refresh_token",
      client_id: COGNITO_CLIENT_ID,
      refresh_token: refreshToken,
    });

    try {
      const response = await fetch(`${COGNITO_DOMAIN}/oauth2/token`, {
        method: "POST",
        headers: { "Content-Type": "application/x-www-form-urlencoded" },
        body: body.toString(),
      });
      if (!response.ok) {
        clearStoredSession();
        return null;
      }
      const tokens = (await response.json()) as {
        id_token?: string;
        access_token?: string;
        refresh_token?: string;
      };
      if (!tokens.id_token) {
        clearStoredSession();
        return null;
      }
      store.setItem(STORAGE_ID_TOKEN, tokens.id_token);
      if (tokens.access_token) store.setItem(STORAGE_ACCESS_TOKEN, tokens.access_token);
      if (tokens.refresh_token) store.setItem(STORAGE_REFRESH_TOKEN, tokens.refresh_token);
      store.setItem(STORAGE_METHOD, "hosted_ui");
      notifyAuthChanged();
      return tokens.id_token;
    } catch {
      return null;
    }
  })().finally(() => {
    hostedRefreshInFlight = null;
  });

  return hostedRefreshInFlight;
}

/**
 * Ensures we have a fresh, unexpired ID token for API Gateway Cognito authorizer calls.
 * Automatically refreshes using Cognito's REFRESH_TOKEN_AUTH when near expiry or when forced.
 */
export async function ensureValidToken(forceRefresh = false): Promise<string | null> {
  if (!isCognitoEnabled()) return null;
  const store = getStorage();
  if (!store) return null;

  if (store.getItem(STORAGE_METHOD) === "hosted_ui" || store.getItem(STORAGE_ID_TOKEN)) {
    const current = store.getItem(STORAGE_ID_TOKEN);
    if (!forceRefresh && current && !isTokenExpired(current, 60)) {
      return current;
    }
    return refreshHostedUiSession();
  }

  const auth = getCognitoAuth();
  if (!auth) return null;

  try {
    const session = await auth.fetchAuthSession(
      forceRefresh ? { forceRefresh: true } : undefined,
    );
    const idJwt = session.tokens?.idToken;
    if (!idJwt) {
      if (cachedSrpIdToken) {
        clearStoredSession();
      }
      return null;
    }
    const idToken = idJwt.toString();
    cachedSrpIdToken = idToken;
    cachedSrpEmail = getEmailFromPayload(idJwt.payload as Record<string, unknown>);
    store.setItem(STORAGE_METHOD, "srp");
    return idToken;
  } catch {
    clearStoredSession();
    return null;
  }
}

function randomBase64Url(byteLength = 32): string {
  const bytes = new Uint8Array(byteLength);
  window.crypto.getRandomValues(bytes);
  let str = "";
  for (const byte of bytes) str += String.fromCharCode(byte);
  return btoa(str).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

async function sha256Base64Url(input: string): Promise<string> {
  const data = new TextEncoder().encode(input);
  const digest = await window.crypto.subtle.digest("SHA-256", data);
  const bytes = new Uint8Array(digest);
  let str = "";
  for (const byte of bytes) str += String.fromCharCode(byte);
  return btoa(str).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

export async function signInWithCognito(): Promise<void> {
  if (!isHostedUiEnabled() || !isBrowser()) return;
  const store = getStorage();
  const verifier = randomBase64Url(48);
  const challenge = await sha256Base64Url(verifier);
  const state = randomBase64Url(16);

  store?.setItem(STORAGE_PKCE_VERIFIER, verifier);
  store?.setItem(STORAGE_OAUTH_STATE, state);

  const params = new URLSearchParams({
    client_id: COGNITO_CLIENT_ID,
    response_type: "code",
    scope: "openid email profile",
    redirect_uri: getRedirectUri(),
    code_challenge_method: "S256",
    code_challenge: challenge,
    state,
  });

  window.location.assign(`${COGNITO_DOMAIN}/oauth2/authorize?${params.toString()}`);
}

export async function handleCognitoCallbackIfPresent(): Promise<void> {
  if (!isHostedUiEnabled() || !isBrowser()) return;
  const url = new URL(window.location.href);
  const code = url.searchParams.get("code");
  const error = url.searchParams.get("error");

  if (error) {
    url.searchParams.delete("error");
    url.searchParams.delete("error_description");
    window.history.replaceState({}, "", url.pathname + url.search);
    throw new Error(`Cognito sign-in failed: ${error}`);
  }
  if (!code) return;

  const store = getStorage();
  const verifier = store?.getItem(STORAGE_PKCE_VERIFIER) ?? "";
  const expectedState = store?.getItem(STORAGE_OAUTH_STATE) ?? "";
  const returnedState = url.searchParams.get("state") ?? "";

  if (!verifier || (expectedState && returnedState !== expectedState)) {
    throw new Error("Invalid OAuth state returned from Cognito.");
  }

  const body = new URLSearchParams({
    grant_type: "authorization_code",
    client_id: COGNITO_CLIENT_ID,
    code,
    redirect_uri: getRedirectUri(),
    code_verifier: verifier,
  });

  const response = await fetch(`${COGNITO_DOMAIN}/oauth2/token`, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: body.toString(),
  });

  if (!response.ok) {
    const text = await response.text().catch(() => "");
    throw new Error(text || "Failed to exchange Cognito authorization code.");
  }

  const tokens = (await response.json()) as {
    id_token?: string;
    access_token?: string;
    refresh_token?: string;
  };
  if (store) {
    if (tokens.id_token) store.setItem(STORAGE_ID_TOKEN, tokens.id_token);
    if (tokens.access_token) store.setItem(STORAGE_ACCESS_TOKEN, tokens.access_token);
    if (tokens.refresh_token) store.setItem(STORAGE_REFRESH_TOKEN, tokens.refresh_token);
    store.setItem(STORAGE_METHOD, "hosted_ui");
    store.removeItem(STORAGE_PKCE_VERIFIER);
    store.removeItem(STORAGE_OAUTH_STATE);
  }

  url.searchParams.delete("code");
  url.searchParams.delete("state");
  window.history.replaceState({}, "", url.pathname + url.search);
  notifyAuthChanged();
}

export function subscribeAuthChange(callback: () => void): () => void {
  if (!isBrowser()) return () => {};
  window.addEventListener(AUTH_CHANGED_EVENT, callback);
  return () => {
    window.removeEventListener(AUTH_CHANGED_EVENT, callback);
  };
}

export async function signOutCognito(): Promise<void> {
  const store = getStorage();
  const method = store?.getItem(STORAGE_METHOD);
  const auth = cognitoAuthInstance;

  if (cognitoUnsubscribe) {
    cognitoUnsubscribe();
    cognitoUnsubscribe = null;
  }

  if (auth) {
    await auth.signOut().catch(() => {});
    auth.dispose();
    cognitoAuthInstance = null;
  }

  clearStoredSession();

  if (method === "hosted_ui" && isHostedUiEnabled() && isBrowser()) {
    const params = new URLSearchParams({
      client_id: COGNITO_CLIENT_ID,
      logout_uri: getRedirectUri(),
    });
    window.location.assign(`${COGNITO_DOMAIN}/logout?${params.toString()}`);
  }
}
