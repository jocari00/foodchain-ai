// Watchlist login with Cognito (#100, course session 04): OAuth2 authorization-code flow with PKCE, done on the server.
// The ID token (a JWT) lives in an httpOnly cookie the browser can't read; the API validates it on every watchlist call.
import "server-only";
import { createHash, randomBytes } from "node:crypto";
import { cookies } from "next/headers";
import { API_URL } from "./api";

export const TOKEN_COOKIE = "fc_id";
const FLOW_COOKIE = "fc_login"; // state + PKCE verifier + where to return, for the few minutes of the login

/** Only a path on this site: "/es/products/1" yes; "//evil.com", "/\\evil.com" or "https://…" become "/".
 * Blocks open redirects through ?returnTo= and the watch form's `back` field. */
export function safePath(path: string | null | undefined): string {
  return typeof path === "string" && /^\/(?![\/\\])/.test(path) ? path : "/";
}

export type AuthConfig = { enabled: boolean; domain?: string; clientId?: string; region?: string };

export async function authConfig(): Promise<AuthConfig> {
  try {
    const response = await fetch(`${API_URL}/auth/config`, { cache: "no-store" });
    return response.ok ? response.json() : { enabled: false };
  } catch {
    return { enabled: false };
  }
}

/** The site's own origin as the browser sees it (Lambda function URL, or localhost). */
export function origin(request: Request): string {
  const url = new URL(request.url);
  const host = request.headers.get("x-forwarded-host") ?? url.host;
  const proto = request.headers.get("x-forwarded-proto") ?? url.protocol.replace(":", "");
  return `${proto}://${host}`;
}

const base64url = (b: Buffer) => b.toString("base64").replaceAll("+", "-").replaceAll("/", "_").replace(/=+$/, "");

/** Start a login: remember state + verifier, return the hosted-login URL. */
export async function startLogin(config: AuthConfig, redirectUri: string, returnTo: string): Promise<string> {
  const state = base64url(randomBytes(16));
  const verifier = base64url(randomBytes(32));
  const challenge = base64url(createHash("sha256").update(verifier).digest());
  (await cookies()).set(FLOW_COOKIE, JSON.stringify({ state, verifier, returnTo: safePath(returnTo) }), {
    httpOnly: true, secure: redirectUri.startsWith("https"), sameSite: "lax", path: "/", maxAge: 600,
  });
  const params = new URLSearchParams({
    response_type: "code", client_id: config.clientId!, redirect_uri: redirectUri, scope: "openid email",
    state, code_challenge: challenge, code_challenge_method: "S256",
  });
  return `${config.domain}/oauth2/authorize?${params}`;
}

/** Finish a login: check state, swap the code for tokens, keep the ID token. Returns where to go next. */
export async function finishLogin(config: AuthConfig, redirectUri: string, code: string, state: string): Promise<string> {
  const jar = await cookies();
  const flow = JSON.parse(jar.get(FLOW_COOKIE)?.value ?? "{}") as { state?: string; verifier?: string; returnTo?: string };
  jar.delete(FLOW_COOKIE);
  if (!flow.state || flow.state !== state || !flow.verifier) throw new Error("The login expired or did not match. Try again.");
  const response = await fetch(`${config.domain}/oauth2/token`, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({
      grant_type: "authorization_code", client_id: config.clientId!, code, redirect_uri: redirectUri,
      code_verifier: flow.verifier,
    }),
    cache: "no-store",
  });
  if (!response.ok) throw new Error(`Cognito did not accept the login (HTTP ${response.status}).`);
  const tokens: { id_token: string; expires_in: number } = await response.json();
  jar.set(TOKEN_COOKIE, tokens.id_token, {
    httpOnly: true, secure: redirectUri.startsWith("https"), sameSite: "lax", path: "/", maxAge: tokens.expires_in,
  });
  return safePath(flow.returnTo);
}

/** The logged-in user's e-mail, read from the ID token for display only (the API verifies the token). */
export async function currentUser(): Promise<{ email: string; token: string } | null> {
  const token = (await cookies()).get(TOKEN_COOKIE)?.value;
  if (!token) return null;
  try {
    const claims = JSON.parse(Buffer.from(token.split(".")[1], "base64url").toString("utf8"));
    if (typeof claims.exp === "number" && claims.exp * 1000 < Date.now()) return null;
    return typeof claims.email === "string" ? { email: claims.email, token } : null;
  } catch {
    return null;
  }
}
