"""Cryptography modülü: kafes tabanlı imza (ML-DSA) ve anahtar kapsülleme (ML-KEM).

Kriptografik çekirdek sıfırdan yazılmaz; NIST FIPS 204 (ML-DSA) ve FIPS 203
(ML-KEM) uygulamaları Open Quantum Safe projesinin ``liboqs`` kütüphanesinden
gelir. Bu modül yalnızca güvenli varsayılanlarla ince bir sarmalayıcı sunar.
"""

from .errors import CryptoError, InvalidKeyError, DecryptionError
from .signatures import (
    DEFAULT_SIG_ALG,
    SUPPORTED_SIG_ALGS,
    SignatureKeyPair,
    generate_signing_keypair,
    sign,
    verify,
)
from .kem import (
    DEFAULT_KEM_ALG,
    SUPPORTED_KEM_ALGS,
    KemKeyPair,
    generate_kem_keypair,
    encapsulate,
    decapsulate,
)
from .hybrid import seal, open_sealed
from .hashing import sha3_256

__all__ = [
    "CryptoError",
    "InvalidKeyError",
    "DecryptionError",
    "DEFAULT_SIG_ALG",
    "SUPPORTED_SIG_ALGS",
    "SignatureKeyPair",
    "generate_signing_keypair",
    "sign",
    "verify",
    "DEFAULT_KEM_ALG",
    "SUPPORTED_KEM_ALGS",
    "KemKeyPair",
    "generate_kem_keypair",
    "encapsulate",
    "decapsulate",
    "seal",
    "open_sealed",
    "sha3_256",
]
