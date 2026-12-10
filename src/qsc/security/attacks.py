"""Saldırı senaryoları.

Her senaryo yeni ve izole bir geliştirme zinciri kurar, gerçek bir saldırıyı
dener ve sistemin bunu engelleyip engellemediğini ``AttackResult`` olarak
döndürür. Saldırılar kod içinde kısayol kullanmaz: saldırgan, gerçek bir
düğümün dışarıdan alabileceği işlem ve blokları üretir.

Senaryolar:

1.  İmza sahteciliği: imzalı işlemin miktarı değiştirilir.
2.  Başkasının parasını harcama: saldırgan kendi anahtarıyla kurbanın adına işlem.
3.  Aynı zincirde tekrar (replay): onaylanmış işlem yeniden gönderilir.
4.  Ağlar arası tekrar: test ağı işlemi ana ağa gönderilir.
5.  Havuzda çift harcama: aynı nonce ile iki farklı işlem.
6.  Enflasyon: madenci coinbase ödülünü şişirir.
7.  Sahte Proof of Work.
8.  Zorluk hilesi: madenci kendi zorluğunu düşürür.
9.  Gelecek zaman damgası.
10. Merkle değişikliği: bloğa aynı işlemi iki kez koymak.
11. Veritabanında geçmişi değiştirme (SQLite).
12. Bellekte geçmişi değiştirme (bütünlük denetimi).
13. Azınlık hash gücüyle çift harcama (%30): dürüst zincir kazanır.
14. Çoğunluk hash gücüyle çift harcama (%51 saldırısı): PoW'un doğası gereği
    başarılı olur; bu senaryo zincirin sınırını gösterir.
"""

from __future__ import annotations

import dataclasses
import json
import random
import sqlite3
import tempfile
from pathlib import Path
from typing import Callable

from ..blockchain import Block, BlockError, Blockchain, SQLiteBlockStore, build_block
from ..consensus import expected_difficulty, mine
from ..consensus.params import DEV_PARAMS, ChainParams
from ..transactions import COIN, TransactionError, create_coinbase, create_transaction
from ..wallet import Wallet
from .audit import audit_chain
from .report import AttackResult

PARAMS = DEV_PARAMS


class Clock:
    def __init__(self, start: int = PARAMS.genesis_timestamp + 1000):
        self.t = start

    def __call__(self) -> float:
        return self.t

    def tick(self, seconds: int = 1) -> int:
        self.t += seconds
        return self.t


class Env:
    """Saldırı ortamı: kurban (alice), satıcı (bob), saldırgan (mallory)."""

    def __init__(self, params: ChainParams = PARAMS, store: SQLiteBlockStore | None = None):
        self.clock = Clock()
        self.chain = Blockchain(params, store=store, clock=self.clock)
        self.alice = Wallet.create(label="alice")
        self.bob = Wallet.create(label="bob")
        self.mallory = Wallet.create(label="mallory")
        for w in (self.alice, self.mallory):
            self.clock.tick()
            self.chain.mine_block(w.address)

    def tx(self, sender: Wallet, recipient: Wallet, amount: int, nonce: int | None = None, **kw):
        return create_transaction(
            sender,
            recipient.address,
            amount,
            kw.pop("fee", 0),
            self.chain.next_nonce(sender.address) if nonce is None else nonce,
            timestamp=kw.pop("timestamp", self.chain.now()),
            chain_id=kw.pop("chain_id", self.chain.params.name),
            **kw,
        )

    def template(self, txs=None, miner: Wallet | None = None, **header_changes) -> Block:
        self.clock.tick()
        base = self.chain.create_block_template((miner or self.mallory).address)
        if txs is not None:
            h = base.header
            base = build_block(h.height, h.prev_hash, [base.transactions[0], *txs], h.timestamp, h.difficulty)
        if header_changes:
            base = dataclasses.replace(base, header=dataclasses.replace(base.header, **header_changes))
        return base


def mine_on(chain: Blockchain, parent_hash: str, miner: Wallet, ts: int, txs=()) -> Block:
    """Herhangi bir bloğun üzerine (gizli dal dahil) geçerli blok kazar."""
    branch = chain.branch(parent_hash)
    parent = branch[-1]
    fees = sum(t.fee for t in txs)
    cb = create_coinbase(miner.address, chain.params.block_reward + fees, parent.height + 1, ts, chain.params.name)
    blk = build_block(parent.height + 1, parent.hash, [cb, *txs], ts, expected_difficulty(branch, chain.params))
    return mine(blk)


def _try_tx(env: Env, tx) -> tuple[bool, str]:
    try:
        env.chain.submit_transaction(tx)
    except TransactionError as exc:
        return True, str(exc)
    return False, "İşlem havuza kabul edildi"


def _try_block(env: Env, block: Block) -> tuple[bool, str]:
    try:
        env.chain.add_block(block)
    except BlockError as exc:
        return True, str(exc)
    return False, "Blok zincire eklendi"


# ---- 1-5: işlem saldırıları -------------------------------------------------
def forged_signature() -> AttackResult:
    env = Env()
    tx = env.tx(env.alice, env.bob, 1 * COIN)
    forged = dataclasses.replace(tx, amount=40 * COIN)
    blocked, why = _try_tx(env, forged)
    return AttackResult("İmza sahteciliği", "işlem", blocked, why)


def spend_others_funds() -> AttackResult:
    env = Env()
    # Mallory, Alice'in adresinden para çekmek ister ama sadece kendi anahtarı var.
    # Göndericiyi Alice'in açık anahtarı yapıp kendi anahtarıyla imzalar.
    unsigned = env.tx(env.mallory, env.bob, 10 * COIN)
    fake = dataclasses.replace(unsigned, sender_public_key=env.alice.public_key)
    fake = dataclasses.replace(fake, signature=env.mallory.sign(fake.signing_bytes(), b"QSC-v1/tx"))
    blocked, why = _try_tx(env, fake)
    return AttackResult("Başkasının parasını harcama", "işlem", blocked, why)


def same_chain_replay() -> AttackResult:
    env = Env()
    tx = env.tx(env.alice, env.bob, 5 * COIN)
    env.chain.submit_transaction(tx)
    env.clock.tick()
    env.chain.mine_block(env.mallory.address)
    blocked, why = _try_tx(env, tx)
    if blocked:
        # Havuzu atlayıp doğrudan bloğa koymayı da dene
        blocked, why = _try_block(env, mine(env.template([tx])))
    return AttackResult("Aynı zincirde tekrar (replay)", "işlem", blocked, why)


def cross_chain_replay() -> AttackResult:
    env = Env()
    foreign = env.tx(env.alice, env.bob, 5 * COIN, chain_id="qsc-main")
    blocked, why = _try_tx(env, foreign)
    if blocked:
        blocked, why = _try_block(env, mine(env.template([foreign])))
    return AttackResult("Ağlar arası tekrar", "işlem", blocked, why)


def mempool_double_spend() -> AttackResult:
    env = Env()
    balance = env.chain.balance(env.mallory.address)
    pay_bob = env.tx(env.mallory, env.bob, balance, nonce=0)
    pay_self = env.tx(env.mallory, Wallet.create(), balance, nonce=0)
    env.chain.submit_transaction(pay_bob)
    blocked, why = _try_tx(env, pay_self)
    if blocked:
        blocked, why = _try_block(env, mine(env.template([pay_bob, pay_self])))
    return AttackResult("Havuzda / blokta çift harcama", "işlem", blocked, why)


# ---- 6-10: blok saldırıları -------------------------------------------------
def inflation() -> AttackResult:
    env = Env()
    tmpl = env.template()
    cb = dataclasses.replace(tmpl.transactions[0], amount=1_000_000 * COIN)
    h = tmpl.header
    blk = mine(build_block(h.height, h.prev_hash, [cb], h.timestamp, h.difficulty))
    blocked, why = _try_block(env, blk)
    return AttackResult("Enflasyon (şişirilmiş coinbase)", "blok", blocked, why)


def fake_pow() -> AttackResult:
    env = Env()
    blk = env.template()
    nonce = 0
    while mine(blk.with_nonce(nonce), max_tries=1) is not None:  # geçersiz nonce bul
        nonce += 1
    blocked, why = _try_block(env, blk.with_nonce(nonce))
    return AttackResult("Sahte Proof of Work", "blok", blocked, why)


def difficulty_cheat() -> AttackResult:
    env = Env()
    blk = mine(env.template(difficulty=1))
    blocked, why = _try_block(env, blk)
    return AttackResult("Zorluk hilesi", "blok", blocked, why)


def future_timestamp() -> AttackResult:
    env = Env()
    blk = mine(env.template(timestamp=env.clock.t + 3 * 3600))
    blocked, why = _try_block(env, blk)
    return AttackResult("Gelecek zaman damgası", "blok", blocked, why)


def merkle_duplicate() -> AttackResult:
    env = Env()
    tx = env.tx(env.mallory, env.bob, COIN)
    blocked, why = _try_block(env, mine(env.template([tx, tx])))
    return AttackResult("Merkle / tekrar eden işlem", "blok", blocked, why)


# ---- 11-12: veri bütünlüğü --------------------------------------------------
def database_tampering() -> AttackResult:
    with tempfile.TemporaryDirectory() as d:
        db = Path(d) / "chain.db"
        with SQLiteBlockStore(db) as store:
            env = Env(store=store)
            env.chain.submit_transaction(env.tx(env.alice, env.bob, 3 * COIN))
            env.clock.tick()
            env.chain.mine_block(env.alice.address)
            target = env.chain.tip.hash
        conn = sqlite3.connect(db)
        (data,) = conn.execute("SELECT data FROM blocks WHERE hash=?", (target,)).fetchone()
        block = json.loads(data)
        block["transactions"][1]["amount"] = 40 * COIN  # Bob'a giden miktarı büyüt
        conn.execute("UPDATE blocks SET data=? WHERE hash=?", (json.dumps(block), target))
        conn.commit()
        conn.close()
        with SQLiteBlockStore(db) as store:
            try:
                Blockchain(PARAMS, store=store, clock=env.clock)
            except BlockError as exc:
                return AttackResult("Veritabanında geçmişi değiştirme", "bütünlük", True, str(exc))
    return AttackResult("Veritabanında geçmişi değiştirme", "bütünlük", False, "Değişiklik fark edilmedi")


def memory_tampering() -> AttackResult:
    env = Env()
    first = env.chain.blocks[1]
    cb = dataclasses.replace(first.transactions[0], amount=5000 * COIN)
    env.chain.blocks[1] = dataclasses.replace(first, transactions=(cb,))
    env.chain.state.balances[env.alice.address] += 4950 * COIN
    report = audit_chain(env.chain)
    detail = report.problems[0] if report.problems else "Denetim sorun bulmadı"
    return AttackResult("Bellekte geçmişi değiştirme", "bütünlük", not report.ok, detail)


# ---- 13-14: hash gücü ile çift harcama -------------------------------------
def hashpower_double_spend(q: float, confirmations: int = 2, seed: int = 7, max_rounds: int = 40):
    """Gerçek bloklarla çift harcama yarışı.

    Mallory Bob'a öder, ödeme ``confirmations`` onay alır. Bu arada Mallory
    aynı parayı kendine gönderen gizli bir dal kazar. Her turda bir sonraki
    bloğu ``q`` olasılıkla Mallory bulur. Gizli dal dürüst zincirden uzun
    olunca yayınlanır.
    """
    env = Env(dataclasses.replace(PARAMS, retarget_interval=10_000))
    rng = random.Random(seed)
    chain = env.chain
    fork_point = chain.tip.hash
    honest_miner = Wallet.create()
    amount = chain.balance(env.mallory.address)

    pay_bob = env.tx(env.mallory, env.bob, amount, nonce=0)
    pay_self = env.tx(env.mallory, Wallet.create(), amount, nonce=0)
    chain.submit_transaction(pay_bob)

    private: list[Block] = []
    secret_parent = fork_point
    honest_blocks = 0
    for _ in range(max_rounds):
        ts = env.clock.tick()
        if rng.random() < q:
            # Gizli dal için ``chain`` sadece okuma amaçlı kullanılır; bloklar
            # yayınlanana kadar ayrı bir kopyada tutulur.
            shadow = Blockchain(chain.params, clock=env.clock)
            for b in chain.branch(fork_point)[1:] + private:
                shadow.add_block(b)
            blk = mine_on(shadow, secret_parent, env.mallory, ts, [pay_self] if not private else [])
            private.append(blk)
            secret_parent = blk.hash
        else:
            chain.mine_block(honest_miner.address)
            honest_blocks += 1
        honest_len = chain.height - chain.index[fork_point].height
        if honest_blocks >= confirmations and len(private) > honest_len:
            for b in private:
                chain.add_block(b)
            break

    reversed_payment = chain.balance(env.bob.address) == 0
    name = f"Çift harcama, saldırgan hash gücü %{int(q * 100)}"
    if reversed_payment:
        detail = f"Gizli dal ({len(private)} blok) dürüst zinciri geçti, Bob'un ödemesi geri alındı"
    else:
        detail = (
            f"Dürüst zincir önde kaldı ({honest_blocks} blok, saldırgan {len(private)}); "
            f"Bob'un ödemesi geçerli"
        )
    report = audit_chain(chain)
    if not report.ok:
        detail += f" | DENETİM HATASI: {report.problems}"
    return AttackResult(name, "konsensüs", not reversed_payment, detail, expected_blocked=q < 0.5)


def minority_double_spend() -> AttackResult:
    return hashpower_double_spend(0.3, confirmations=3, seed=1)


def majority_double_spend() -> AttackResult:
    return hashpower_double_spend(0.7, confirmations=2, seed=1)


ALL_ATTACKS: list[Callable[[], AttackResult]] = [
    forged_signature,
    spend_others_funds,
    same_chain_replay,
    cross_chain_replay,
    mempool_double_spend,
    inflation,
    fake_pow,
    difficulty_cheat,
    future_timestamp,
    merkle_duplicate,
    database_tampering,
    memory_tampering,
    minority_double_spend,
    majority_double_spend,
]


def run_all_attacks() -> list[AttackResult]:
    return [attack() for attack in ALL_ATTACKS]
