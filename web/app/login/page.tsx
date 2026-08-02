"use client";

import { Suspense, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";

import { Mark } from "@/components/icons";
import { createClient } from "@/lib/supabase/client";

/*
  Email and password, not Google.

  ⚠️ Supabase's built-in email sender is rate limited to a handful per hour on
  the free tier. If "Confirm email" is ON in the dashboard, signup sends a
  confirmation and the second person to try it in a demo gets nothing. Turn it
  OFF under Authentication → Sign In / Providers → Email.

  The error text below says so, because a silent "check your email" that never
  arrives is the worst failure this screen can have.
*/

function LoginForm() {
  const router = useRouter();
  const params = useSearchParams();
  const next = params.get("next") || "/handover";

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [mode, setMode] = useState<"in" | "up">("in");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<{ bad: boolean; text: string } | null>(null);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setNote(null);
    const supabase = createClient();

    const { data, error } =
      mode === "in"
        ? await supabase.auth.signInWithPassword({ email, password })
        : await supabase.auth.signUp({ email, password });

    setBusy(false);

    if (error) {
      setNote({ bad: true, text: error.message });
      return;
    }
    if (mode === "up" && !data.session) {
      // Signed up but no session => Supabase is waiting on a confirmation
      // email. Say exactly what to change rather than "check your inbox".
      setNote({
        bad: true,
        text:
          "Signed up, but Supabase wants to confirm the address by email — " +
          "and the free tier sends very few. Turn OFF “Confirm email” under " +
          "Authentication → Sign In / Providers → Email, then sign in.",
      });
      return;
    }
    router.push(next);
    router.refresh();
  }

  return (
    <div className="wrap wrap-tight py-10 sm:py-16">
      <div className="surface rise p-6 sm:p-8">
        <Mark className="h-10 w-10" />
        <h1 className="h1 mt-4">
          {mode === "in" ? "Welcome back" : "Create your account"}
        </h1>
        <p className="mt-2 text-sm text-dim">
          You only need this to run your own kitchen. Asking the market works without it.
        </p>

        <form onSubmit={submit} className="mt-6 space-y-4">
          <div>
            <label htmlFor="email" className="label">
              Email
            </label>
            <input
              id="email"
              type="email"
              required
              autoComplete="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="you@kitchen.com"
              className="field mt-1.5"
            />
          </div>
          <div>
            <label htmlFor="password" className="label">
              Password
            </label>
            <input
              id="password"
              type="password"
              required
              minLength={6}
              autoComplete={mode === "in" ? "current-password" : "new-password"}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder={mode === "in" ? "Your password" : "At least 6 characters"}
              className="field mt-1.5"
            />
          </div>
          <button type="submit" disabled={busy} className="btn btn-accent btn-block">
            {busy ? "One moment…" : mode === "in" ? "Sign in" : "Sign up"}
          </button>
        </form>

        {note && (
          <p className={`mt-4 ${note.bad ? "note note-bad" : "note note-ok"}`}>
            {note.text}
          </p>
        )}

        <button
          onClick={() => {
            setMode(mode === "in" ? "up" : "in");
            setNote(null);
          }}
          className="a-quiet mt-6 text-sm"
        >
          {mode === "in"
            ? "No account? Create one"
            : "Already have an account? Sign in"}
        </button>
      </div>
    </div>
  );
}

/*
  ⚠️ useSearchParams() must sit inside a Suspense boundary, or the build fails
  with "should be wrapped in a suspense boundary". It opts the subtree into
  client rendering, and Next needs a fallback to prerender the shell around it.
*/
export default function LoginPage() {
  return (
    <Suspense
      fallback={<div className="wrap wrap-tight py-16 text-dim">Loading…</div>}
    >
      <LoginForm />
    </Suspense>
  );
}
