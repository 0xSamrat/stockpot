"use client";

import { createBrowserClient } from "@supabase/ssr";

/**
 * Supabase in the browser.
 *
 * Both values are public by design. The publishable key can only do what Row
 * Level Security allows, which is why it is safe to ship.
 *
 * ⚠️ The service_role key must NEVER appear in this file or any NEXT_PUBLIC_
 * variable. It bypasses every policy.
 */
export function createClient() {
  return createBrowserClient(
    process.env.NEXT_PUBLIC_SUPABASE_URL!,
    process.env.NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY!,
  );
}
