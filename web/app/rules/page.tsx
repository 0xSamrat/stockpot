import Link from "next/link";

import {
  Bolt,
  Card,
  Check,
  Chart,
  Clock,
  Leaf,
  Shield,
  Store,
  Truck,
} from "@/components/icons";

export const metadata = { title: "The rules" };

/*
  Every rule Stockpot runs on, in one place, in plain English.

  ⚠️ THIS PAGE MUST NEVER DESCRIBE A RULE THAT IS NOT BUILT.

  That is the entire point of it. The docs already claimed "radius-limited
  delivery" for a fortnight while no line of code checked a distance — exactly
  the sort of thing a judge can falsify in one question. So anything not yet
  real is listed under "Not built yet" at the bottom, by name, rather than
  quietly written as though it works.

  If you add a rule to the code, add it here. If you write it here first, you
  have written a lie.
*/

type Rule = { rule: string; why: string };

function Section({
  icon,
  title,
  lead,
  rules,
}: {
  icon: React.ReactNode;
  title: string;
  lead: string;
  rules: Rule[];
}) {
  return (
    <section className="surface p-5 sm:p-7">
      <h2 className="h2 flex items-center gap-2.5">
        <span className="flex h-8 w-8 flex-none items-center justify-center rounded-full bg-accent/10 text-accent">
          {icon}
        </span>
        {title}
      </h2>
      <p className="mt-2 text-sm text-dim">{lead}</p>
      <dl className="rows mt-4">
        {rules.map((r) => (
          <div key={r.rule} className="py-3.5 first:pt-0 last:pb-0">
            <dt className="font-medium">{r.rule}</dt>
            <dd className="mt-1 text-sm leading-relaxed text-dim">{r.why}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

export default function RulesPage() {
  return (
    <div className="wrap wrap-narrow py-8 sm:py-12">
      <p className="eyebrow">How Stockpot works</p>
      <h1 className="display mt-2">The rules.</h1>
      <p className="lede mt-3">
        Your kitchen&apos;s agent trades on your behalf. These are every rule
        it follows, and why each one exists. Nothing here is a promise about
        the future — it is what the software does today.
      </p>

      <div className="mt-8 grid gap-4">
        <Section
          icon={<Chart className="h-4 w-4" />}
          title="When your agent decides to trade"
          lead="Two sums, run for every ingredient, every day."
          rules={[
            {
              rule: "It offers food up when you will not use it in time",
              why: "If your stock will last longer than the food will, the rest goes in the bin. That is the moment to sell it.",
            },
            {
              rule: "It goes looking when you will run out before a delivery arrives",
              why: "If your stock runs out sooner than your supplier can restock, you are about to be short. That is the moment to buy.",
            },
            {
              rule: "The same signal will not fire twice in a day",
              why: "Otherwise one problem becomes fifty listings, and nobody can see what is really happening.",
            },
          ]}
        />

        <Section
          icon={<Bolt className="h-4 w-4" />}
          title="Who gets asked"
          lead="Not everybody sees every auction."
          rules={[
            {
              rule: "Only kitchens that cook with that ingredient",
              why: "A bakery has no opinion about paneer. Asking anyway wasted an AI call and put strangers in your results.",
            },
            {
              rule: "You are never asked about your own listing",
              why: "Bidding against yourself is not a market.",
            },
            {
              rule: "A new kitchen only watches until you say otherwise",
              why: "Your agent decides and writes down what it would have done, but spends nothing, until you switch it on. Trust earned rather than asked for.",
            },
          ]}
        />

        <Section
          icon={<Store className="h-4 w-4" />}
          title="How an auction runs"
          lead="Two kinds, running in opposite directions."
          rules={[
            {
              rule: "Selling spare food: the highest offer wins",
              why: "You are giving something up, so you want the best price for it.",
            },
            {
              rule: "Buying what you are short of: the lowest offer wins",
              why: "You are the one paying, so you want it cheapest.",
            },
            {
              rule: "A tie goes to whoever bid first",
              why: "And if two bids land in the same instant, the tie is broken the same way every single time. The same auction always produces the same winner.",
            },
            {
              rule: "A clock closes it, not a person",
              why: "The clock is kept outside the app, so killing and restarting the app mid-auction still closes it on time.",
            },
            {
              rule: "No bids means it expires, not that it hangs",
              why: "A listing nobody wanted must end, or it sits open for ever.",
            },
          ]}
        />

        <Section
          icon={<Shield className="h-4 w-4" />}
          title="Bids that get refused"
          lead="Every refusal comes with the reason, in words, on screen."
          rules={[
            { rule: "The auction is not open", why: "It has not started, or it is already finished." },
            { rule: "The window has closed", why: "Late is late." },
            { rule: "It is your own listing", why: "See above." },
            {
              rule: "Below the seller's floor, or above the buyer's ceiling",
              why: "Both sides set a limit before bidding begins. Nothing gets through it.",
            },
            { rule: "A price or amount of zero or less", why: "Not a bid." },
            { rule: "More than is actually on offer", why: "You cannot buy 20kg from a 15kg listing." },
            { rule: "The wrong currency", why: "Two currencies in one auction is a bug, not a trade." },
            {
              rule: "A bid that does not beat your own live one",
              why: "Otherwise you could quietly walk your own offer backwards after seeing the competition.",
            },
          ]}
        />

        <Section
          icon={<Truck className="h-4 w-4" />}
          title="How far food will travel"
          lead="Somebody has to drive it, so distance is a rule and not a hope."
          rules={[
            {
              rule: "You set two distances, not one",
              why: "How far you will drive to deliver, and how far you will accept a delivery from. They are different questions — a corner shop that will walk 500m and a caterer with a van should not be forced to share a number.",
            },
            {
              rule: "The stricter of the two wins",
              why: "A trade only happens if both kitchens are happy with the distance. Your limit is yours; nobody can talk you past it.",
            },
            {
              rule: "Food close to its date travels less far",
              why: "Something with a day left goes 5km, three days left goes 15km. It only ever shortens the trip — a long shelf life never stretches your own limit.",
            },
            {
              rule: "A kitchen too far away is never even asked",
              why: "It saves everyone time, and saves us paying an AI to be told what a subtraction already knew.",
            },
            {
              rule: "And if it bids anyway, the bid is refused",
              why: "Not asking is politeness. This is the rule. The refusal tells you exactly how far apart you were.",
            },
            {
              rule: "If either of you has not set a location, the trade is allowed",
              why: "We will not guess. Screens say \u201clocation not set\u201d rather than pretending to know, so you can see why a far-away kitchen got through.",
            },
          ]}
        />

        <Section
          icon={<Card className="h-4 w-4" />}
          title="Money"
          lead="The part that has to be right."
          rules={[
            {
              rule: "Your card is approved once, up to a limit you set",
              why: "Your agent physically cannot spend above it. The card network refuses, not our code. That is the difference between a promise and a guarantee.",
            },
            {
              rule: "Nothing is charged until the food arrives and you accept it",
              why: "Winning an auction moves no money at all.",
            },
            {
              rule: "Half turns up, you pay for half",
              why: "You are charged for what you actually accepted, never the amount agreed.",
            },
            {
              rule: "Rounding goes your way",
              why: "On a part delivery the fraction of a paisa is left with the buyer, because the seller set the price.",
            },
            {
              rule: "Pressing charge twice charges once",
              why: "The database refuses the second one. A retry after a dropped connection cannot take your money twice.",
            },
            {
              rule: "Reject the delivery and nothing is charged",
              why: "No money moves, and the approval is cancelled.",
            },
          ]}
        />

        <Section
          icon={<Truck className="h-4 w-4" />}
          title="Handover"
          lead="Proof that food actually changed hands."
          rules={[
            {
              rule: "The buyer gets a six-character code",
              why: "Only the buyer ever sees it. It is scrambled before it is stored, so it is not sitting in our database in plain sight.",
            },
            {
              rule: "The seller must type that code, out loud from the buyer",
              why: "Saying it in person is what proves the driver is genuinely standing there.",
            },
            {
              rule: "The seller can never look the code up",
              why: "If they could, the code would prove nothing. Trying it returns a refusal.",
            },
            {
              rule: "Three wrong tries and it locks",
              why: "After that even the right code is refused, or the limit would only slow an attacker down instead of stopping them.",
            },
            {
              rule: "A two-hour window, opened when the seller sets off",
              why: "Enter it too early or too late and the code is dead.",
            },
          ]}
        />

        <Section
          icon={<Leaf className="h-4 w-4" />}
          title="Getting paid"
          lead="You sell, we collect, we pass it on."
          rules={[
            {
              rule: "The buyer's card pays Stockpot, not you directly",
              why: "Card networks will only pay a registered business, and a restaurant is not one. We are honest about the money stopping here on the way through.",
            },
            {
              rule: "We keep 2.8%",
              why: "Taken off the seller, never added onto the buyer — and shown as its own line so you can see exactly what was taken.",
            },
            {
              rule: "Rounding goes the seller's way",
              why: "Any fraction of a paisa in the fee stays with you.",
            },
            {
              rule: "A person makes the bank transfer",
              why: "Our card provider has no way to send money out, so somebody sends it and records the bank reference. You can check that reference against your own statement. We never show a tick for money that has not moved.",
            },
            {
              rule: "The same earnings cannot be paid twice",
              why: "Each line of your statement can only ever belong to one transfer.",
            },
            {
              rule: "A failed transfer gives the money straight back",
              why: "It returns to your balance. Nothing is lost, and you can ask again.",
            },
            {
              rule: "You cannot mark your own payout as sent",
              why: "The person receiving the money is not the person who confirms it went.",
            },
          ]}
        />

        <Section
          icon={<Clock className="h-4 w-4" />}
          title="When it asks you first"
          lead="You set the line."
          rules={[
            {
              rule: "Under your limit, it just gets on with it",
              why: "That is the point of having an agent.",
            },
            {
              rule: "Over your limit, it texts you and waits",
              why: "Nothing happens until you reply. A thumbs up is enough.",
            },
            {
              rule: "No answer means no",
              why: "After two minutes it gives up and declines, so a silent phone frees the market instead of freezing it.",
            },
            {
              rule: "Set the limit to zero and it asks about everything",
              why: "Your agent, your rules.",
            },
          ]}
        />

        <Section
          icon={<Check className="h-4 w-4" />}
          title="Honesty"
          lead="Rules about what we tell you."
          rules={[
            {
              rule: "Made-up data is labelled as made-up, everywhere it appears",
              why: "Sample sales are marked as sample sales. You can always ask which figures came from your real till.",
            },
            {
              rule: "Your waste number is an estimate, and says so twice",
              why: "Nothing anywhere measures what you actually threw away. We show the working instead of a confident number with no source.",
            },
            {
              rule: "Every decision is written down, including the refusals",
              why: "The reasons your agent said no are usually more interesting than the times it said yes.",
            },
          ]}
        />

        {/* ⚠️ THE MOST IMPORTANT SECTION ON THE PAGE. */}
        <section className="surface border-warn/30 p-5 sm:p-7">
          <h2 className="h2 flex items-center gap-2.5">
            <span className="flex h-8 w-8 flex-none items-center justify-center rounded-full bg-(--c-warn-soft) text-warn">
              <Clock className="h-4 w-4" />
            </span>
            Not built yet
          </h2>
          <p className="mt-2 text-sm text-dim">
            Things people reasonably assume are here, and are not. We would
            rather list them than let you find out.
          </p>
          <dl className="rows mt-4">
            <div className="py-3.5">
              <dt className="font-medium">Nobody moves the food but a person</dt>
              <dd className="mt-1 text-sm leading-relaxed text-dim">
                There is no courier, no tracking, no route. Someone drives.
              </dd>
            </div>
            <div className="py-3.5">
              <dt className="font-medium">One country, one currency</dt>
              <dd className="mt-1 text-sm leading-relaxed text-dim">
                Trading across a border needs several currencies, customs and
                food licences. It is not a longer drive; it is a different
                product.
              </dd>
            </div>
            <div className="py-3.5">
              <dt className="font-medium">A cash-out is sent by a human</dt>
              <dd className="mt-1 text-sm leading-relaxed text-dim">
                Prava cannot pay a third party, so nothing pays you
                automatically. What you are owed is tracked to the paisa;
                the transfer itself is made by a person, who records the
                reference against it.
              </dd>
            </div>
            <div className="py-3.5">
              <dt className="font-medium">No reputation score yet</dt>
              <dd className="mt-1 text-sm leading-relaxed text-dim">
                A kitchen that lets you down does not yet carry that record
                into the next auction.
              </dd>
            </div>
            <div className="py-3.5 last:pb-0">
              <dt className="font-medium">We do not check your bank details</dt>
              <dd className="mt-1 text-sm leading-relaxed text-dim">
                Nothing we have can. Read the last four digits back before your
                first payout.
              </dd>
            </div>
          </dl>
        </section>
      </div>

      <footer className="mt-8 text-sm text-dim">
        <p>
          Something here not match what you saw?{" "}
          <Link href="/judge" className="a-accent">
            Try it yourself
          </Link>{" "}
          — judge mode needs no account and spends nothing.
        </p>
      </footer>
    </div>
  );
}
