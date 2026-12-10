"""Proof of Work.

Bir blok, başlık özetinin (SHA3-256) ilk ``difficulty`` biti sıfır ise
geçerlidir; yani özet tamsayı olarak ``2**(256 - difficulty)`` değerinden
küçük olmalıdır. Zorluk bir arttıkça ortalama gereken deneme sayısı iki katına
çıkar.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..blockchain.block import Block


def target_for(difficulty: int) -> int:
    if not 0 <= difficulty <= 256:
        raise ValueError("Zorluk 0-256 arasında olmalı")
    return 1 << (256 - difficulty)


def check_pow(block: "Block") -> bool:
    return int.from_bytes(block.header.hash_bytes, "big") < target_for(block.header.difficulty)


def mine(block: "Block", start_nonce: int = 0, max_tries: int | None = None) -> "Block | None":
    """Geçerli bir nonce bulana kadar dener. Bulamazsa ``None`` döner."""
    header = block.header
    prefix = header.prefix_bytes()
    target = target_for(header.difficulty)
    nonce = start_nonce
    end = 2**64 if max_tries is None else min(2**64, start_nonce + max_tries)
    hash_with_nonce = header.hash_with_nonce
    while nonce < end:
        if int.from_bytes(hash_with_nonce(prefix, nonce), "big") < target:
            return block.with_nonce(nonce)
        nonce += 1
    return None
