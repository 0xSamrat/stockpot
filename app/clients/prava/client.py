"""The real Prava HTTP client.

Money conversion happens HERE and only here. Prava speaks decimal strings
("1400.00"); we speak integer minor units (140000 paise). Every crossing of
that boundary is in this file, so there is one place to check when a number
looks wrong on stage.

The single most important behaviour in this module is `wait_for_result`.
On 30 Jul a session reported AUTH_NOT_SUPPORTED and VIC_TRANSACTION_ERROR on
an early read, and then SUCCEEDED. A client that polls once and gives up would
report false payment failures — the worst possible bug in a payments demo.
So: poll until terminal, never conclude from one read.
"""

from __future__ import annotations

import asyncio
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

import httpx
import structlog

from app.clients.prava.base import (
    CardCredential,
    LineStatus,
    Mandate,
    MandateCharge,
    Merchant,
    PaymentResult,
    PravaError,
    Product,
    Session,
    SessionStatus,
)
from app.config import get_settings

log = structlog.get_logger("app.clients.prava")

DEFAULT_TIMEOUT = 25.0
POLL_INTERVAL_SECONDS = 2.0
POLL_TIMEOUT_SECONDS = 180.0

# Prava returns these for transient internal problems. Retry them — verified
# 30 Jul, when a charge failed 3 times on DB_INFRASTRUCTURE_ERROR and then
# succeeded, moving real money.
RETRYABLE_CODES = frozenset({"DB_INFRASTRUCTURE_ERROR"})
RETRY_ATTEMPTS = 4
RETRY_DELAY_SECONDS = 2.0


def minor_to_decimal_string(amount_minor: int) -> str:
    """140000 -> "1400.00". Prava wants two decimal places as a string."""
    return str((Decimal(amount_minor) / 100).quantize(Decimal("0.01")))


def decimal_string_to_minor(amount: str | Decimal) -> int:
    """ "1400.00" -> 140000. Never float — this is money."""
    return int(
        (Decimal(str(amount)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    )


class HttpPravaClient:
    """Talks to `https://sandbox.api.prava.space` with the SECRET key.

    NOTE the host: `api.prava.space` rejects a sk_test_ key with
    AUTH_1001 "Invalid API key" — which looks identical to a bad key. Their
    own skills repo documents the wrong host. Verified 30 Jul.
    """

    def __init__(
        self,
        *,
        base_url: str | None = None,
        secret_key: str | None = None,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        settings = get_settings()
        self._base_url = (base_url or settings.prava_base_url or "").rstrip("/")
        self._secret_key = secret_key or settings.prava_secret_key
        if not self._base_url or not self._secret_key:
            raise PravaError(
                "Prava is not configured: set PRAVA_BASE_URL and PRAVA_SECRET_KEY"
            )
        self._client = httpx.AsyncClient(
            base_url=self._base_url,
            timeout=timeout,
            headers={
                "Authorization": f"Bearer {self._secret_key}",
                "Content-Type": "application/json",
            },
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _request(self, method: str, path: str, **kw) -> dict:
        try:
            resp = await self._client.request(method, path, **kw)
        except httpx.HTTPError as exc:
            raise PravaError(f"{method} {path} failed: {exc}") from exc

        # Their response id is what support asks for first. Log it always.
        response_id = resp.headers.get("x-response-id")
        try:
            body = resp.json()
        except ValueError:
            body = {}

        log.info(
            "prava.call",
            method=method,
            path=path,
            status=resp.status_code,
            x_response_id=response_id,
        )

        if resp.status_code >= 400:
            err = body.get("error") or {}
            raise PravaError(
                err.get("message") or f"{method} {path} -> {resp.status_code}",
                code=err.get("code"),
                status=resp.status_code,
            )
        return body

    # ------------------------------------------------------------------
    # Sessions
    # ------------------------------------------------------------------

    async def create_session(
        self,
        *,
        user_id: str,
        user_email: str,
        amount_minor: int,
        currency: str,
        description: str,
        merchant: Merchant,
        products: list[Product],
        effective_until_minutes: int = 15,
    ) -> Session:
        total = minor_to_decimal_string(amount_minor)
        body = {
            "user_id": user_id,
            "user_email": user_email,
            "total_amount": total,
            "currency": currency,
            "description": description,
            "purchase_context": [
                {
                    "merchant_details": {
                        "name": merchant.name,
                        "url": merchant.url,
                        "country_code_iso2": merchant.country_code_iso2,
                        "category_code": merchant.category_code,
                    },
                    "product_details": [
                        {
                            "description": p.description,
                            "unit_price": str(p.unit_price),
                            "quantity": p.quantity,
                        }
                        for p in products
                    ],
                    "effective_until_minutes": effective_until_minutes,
                }
            ],
        }
        data = await self._request("POST", "/v1/sessions", json=body)
        return Session(
            session_id=data["session_id"],
            order_id=data["order_id"],
            iframe_url=data["iframe_url"],
            expires_at=datetime.fromisoformat(
                data["expires_at"].replace("Z", "+00:00")
            ),
        )

    async def create_mandate(
        self,
        *,
        user_id: str,
        user_email: str,
        cap_minor: int,
        currency: str,
        description: str,
        merchant: Merchant,
        products: list[Product],
        max_charges: int = 5,
        recurring_frequency: str = "one_time",
        merchant_scope: str = "any",
        valid_until: datetime | None = None,
    ) -> Session:
        """Create a STANDING SPEND AUTHORISATION, not a one-off purchase.

        ⚠️ THE MISTAKE THIS EXISTS TO PREVENT ⚠️

        `create_session` (above) makes a CHECKOUT. Its amount is consumed by
        that single purchase, so a later `charge_mandate` fails with the
        amounts ADDED TOGETHER — ask for ₹1,120 against a "₹1,400 mandate" and
        Visa complains about ₹2,520. That cost hours on 30 Jul and the error
        message never says "you used the wrong endpoint".

        The difference is the `mandate_setup` block below. With it:
          - `validUntil` is 7 DAYS, not 15 minutes
          - mandate `state` is `available` and `remaining` is the full cap
          - charges within the cap actually work

        `max_charges` DEFAULTS TO 1 at Prava's end. It is set explicitly here,
        because a "recurring" mandate that allows exactly one charge is what
        made their own support believe the feature was not live.

        Returns the Session whose `iframe_url` the owner opens to approve with
        a passkey. The mandate exists only after that approval — find it with
        `find_mandate_for_user`.
        """
        body = {
            "user_id": user_id,
            "user_email": user_email,
            "total_amount": minor_to_decimal_string(cap_minor),
            "currency": currency,
            "description": description,
            "mandate_setup": {
                "intent": "mandate_setup",
                "recurring_frequency": recurring_frequency,
                "merchant_scope": merchant_scope,
                "max_charges": max_charges,
                **(
                    {"valid_until": valid_until.isoformat().replace("+00:00", "Z")}
                    if valid_until
                    else {}
                ),
            },
            "purchase_context": [
                {
                    "merchant_details": {
                        "name": merchant.name,
                        "url": merchant.url,
                        "country_code_iso2": merchant.country_code_iso2,
                        "category_code": merchant.category_code,
                    },
                    "product_details": [
                        {
                            "description": p.description,
                            "unit_price": str(p.unit_price),
                            "quantity": p.quantity,
                        }
                        for p in products
                    ],
                    "effective_until_minutes": 1440,
                }
            ],
        }
        data = await self._request("POST", "/v1/sessions", json=body)
        log.info(
            "prava.mandate_session_created",
            session_id=data["session_id"],
            cap_minor=cap_minor,
            max_charges=max_charges,
        )
        return Session(
            session_id=data["session_id"],
            order_id=data["order_id"],
            iframe_url=data["iframe_url"],
            expires_at=datetime.fromisoformat(
                data["expires_at"].replace("Z", "+00:00")
            ),
        )

    async def find_mandate_for_user(self, user_id: str) -> Mandate | None:
        """The newest usable mandate belonging to `user_id`.

        Mandates carry `externalUserId`, which is the `user_id` given at
        session creation. Only `state == "available"` can be charged — a
        mandate can read `status: active` while its state is `expired`.
        """
        data = await self._request("GET", "/v1/mandates")
        mine = [
            m
            for m in data.get("mandates", [])
            if m.get("externalUserId") == user_id and m.get("state") == "available"
        ]
        if not mine:
            return None
        mine.sort(key=lambda m: m.get("createdAt", ""), reverse=True)
        return _parse_mandate(mine[0])

    async def get_payment_result(self, session_id: str) -> PaymentResult:
        data = await self._request("GET", f"/v1/sessions/{session_id}/payment-result")
        return parse_payment_result(data)

    async def wait_for_result(
        self,
        session_id: str,
        *,
        interval: float = POLL_INTERVAL_SECONDS,
        give_up_after: float = POLL_TIMEOUT_SECONDS,
    ) -> PaymentResult:
        """Poll until the session reaches a terminal state.

        NEVER conclude from a single read. Sessions pass through transient
        AUTH_NOT_SUPPORTED and VIC_TRANSACTION_ERROR states that then resolve
        into a successful credential. Observed on 30 Jul; see
        `tests/fixtures/prava/payment-result-SUCCESS.json`.
        """
        deadline = asyncio.get_running_loop().time() + give_up_after
        last = await self.get_payment_result(session_id)
        while not last.is_terminal:
            if asyncio.get_running_loop().time() >= deadline:
                log.warning("prava.poll_timeout", session_id=session_id)
                return last
            await asyncio.sleep(interval)
            last = await self.get_payment_result(session_id)
        return last

    async def report_status(self, session_id: str, *, approved: bool) -> None:
        """NOT YET VERIFIED against the sandbox — shape from openapi.json."""
        await self._request(
            "POST",
            f"/v1/sessions/{session_id}/report-status",
            json={"status": "APPROVED" if approved else "DECLINED"},
        )

    # ------------------------------------------------------------------
    # Mandates
    # ------------------------------------------------------------------

    async def list_mandates(self) -> list[Mandate]:
        data = await self._request("GET", "/v1/mandates")
        return [_parse_mandate(m) for m in data.get("mandates", [])]

    async def charge_mandate(
        self, mandate_id: str, *, amount_minor: int, currency: str, reference: str
    ) -> MandateCharge:
        """Charge a mandate. NOT YET VERIFIED — shape from openapi.json.

        `reference` is Prava's idempotency key. Replaying it returns the
        original charge with `deduplicated: true`. But their dedup does NOT
        survive a failure — "failed charges clear their key" — which is why our
        own `charges.status` column is the real protection.

        An over-cap charge is a NORMAL result with THRESHOLD_EXCEEDED, not an
        exception. That refusal is the demo.
        """
        body = {
            "amount": minor_to_decimal_string(amount_minor),
            "reference": reference,
        }

        # DB_INFRASTRUCTURE_ERROR is TRANSIENT. Verified 30 Jul: the same
        # charge failed with it several times and then went straight through
        # on a retry, moving real money (remaining fell 1400.00 -> 280.00).
        # Giving up on it would abandon a payment that would have worked.
        #
        # Retrying is safe because `reference` is Prava's idempotency key: a
        # replay of a charge that DID land comes back deduplicated rather than
        # charging twice.
        last_exc: PravaError | None = None
        for attempt in range(RETRY_ATTEMPTS):
            try:
                data = await self._request(
                    "POST", f"/v1/mandates/{mandate_id}/charge", json=body
                )
                break
            except PravaError as exc:
                if exc.code == "THRESHOLD_EXCEEDED":
                    return MandateCharge(
                        charge_id=None,
                        status="failed",
                        amount_minor=amount_minor,
                        error_code=exc.code,
                        error_message=str(exc),
                    )
                if exc.code not in RETRYABLE_CODES:
                    raise
                last_exc = exc
                log.warning(
                    "prava.charge_retrying",
                    mandate_id=mandate_id,
                    reference=reference,
                    code=exc.code,
                    attempt=attempt + 1,
                )
                await asyncio.sleep(RETRY_DELAY_SECONDS * (attempt + 1))
        else:
            raise last_exc or PravaError("charge failed after retries")

        # REAL shape, recorded 31 Jul (tests/fixtures/prava/mandate-charge-*.json):
        #   HTTP 200 even for a decline. camelCase. errorCode at the TOP level,
        #   NOT nested under "error" like the session endpoints. Getting this
        #   wrong made every decline look like a silent failure with no reason.
        creds = data.get("credentials") or {}
        status = data.get("status", "succeeded")
        error_code = data.get("errorCode") or data.get("error_code")
        error_message = data.get("errorMessage") or data.get("error_message")

        return MandateCharge(
            charge_id=(
                data.get("transactionId") or data.get("charge_id") or data.get("id")
            ),
            status=status,
            amount_minor=amount_minor,
            deduplicated=bool(data.get("deduplicated")),
            error_code=error_code,
            error_message=error_message,
            credential=(
                CardCredential(
                    token=creds["token"],
                    dynamic_cvv=creds.get("dynamicCvv") or creds.get("dynamic_cvv", ""),
                    expiry_month=str(
                        creds.get("expiryMonth") or creds.get("expiry_month", "")
                    ),
                    expiry_year=str(
                        creds.get("expiryYear") or creds.get("expiry_year", "")
                    ),
                )
                if creds.get("token")
                else None
            ),
        )


def _parse_mandate(m: dict) -> Mandate:
    approved = decimal_string_to_minor(m.get("approvedAmount", "0"))
    # The live API returns `remaining`, not `spent` — spend is the difference.
    # Reading a missing `spent` as 0 would report a used-up mandate as untouched.
    if "remaining" in m:
        spent = approved - decimal_string_to_minor(m["remaining"])
    else:
        spent = decimal_string_to_minor(m.get("spent", "0"))
    return Mandate(
        mandate_id=m.get("id") or m.get("mandate_id", ""),
        status=m.get("status", "unknown"),
        state=m.get("state", "unknown"),
        approved_amount_minor=approved,
        spent_minor=spent,
        currency=m.get("currency", ""),
        charge_count=int(m.get("chargeCount", 0) or 0),
    )


def parse_payment_result(data: dict) -> PaymentResult:
    """Turn the raw body into a PaymentResult.

    Shared by the real client and the fake so both agree by construction —
    that is what the contract test checks.

    Picks the FIRST transaction carrying a credential, not transactions[0].
    A session accumulates failed attempts, and on 30 Jul the successful one
    was second in the list.
    """
    transactions = data.get("transactions") or []

    credential = None
    error_code = error_message = None

    for txn in transactions:
        for line in txn.get("line_items") or []:
            if line.get("status") == LineStatus.CREDENTIALS_GENERATED and line.get(
                "token"
            ):
                credential = CardCredential(
                    token=line["token"],
                    dynamic_cvv=line.get("dynamic_cvv") or "",
                    expiry_month=str(line.get("expiry_month") or ""),
                    expiry_year=str(line.get("expiry_year") or ""),
                )
                break
        if credential:
            break

    if credential is None:
        for txn in transactions:
            err = txn.get("error") or {}
            if err.get("code"):
                error_code = err["code"]
                error_message = err.get("message")
                break

    raw_status = data.get("status", "pending")
    try:
        status = SessionStatus(raw_status)
    except ValueError:
        status = SessionStatus.PENDING

    return PaymentResult(
        session_id=data.get("session_id", ""),
        order_id=data.get("order_id", ""),
        status=status,
        credential=credential,
        error_code=error_code,
        error_message=error_message,
        attempts=tuple(transactions),
    )
