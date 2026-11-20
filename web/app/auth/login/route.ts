import { NextResponse } from "next/server";
import { authConfig, origin, startLogin } from "@/lib/auth";

// GET /auth/login?returnTo=/es/products/123 → Cognito's hosted login page (sign up or sign in).
export async function GET(request: Request) {
  const config = await authConfig();
  const site = origin(request);
  const returnTo = new URL(request.url).searchParams.get("returnTo") ?? "/";
  if (!config.enabled) return NextResponse.redirect(new URL(returnTo.startsWith("/") ? returnTo : "/", site));
  return NextResponse.redirect(await startLogin(config, `${site}/auth/callback`, returnTo));
}
