import Link from "next/link";

import { Check } from "@/components/icons";
import type { OnboardingStep } from "@/lib/api";
import { nextTask, TASKS } from "@/lib/steps";

/**
 * How far along you are, as five named stops rather than a bar and a fraction.
 *
 * A bar reading "3 of 5 done" tells you the arithmetic and nothing else. This
 * says which three, and what the next two are, which is what someone halfway
 * through actually wants to know.
 *
 * ⚠️ EVERY STOP IS A LINK, INCLUDING THE ONES AHEAD. The highlight says what is
 * RECOMMENDED next; it must never lock the rest. Anyone held up on one step —
 * a till with no sales in it, say — has to be able to get on with the others,
 * and an optional step nobody can reach is not optional. Where a step really
 * does depend on another, its own page explains why rather than the door being
 * invisible.
 */
export default function Track({ steps }: { steps: OnboardingStep[] }) {
  const byId = new Map(steps.map((s) => [s.step, s]));
  const next = nextTask(steps);

  return (
    <ol className="flex items-start gap-1.5 sm:gap-2">
      {TASKS.map((task) => {
        const done = byId.get(task.step)?.done ?? false;
        const now = next?.step === task.step;
        return (
          <li key={task.step} className="min-w-0 flex-1">
            <Link
              href={task.href}
              className="group block"
              aria-current={now ? "step" : undefined}
            >
              <span
                className={`block h-1.5 rounded-full transition-colors ${
                  done
                    ? "bg-go"
                    : now
                      ? "bg-accent"
                      : "bg-edge group-hover:bg-edge/80"
                }`}
              />
              <span
                className={`mt-2 flex items-center gap-1 truncate text-xs ${
                  done
                    ? "text-go"
                    : now
                      ? "font-semibold text-ink"
                      : "text-faint"
                }`}
              >
                {done && <Check className="h-3 w-3 flex-none" />}
                {task.label}
              </span>
            </Link>
          </li>
        );
      })}
    </ol>
  );
}
