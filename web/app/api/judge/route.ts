import { NextResponse } from "next/server";
import { api, ApiError } from "@/lib/api";
import { serviceHeaders } from "@/lib/session";
import { currentUser } from "@/lib/supabase/server";

/**
 * Route handler for judge mode.
 *
 * The browser posts here; THIS runs on the server and adds the API key. That
 * is the whole point of the move to Next.js — the old HTML fetched every
 * kitchen's key from /demo/keys and held them in the browser.
 *
 * ⚠️ IT SAYS WHO IS ASKING, WHEN SOMEBODY IS. Without that the API cannot
 * tell an owner from a stranger, so it posted every request as Judge's Café —
 * and a signed-in owner's own auction never reached their deliveries page.
 * Signed out, no headers go up and judge mode works exactly as before.
 */
export async function POST(request: Request) {
  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ detail: "body is not JSON" }, { status: 400 });
  }

  try {
    const user = await currentUser();
    return NextResponse.json(
      await api("/judge/shortage", {
        method: "POST",
        body,
        ...(user ? { headers: serviceHeaders(user.id) } : {}),
      }),
    );
  } catch (err) {
    if (err instanceof ApiError) {
      return NextResponse.json(
        { detail: err.detail ?? err.message },
        { status: err.status || 502 },
      );
    }
    return NextResponse.json({ detail: "unexpected error" }, { status: 500 });
  }
}
