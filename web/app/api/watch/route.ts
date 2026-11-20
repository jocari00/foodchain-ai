import { NextResponse } from "next/server";
import { API_URL } from "@/lib/api";
import { currentUser, origin } from "@/lib/auth";

// POST /api/watch (a plain form on the product page): add or remove a watch on a commodity for the logged-in user.
// The ID token goes to the API as a Bearer token; the API checks it and uses its e-mail as the subscriber (#100).
export async function POST(request: Request) {
  const form = await request.formData();
  const back = String(form.get("back") ?? "/");
  const site = origin(request);
  const user = await currentUser();
  if (!user) return NextResponse.redirect(new URL(`/auth/login?returnTo=${encodeURIComponent(back)}`, site), 303);
  const commodity = String(form.get("commodity") ?? "");
  const remove = form.get("action") === "remove";
  const response = await fetch(
    remove ? `${API_URL}/watchlist/${encodeURIComponent(commodity)}` : `${API_URL}/watchlist`,
    {
      method: remove ? "DELETE" : "POST",
      headers: { Authorization: `Bearer ${user.token}`, "Content-Type": "application/json" },
      body: remove ? undefined : JSON.stringify({ commodity, threshold_pct: Number(form.get("threshold") ?? 10) }),
      cache: "no-store",
    },
  );
  const result = response.ok ? (remove ? "removed" : "added") : "error";
  const target = new URL(back.startsWith("/") ? back : "/", site);
  target.searchParams.set("watch", result);
  return NextResponse.redirect(target, 303);
}
