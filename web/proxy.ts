import { createServerClient } from "@supabase/ssr";
import { NextResponse, type NextRequest } from "next/server";

/**
 * ⚠️ THIS FILE IS `proxy.ts`, NOT `middleware.ts`.
 *
 * Next.js 16 renamed the convention. The `middleware` filename and the
 * `middleware` named export are both deprecated, and the runtime here is
 * always `nodejs` — `edge` is not supported in `proxy` and cannot be
 * configured.
 *
 * What it does: refreshes the Supabase session on every request. Server
 * Components cannot write cookies, so without this a session would expire and
 * never renew, and the user would be silently logged out mid-flow.
 */

// Pages anyone may see, and NOTHING else.
//
// The landing page, so there is something to arrive at. Login and the auth
// callback, or nobody could sign in. And judge mode, which exists for a
// stranger with no account — that is the entire point of it.
//
// ⚠️ /market USED TO BE HERE. It showed whichever kitchen the one shared API
// key belonged to, which is exactly the problem `auth_user_id` fixes: a
// visitor was looking at somebody else's stock and money. It is now behind
// the login, where each person sees their own.
const PUBLIC = [
  "/",
  "/login",
  "/auth",
  "/judge",
  // ⚠️ THE RULES MUST BE READABLE WITHOUT AN ACCOUNT. A page explaining how
  // the market treats your money, hidden behind a login, is worth nothing —
  // and it is linked from the footer of every page including this one, so
  // bouncing it to /login made the footer lie. Caught by a screenshot.
  "/rules",
  // ⚠️ THE JUDGE PAGE AND ITS ROUTE HANDLER MUST MATCH.
  //
  // Making the page public but its API private meant the fetch got redirected
  // to /login, res.json() threw on the redirect body, and the visitor saw
  // "Could not reach the market. Is the API running?" while both servers were
  // perfectly healthy.
  //
  // This route creates a SHORTAGE listing and reads back agent decisions. It
  // spends nothing and reveals nothing about any kitchen's credentials.
  "/api/judge",
];

export async function proxy(request: NextRequest) {
  let response = NextResponse.next({ request });

  const supabase = createServerClient(
    process.env.NEXT_PUBLIC_SUPABASE_URL!,
    process.env.NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY!,
    {
      cookies: {
        getAll() {
          return request.cookies.getAll();
        },
        setAll(list) {
          for (const { name, value } of list) {
            request.cookies.set(name, value);
          }
          response = NextResponse.next({ request });
          for (const { name, value, options } of list) {
            response.cookies.set(name, value, options);
          }
        },
      },
    },
  );

  // getUser(), not getSession(). getSession() trusts the cookie as-is;
  // getUser() verifies it with Supabase, so a forged cookie does not pass.
  const {
    data: { user },
  } = await supabase.auth.getUser();

  const { pathname } = request.nextUrl;
  const isPublic = PUBLIC.some(
    (p) => pathname === p || pathname.startsWith(`${p}/`),
  );

  if (!user && !isPublic) {
    const login = request.nextUrl.clone();
    login.pathname = "/login";
    // Come back where they were trying to go.
    login.searchParams.set("next", pathname);
    return NextResponse.redirect(login);
  }

  return response;
}

export const config = {
  matcher: [
    /*
      Everything except static assets and images.

      Route handlers under /api are covered too — they act with a kitchen's
      API key and must not be callable by a signed-out browser. The ONE
      exception is /api/judge, listed in PUBLIC above: judge mode is for
      strangers by design. /api/fulfilment stays protected — it drives the
      handover and the charge.

      This is the COARSE check: signed in, or not. Whether a kitchen has
      finished setting up is decided by requireKitchen() in lib/session.ts,
      which needs a call to the API and so does not belong on a code path
      that runs for every single request.
    */
    "/((?!_next/static|_next/image|favicon.ico|.*\\.(?:svg|png|jpg|jpeg|gif|webp)$).*)",
  ],
};
