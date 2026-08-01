"use client";

import { Suspense, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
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
    <div className="mx-auto max-w-sm px-6 py-16">
      <h1 className="text-2xl font-bold">
        {mode === "in" ? "Sign in" : "Create an account"}
      </h1>
      <p className="mt-2 text-sm text-dim">
        You only need this to act as a kitchen. The market and your waste
        number are public.
      </p>

      <form onSubmit={submit} className="mt-6 space-y-3">
        <input
          type="email"
          required
          autoComplete="email"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          placeholder="you@kitchen.com"
          className="w-full rounded-lg border border-line bg-panel px-4 py-3"
        />
        <input
          type="password"
          required
          minLength={6}
          autoComplete={mode === "in" ? "current-password" : "new-password"}
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          placeholder="password"
          className="w-full rounded-lg border border-line bg-panel px-4 py-3"
        />
        <button
          type="submit"
          disabled={busy}
          className="w-full rounded-lg bg-link px-4 py-3 font-semibold text-bg disabled:opacity-40"
        >
          {busy ? "…" : mode === "in" ? "Sign in" : "Sign up"}
        </button>
      </form>

      {note && (
        <p
          className={`mt-4 rounded-lg border px-4 py-3 text-sm ${
            note.bad
              ? "border-stop/40 bg-stop/10 text-stop"
              : "border-go/40 bg-go/10 text-go"
          }`}
        >
          {note.text}
        </p>
      )}

      <button
        onClick={() => {
          setMode(mode === "in" ? "up" : "in");
          setNote(null);
        }}
        className="mt-6 text-sm text-dim underline hover:text-link"
      >
        {mode === "in"
          ? "No account? Create one"
          : "Already have an account? Sign in"}
      </button>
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
      fallback={
        <div className="mx-auto max-w-sm px-6 py-16 text-dim">Loading…</div>
      }
    >
      <LoginForm />
    </Suspense>
  );
}
