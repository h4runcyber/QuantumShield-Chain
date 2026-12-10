"""Blok ve blok başlığı."""

from __future__ import annotations

from dataclasses import dataclass, replace

from ..crypto import sha3_256
from ..encoding import canonical_json
from ..transactions import Transaction, TransactionError
from .merkle import merkle_root

BLOCK_VERSION = 1
ZERO_HASH = "00" * 32


class BlockError(TransactionError):
    """Blok geçersiz."""


@dataclass(frozen=True)
class BlockHeader:
    height: int
    prev_hash: str
    merkle_root: str
    timestamp: int
    difficulty: int  # hash'in başında olması gereken sıfır bit sayısı
    nonce: int = 0
    version: int = BLOCK_VERSION

    def prefix_bytes(self) -> bytes:
        """``nonce`` hariç başlık. Madencilikte bir kez hesaplanır."""
        return canonical_json(
            {
                "version": self.version,
                "height": self.height,
                "prev_hash": self.prev_hash,
                "merkle_root": self.merkle_root,
                "timestamp": self.timestamp,
                "difficulty": self.difficulty,
            }
        )

    @staticmethod
    def hash_with_nonce(prefix: bytes, nonce: int) -> bytes:
        return sha3_256(prefix + nonce.to_bytes(8, "big"))

    @property
    def hash_bytes(self) -> bytes:
        return self.hash_with_nonce(self.prefix_bytes(), self.nonce)

    @property
    def hash(self) -> str:
        return self.hash_bytes.hex()

    def to_dict(self) -> dict:
        return {
            "version": self.version,
            "height": self.height,
            "prev_hash": self.prev_hash,
            "merkle_root": self.merkle_root,
            "timestamp": self.timestamp,
            "difficulty": self.difficulty,
            "nonce": self.nonce,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "BlockHeader":
        h = cls(**{k: d[k] for k in (
            "version", "height", "prev_hash", "merkle_root", "timestamp", "difficulty", "nonce"
        )})
        for name in ("version", "height", "timestamp", "difficulty", "nonce"):
            v = getattr(h, name)
            if type(v) is not int or v < 0:
                raise BlockError(f"Başlık alanı geçersiz: {name}")
        if h.nonce >= 2**64:
            raise BlockError("Nonce 64 biti aşıyor")
        return h


@dataclass(frozen=True)
class Block:
    header: BlockHeader
    transactions: tuple[Transaction, ...]

    @property
    def hash(self) -> str:
        return self.header.hash

    @property
    def height(self) -> int:
        return self.header.height

    def compute_merkle_root(self) -> str:
        return merkle_root([bytes.fromhex(tx.txid) for tx in self.transactions]).hex()

    def with_nonce(self, nonce: int) -> "Block":
        return replace(self, header=replace(self.header, nonce=nonce))

    def to_dict(self) -> dict:
        return {
            "header": self.header.to_dict(),
            "transactions": [tx.to_dict() for tx in self.transactions],
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Block":
        try:
            header = BlockHeader.from_dict(d["header"])
            txs = tuple(Transaction.from_dict(t) for t in d["transactions"])
        except (KeyError, TypeError, ValueError) as exc:
            raise BlockError(f"Bozuk blok verisi: {exc}") from exc
        return cls(header, txs)


def build_block(
    height: int,
    prev_hash: str,
    transactions: list[Transaction],
    timestamp: int,
    difficulty: int,
) -> Block:
    """Nonce'u henüz bulunmamış (madencilik bekleyen) bir blok oluşturur."""
    txs = tuple(transactions)
    root = merkle_root([bytes.fromhex(tx.txid) for tx in txs]).hex()
    return Block(BlockHeader(height, prev_hash, root, timestamp, difficulty), txs)


def block_size(block: Block) -> int:
    """Bloğun kanonik serileştirilmiş boyutu (bayt)."""
    return len(canonical_json(block.to_dict()))
