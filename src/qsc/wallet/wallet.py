"""Cüzdan: bir kullanıcının imza (ML-DSA) ve şifreleme (ML-KEM) anahtarları."""

from __future__ import annotations

from dataclasses import dataclass

from ..crypto import (
    DEFAULT_KEM_ALG,
    DEFAULT_SIG_ALG,
    KemKeyPair,
    SignatureKeyPair,
    generate_kem_keypair,
    generate_signing_keypair,
    open_sealed,
)
from ..crypto.signatures import DEFAULT_CONTEXT
from .address import derive_address


@dataclass(frozen=True)
class Wallet:
    signing: SignatureKeyPair
    encryption: KemKeyPair
    label: str = ""

    @classmethod
    def create(
        cls,
        label: str = "",
        sig_alg: str = DEFAULT_SIG_ALG,
        kem_alg: str = DEFAULT_KEM_ALG,
    ) -> "Wallet":
        return cls(generate_signing_keypair(sig_alg), generate_kem_keypair(kem_alg), label)

    @property
    def address(self) -> str:
        return derive_address(self.signing.public_key, self.signing.algorithm)

    @property
    def public_key(self) -> bytes:
        return self.signing.public_key

    def sign(self, message: bytes, context: bytes = DEFAULT_CONTEXT) -> bytes:
        return self.signing.sign(message, context)

    def verify(self, message: bytes, signature: bytes, context: bytes = DEFAULT_CONTEXT) -> bool:
        return self.signing.verify(message, signature, context)

    def decrypt(self, package: bytes, associated_data: bytes = b"") -> bytes:
        """``qsc.crypto.seal`` ile bu cüzdana şifrelenmiş bir mesajı çözer."""
        return open_sealed(self.encryption, package, associated_data)

    def public_info(self) -> dict:
        """Paylaşılabilir bilgiler (gizli anahtar içermez)."""
        return {
            "label": self.label,
            "address": self.address,
            "signature_algorithm": self.signing.algorithm,
            "signing_public_key": self.signing.public_key.hex(),
            "kem_algorithm": self.encryption.algorithm,
            "kem_public_key": self.encryption.public_key.hex(),
        }
