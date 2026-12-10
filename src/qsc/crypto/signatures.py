"""ML-DSA (FIPS 204) dijital imzaları.

Her imza, protokol sürümünü ve kullanım amacını ayırt eden bir bağlam dizesi
(context string) ile atılır. Böylece örneğin bir işlem için atılan imza başka
bir mesaj türü için yeniden kullanılamaz (domain separation).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ._oqs import oqs
from .errors import InvalidKeyError

DEFAULT_SIG_ALG = "ML-DSA-65"  # NIST güvenlik seviyesi 3
SUPPORTED_SIG_ALGS = ("ML-DSA-44", "ML-DSA-65", "ML-DSA-87")

# Bağlam dizesi en fazla 255 bayt olabilir (FIPS 204).
DEFAULT_CONTEXT = b"QSC-v1"


def _check_alg(alg: str) -> None:
    if alg not in SUPPORTED_SIG_ALGS:
        raise InvalidKeyError(f"Desteklenmeyen imza algoritması: {alg}")


def _check_context(context: bytes) -> None:
    if len(context) > 255:
        raise ValueError("Bağlam dizesi 255 baytı geçemez")


@dataclass(frozen=True)
class SignatureKeyPair:
    """ML-DSA anahtar çifti. Gizli anahtar ``repr`` içinde gösterilmez."""

    algorithm: str
    public_key: bytes
    secret_key: bytes = field(repr=False)

    def __post_init__(self) -> None:
        _check_alg(self.algorithm)
        with oqs.Signature(self.algorithm) as s:
            if len(self.public_key) != s.details["length_public_key"]:
                raise InvalidKeyError("Açık anahtar boyutu hatalı")
            if len(self.secret_key) != s.details["length_secret_key"]:
                raise InvalidKeyError("Gizli anahtar boyutu hatalı")

    def sign(self, message: bytes, context: bytes = DEFAULT_CONTEXT) -> bytes:
        return sign(self.algorithm, self.secret_key, message, context)

    def verify(self, message: bytes, signature: bytes, context: bytes = DEFAULT_CONTEXT) -> bool:
        return verify(self.algorithm, self.public_key, message, signature, context)


def generate_signing_keypair(algorithm: str = DEFAULT_SIG_ALG) -> SignatureKeyPair:
    """Yeni bir ML-DSA anahtar çifti üretir."""
    _check_alg(algorithm)
    with oqs.Signature(algorithm) as s:
        public_key = s.generate_keypair()
        secret_key = s.export_secret_key()
    return SignatureKeyPair(algorithm, bytes(public_key), bytes(secret_key))


def sign(algorithm: str, secret_key: bytes, message: bytes, context: bytes = DEFAULT_CONTEXT) -> bytes:
    """Mesajı ML-DSA ile imzalar."""
    _check_alg(algorithm)
    _check_context(context)
    with oqs.Signature(algorithm, secret_key) as s:
        return bytes(s.sign_with_ctx_str(message, context))


def verify(
    algorithm: str,
    public_key: bytes,
    message: bytes,
    signature: bytes,
    context: bytes = DEFAULT_CONTEXT,
) -> bool:
    """İmzayı doğrular. Geçersiz girişlerde istisna yerine ``False`` döner."""
    if algorithm not in SUPPORTED_SIG_ALGS or len(context) > 255:
        return False
    with oqs.Signature(algorithm) as s:
        if len(public_key) != s.details["length_public_key"]:
            return False
        if len(signature) > s.details["length_signature"]:
            return False
        try:
            return bool(s.verify_with_ctx_str(message, signature, context, public_key))
        except Exception:
            return False
