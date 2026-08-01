import { NextResponse } from "next/server";

import { api, ApiError } from "@/lib/api";
import { serviceHeaders } from "@/lib/session";
import { currentUser } from "@/lib/supabase/server";

/**
 * Step 1 — connecting a till.
 *
 * ⚠️ THE IDENTITY IS ADDED HERE, NEVER TAKEN FROM THE BODY. The browser says
 * which provider and (for Square) supplies a token; it does NOT get to say
 * which kitchen it is. That comes from the verified session, so a signed-in
 * person can only ever set up their own.
 */
export async function POST(request: Request) {
  const user = await currentUser();
  if (!user) {
    return NextResponse.json({ detail: "not signed in" }, { status: 401 });
  }

  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ detail: "body is not JSON" }, { status: 400 });
  }

  try {
    return NextResponse.json(
      await api("/onboarding/pos", {
        method: "POST",
        body,
        headers: serviceHeaders(user.id),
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
