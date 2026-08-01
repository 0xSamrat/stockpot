"""Encryption at rest for POS access tokens.

`docs/01-ARCHITECTURE.md` lists "POS access tokens encrypted at rest" as a
security note worth 30 seconds in the demo. This module is what makes that
claim true. Do not say it on stage without this wired up.

Design, and why:

- **Fernet** (AES-128-CBC + HMAC-SHA256, from `cryptography`). Authenticated,
  so a tampered ciphertext fails loudly instead of decrypting to rubbish.
- **`MultiFernet` for rotation.** `ENCRYPTION_KEY` takes a comma-separated
  list. The FIRST key encrypts; every key is tried on decrypt. So rotating is:
  put the new key first, leave the old one behind it, re-save the rows, then
  drop the old key. "How do you rotate?" is a fair question and this is a real
  answer.
- **Missing key raises, it does not silently fall back to plaintext.** A
  fallback would mean the one time you forget the key is the one time your
  secrets land in the database in the clear — and everything would look fine.
- **The key lives in `.env`, never in git.** `.gitignore` covers `.env`.
"""

from __future__ import annotations

from functools import lru_cache

import structlog
from cryptography.fernet import Fernet, InvalidToken, MultiFernet

from app.config import get_settings

log = structlog.get_logger("app.security.crypto")


class EncryptionNotConfigured(RuntimeError):
    """No ENCRYPTION_KEY. Raised rather than storing a secret in the clear."""

    def __init__(self) -> None:
        super().__init__(
            "ENCRYPTION_KEY is not set, so a secret cannot be stored safely. "
            "Generate one with:  uv run python -m app.security.crypto  "
            "then put it in .env. Refusing to write plaintext."
        )


class DecryptionFailed(RuntimeError):
    """Ciphertext did not decrypt under any configured key.

    Usually means the key was rotated out, or the value was tampered with.
    """


def generate_key() -> str:
    """A fresh Fernet key, url-safe base64."""
    return Fernet.generate_key().decode()


@lru_cache
def _cipher() -> MultiFernet:
    raw = (get_settings().encryption_key or "").strip()
    if not raw:
        raise EncryptionNotConfigured
    keys = [k.strip() for k in raw.split(",") if k.strip()]
    if not keys:
        raise EncryptionNotConfigured
    try:
        return MultiFernet([Fernet(k) for k in keys])
    except (ValueError, TypeError) as exc:
        raise EncryptionNotConfigured from exc


def is_configured() -> bool:
    """For the startup banner, so a missing key is visible before it bites."""
    try:
        _cipher()
    except EncryptionNotConfigured:
        return False
    return True


def encrypt(plaintext: str) -> str:
    """Encrypt with the primary (first) key."""
    if not plaintext:
        raise ValueError("refusing to encrypt an empty value")
    return _cipher().encrypt(plaintext.encode()).decode()


def decrypt(ciphertext: str) -> str:
    """Decrypt, trying every configured key so rotation keeps old rows readable."""
    try:
        return _cipher().decrypt(ciphertext.encode()).decode()
    except InvalidToken as exc:
        raise DecryptionFailed(
            "could not decrypt under any configured key — was ENCRYPTION_KEY "
            "rotated without re-saving these rows?"
        ) from exc


def rotate(ciphertext: str) -> str:
    """Re-encrypt an existing value under the primary key.

    Used by a rotation pass: read every row, `rotate()` it, write it back,
    then remove the retired key from ENCRYPTION_KEY.
    """
    return _cipher().rotate(ciphertext.encode()).decode()


if __name__ == "__main__":  # pragma: no cover - operator convenience
    print(generate_key())
