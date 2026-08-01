import { NextResponse } from "next/server";
import { api, ApiError } from "@/lib/api";

/**
 * Route handler for judge mode.
 *
 * The browser posts here; THIS runs on the server and adds the API key. That
 * is the whole point of the move to Next.js — the old HTML fetched every
 * kitchen's key from /demo/keys and held them in the browser.
 */
export async function POST(request: Request) {
  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ detail: "body is not JSON" }, { status: 400 });
  }

  try {
    return NextResponse.json(await api("/judge/shortage", { method: "POST", body }));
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
