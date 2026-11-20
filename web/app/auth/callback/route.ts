import { NextResponse } from "next/server";
import { authConfig, finishLogin, origin } from "@/lib/auth";

// GET /auth/callback?code=…&state=… (Cognito sends the browser here after login) → back to the page the user was on.
export async function GET(request: Request) {
  const params = new URL(request.url).searchParams;
  const site = origin(request);
  const config = await authConfig();
  const code = params.get("code");
  const state = params.get("state");
  if (!config.enabled || !code || !state) return NextResponse.redirect(new URL("/", site));
  try {
    const next = await finishLogin(config, `${site}/auth/callback`, code, state);
    return NextResponse.redirect(new URL(next, site));
  } catch (error) {
    return new NextResponse(String(error instanceof Error ? error.message : error), { status: 400 });
  }
}
