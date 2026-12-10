"""Zincir yönetimi: blok ekleme, işlem havuzu (mempool), madencilik.

Bu aşamada zincir tek bir doğrusal daldır: yeni blok sadece ucu uzatabilir.
Çatallanma (fork) seçimi P2P ağ katmanıyla birlikte eklenecek.
"""

from __future__ import annotations

import time
from typing import Callable

from ..consensus import ChainParams, expected_difficulty, median_time_past, mine, validate_block
from ..transactions import Transaction, TransactionError, create_coinbase
from .block import ZERO_HASH, Block, BlockError, build_block
from .state import State
from .storage import SQLiteBlockStore


class ChainIntegrityError(BlockError):
    """Kayıtlı zincir doğrulanamadı."""


def make_genesis(params: ChainParams) -> Block:
    return build_block(
        height=0,
        prev_hash=ZERO_HASH,
        transactions=[],
        timestamp=params.genesis_timestamp,
        difficulty=0,
    )


class Blockchain:
    def __init__(
        self,
        params: ChainParams | None = None,
        store: SQLiteBlockStore | None = None,
        clock: Callable[[], float] = time.time,
    ):
        self.params = params or ChainParams()
        self.store = store
        self.clock = clock
        self.genesis = make_genesis(self.params)
        self.blocks: list[Block] = [self.genesis]
        self.state = State()
        self.mempool: dict[str, Transaction] = {}
        if store is not None:
            self._load_from_store()
            self._load_mempool()

    # ---- okuma ------------------------------------------------------------
    @property
    def tip(self) -> Block:
        return self.blocks[-1]

    @property
    def height(self) -> int:
        return self.tip.height

    def now(self) -> int:
        return int(self.clock())

    def get_block(self, height: int) -> Block:
        return self.blocks[height]

    def find_block(self, block_hash: str) -> Block | None:
        return next((b for b in self.blocks if b.hash == block_hash), None)

    def balance(self, address: str) -> int:
        return self.state.balance(address)

    def next_nonce(self, address: str) -> int:
        """Bekleyen işlemler dahil, bu adresin bir sonraki nonce'u."""
        return self._pending_state().nonce(address)

    # ---- blok ekleme ------------------------------------------------------
    def add_block(self, block: Block) -> None:
        new_state = validate_block(block, self.blocks, self.state, self.params, self.now())
        if self.store is not None:
            self.store.append(block)
        self.blocks.append(block)
        self.state = new_state
        for tx in block.transactions:
            self.mempool.pop(tx.txid, None)
        self._prune_mempool()
        self._persist_mempool()

    def _load_from_store(self) -> None:
        try:
            stored = self.store.load_all()
            if not stored:
                self.store.append(self.genesis)
                return
            if Block.from_dict(stored[0]).hash != self.genesis.hash:
                raise ChainIntegrityError("Kayıtlı genesis bloğu bu zincire ait değil")
            for data in stored[1:]:
                block = Block.from_dict(data)
                # Yüklenen bloklar geçmişte kabul edildi; gelecek zaman
                # kontrolü yükleme anına göre değil blok zamanına göre yapılır.
                self.state = validate_block(
                    block, self.blocks, self.state, self.params, now=block.header.timestamp
                )
                self.blocks.append(block)
        except ChainIntegrityError:
            raise
        except (BlockError, ValueError, KeyError, TypeError) as exc:
            raise ChainIntegrityError(
                f"Kayıtlı zincir {len(self.blocks)}. blokta doğrulanamadı: {exc}"
            ) from exc

    def verify_integrity(self) -> None:
        """Tüm zinciri genesis'ten itibaren yeniden doğrular."""
        chain = [self.genesis]
        state = State()
        if self.blocks[0].hash != self.genesis.hash:
            raise ChainIntegrityError("Genesis bloğu değiştirilmiş")
        for block in self.blocks[1:]:
            try:
                state = validate_block(block, chain, state, self.params, now=block.header.timestamp)
            except BlockError as exc:
                raise ChainIntegrityError(f"{block.height}. blok geçersiz: {exc}") from exc
            chain.append(block)
        if state != self.state:
            raise ChainIntegrityError("Hesap durumu zincirle eşleşmiyor")

    # ---- işlem havuzu -----------------------------------------------------
    def _pending_state(self) -> State:
        state = self.state.copy()
        for tx in self.mempool.values():
            try:
                state.apply_transaction(tx)
            except TransactionError:
                pass
        return state

    def submit_transaction(self, tx: Transaction) -> str:
        """İşlemi doğrular ve havuza ekler. İşlem kimliğini döndürür."""
        if tx.is_coinbase:
            raise TransactionError("Coinbase işlemi havuza eklenemez")
        if tx.txid in self.mempool:
            raise TransactionError("İşlem zaten havuzda")
        tx.validate_structure()
        if tx.timestamp > self.now() + self.params.max_future_drift:
            raise TransactionError("İşlem zaman damgası gelecekte")
        self._pending_state().apply_transaction(tx)
        self.mempool[tx.txid] = tx
        self._persist_mempool()
        return tx.txid

    def _persist_mempool(self) -> None:
        if self.store is not None:
            self.store.save_mempool(self.mempool.values())

    def _load_mempool(self) -> None:
        """Kayıtlı bekleyen işlemleri yeniden doğrulayarak yükler."""
        for data in self.store.load_mempool():
            try:
                tx = Transaction.from_dict(data)
                tx.validate_structure()
                self._pending_state().apply_transaction(tx)
                self.mempool[tx.txid] = tx
            except TransactionError:
                continue
        self._persist_mempool()

    def _prune_mempool(self) -> None:
        state = self.state.copy()
        kept: dict[str, Transaction] = {}
        for txid, tx in self.mempool.items():
            try:
                state.apply_transaction(tx)
                kept[txid] = tx
            except TransactionError:
                pass
        self.mempool = kept

    # ---- madencilik -------------------------------------------------------
    def create_block_template(self, miner_address: str, timestamp: int | None = None) -> Block:
        ts = self.now() if timestamp is None else timestamp
        ts = max(ts, median_time_past(self.blocks, self.params) + 1)
        state = self.state.copy()
        selected: list[Transaction] = []
        limit = self.params.max_block_transactions - 1
        for tx in self.mempool.values():
            if len(selected) >= limit:
                break
            try:
                state.apply_transaction(tx)
                selected.append(tx)
            except TransactionError:
                continue
        fees = sum(tx.fee for tx in selected)
        height = self.height + 1
        coinbase = create_coinbase(miner_address, self.params.block_reward + fees, height, ts)
        return build_block(
            height=height,
            prev_hash=self.tip.hash,
            transactions=[coinbase, *selected],
            timestamp=ts,
            difficulty=expected_difficulty(self.blocks, self.params),
        )

    def mine_block(self, miner_address: str, timestamp: int | None = None) -> Block:
        """Bloğu oluşturur, PoW'u çözer ve zincire ekler."""
        template = self.create_block_template(miner_address, timestamp)
        block = mine(template)
        if block is None:  # 2^64 deneme; pratikte olmaz
            raise BlockError("Nonce alanı tükendi")
        self.add_block(block)
        return block
