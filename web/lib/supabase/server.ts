import { createServerClient } from "@supabase/ssr";
import { cookies } from "next/headers";

/**
 * Supabase on the server.
 *
 * ⚠️ Next.js 16: `cookies()` is a Promise. Synchronous access was removed, so
 * this helper is async and every caller must await it.
 *
 * Uses getAll/setAll — the single-cookie get/set/remove form is deprecated in
 * @supabase/ssr and loses chunked sessions, which is how a long JWT is stored.
 */
export async function createClient() {
  const store = await cookies();

  return createServerClient(
    process.env.NEXT_PUBLIC_SUPABASE_URL!,
    process.env.NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY!,
    {
      cookies: {
        getAll() {
          return store.getAll();
        },
        setAll(list) {
          try {
            for (const { name, value, options } of list) {
              store.set(name, value, options);
            }
          } catch {
            // Called from a Server Component, where cookies are read-only.
            // Harmless: `proxy.ts` refreshes the session on every request, so
            // the write that matters has already happened there.
          }
        },
      },
    },
  );
}

/** The signed-in user, or null. Never throws. */
export async function currentUser() {
  const supabase = await createClient();
  const {
    data: { user },
  } = await supabase.auth.getUser();
  return user;
}
