/**
 * Small shared formatters.
 *
 * ⚠️ `tidyQty` LIVED INSIDE THE MARKET SCREEN, and the deliveries screen needed
 * it too. Copying it would have been three lines and a slow divergence: one
 * screen showing "9.8kg" and the other "9.800kg" for the same trade, which
 * reads like two different amounts.
 */

/** 10.000 -> 10, 9.800 -> 9.8. Decimal keeps its scale over the wire. */
export function tidyQty(raw: string | null): string {
  if (!raw) return "";
  const n = Number(raw);
  return Number.isFinite(n) ? String(n) : raw;
}
