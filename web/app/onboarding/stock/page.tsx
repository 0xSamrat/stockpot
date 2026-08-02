import { api } from "@/lib/api";
import { taskAfter } from "@/lib/steps";
import { requireKitchen, serviceHeaders } from "@/lib/session";
import StepFrame from "../StepFrame";
import CountStock, { type StockLine } from "./CountStock";

export const metadata = { title: "Count your stock" };
export const dynamic = "force-dynamic";

type StockResponse = {
  stock: {
    sku: string;
    /** The real ingredient name, from the recipe book. */
    name: string;
    qty: string;
    unit: string;
    /** False when nobody has counted this one yet — it still needs a row. */
    counted: boolean;
  }[];
};

export default async function StockPage() {
  const { user, state } = await requireKitchen({ allowUnfinished: true });

  let lines: StockLine[] = [];
  try {
    const { stock } = await api<StockResponse>("/stock", {
      headers: serviceHeaders(user.id),
    });
    lines = stock.map((s) => ({
      sku: s.sku,
      // The API supplies the real name now; the old title-cased sku was a
      // stand-in from before it did.
      name:
        s.name ??
        s.sku.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase()),
      unit: s.unit,
      // An uncounted ingredient starts blank rather than at a confident "0",
      // so nobody saves a shelf full of zeroes by pressing straight through.
      qty: s.counted ? s.qty : "",
    }));
  } catch {
    // An empty list is handled on screen. A kitchen with no sales yet simply
    // has no ingredients to count, which is a state, not an error.
    lines = [];
  }

  return (
    <StepFrame
      step={5}
      title="What is on your shelf?"
      intro="Walk the fridge and put in what you can see. Roughly is fine."
      why="Your agent will not sell food you do not have, and will not let you run short before a delivery arrives. This is the number it trusts."
      state={state}
    >
      <CountStock
        lines={lines}
        nextHref={taskAfter(5, state.steps)?.href ?? "/onboarding"}
      />
    </StepFrame>
  );
}
