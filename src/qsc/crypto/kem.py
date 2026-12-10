"""ML-KEM (FIPS 203) anahtar kapsülleme.

İki düğüm, açık bir kanal üzerinden ortak bir 32 baytlık gizli anahtar
üzerinde anlaşmak için kullanır. Bu gizli anahtar daha sonra simetrik
şifreleme (AES-256-GCM) için türetilir; bkz. ``hybrid.py``.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ._oqs import oqs
from .errors import DecryptionError, InvalidKeyError

DEFAULT_KEM_ALG = "ML-KEM-768"  # NIST güvenlik seviyesi 3
SUPPORTED_KEM_ALGS = ("ML-KEM-512", "ML-KEM-768", "ML-KEM-1024")


def _check_alg(alg: str) -> None:
    if alg not in SUPPORTED_KEM_ALGS:
        raise InvalidKeyError(f"Desteklenmeyen KEM algoritması: {alg}")


@dataclass(frozen=True)
class KemKeyPair:
    algorithm: str
    public_key: bytes
    secret_key: bytes = field(repr=False)

    def __post_init__(self) -> None:
        _check_alg(self.algorithm)
        with oqs.KeyEncapsulation(self.algorithm) as k:
            if len(self.public_key) != k.details["length_public_key"]:
                raise InvalidKeyError("Açık anahtar boyutu hatalı")
            if len(self.secret_key) != k.details["length_secret_key"]:
                raise InvalidKeyError("Gizli anahtar boyutu hatalı")

    def decapsulate(self, ciphertext: bytes) -> bytes:
        return decapsulate(self.algorithm, self.secret_key, ciphertext)


def generate_kem_keypair(algorithm: str = DEFAULT_KEM_ALG) -> KemKeyPair:
    _check_alg(algorithm)
    with oqs.KeyEncapsulation(algorithm) as k:
        public_key = k.generate_keypair()
        secret_key = k.export_secret_key()
    return KemKeyPair(algorithm, bytes(public_key), bytes(secret_key))


def encapsulate(algorithm: str, public_key: bytes) -> tuple[bytes, bytes]:
    """Alıcının açık anahtarına karşı (şifreli_metin, ortak_gizli) üretir."""
    _check_alg(algorithm)
    with oqs.KeyEncapsulation(algorithm) as k:
        if len(public_key) != k.details["length_public_key"]:
            raise InvalidKeyError("Açık anahtar boyutu hatalı")
        ciphertext, shared_secret = k.encap_secret(public_key)
    return bytes(ciphertext), bytes(shared_secret)


def decapsulate(algorithm: str, secret_key: bytes, ciphertext: bytes) -> bytes:
    """Şifreli metinden ortak gizli anahtarı çıkarır.

    ML-KEM "örtük reddetme" kullanır: bozuk bir şifreli metin hata vermez,
    rastgele görünen farklı bir gizli değer döndürür. Bozulma, bu değerle
    yapılan AEAD şifre çözme adımında yakalanır.
    """
    _check_alg(algorithm)
    with oqs.KeyEncapsulation(algorithm, secret_key) as k:
        if len(ciphertext) != k.details["length_ciphertext"]:
            raise DecryptionError("Şifreli metin boyutu hatalı")
        return bytes(k.decap_secret(ciphertext))
