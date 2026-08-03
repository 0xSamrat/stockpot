/**
 * The FastAPI client.
 *
 * ⚠️ SERVER SIDE ONLY. A kitchen's API key authorises spending its money and
 * reading its delivery codes. It lives in `STOCKPOT_API_KEY` — deliberately
 * NOT `NEXT_PUBLIC_`, so Next.js will not inline it into the browser bundle.
 *
 * This is the whole reason the app moved to Next.js: the old HTML page fetched
 * every kitchen's key from `/demo/keys` and held them in the browser. Here the
 * browser holds a session; the server holds the key.
 *
 * Anything a browser needs goes through a route handler in `app/api/`.
 */

export const API_URL = (
  process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000"
).replace(/\/$/, "");

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly detail: unknown,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

type Options = {
  method?: string;
  body?: unknown;
  /** The kitchen acting. Server-side callers pass this explicitly. */
  apiKey?: string;
  /**
   * Extra headers. Used for the service path — `X-Service-Key` plus
   * `X-Auth-User` — which is how a signed-in visitor acts as THEIR OWN
   * kitchen instead of the one shared key. See lib/session.ts.
   *
   * When these are given, the shared `STOCKPOT_API_KEY` is deliberately NOT
   * sent: the API tries the key first, so leaving it on would quietly make
   * every signed-in person the demo kitchen again — the exact bug the
   * service path exists to fix.
   */
  headers?: Record<string, string>;
  /** Seconds to cache. 0 disables — use for anything live. */
  revalidate?: number;
};

export async function api<T>(path: string, opts: Options = {}): Promise<T> {
  const { method = "GET", body, apiKey, revalidate = 0 } = opts;

  const headers: Record<string, string> = { "Content-Type": "application/json" };
  const acting = opts.headers?.["X-Auth-User"];
  const key = apiKey ?? (acting ? undefined : process.env.STOCKPOT_API_KEY);
  if (key) headers["X-API-Key"] = key;
  Object.assign(headers, opts.headers ?? {});

  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      // `revalidate: 0` means "never cache". The market changes every few
      // seconds; a cached auction list is a dashboard that quietly lies.
      next: revalidate > 0 ? { revalidate } : { revalidate: 0 },
    });
  } catch (cause) {
    // The API being unreachable is the single most likely failure once these
    // are two separately deployed things. Say so plainly rather than letting
    // a TypeError surface as a blank screen.
    throw new ApiError(
      0,
      String(cause),
      `Cannot reach the Stockpot API at ${API_URL}. Is it running?`,
    );
  }

  const text = await res.text();
  let parsed: unknown = null;
  try {
    parsed = text ? JSON.parse(text) : null;
  } catch {
    parsed = text;
  }

  if (!res.ok) {
    const detail =
      parsed && typeof parsed === "object" && "detail" in parsed
        ? (parsed as { detail: unknown }).detail
        : parsed;
    throw new ApiError(
      res.status,
      detail,
      typeof detail === "string" ? detail : `${method} ${path} → ${res.status}`,
    );
  }
  return parsed as T;
}

/* ---------------------------------------------------------------------------
 * Shapes, mirroring the FastAPI responses. Hand-written rather than generated
 * so the fields carry the same explanations the API gives them.
 * ------------------------------------------------------------------------ */

export type Health = {
  status: string;
  db: string;
  redis: string;
  env: string;
  currency: string;
  integrations: Record<string, boolean>;
};

export type WasteItem = {
  sku: string;
  name: string;
  unit: string;
  used_qty: string;
  wasted_qty: string;
  wasted_minor: number;
  spoilage_rate: string;
  shelf_life_days: number | null;
  priced: boolean;
};

export type Waste = {
  /** Always "estimate". Nothing measures spoilage — see app/brain/waste.py. */
  basis: "estimate";
  ready: boolean;
  message?: string;
  headline?: string;
  total_wasted_minor?: number;
  currency?: string;
  window_days: number;
  days_with_data?: number;
  worst_item?: {
    sku: string;
    name: string;
    used_qty: string;
    wasted_qty: string;
    unit: string;
    wasted_minor: number;
    sentence: string;
  } | null;
  items?: WasteItem[];
  how_we_got_this?: {
    method: string;
    measured: string;
    assumed: string;
    spoilage_rate_used: string;
    bands: Record<string, string>;
    adjust: string;
    items_with_no_reference_price: string[];
    note: string;
  };
};

export type OnboardingStep = {
  step: number;
  name: string;
  /**
   * `task` — the owner does it, and a tick means they did.
   * `fact` — simply true. Stated, never ticked.
   *
   * Steps 4 and 6 used to report `done: true` unconditionally, so a brand new
   * kitchen opened on green ticks against things nobody had touched.
   */
  kind: "task" | "fact";
  done: boolean;
  gate: boolean;
  /** Written for the OWNER. Never an API endpoint. */
  detail: string | null;
  /** Step 1 only: when the till was last read. */
  last_synced_at?: string | null;
};

export type OnboardingState = {
  restaurant: string;
  shadow_mode: boolean;
  /** The raw figure, so a screen that changes it need not parse "₹1,000.00". */
  auto_threshold_minor: number;
  currency: string;
  steps: OnboardingStep[];
  blocked: string[];
};

export type LinkCode = {
  code: string;
  expires_in_seconds: number;
  sms_link: string;
  instructions: string;
};

export type Settled = {
  /** Every succeeded charge, all time. */
  total_minor: number;
  charges: number;
  currency: string;
};

export type Trade = {
  listing_id: string;
  kind: "SURPLUS" | "SHORTAGE";
  qty: string;
  unit: string;
  price_minor: number;
  your_role: "buyer" | "seller";
  /** What the food is. The one word people actually recognise a trade by. */
  item: string | null;
  /** The kitchen at the other end — never your own name. */
  other_party: string | null;
  /** Nothing left to do on this one. */
  settled: boolean;
  /** When the auction closed. The tie-breaker when all else matches. */
  at: string | null;
};

export type Fulfilment = {
  listing_id: string;
  status: string;
  kind: string;
  /** One person may play both kitchens. The role checks are relaxed. */
  demo_mode: boolean;
  item: string | null;
  qty: string;
  unit: string;
  currency: string;
  winning_price_minor: number | null;
  seller: { id: string; name: string };
  buyer: { id: string; name: string };
  your_role: "buyer" | "seller";
  code_issued: boolean;
  attempts_used: number;
  code_accepted: boolean;
  window_closes_at: string | null;
  enroute: boolean;
  outcome: string | null;
  accepted_qty: string | null;
  charge: {
    status: string;
    amount_minor: number;
    currency: string;
    failure_reason: string | null;
  } | null;
};

export type DataSources = {
  summary: {
    orders_from_a_real_pos: number;
    orders_generated_locally: number;
  };
  what_is_real: Record<string, string>;
  what_is_not: Record<string, string>;
  pos_connections: {
    restaurant: string;
    provider: string;
    account_id: string;
    last_synced_at: string | null;
  }[];
  per_kitchen: {
    restaurant: string;
    orders_from_pos: number;
    orders_generated: number;
    orders_total: number;
    newest_order: string | null;
  }[];
};

/* ---------------------------------------------------------------------------
 * Payouts — what a kitchen has earned, and getting it to their bank.
 *
 * ⚠️ NOTHING HERE CARRIES AN ACCOUNT NUMBER. The API only ever returns
 * `masked`, and these types have nowhere to put the real thing on purpose.
 * ------------------------------------------------------------------------ */

export type PayoutBalance = {
  /** Earned, fee already deducted, not yet sent. */
  owed_minor: number;
  /** Raised and waiting on a bank transfer. */
  pending_minor: number;
  /** Actually reached their bank, all time. */
  paid_minor: number;
  /** Gross sales before the fee, all time. */
  earned_minor: number;
  fees_minor: number;
  currency: string;
  /** Already formatted — "2.8%". */
  fee_percent: string;
  can_cash_out: boolean;
  headline: string;
};

export type PayoutAccount = {
  configured: boolean;
  method?: "bank" | "upi";
  account_name?: string;
  /** "••••5678". The only form that ever leaves the server. */
  masked?: string;
  ifsc?: string | null;
  updated_at?: string | null;
  note: string;
};

export type Payout = {
  id: string;
  at: string;
  amount_minor: number;
  currency: string;
  status: "pending" | "paid" | "failed";
  rail: string;
  /** False on the manual rail, so a screen can say a person is involved. */
  automatic: boolean;
  reference: string | null;
  destination_masked: string | null;
  paid_at: string | null;
  failure_reason: string | null;
  detail: string;
};

export type StatementLine = {
  id: string;
  at: string;
  /** purchase | sale_payable | fee | adjustment */
  kind: string;
  direction: "debit" | "credit";
  amount_minor: number;
  currency: string;
  memo: string | null;
  listing_id: string | null;
  /** True once a payout has claimed this line. */
  settled: boolean;
};

export type PayoutDue = {
  payout_id: string;
  restaurant_id: string;
  restaurant: string;
  amount_minor: number;
  currency: string;
  destination_masked: string | null;
  destination_name: string | null;
  destination_method: string | null;
  raised_at: string;
};

export type KitchenLocation = {
  lat: number | null;
  lng: number | null;
  /** How far this kitchen will drive to deliver. Metres. */
  deliver_radius_m: number;
  /** How far it will accept a delivery from. Metres. */
  accept_radius_m: number;
  /** False until both halves of a coordinate are set. */
  located: boolean;
  detail: string;
};

export type Neighbour = {
  restaurant_id: string;
  name: string;
  /** Null when either side has no location. Never zero. */
  distance_m: number | null;
  /** Both radii and the perishability cap, already applied. */
  in_range: boolean;
  reason: string;
};

/** ⚠️ Carries NO coordinates — other kitchens see a distance, not an address. */
export type Neighbours = {
  located: boolean;
  deliver_radius_m: number;
  accept_radius_m: number;
  neighbours: Neighbour[];
  detail: string;
};

/** ⚠️ SEEDED demo kitchens only. A real signup's pin is never returned. */
export type DemoArea = {
  centre_lat: number;
  centre_lng: number;
  kitchens: { name: string; lat: number; lng: number }[];
  detail: string;
};

/** Money, in the same shape the rest of the app prints it. */
export function money(minor: number, currency = "INR"): string {
  const symbol =
    { INR: "₹", USD: "$", GBP: "£", EUR: "€" }[currency] ?? `${currency} `;
  return `${symbol}${(minor / 100).toLocaleString(undefined, {
    minimumFractionDigits: 2,
  })}`;
}
