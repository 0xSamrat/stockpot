import { NextResponse } from "next/server";
import { api, ApiError } from "@/lib/api";
import { serviceHeaders } from "@/lib/session";
import { currentUser } from "@/lib/supabase/server";

/**
 * Proxy for the fulfilment endpoints.
 *
 * ⚠️ THE ROLE IS THE WHOLE MECHANISM, so the acting kitchen's key must be
 * chosen per request — the buyer reveals the code, the SELLER types it back.
 * The browser names which party it is acting as; the server looks up that
 * kitchen's key and never hands it over.
 *
 * In demo mode the keys come from the API's own /demo/keys, which exists so
 * one browser can play both sides. With Supabase auth this becomes "the key
 * of the kitchen you are logged in as", and acting as the counterparty stops
 * being possible at all.
 */

type DemoKeys = { keys: Record<string, string> };

/**
 * Who this request acts as.
 *
 * ⚠️ FALLING BACK TO THE DEMO KEY ACTS AS THE WRONG KITCHEN.
 *
 * The old fallback was `STOCKPOT_API_KEY` for any party it did not recognise,
 * which is fine while every trade on the screen belongs to the sample cafés
 * and useless the moment one is yours: your own kitchen is not in /demo/keys,
 * so every button would have acted as the demo kitchen and come back 403 "you
 * are not part of this trade". Anything not a known demo café is now assumed
 * to be the signed-in account, and proved as that account.
 */
async function actAs(
  party: string | null,
): Promise<{ apiKey?: string; headers?: Record<string, string> }> {
  if (party) {
    try {
      const { keys } = await api<DemoKeys>("/demo/keys");
      if (keys[party]) return { apiKey: keys[party] };
    } catch {
      // /demo/keys is off outside a demo. Fall through to the real account.
    }
  }
  const user = await currentUser();
  if (user) return { headers: serviceHeaders(user.id) };
  return { apiKey: process.env.STOCKPOT_API_KEY };
}

async function forward(
  request: Request,
  path: string[],
  method: "GET" | "POST",
) {
  const url = new URL(request.url);
  const who = await actAs(url.searchParams.get("as"));
  let body: unknown;
  if (method === "POST") {
    const text = await request.text();
    body = text ? JSON.parse(text) : undefined;
  }
  try {
    const data = await api(`/fulfilment/${path.join("/")}`, {
      method,
      body,
      ...who,
    });
    return NextResponse.json(data);
  } catch (err) {
    if (err instanceof ApiError) {
      // A 403 here is not a bug — it is the product working. The page shows
      // it deliberately.
      return NextResponse.json(
        { detail: err.detail ?? err.message },
        { status: err.status || 502 },
      );
    }
    return NextResponse.json({ detail: "unexpected error" }, { status: 500 });
  }
}

export async function GET(
  request: Request,
  ctx: { params: Promise<{ path: string[] }> },
) {
  // ⚠️ Next.js 16: params is a Promise. Synchronous access was removed.
  const { path } = await ctx.params;
  return forward(request, path, "GET");
}

export async function POST(
  request: Request,
  ctx: { params: Promise<{ path: string[] }> },
) {
  const { path } = await ctx.params;
  return forward(request, path, "POST");
}
