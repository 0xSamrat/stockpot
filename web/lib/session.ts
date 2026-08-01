/**
 * Who is signed in, which kitchen is theirs, and have they set it up yet.
 *
 * ⚠️ SERVER SIDE ONLY. `STOCKPOT_SERVICE_KEY` lets its holder act as any
 * account, so it must never be `NEXT_PUBLIC_` and never reach a browser.
 *
 * How the trust works:
 *
 *   browser ──session cookie──▶ this server ──service key + user id──▶ FastAPI
 *
 * `currentUser()` calls Supabase's `getUser()`, which VERIFIES the session
 * rather than trusting the cookie. Only after that do we tell the API which
 * account a request belongs to.
 *
 * Two layers guard a page, on purpose:
 *
 *   proxy.ts       coarse — is anybody signed in at all
 *   requireKitchen  precise — do they have a kitchen, and is it set up
 *
 * The precise check is NOT in the proxy because the proxy runs on every
 * single request and this needs a call to the API.
 */

import { redirect } from "next/navigation";

import { api, ApiError, type OnboardingState } from "@/lib/api";
import { currentUser } from "@/lib/supabase/server";

export type Kitchen = {
  restaurant_id: string;
  name: string;
  created: boolean;
  shadow_mode: boolean;
};

/** Headers that tell the API which signed-in account this is. */
export function serviceHeaders(userId: string): Record<string, string> {
  return {
    "X-Service-Key": process.env.STOCKPOT_SERVICE_KEY ?? "",
    "X-Auth-User": userId,
  };
}

/**
 * The kitchen for this account, creating it on first use.
 *
 * Idempotent at both ends: `POST /kitchens` returns the existing kitchen
 * rather than a second one, so calling this on every page load is safe.
 */
export async function claimKitchen(userId: string, name: string): Promise<Kitchen> {
  return api<Kitchen>("/kitchens", {
    method: "POST",
    body: { name },
    headers: serviceHeaders(userId),
  });
}

/**
 * Gate a page. Returns the signed-in user's kitchen and its setup state, or
 * redirects — to `/login` if signed out, to `/onboarding` if the kitchen has
 * not passed step 1.
 *
 * `allowUnfinished` is for the onboarding pages themselves, which obviously
 * must be reachable BEFORE setup is done, or the gate would be a locked door
 * with the key inside.
 */
export async function requireKitchen(options: { allowUnfinished?: boolean } = {}) {
  const user = await currentUser();
  if (!user) redirect("/login");

  // A kitchen named after the account until they rename it. Better than
  // asking for a name on a screen nobody has any context for yet.
  const fallbackName = user.email?.split("@")[0] ?? "My Kitchen";
  const kitchen = await claimKitchen(user.id, `${fallbackName}'s Kitchen`);

  let state: OnboardingState;
  try {
    state = await api<OnboardingState>("/onboarding/state", {
      headers: serviceHeaders(user.id),
    });
  } catch (error) {
    // If the API is unreachable, send them to onboarding rather than showing
    // a page full of blanks that looks like their kitchen is empty.
    if (error instanceof ApiError && !options.allowUnfinished) redirect("/onboarding");
    throw error;
  }

  const gate = state.steps.find((s) => s.gate);
  const passed = gate?.done ?? false;

  if (!passed && !options.allowUnfinished) redirect("/onboarding");

  return { user, kitchen, state, passed };
}
