import { API_URL } from "@/lib/api";

// The chat page posts here; we forward to the FastAPI agent so API_URL never reaches the browser.
// Errors come back as {detail} with the API's status (502 = the language model is unavailable).
export async function POST(request: Request) {
  const body = await request.text();
  try {
    const response = await fetch(`${API_URL}/agent/chat`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body,
      cache: "no-store",
    });
    return new Response(await response.text(), {
      status: response.status,
      headers: { "Content-Type": "application/json" },
    });
  } catch (error) {
    return Response.json({ detail: `Could not reach the API (${String(error)})` }, { status: 502 });
  }
}
