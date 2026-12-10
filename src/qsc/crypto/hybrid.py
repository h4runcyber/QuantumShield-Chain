"""ML-KEM + AES-256-GCM ile açık anahtarlı şifreleme (KEM-DEM yapısı).

``seal`` alıcının ML-KEM açık anahtarıyla bir mesajı şifreler, ``open_sealed``
alıcının gizli anahtarıyla çözer. Ortak gizli değer HKDF-SHA3-256 ile AES
anahtarına türetilir. P2P katmanı düğümler arası şifreli iletişim için bunu
kullanacak.

Paket biçimi (bayt dizisi)::

    sürüm(1) | kem_şifreli_metin | nonce(12) | aes_gcm_şifreli_metin+etiket
"""

from __future__ import annotations

import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from ._oqs import oqs
from .errors import DecryptionError
from .kem import DEFAULT_KEM_ALG, KemKeyPair, decapsulate, encapsulate

VERSION = 1
_NONCE_LEN = 12
_INFO = b"QSC-v1 hybrid ML-KEM AES-256-GCM"


def _derive_key(shared_secret: bytes, kem_ciphertext: bytes) -> bytes:
    return HKDF(
        algorithm=hashes.SHA3_256(),
        length=32,
        salt=kem_ciphertext,
        info=_INFO,
    ).derive(shared_secret)


def seal(
    recipient_public_key: bytes,
    plaintext: bytes,
    associated_data: bytes = b"",
    algorithm: str = DEFAULT_KEM_ALG,
) -> bytes:
    kem_ct, shared = encapsulate(algorithm, recipient_public_key)
    key = _derive_key(shared, kem_ct)
    nonce = os.urandom(_NONCE_LEN)
    ct = AESGCM(key).encrypt(nonce, plaintext, associated_data)
    return bytes([VERSION]) + kem_ct + nonce + ct


def open_sealed(recipient: KemKeyPair, package: bytes, associated_data: bytes = b"") -> bytes:
    with oqs.KeyEncapsulation(recipient.algorithm) as k:
        ct_len = k.details["length_ciphertext"]
    if len(package) < 1 + ct_len + _NONCE_LEN + 16 or package[0] != VERSION:
        raise DecryptionError("Geçersiz paket")
    kem_ct = package[1 : 1 + ct_len]
    nonce = package[1 + ct_len : 1 + ct_len + _NONCE_LEN]
    body = package[1 + ct_len + _NONCE_LEN :]
    shared = decapsulate(recipient.algorithm, recipient.secret_key, kem_ct)
    key = _derive_key(shared, kem_ct)
    try:
        return AESGCM(key).decrypt(nonce, body, associated_data)
    except InvalidTag as exc:
        raise DecryptionError("Bütünlük doğrulaması başarısız") from exc
