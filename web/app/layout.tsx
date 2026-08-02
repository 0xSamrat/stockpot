import type { Metadata, Viewport } from "next";
import Link from "next/link";

import SiteNav from "@/components/SiteNav";
import { Mark } from "@/components/icons";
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
  title: {
    default: "Stockpot",
    template: "%s · Stockpot",
  },
  description:
    "A live exchange where restaurants' AI agents trade surplus ingredients, " +
    "settling on real card payments released only on verified delivery.",
};

export const viewport: Viewport = {
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#edeffa" },
    { media: "(prefers-color-scheme: dark)", color: "#08080f" },
  ],
};

/*
  ⚠️ THIS RUNS BEFORE THE PAGE PAINTS, AND THAT IS THE WHOLE POINT.

  The server has no idea which theme you chose — it cannot read localStorage —
  so it always sends light. Without this script the browser would paint the
  light page, then React would hydrate and flip it to dark: a white flash in a
  dark room, every single load.

  A saved choice wins. With no saved choice we follow the computer's setting.
  Wrapped in try/catch because localStorage throws outright in some private
  browsing modes, and a theme is not worth a blank page.
*/
const THEME_SCRIPT = `(function(){try{var t=localStorage.getItem("theme");if(!t){t=window.matchMedia("(prefers-color-scheme: dark)").matches?"dark":"light"}document.documentElement.setAttribute("data-theme",t)}catch(e){}})()`;

export default async function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  // Never throws — a Supabase outage must not blank the whole site.
  const user = await currentUser().catch(() => null);

  return (
    <html
      lang="en"
      data-theme="light"
      className="h-full antialiased"
      suppressHydrationWarning
    >
      <head>
        <script dangerouslySetInnerHTML={{ __html: THEME_SCRIPT }} />
      </head>
      <body className="flex min-h-full flex-col">
        <SiteNav signedIn={Boolean(user)} email={user?.email} />

        <main className="flex-1 pb-16">{children}</main>

        <footer className="mt-auto border-t border-line/70 py-8">
          <div className="wrap flex flex-col items-start gap-4 text-sm text-dim sm:flex-row sm:items-center">
            <span className="flex items-center gap-2 font-semibold text-ink">
              <Mark className="h-5 w-5" />
              Stockpot
            </span>
            <span className="text-faint">money moves only when food does</span>
            <nav className="flex flex-wrap gap-4 sm:ml-auto">
              <Link href="/rules" className="a-quiet">
                The rules
              </Link>
              <Link href="/judge" className="a-quiet">
                Ask the market
              </Link>
              <Link href="/market" className="a-quiet">
                Live market
              </Link>
              <Link href="/onboarding" className="a-quiet">
                Set up a kitchen
              </Link>
            </nav>
          </div>
        </footer>
      </body>
    </html>
  );
}
