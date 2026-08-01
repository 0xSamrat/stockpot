"""P7-01 — delivery codes. Pure functions, no database.

A 6-character code the buyer receives and the seller types in on arrival.
It is the proof that food physically moved, and nothing is charged without it.

Three decisions worth knowing:

**The alphabet excludes 0/O and 1/I/L.** A human reads this code aloud in a
noisy kitchen. "Was that a zero or an O?" is a failed delivery. 31 usable
characters gives 31^6 ≈ 887 million codes, which is ample against a 3-attempt
limit.

**Stored as an HMAC, not a plain hash.** A plain SHA-256 of a 6-character code
is trivially reversible with a rainbow table — 887 million hashes is minutes of
GPU time. The HMAC key lives in `ENCRYPTION_KEY`, outside the database, so a
stolen database dump alone cannot recover a single code.

**The listing id is mixed into the HMAC.** A code is therefore only valid for
the delivery it was issued for. Capturing one and replaying it against a
different listing produces a different digest and fails.

`docs/03-PLAN.md` P7-01: "plaintext code appears in no log or DB column."
Nothing in this module logs, and only `hash_code`'s output is ever persisted.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets

from app.config import get_settings

# No 0/O, no 1/I/L. Read aloud across a counter without ambiguity.
ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
CODE_LENGTH = 6
MAX_ATTEMPTS = 3


class DeliveryCodeNotConfigured(RuntimeError):
    def __init__(self) -> None:
        super().__init__(
            "ENCRYPTION_KEY is not set, so delivery codes cannot be hashed "
            "safely. Refusing to fall back to an unkeyed hash — a 6-character "
            "code behind a plain SHA-256 is reversible in minutes."
        )


def _pepper() -> bytes:
    """Server-side key for the HMAC. Never stored beside the digest."""
    raw = (get_settings().encryption_key or "").strip()
    if not raw:
        raise DeliveryCodeNotConfigured
    # First key only — rotating the encryption key would invalidate in-flight
    # codes, which is acceptable: they live for two hours.
    return raw.split(",")[0].strip().encode()


def generate_code() -> str:
    """A fresh code. `secrets`, not `random` — this guards money."""
    return "".join(secrets.choice(ALPHABET) for _ in range(CODE_LENGTH))


def normalise(code: str) -> str:
    """Forgive spacing and case. A seller typing 'a2 c4' on a phone should not
    fail a delivery over formatting."""
    return "".join(code.split()).upper()


def hash_code(code: str, listing_id: str) -> str:
    """Keyed digest, bound to the listing. Only this ever reaches the database."""
    msg = f"{listing_id}:{normalise(code)}".encode()
    return hmac.new(_pepper(), msg, hashlib.sha256).hexdigest()


def verify_code(code: str, listing_id: str, code_hash: str) -> bool:
    """Constant-time comparison, so response timing leaks nothing."""
    if not code or not code_hash:
        return False
    return hmac.compare_digest(hash_code(code, listing_id), code_hash)
