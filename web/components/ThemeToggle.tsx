"use client";

import { Moon, Sun } from "./icons";

/**
 * Light or dark, and it remembers.
 *
 * ⚠️ THIS COMPONENT HOLDS NO STATE, ON PURPOSE.
 *
 * The theme lives in one place — the `data-theme` attribute on <html>, set by
 * the tiny script in the layout before the page paints. Which icon shows is
 * decided by CSS off that same attribute. So there is nothing for React to
 * get wrong on hydration: no mismatch, no flash, no "mounted" flag.
 */
export default function ThemeToggle({ className = "" }: { className?: string }) {
  function flip() {
    const root = document.documentElement;
    const next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
    root.setAttribute("data-theme", next);
    try {
      localStorage.setItem("theme", next);
    } catch {
      /* private browsing — the choice just does not survive a reload */
    }
  }

  return (
    <button
      type="button"
      onClick={flip}
      title="Switch between light and dark"
      aria-label="Switch between light and dark"
      className={`inline-flex h-9 w-9 items-center justify-center rounded-full border border-line bg-solid text-dim transition-colors hover:text-accent ${className}`}
    >
      <Moon className="h-4 w-4 dark:hidden" />
      <Sun className="hidden h-4 w-4 dark:block" />
    </button>
  );
}
