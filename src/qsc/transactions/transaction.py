"""İşlem (transaction) yapısı.

Hesap tabanlı model kullanılır: her adresin bir bakiyesi ve bir ``nonce``
sayacı vardır. ``nonce`` her işlemde bir artar; böylece aynı imzalı işlem
ikinci kez zincire eklenemez (tekrar saldırısı / replay koruması).

Miktarlar tamsayıdır; 1 QSC = 1_000_000 birim. Kayan nokta kullanılmaz.

Her işlem bir ``chain_id`` taşır ve imza bunu da kapsar; böylece test ağında
imzalanan bir işlem ana ağda (veya başka bir çatalda) yeniden oynatılamaz.

Coinbase işlemi bloğun ilk işlemidir, göndericisi ve imzası yoktur; madenciye
blok ödülünü ve ücretleri verir. ``nonce`` alanı coinbase'de blok yüksekliğini
taşır, böylece her coinbase'in özeti benzersizdir.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field, replace

from ..crypto import SUPPORTED_SIG_ALGS, sha3_256, verify
from ..crypto.errors import CryptoError
from ..encoding import canonical_json
from ..wallet.address import derive_address, is_valid_address

COIN = 1_000_000
DEFAULT_CHAIN_ID = "qsc-main"
TX_CONTEXT = b"QSC-v1/tx"
TX_VERSION = 1
MAX_AMOUNT = 21_000_000 * COIN
MAX_MEMO_BYTES = 256


class TransactionError(CryptoError):
    """İşlem geçersiz."""


@dataclass(frozen=True)
class Transaction:
    recipient: str
    amount: int
    fee: int
    nonce: int
    timestamp: int
    chain_id: str = DEFAULT_CHAIN_ID
    sender_public_key: bytes = b""  # coinbase için boş
    sender_algorithm: str = ""
    memo: str = ""
    version: int = TX_VERSION
    signature: bytes = field(default=b"", repr=False)

    # ---- kimlik ve serileştirme -------------------------------------------
    @property
    def is_coinbase(self) -> bool:
        return not self.sender_public_key

    @property
    def sender(self) -> str | None:
        if self.is_coinbase:
            return None
        return derive_address(self.sender_public_key, self.sender_algorithm)

    def _body(self) -> dict:
        return {
            "version": self.version,
            "chain_id": self.chain_id,
            "sender_public_key": self.sender_public_key.hex(),
            "sender_algorithm": self.sender_algorithm,
            "recipient": self.recipient,
            "amount": self.amount,
            "fee": self.fee,
            "nonce": self.nonce,
            "timestamp": self.timestamp,
            "memo": self.memo,
        }

    def signing_bytes(self) -> bytes:
        """İmzalanan baytlar (imza alanı hariç)."""
        return canonical_json(self._body())

    @property
    def txid(self) -> str:
        """İşlem kimliği: imza dahil tüm içeriğin SHA3-256 özeti."""
        return sha3_256(self.signing_bytes() + self.signature).hex()

    def to_dict(self) -> dict:
        return {**self._body(), "signature": self.signature.hex()}

    @classmethod
    def from_dict(cls, d: dict) -> "Transaction":
        try:
            return cls(
                version=int(d["version"]),
                chain_id=str(d["chain_id"]),
                sender_public_key=bytes.fromhex(d["sender_public_key"]),
                sender_algorithm=str(d["sender_algorithm"]),
                recipient=str(d["recipient"]),
                amount=d["amount"],
                fee=d["fee"],
                nonce=d["nonce"],
                timestamp=d["timestamp"],
                memo=str(d.get("memo", "")),
                signature=bytes.fromhex(d["signature"]),
            )
        except (KeyError, ValueError, TypeError) as exc:
            raise TransactionError(f"Bozuk işlem verisi: {exc}") from exc

    # ---- doğrulama --------------------------------------------------------
    def validate_structure(self) -> None:
        """Duruma (bakiye, nonce) bakmadan yapılabilen tüm kontroller."""
        if self.version != TX_VERSION:
            raise TransactionError("Desteklenmeyen işlem sürümü")
        for name in ("amount", "fee", "nonce", "timestamp"):
            value = getattr(self, name)
            if type(value) is not int or value < 0:
                raise TransactionError(f"{name} negatif olmayan bir tamsayı olmalı")
        if self.amount > MAX_AMOUNT or self.fee > MAX_AMOUNT:
            raise TransactionError("Miktar üst sınırı aşıyor")
        if not self.chain_id or len(self.chain_id) > 32:
            raise TransactionError("chain_id geçersiz")
        if not is_valid_address(self.recipient):
            raise TransactionError("Alıcı adresi geçersiz")
        if len(self.memo.encode()) > MAX_MEMO_BYTES:
            raise TransactionError("Not alanı çok uzun")

        if self.is_coinbase:
            if self.sender_algorithm or self.signature or self.fee:
                raise TransactionError("Coinbase işleminde gönderici, imza veya ücret olamaz")
            return

        if self.sender_algorithm not in SUPPORTED_SIG_ALGS:
            raise TransactionError("Desteklenmeyen imza algoritması")
        if self.amount == 0:
            raise TransactionError("Miktar sıfır olamaz")
        if self.sender == self.recipient:
            raise TransactionError("Kendine gönderim yapılamaz")
        if not verify(
            self.sender_algorithm,
            self.sender_public_key,
            self.signing_bytes(),
            self.signature,
            TX_CONTEXT,
        ):
            raise TransactionError("İmza geçersiz")


def create_transaction(
    wallet,
    recipient: str,
    amount: int,
    fee: int,
    nonce: int,
    memo: str = "",
    timestamp: int | None = None,
    chain_id: str = DEFAULT_CHAIN_ID,
) -> Transaction:
    """Cüzdanla imzalanmış yeni bir işlem oluşturur."""
    unsigned = Transaction(
        recipient=recipient,
        amount=amount,
        fee=fee,
        nonce=nonce,
        timestamp=int(time.time()) if timestamp is None else timestamp,
        chain_id=chain_id,
        sender_public_key=wallet.signing.public_key,
        sender_algorithm=wallet.signing.algorithm,
        memo=memo,
    )
    signature = wallet.sign(unsigned.signing_bytes(), TX_CONTEXT)
    tx = replace(unsigned, signature=signature)
    tx.validate_structure()
    return tx


def create_coinbase(
    miner_address: str,
    amount: int,
    height: int,
    timestamp: int,
    chain_id: str = DEFAULT_CHAIN_ID,
) -> Transaction:
    return Transaction(
        chain_id=chain_id,
        recipient=miner_address,
        amount=amount,
        fee=0,
        nonce=height,
        timestamp=timestamp,
    )
