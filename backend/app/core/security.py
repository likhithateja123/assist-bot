import base64
import hashlib
import hmac
import secrets
from typing import Optional
from urllib.parse import urlparse

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings


class EncryptionError(RuntimeError):
    """Raised when ENCRYPTION_KEY is missing, invalid, or decryption fails."""


def _build_fernet(raw_key: Optional[str] = None) -> Fernet:
    key = (raw_key if raw_key is not None else get_settings().encryption_key).strip()
    if not key:
        raise EncryptionError(
            "ENCRYPTION_KEY is not configured. Generate one with: "
            "python -c \"from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())\""
        )
    try:
        return Fernet(key.encode("utf-8"))
    except Exception as exc:
        raise EncryptionError(
            "ENCRYPTION_KEY is not a valid URL-safe base64-encoded 32-byte Fernet key."
        ) from exc


def encrypt_secret(plaintext: str, key: Optional[str] = None) -> str:
    if not plaintext:
        raise ValueError("Cannot encrypt an empty secret.")
    fernet = _build_fernet(key)
    return fernet.encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_secret(ciphertext: str, key: Optional[str] = None) -> str:
    if not ciphertext:
        raise ValueError("Cannot decrypt an empty ciphertext.")
    fernet = _build_fernet(key)
    try:
        return fernet.decrypt(ciphertext.encode("utf-8")).decode("utf-8")
    except InvalidToken as exc:
        raise EncryptionError("Failed to decrypt stored API key with current ENCRYPTION_KEY.") from exc


def mask_api_key(api_key: str) -> str:
    cleaned = api_key.strip()
    if len(cleaned) <= 8:
        return "*" * len(cleaned)
    return f"{cleaned[:4]}...{cleaned[-4:]}"


def generate_widget_key(prefix: str = "pk_live_") -> str:
    return f"{prefix}{secrets.token_urlsafe(24)}"


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def verify_admin_key(provided_key: Optional[str]) -> bool:
    expected = get_settings().admin_api_key
    if not expected or not provided_key:
        return False
    return hmac.compare_digest(provided_key.strip(), expected.strip())


def normalize_origin(origin: str) -> str:
    parsed = urlparse(origin.strip())
    if not parsed.scheme or not parsed.netloc:
        return origin.strip().rstrip("/").lower()
    return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"


def is_origin_allowed(origin: Optional[str], allowed_origins: list[str]) -> bool:
    """Checks Origin header against tenant's allowed_origins allowlist.

    - Empty allowlist or '*' permits all origins (useful during local integration).
    - Non-browser clients without an Origin header (e.g. mobile apps / cURL) are permitted.
    - Supports exact match and subdomain wildcard like 'https://*.example.com'.
    """
    if not origin:
        return True
    if not allowed_origins:
        return True

    norm_origin = normalize_origin(origin)
    for pattern in allowed_origins:
        p = pattern.strip().lower()
        if not p:
            continue
        if p == "*":
            return True
        if "*." in p:
            parsed_p = urlparse(p)
            parsed_o = urlparse(norm_origin)
            suffix = parsed_p.netloc.replace("*.", ".", 1)
            if parsed_p.scheme == parsed_o.scheme and parsed_o.netloc.endswith(suffix):
                return True
        elif normalize_origin(p) == norm_origin:
            return True
    return False
