import { cookies } from "next/headers";
import { NextResponse } from "next/server";
import { authConfig, origin, TOKEN_COOKIE } from "@/lib/auth";

// GET /auth/logout → forget the token here and in Cognito's hosted session, then back to the home page.
export async function GET(request: Request) {
  (await cookies()).delete(TOKEN_COOKIE);
  const site = origin(request);
  const config = await authConfig();
  if (!config.enabled) return NextResponse.redirect(new URL("/", site));
  const params = new URLSearchParams({ client_id: config.clientId!, logout_uri: `${site}/` });
  return NextResponse.redirect(`${config.domain}/logout?${params}`);
}
