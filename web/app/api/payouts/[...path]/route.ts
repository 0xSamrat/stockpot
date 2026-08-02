import { NextResponse } from "next/server";

import { api, ApiError } from "@/lib/api";
import { serviceHeaders } from "@/lib/session";
import { currentUser } from "@/lib/supabase/server";

/**
 * Everything the browser can do about a kitchen's money, forwarded to the API
 * as the signed-in person's own kitchen.
 *
 * ⚠️ THE IDENTITY IS ADDED HERE, NEVER TAKEN FROM THE BODY. Same rule as the
 * onboarding handler: the browser says what it wants done, not which kitchen
 * it is. That comes from the verified session.
 *
 * ⚠️ SEPARATE LISTS PER VERB, and the admin paths are on NEITHER. A kitchen
 * must never be able to mark its own payout paid — that is the one control on
 * a rail where a human makes the transfer. The operator console has its own
 * handler with its own reason for existing.
 */
const GETTABLE: Record<string, string> = {
  balance: "/payouts/balance",
  account: "/payouts/account",
  statement: "/payouts/statement",
  list: "/payouts",
};

const POSTABLE: Record<string, string> = {
  "cash-out": "/payouts/cash-out",
};

const PUTTABLE: Record<string, string> = {
  account: "/payouts/account",
};

async function forward(
  target: string | undefined,
  init: { method?: string; body?: unknown } = {},
) {
  if (!target) {
    // 404, not 403 — no reason to confirm which paths exist.
    return NextResponse.json({ detail: "not found" }, { status: 404 });
  }

  const user = await currentUser();
  if (!user) {
    return NextResponse.json({ detail: "not signed in" }, { status: 401 });
  }

  try {
    return NextResponse.json(
      await api(target, { ...init, headers: serviceHeaders(user.id) }),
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
  // ⚠️ Next.js 16: params is a Promise. Synchronous access was removed.
  { params }: { params: Promise<{ path: string[] }> },
) {
  const { path } = await params;
  return forward(GETTABLE[path.join("/")]);
}

export async function POST(
  request: Request,
  { params }: { params: Promise<{ path: string[] }> },
) {
  const { path } = await params;
  const target = POSTABLE[path.join("/")];
  // Cash-out takes no body, so a missing one is not an error.
  const body = await request.json().catch(() => ({}));
  return forward(target, { method: "POST", body });
}

export async function PUT(
  request: Request,
  { params }: { params: Promise<{ path: string[] }> },
) {
  const { path } = await params;
  const target = PUTTABLE[path.join("/")];

  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ detail: "body is not JSON" }, { status: 400 });
  }
  return forward(target, { method: "PUT", body });
}
