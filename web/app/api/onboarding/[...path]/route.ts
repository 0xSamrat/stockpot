import { NextResponse } from "next/server";

import { api, ApiError } from "@/lib/api";
import { serviceHeaders } from "@/lib/session";
import { currentUser } from "@/lib/supabase/server";

/**
 * Every setup action the browser can take, forwarded to the API as the
 * signed-in person's own kitchen.
 *
 * ⚠️ THE IDENTITY IS ADDED HERE, NEVER TAKEN FROM THE BODY. The browser says
 * what it wants done; it does NOT get to say which kitchen it is. That comes
 * from the verified session, so a signed-in person can only ever set up their
 * own.
 *
 * ⚠️ AND THE PATH IS ON A LIST. A catch-all that forwarded anything would be
 * an open door with the service key in it — that key can act as any account.
 * Only these five, and only POST.
 */
const ALLOWED: Record<string, string> = {
  pos: "/onboarding/pos",
  "link-code": "/onboarding/link-code",
  "shadow-mode": "/onboarding/shadow-mode",
  "spending-limit": "/onboarding/spending-limit",
  "payment-email": "/onboarding/payment-email",
  mandate: "/onboarding/mandate",
  sync: "/onboarding/sync",
  // Not under /onboarding on the API side — it is the real stock endpoint,
  // reached during setup.
  "stock-count": "/stock/count",
  // Nor is this: renaming is its own explicit act on the kitchen itself, kept
  // off POST /kitchens so a stale tab reloading cannot revert it.
  rename: "/kitchens/rename",
  location: "/kitchens/location",
  nearby: "/kitchens/nearby",
  "demo-area": "/kitchens/demo-area",
  "suggested-stock": "/stock/suggested",
};

/**
 * Reads have their OWN list, deliberately.
 *
 * Sharing one list would make every write target reachable by GET as well.
 * Most would simply 405 at the API, but a whitelist whose entries mean
 * different things depending on the verb is one refactor away from being
 * wrong, and this one carries the service key.
 */
const ALLOWED_GET: Record<string, string> = {
  "mandate-status": "/onboarding/mandate",
  location: "/kitchens/location",
  nearby: "/kitchens/nearby",
  "demo-area": "/kitchens/demo-area",
  "suggested-stock": "/stock/suggested",
};

export async function POST(
  request: Request,
  // ⚠️ Next.js 16: params is a Promise. Synchronous access was removed.
  { params }: { params: Promise<{ path: string[] }> },
) {
  const { path } = await params;
  const target = ALLOWED[path.join("/")];
  if (!target) {
    // 404, not 403 — no reason to confirm which paths exist.
    return NextResponse.json({ detail: "not found" }, { status: 404 });
  }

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
      await api(target, {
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

export async function GET(
  _request: Request,
  { params }: { params: Promise<{ path: string[] }> },
) {
  const { path } = await params;
  const target = ALLOWED_GET[path.join("/")];
  if (!target) {
    return NextResponse.json({ detail: "not found" }, { status: 404 });
  }

  const user = await currentUser();
  if (!user) {
    return NextResponse.json({ detail: "not signed in" }, { status: 401 });
  }

  try {
    return NextResponse.json(
      await api(target, { headers: serviceHeaders(user.id) }),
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
