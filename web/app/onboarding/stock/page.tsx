import { api } from "@/lib/api";
import { requireKitchen, serviceHeaders } from "@/lib/session";
import StepFrame from "../StepFrame";
import CountStock, { type StockLine } from "./CountStock";

export const metadata = { title: "Stockpot — count your stock" };
export const dynamic = "force-dynamic";

type StockResponse = {
  stock: { sku: string; qty: string; unit: string }[];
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
      name: s.sku.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase()),
      unit: s.unit,
      qty: s.qty,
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
      <CountStock lines={lines} />
    </StepFrame>
  );
}
