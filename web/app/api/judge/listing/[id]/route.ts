import { NextResponse } from "next/server";
import { api, ApiError } from "@/lib/api";
import { serviceHeaders } from "@/lib/session";
import { currentUser } from "@/lib/supabase/server";

/**
 * One auction's state, for the "what happens next" card on /judge.
 *
 * The browser polls this until the auction closes, so the person who asked
 * finds out who won without refreshing or guessing. Before this existed the
 * page showed the bids landing and then simply stopped, with nothing to say
 * that the auction was still open, that it would close in half a minute, or
 * that a delivery was waiting for them afterwards.
 *
 * Signed in, it asks as that account, matching the POST next door — the
 * auction belongs to whoever asked for it. Signed out it falls back to the
 * shared key, because judge mode has to work for a stranger.
 */
export async function GET(
  _request: Request,
  ctx: { params: Promise<{ id: string }> },
) {
  // ⚠️ Next.js 16: params is a Promise. Synchronous access was removed.
  const { id } = await ctx.params;
  const user = await currentUser();
  try {
    const data = await api(`/judge/listing/${id}`, {
      ...(user ? { headers: serviceHeaders(user.id) } : {}),
    });
    return NextResponse.json(data);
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
