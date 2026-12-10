"""Zincir yönetimi: blok ekleme, çatallanma seçimi, işlem havuzu, madencilik.

Çatallanma (fork) seçimi: Düğüm bildiği tüm geçerli blokları saklar. Ana
zincir, toplam işi (her blok için ``2**zorluk``) en büyük olan daldır. Bir yan
dal ana zincirden daha fazla iş biriktirirse zincir o dala geçer
(yeniden düzenleme / reorg). Terk edilen bloklardaki işlemler havuza geri
döner. Eşit işte ilk görülen dal korunur.

Not: Yan dal blokları doğrulanırken o dalın durumu genesis'ten yeniden
hesaplanır. Bu basit ve güvenli bir yöntemdir; büyük zincirlerde durum
anlık görüntüleri (snapshot) ile hızlandırılabilir.
"""

from __future__ import annotations

import time
from dataclasses import replace
from typing import Callable, Literal

from ..consensus import (
    ChainParams,
    block_work,
    expected_difficulty,
    median_time_past,
    mine,
    validate_block,
)
from ..crypto import sha3_256
from ..transactions import Transaction, TransactionError, create_coinbase
from .block import ZERO_HASH, Block, BlockError, build_block
from .state import State
from .storage import SQLiteBlockStore

AddResult = Literal["extended", "side", "reorg"]


class ChainIntegrityError(BlockError):
    """Kayıtlı zincir doğrulanamadı."""


def make_genesis(params: ChainParams) -> Block:
    """Genesis bloğu. Merkle kökü alanı zincir adına bağlanır; böylece farklı
    ağların genesis özetleri (ve tüm zincirleri) birbirinden ayrılır."""
    block = build_block(
        height=0,
        prev_hash=ZERO_HASH,
        transactions=[],
        timestamp=params.genesis_timestamp,
        difficulty=0,
    )
    tag = sha3_256(b"QSC genesis:" + params.name.encode()).hex()
    return replace(block, header=replace(block.header, merkle_root=tag))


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
        self.blocks: list[Block] = [self.genesis]  # ana zincir
        self.index: dict[str, Block] = {self.genesis.hash: self.genesis}  # bilinen tüm bloklar
        self.total_work: dict[str, int] = {self.genesis.hash: 0}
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
        return self.index.get(block_hash)

    def is_main_chain(self, block_hash: str) -> bool:
        b = self.index.get(block_hash)
        return b is not None and b.height <= self.height and self.blocks[b.height].hash == block_hash

    def balance(self, address: str) -> int:
        return self.state.balance(address)

    def next_nonce(self, address: str) -> int:
        """Bekleyen işlemler dahil, bu adresin bir sonraki nonce'u."""
        return self._pending_state().nonce(address)

    def _branch(self, tip_hash: str) -> list[Block]:
        """Genesis'ten verilen bloğa kadar olan dal."""
        branch = []
        h = tip_hash
        while h != ZERO_HASH:
            b = self.index[h]
            branch.append(b)
            h = b.header.prev_hash
        branch.reverse()
        return branch

    def _replay(self, branch: list[Block]) -> State:
        state = State()
        chain = branch[:1]
        for b in branch[1:]:
            state = validate_block(b, chain, state, self.params, now=b.header.timestamp)
            chain.append(b)
        return state

    # ---- blok ekleme ------------------------------------------------------
    def add_block(self, block: Block) -> AddResult:
        """Bloğu doğrular ve ekler.

        Dönüş: ``"extended"`` ana zincir uzadı, ``"side"`` yan dala eklendi,
        ``"reorg"`` yan dal ağır bastı ve ana zincir değişti.
        """
        result = self._accept(block, now=self.now())
        if self.store is not None:
            self.store.append(block)
        self._persist_mempool()
        return result

    def _accept(self, block: Block, now: int) -> AddResult:
        if block.hash in self.index:
            raise BlockError("Blok zaten biliniyor")
        parent = self.index.get(block.header.prev_hash)
        if parent is None:
            raise BlockError("Önceki blok bilinmiyor (yetim blok)")

        if parent.hash == self.tip.hash:
            new_state = validate_block(block, self.blocks, self.state, self.params, now)
            self._register(block, parent)
            self.blocks.append(block)
            self.state = new_state
            self._remove_confirmed(block.transactions)
            self._prune_mempool()
            return "extended"

        branch = self._branch(parent.hash)
        new_state = validate_block(block, branch, self._replay(branch), self.params, now)
        self._register(block, parent)
        if self.total_work[block.hash] <= self.total_work[self.tip.hash]:
            return "side"
        self._reorg(branch + [block], new_state)
        return "reorg"

    def _register(self, block: Block, parent: Block) -> None:
        self.index[block.hash] = block
        self.total_work[block.hash] = self.total_work[parent.hash] + block_work(
            block.header.difficulty
        )

    def _reorg(self, new_chain: list[Block], new_state: State) -> None:
        fork = 0
        while (
            fork < min(len(new_chain), len(self.blocks))
            and new_chain[fork].hash == self.blocks[fork].hash
        ):
            fork += 1
        abandoned = self.blocks[fork:]
        self.blocks = new_chain
        self.state = new_state
        # Terk edilen bloklardaki işlemler havuza geri döner (geçerliyse).
        returned = {
            tx.txid: tx for b in abandoned for tx in b.transactions if not tx.is_coinbase
        }
        self.mempool = {**returned, **self.mempool}
        for b in new_chain[fork:]:
            self._remove_confirmed(b.transactions)
        self._prune_mempool()

    def _remove_confirmed(self, txs) -> None:
        for tx in txs:
            self.mempool.pop(tx.txid, None)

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
                self._accept(block, now=block.header.timestamp)
        except ChainIntegrityError:
            raise
        except (BlockError, ValueError, KeyError, TypeError) as exc:
            raise ChainIntegrityError(f"Kayıtlı zincir doğrulanamadı: {exc}") from exc

    def verify_integrity(self) -> None:
        """Ana zinciri genesis'ten itibaren yeniden doğrular."""
        if self.blocks[0].hash != self.genesis.hash:
            raise ChainIntegrityError("Genesis bloğu değiştirilmiş")
        chain = [self.genesis]
        state = State()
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
        """İşlemi doğrular ve havuza ekler. İşlem kimliğini döndürür.

        Konsensüs kurallarına ek olarak havuz politikası uygulanır: en düşük
        ücret, en eski işlem yaşı ve havuz boyutu. Havuz doluysa yeni işlem
        yalnızca en düşük ücretli işlemden yüksek ücret ödüyorsa girer.
        """
        p = self.params
        if tx.is_coinbase:
            raise TransactionError("Coinbase işlemi havuza eklenemez")
        if tx.txid in self.mempool:
            raise TransactionError("İşlem zaten havuzda")
        if tx.chain_id != p.name:
            raise TransactionError(f"İşlem başka bir zincire ait: {tx.chain_id}")
        tx.validate_structure()
        now = self.now()
        if tx.timestamp > now + p.max_future_drift:
            raise TransactionError("İşlem zaman damgası gelecekte")
        if tx.timestamp < now - p.tx_max_age:
            raise TransactionError("İşlem çok eski")
        if tx.fee < p.min_fee:
            raise TransactionError(f"Ücret çok düşük (en az {p.min_fee} birim)")
        self._pending_state().apply_transaction(tx)

        if len(self.mempool) >= p.max_mempool_size:
            lowest = min(self.mempool.values(), key=lambda t: t.fee)
            if tx.fee <= lowest.fee:
                raise TransactionError("Havuz dolu ve ücret yetersiz")
            del self.mempool[lowest.txid]
        self.mempool[tx.txid] = tx
        self._prune_mempool()
        self._persist_mempool()
        return tx.txid

    def _prune_mempool(self) -> None:
        """Artık uygulanamayan işlemleri (çift harcama, eski nonce) atar."""
        state = self.state.copy()
        kept: dict[str, Transaction] = {}
        pending = sorted(self.mempool.values(), key=lambda t: (t.sender, t.nonce))
        for tx in pending:
            try:
                state.apply_transaction(tx)
                kept[tx.txid] = tx
            except TransactionError:
                pass
        self.mempool = {txid: tx for txid, tx in self.mempool.items() if txid in kept}

    def _persist_mempool(self) -> None:
        if self.store is not None:
            self.store.save_mempool(self.mempool.values())

    def _load_mempool(self) -> None:
        """Kayıtlı bekleyen işlemleri yeniden doğrulayarak yükler."""
        for data in self.store.load_mempool():
            try:
                self.submit_transaction(Transaction.from_dict(data))
            except TransactionError:
                continue
        self._persist_mempool()

    # ---- madencilik -------------------------------------------------------
    def select_transactions(self) -> list[Transaction]:
        """Bloğa girecek işlemleri seçer: her adımda o an uygulanabilir olan
        en yüksek ücretli işlem alınır (aynı göndericinin nonce sırası korunur)."""
        state = self.state.copy()
        remaining = list(self.mempool.values())
        selected: list[Transaction] = []
        limit = self.params.max_block_transactions - 1
        while remaining and len(selected) < limit:
            ready = [
                tx for tx in remaining
                if tx.nonce == state.nonce(tx.sender)
            ]
            if not ready:
                break
            best = max(ready, key=lambda t: (t.fee, -t.timestamp))
            remaining.remove(best)
            try:
                state.apply_transaction(best)
                selected.append(best)
            except TransactionError:
                continue
        return selected

    def create_block_template(self, miner_address: str, timestamp: int | None = None) -> Block:
        ts = self.now() if timestamp is None else timestamp
        ts = max(ts, median_time_past(self.blocks, self.params) + 1)
        selected = self.select_transactions()
        fees = sum(tx.fee for tx in selected)
        height = self.height + 1
        coinbase = create_coinbase(
            miner_address, self.params.block_reward + fees, height, ts, self.params.name
        )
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
