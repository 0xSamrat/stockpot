"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";

import ThemeToggle from "./ThemeToggle";
import { ArrowRight, Close, Mark, Menu } from "./icons";

/*
  The header, on every page.

  ⚠️ THE LINKS CHANGE WITH WHO IS LOOKING. A signed-out visitor gets the two
  things they can actually do — try it, or sign in. Everything else behind the
  login would only send them to a login screen, which is a dead end dressed up
  as a menu.

  Below 768px the links collapse into a sheet. It closes on navigation,
  because a menu still covering the page you just asked for is a bug.
*/

/*
  ⚠️ NAMED FOR A KITCHEN OWNER, NOT FOR A HACKATHON.

  These read "Setup, Market, Handover, Earnings, Judge mode" until 2 Aug.
  "Handover" is warehouse jargon. "Judge mode" is meaningless to anybody who
  is not judging a competition — it is the single most useful screen in the
  product and its name told a restaurant owner nothing.

  The URLs are deliberately unchanged: /judge is on the public allow-list in
  proxy.ts, scripts/check.sh probes it, and docs/04-DEMO.md walks through it.
  Renaming a label is free; renaming a route breaks four other things.

  ⚠️ /judge IS IN THE SIGNED-IN NAV ONLY. See the note on PUBLIC_LINKS below.
*/
const APP_LINKS = [
  { href: "/onboarding", label: "Your kitchen" },
  { href: "/market", label: "Live market" },
  { href: "/handover", label: "Deliveries" },
  { href: "/earnings", label: "Earnings" },
  { href: "/judge", label: "Ask the market" },
];

/* ⚠️ SIGNED OUT, THE HEADER CARRIES NO LINKS — just the mark and a way in.
   "Ask the market" is a tool for somebody who already has a kitchen; putting
   it in front of a stranger sends them into the product before they have any
   reason to be there. Signed in it is the fifth nav item, because by then it
   is the fastest way to buy something you have run out of. The footer links
   it either way, so a visitor who wants it can still find it. */
const PUBLIC_LINKS: { href: string; label: string }[] = [];

export default function SiteNav({
  signedIn,
  email,
}: {
  signedIn: boolean;
  email?: string | null;
}) {
  const pathname = usePathname();
  const [open, setOpen] = useState(false);
  const links = signedIn ? APP_LINKS : PUBLIC_LINKS;

  // Close on navigation. Adjusted during render rather than in an effect —
  // same result, one render earlier, and no setState-in-effect lint error.
  const [lastPath, setLastPath] = useState(pathname);
  if (pathname !== lastPath) {
    setLastPath(pathname);
    setOpen(false);
  }

  // Stop the page scrolling behind an open sheet.
  useEffect(() => {
    document.body.style.overflow = open ? "hidden" : "";
    return () => {
      document.body.style.overflow = "";
    };
  }, [open]);

  const active = (href: string) =>
    href === "/" ? pathname === "/" : pathname.startsWith(href);

  return (
    // The gradient is the scrim: content scrolling past fades out behind the
    // floating pill instead of colliding with it raw.
    <header className="sticky top-0 z-50 bg-gradient-to-b from-(--c-bg) from-55% to-transparent pt-3 pb-3">
      <div className="wrap">
        <nav className="surface flex items-center gap-2 rounded-full py-2 pr-2 pl-3 sm:pl-4">
          <Link
            href="/"
            className="flex items-center gap-2 pr-1 text-[1.0625rem] font-bold tracking-tight"
          >
            <Mark className="h-7 w-7" />
            Stockpot
          </Link>

          <div className="mx-auto hidden items-center gap-1 md:flex">
            {links.map((l) => (
              <Link
                key={l.href}
                href={l.href}
                className={`rounded-full px-3.5 py-1.5 text-sm font-medium transition-colors ${
                  active(l.href)
                    ? "bg-accent/10 text-accent"
                    : "text-dim hover:text-ink"
                }`}
              >
                {l.label}
              </Link>
            ))}
          </div>

          <div className="ml-auto flex items-center gap-2 md:ml-0">
            <ThemeToggle />

            {signedIn ? (
              <form action="/auth/signout" method="post" className="hidden md:block">
                <button
                  type="submit"
                  className="btn btn-quiet btn-sm"
                  title={email ?? undefined}
                >
                  Sign out
                </button>
              </form>
            ) : (
              <div className="hidden items-center gap-2 md:flex">
                <Link href="/login" className="btn btn-quiet btn-sm">
                  Sign in
                </Link>
                <Link href="/login?next=%2Fonboarding" className="btn btn-accent btn-sm">
                  Get started
                  <ArrowRight className="h-3.5 w-3.5" />
                </Link>
              </div>
            )}

            <button
              type="button"
              onClick={() => setOpen((v) => !v)}
              aria-expanded={open}
              aria-label={open ? "Close menu" : "Open menu"}
              className="inline-flex h-9 w-9 items-center justify-center rounded-full border border-line bg-solid text-dim md:hidden"
            >
              {open ? <Close /> : <Menu />}
            </button>
          </div>
        </nav>

        {open && (
          <div className="surface rise mt-2 overflow-hidden rounded-3xl p-2 md:hidden">
            {links.map((l) => (
              <Link
                key={l.href}
                href={l.href}
                className={`flex items-center justify-between rounded-2xl px-4 py-3 text-[0.9375rem] font-medium ${
                  active(l.href) ? "bg-accent/10 text-accent" : "text-ink"
                }`}
              >
                {l.label}
                <ArrowRight className="h-4 w-4 opacity-40" />
              </Link>
            ))}

            <div className="mt-1 border-t border-line p-2 pt-3">
              {signedIn ? (
                <form action="/auth/signout" method="post">
                  <button type="submit" className="btn btn-ghost btn-block">
                    Sign out
                  </button>
                </form>
              ) : (
                <div className="grid gap-2">
                  <Link href="/login" className="btn btn-ghost btn-block">
                    Sign in
                  </Link>
                  <Link
                    href="/login?next=%2Fonboarding"
                    className="btn btn-accent btn-block"
                  >
                    Get started
                  </Link>
                </div>
              )}
            </div>
          </div>
        )}
      </div>
    </header>
  );
}
