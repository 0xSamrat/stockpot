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

export type Trade = {
  listing_id: string;
  kind: "SURPLUS" | "SHORTAGE";
  qty: string;
  unit: string;
  price_minor: number;
  your_role: "buyer" | "seller";
};

export type Fulfilment = {
  listing_id: string;
  status: string;
  kind: string;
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

/** Money, in the same shape the rest of the app prints it. */
export function money(minor: number, currency = "INR"): string {
  const symbol =
    { INR: "₹", USD: "$", GBP: "£", EUR: "€" }[currency] ?? `${currency} `;
  return `${symbol}${(minor / 100).toLocaleString(undefined, {
    minimumFractionDigits: 2,
  })}`;
}
