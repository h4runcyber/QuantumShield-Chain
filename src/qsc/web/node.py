"""Web arayüzünün arkasındaki düğüm: zincir + yerel cüzdanlar + kilit.

Cüzdanlar bellekte tutulur ve sunucu kapanınca kaybolur. Arayüz yerel
geliştirme ve gösterim içindir; varsayılan olarak yalnızca 127.0.0.1'e bağlanır.
"""

from __future__ import annotations

import threading
import time
from decimal import Decimal, InvalidOperation

from ..blockchain import Block, Blockchain
from ..transactions import COIN, Transaction, TransactionError, create_transaction
from ..wallet import Wallet
from .explorer import ExplorerIndex


def to_units(value) -> int:
    try:
        d = Decimal(str(value)) * COIN
    except InvalidOperation as exc:
        raise TransactionError(f"Geçersiz miktar: {value}") from exc
    if d != d.to_integral_value() or d < 0:
        raise TransactionError("Miktar en fazla 6 ondalık basamak olabilir ve negatif olamaz")
    return int(d)


def fmt(units: int) -> str:
    return f"{Decimal(units) / COIN:f}"


class Node:
    def __init__(self, chain: Blockchain, p2p=None):
        self.chain = chain
        self.p2p = p2p  # isteğe bağlı qsc.network.P2PNode
        self.wallets: dict[str, Wallet] = {}
        # P2P düğümüyle aynı kilit: zincire iki iş parçacığından erişiliyor
        self.lock = p2p.chain_lock if p2p is not None else threading.RLock()
        self.started = time.time()
        self.last_mining: dict | None = None
        self.explorer = ExplorerIndex(chain)  # gezgin için işlem/adres indeksi

    # ---- cüzdanlar --------------------------------------------------------
    def create_wallet(self, label: str) -> Wallet:
        label = label.strip()
        if not label or len(label) > 32:
            raise ValueError("Etiket 1-32 karakter olmalı")
        with self.lock:
            if label in self.wallets:
                raise ValueError("Bu etiketle bir cüzdan zaten var")
            w = Wallet.create(label=label)
            self.wallets[label] = w
            return w

    def wallet(self, label: str) -> Wallet:
        try:
            return self.wallets[label]
        except KeyError:
            raise ValueError(f"Cüzdan bulunamadı: {label}") from None

    def wallet_info(self, w: Wallet) -> dict:
        return {
            "label": w.label,
            "address": w.address,
            "balance": fmt(self.chain.balance(w.address)),
            "pending_nonce": self.chain.next_nonce(w.address),
            "signature_algorithm": w.signing.algorithm,
            "kem_algorithm": w.encryption.algorithm,
        }

    # ---- işlemler ---------------------------------------------------------
    def send(self, from_label: str, to_address: str, amount, fee=0, memo: str = "") -> Transaction:
        with self.lock:
            w = self.wallet(from_label)
            tx = create_transaction(
                w, to_address, to_units(amount), to_units(fee),
                self.chain.next_nonce(w.address), memo=memo, chain_id=self.chain.params.name,
                timestamp=self.chain.now(),
            )
            self.chain.submit_transaction(tx)
        if self.p2p is not None:
            from ..network import protocol as P

            self.p2p._remember_tx(tx.txid)
            self.p2p.call_soon(self.p2p._broadcast({"type": P.NEW_TX, "tx": tx.to_dict()}))
        return tx

    def mine(self, miner_label: str, count: int = 1) -> list[Block]:
        if not 1 <= count <= 20:
            raise ValueError("Tek seferde 1-20 blok kazılabilir")
        with self.lock:
            w = self.wallet(miner_label)
            blocks = []
            start = time.perf_counter()
            for _ in range(count):
                blocks.append(self.chain.mine_block(w.address))
            elapsed = time.perf_counter() - start
            hashes = sum(b.header.nonce + 1 for b in blocks)
            self.last_mining = {
                "blocks": count,
                "seconds": round(elapsed, 3),
                "hashes": hashes,
                "hash_rate": round(hashes / elapsed) if elapsed > 0 else None,
            }
        if self.p2p is not None:
            for b in blocks:
                self.p2p.call_soon(self.p2p.announce_block(b))
        return blocks

    # ---- görünümler -------------------------------------------------------
    def status(self) -> dict:
        c = self.chain
        supply = sum(c.state.balances.values())
        recent = c.blocks[-11:]
        avg_time = None
        if len(recent) > 2:
            avg_time = round(
                (recent[-1].header.timestamp - recent[1].header.timestamp) / (len(recent) - 2), 2
            )
        return {
            "network": c.params.name,
            "height": c.height,
            "tip": c.tip.hash,
            "difficulty": expected_next_difficulty(c),
            "mempool": len(c.mempool),
            "known_blocks": len(c.index),
            "total_supply": fmt(supply),
            "block_reward": fmt(c.params.block_reward),
            "avg_block_time": avg_time,
            "target_block_time": c.params.target_block_time,
            "last_mining": self.last_mining,
            "peers": len(self.p2p.peers) if self.p2p is not None else None,
            "uptime": round(time.time() - self.started),
        }


def expected_next_difficulty(chain: Blockchain) -> int:
    from ..consensus import expected_difficulty

    return expected_difficulty(chain.blocks, chain.params)


def tx_view(tx: Transaction) -> dict:
    return {
        "txid": tx.txid,
        "coinbase": tx.is_coinbase,
        "sender": tx.sender,
        "recipient": tx.recipient,
        "amount": fmt(tx.amount),
        "fee": fmt(tx.fee),
        "nonce": tx.nonce,
        "timestamp": tx.timestamp,
        "memo": tx.memo,
        "algorithm": tx.sender_algorithm or None,
        "signature_bytes": len(tx.signature),
        "public_key_bytes": len(tx.sender_public_key),
    }


def block_summary(b: Block) -> dict:
    return {
        "height": b.height,
        "hash": b.hash,
        "timestamp": b.header.timestamp,
        "difficulty": b.header.difficulty,
        "nonce": b.header.nonce,
        "transactions": len(b.transactions),
        "miner": b.transactions[0].recipient if b.transactions else None,
    }


def block_view(b: Block, main_chain: bool) -> dict:
    return {
        **block_summary(b),
        "prev_hash": b.header.prev_hash,
        "merkle_root": b.header.merkle_root,
        "main_chain": main_chain,
        "txs": [tx_view(t) for t in b.transactions],
    }
