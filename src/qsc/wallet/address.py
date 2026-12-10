"""Açık anahtardan adres türetme.

Biçim: ``"QSC"`` + hex( sürüm(1) | özet(20) | sağlama(4) )

* özet    = SHA3-256(algoritma_adı | 0x00 | açık_anahtar) ilk 20 bayt
* sağlama = SHA3-256(sürüm | özet) ilk 4 bayt (yazım hatalarını yakalar)

ML-DSA açık anahtarları büyüktür (ML-DSA-65 için 1952 bayt); adres bu yüzden
anahtarın kendisi değil özetidir. İşlemler doğrulanırken açık anahtar işlemle
birlikte gönderilir ve adresle eşleştiği kontrol edilir.
"""

from __future__ import annotations

from ..crypto.hashing import sha3_256

ADDRESS_PREFIX = "QSC"
ADDRESS_VERSION = 1
_HASH_LEN = 20
_CHECKSUM_LEN = 4
_RAW_LEN = 1 + _HASH_LEN + _CHECKSUM_LEN


def derive_address(public_key: bytes, algorithm: str) -> str:
    digest = sha3_256(algorithm.encode() + b"\x00" + public_key)[:_HASH_LEN]
    body = bytes([ADDRESS_VERSION]) + digest
    checksum = sha3_256(body)[:_CHECKSUM_LEN]
    return ADDRESS_PREFIX + (body + checksum).hex()


def is_valid_address(address: str) -> bool:
    if not isinstance(address, str) or not address.startswith(ADDRESS_PREFIX):
        return False
    hex_part = address[len(ADDRESS_PREFIX):]
    if hex_part != hex_part.lower():
        return False
    try:
        raw = bytes.fromhex(hex_part)
    except ValueError:
        return False
    if len(raw) != _RAW_LEN or raw[0] != ADDRESS_VERSION:
        return False
    body, checksum = raw[:-_CHECKSUM_LEN], raw[-_CHECKSUM_LEN:]
    return sha3_256(body)[:_CHECKSUM_LEN] == checksum
