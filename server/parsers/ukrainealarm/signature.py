"""Webhook signature check, per https://api.ukrainealarm.com/webhook-signature-validation.html

Headers: X-Webhook-Signature (base64), X-Webhook-Timestamp (unix seconds), X-Webhook-Key-Id,
X-Webhook-Signature-Alg (rsa-sha256). Signed string: f"{timestamp}.{raw_body}" with RSA PKCS#1 v1.5 + SHA-256.
"""

from __future__ import annotations

import base64
import binascii
import time
from typing import Mapping, Optional

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

MAX_SKEW_SECONDS = 300


class SignatureError(Exception):
    pass


def load_public_key(pem: bytes):
    if b"BEGIN CERTIFICATE" in pem:
        from cryptography import x509

        return x509.load_pem_x509_certificate(pem).public_key()
    return serialization.load_pem_public_key(pem)


def verify(public_key, headers: Mapping[str, str], raw_body: bytes, now: Optional[float] = None) -> str:
    """Raise SignatureError if the request is not valid. Returns the timestamp header on success."""
    signature = headers.get("X-Webhook-Signature")
    timestamp = headers.get("X-Webhook-Timestamp")
    algorithm = (headers.get("X-Webhook-Signature-Alg") or "").lower()

    if not signature or not timestamp:
        raise SignatureError("missing signature headers")
    if algorithm and algorithm != "rsa-sha256":
        raise SignatureError(f"unsupported algorithm {algorithm}")
    try:
        ts = int(timestamp)
    except ValueError as exc:
        raise SignatureError("bad timestamp") from exc
    if abs((now if now is not None else time.time()) - ts) > MAX_SKEW_SECONDS:
        raise SignatureError("timestamp too old or in the future")
    try:
        sig = base64.b64decode(signature, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise SignatureError("signature is not base64") from exc

    payload = timestamp.encode() + b"." + raw_body
    try:
        public_key.verify(sig, payload, padding.PKCS1v15(), hashes.SHA256())
    except InvalidSignature as exc:
        raise SignatureError("signature mismatch") from exc
    return timestamp
