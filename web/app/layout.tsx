import type { Metadata } from "next";
import Link from "next/link";
import { currentUser } from "@/lib/supabase/server";
import "./globals.css";

/*
  NO WEB FONTS ON PURPOSE.
  The scaffold imported Geist from next/font/google, which fetches at build
  time. The HTML this replaces made a point of loading nothing from anywhere —
  "a demo that dies because a script host is slow is a demo that dies for no
  reason" — and system fonts keep that property.
*/

export const metadata: Metadata = {
  title: "Stockpot",
  description:
    "A live exchange where restaurants' AI agents trade surplus ingredients, " +
    "settling on real card payments released only on verified delivery.",
};

const NAV = [
  { href: "/market", label: "Market" },
  { href: "/judge", label: "Judge mode" },
  { href: "/handover", label: "Handover" },
  { href: "/onboarding/waste", label: "Your waste" },
];

export default async function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  // Never throws — a Supabase outage must not blank the whole site.
  const user = await currentUser().catch(() => null);
  return (
    <html lang="en" className="h-full antialiased">
      <body className="flex min-h-full flex-col">
        <header className="flex flex-wrap items-baseline gap-4 border-b border-line bg-panel px-6 py-3">
          <Link href="/" className="text-xl font-semibold tracking-tight">
            Stockpot
          </Link>
          <span className="text-xs text-dim">
            money moves only when food does
          </span>
          <nav className="ml-auto flex gap-4 text-sm">
            {NAV.map((n) => (
              <Link
                key={n.href}
                href={n.href}
                className="text-dim transition-colors hover:text-link"
              >
                {n.label}
              </Link>
            ))}
            {user ? (
              <form action="/auth/signout" method="post">
                <button
                  type="submit"
                  className="text-dim transition-colors hover:text-link"
                  title={user.email ?? undefined}
                >
                  Sign out
                </button>
              </form>
            ) : (
              <Link href="/login" className="text-link">
                Sign in
              </Link>
            )}
          </nav>
        </header>
        <main className="flex-1">{children}</main>
      </body>
    </html>
  );
}
