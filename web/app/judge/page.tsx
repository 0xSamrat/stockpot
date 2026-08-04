import { currentUser } from "@/lib/supabase/server";
import JudgeClient from "./JudgeClient";

export const metadata = { title: "Ask the market" };
export const dynamic = "force-dynamic";

/**
 * ⚠️ THIS PAGE MUST WORK WITH NOBODY SIGNED IN. It is the never-cut path in
 * docs/03-PLAN.md: a stranger types what they ran out of and watches six
 * kitchens decide. So this wrapper only *asks* who the caller is — it never
 * requires one.
 *
 * What the answer changes is what happens after the auction. Signed in, it is
 * your auction and your delivery, so the screen hands you on to it. Signed
 * out, you are borrowing a demo kitchen: the trade is not yours to take, and
 * saying otherwise would point you at a screen that redirects to a login.
 */
export default async function JudgePage() {
  const user = await currentUser();
  return <JudgeClient signedIn={Boolean(user)} />;
}
