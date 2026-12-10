"""Zincir genelinde kullanılan özet (hash) fonksiyonları."""

import hashlib


def sha3_256(data: bytes) -> bytes:
    """SHA3-256 özeti döndürür (32 bayt)."""
    return hashlib.sha3_256(data).digest()
