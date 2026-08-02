import { NextResponse } from "next/server";

import { api, ApiError } from "@/lib/api";
import { currentUser } from "@/lib/supabase/server";

/**
 * The operator's side: who is owed money, and recording that a transfer went.
 *
 * ⚠️ THIS HANDLER EXISTS SO THE SERVICE KEY NEVER REACHES A BROWSER. It is
 * added on the server, exactly like `serviceHeaders` does for a kitchen's own
 * requests — but WITHOUT `X-Auth-User`, because these routes act as the
 * platform rather than as any one kitchen.
 *
 * ⚠️ WHY A KITCHEN CANNOT REACH THESE. The whole control on a manual rail is
 * that the person who receives the money is not the person who says it was
 * sent. The API enforces it by demanding the service key; this handler is the
 * only thing that holds it, and it is deliberately a separate file from the
 * kitchen-facing one so the two lists can never be merged by accident.
 *
 * ⚠️ AND IT IS STILL BEHIND THE LOGIN. `proxy.ts` refuses anyone signed out.
 * For the 48-hour build every signed-in person can open the console, which is
 * honest for a single-operator demo and written down in docs/05-RISKS.md
 * rather than left to be discovered.
 */
const GETTABLE: Record<string, string> = {
  due: "/admin/payouts/due",
};

/** `<payout id>/mark-paid` and `<payout id>/mark-failed`. */
const POSTABLE = new Set(["mark-paid", "mark-failed"]);

function operatorHeaders(): Record<string, string> {
  return { "X-Service-Key": process.env.STOCKPOT_SERVICE_KEY ?? "" };
}

async function forward(
  target: string,
  init: { method?: string; body?: unknown } = {},
) {
  const user = await currentUser();
  if (!user) {
    return NextResponse.json({ detail: "not signed in" }, { status: 401 });
  }

  try {
    return NextResponse.json(
      await api(target, { ...init, headers: operatorHeaders() }),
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
  const target = GETTABLE[path.join("/")];
  if (!target) {
    return NextResponse.json({ detail: "not found" }, { status: 404 });
  }
  return forward(target);
}

export async function POST(
  request: Request,
  { params }: { params: Promise<{ path: string[] }> },
) {
  const { path } = await params;
  const [payoutId, action] = path;

  // A uuid and a known action, or nothing. Never an arbitrary forwarded path —
  // this handler carries the key that can act as the platform.
  const looksLikeId =
    /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(
      payoutId ?? "",
    );
  if (!looksLikeId || !POSTABLE.has(action ?? "")) {
    return NextResponse.json({ detail: "not found" }, { status: 404 });
  }

  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ detail: "body is not JSON" }, { status: 400 });
  }

  return forward(`/admin/payouts/${payoutId}/${action}`, {
    method: "POST",
    body,
  });
}
