"""Aşama 4: çatallanma seçimi, ağlar arası tekrar koruması ve havuz politikası."""

import dataclasses

import pytest

from qsc.blockchain import BlockError, Blockchain, SQLiteBlockStore, build_block
from qsc.blockchain.block import block_size
from qsc.blockchain.chain import make_genesis
from qsc.consensus import expected_difficulty, mine
from qsc.consensus.params import DEV_PARAMS, ChainParams
from qsc.transactions import COIN, TransactionError, create_coinbase, create_transaction
from qsc.wallet import Wallet

P = DEV_PARAMS
REWARD = P.block_reward


def mine_on(chain, parent_hash, miner, ts, txs=()):
    """Belirli bir bloğun üzerine (yan dal dahil) blok kazar."""
    branch = chain._branch(parent_hash)
    parent = branch[-1]
    cb = create_coinbase(
        miner.address, REWARD + sum(t.fee for t in txs), parent.height + 1, ts, chain.params.name
    )
    blk = build_block(
        parent.height + 1, parent.hash, [cb, *txs], ts, expected_difficulty(branch, chain.params)
    )
    return mine(blk)


def tx(chain, sender, recipient, amount, fee=0, nonce=None, **kw):
    return create_transaction(
        sender, recipient.address, amount, fee,
        chain.next_nonce(sender.address) if nonce is None else nonce,
        timestamp=kw.pop("timestamp", chain.now()), chain_id=kw.pop("chain_id", chain.params.name), **kw,
    )


# ---- çatallanma seçimi ----------------------------------------------------
def test_side_branch_then_reorg(chain, clock, alice, bob):
    g = chain.genesis.hash
    clock.advance(10)
    a1 = mine_on(chain, g, alice, clock.t)
    assert chain.add_block(a1) == "extended"

    b1 = mine_on(chain, g, bob, clock.t + 1)
    assert chain.add_block(b1) == "side"  # eşit iş: ilk görülen kalır
    assert chain.tip.hash == a1.hash
    assert chain.balance(bob.address) == 0

    b2 = mine_on(chain, b1.hash, bob, clock.t + 2)
    assert chain.add_block(b2) == "reorg"
    assert [b.hash for b in chain.blocks[1:]] == [b1.hash, b2.hash]
    assert chain.balance(alice.address) == 0
    assert chain.balance(bob.address) == 2 * REWARD
    assert not chain.is_main_chain(a1.hash) and chain.is_main_chain(b1.hash)
    chain.verify_integrity()


def test_reorg_returns_transactions_to_mempool(chain, clock, alice, bob):
    g = chain.genesis.hash
    clock.advance(10)
    a1 = mine_on(chain, g, alice, clock.t)
    chain.add_block(a1)
    clock.advance(1)
    payment = tx(chain, alice, bob, 3 * COIN)
    a2 = mine_on(chain, a1.hash, alice, clock.t, [payment])
    chain.add_block(a2)
    assert chain.balance(bob.address) == 3 * COIN

    # Rakip dal a1 üzerinden, ödemeyi içermeyen iki blok
    m = Wallet.create()
    c2 = mine_on(chain, a1.hash, m, clock.t + 1)
    assert chain.add_block(c2) == "side"
    assert chain.add_block(mine_on(chain, c2.hash, m, clock.t + 2)) == "reorg"
    assert chain.balance(bob.address) == 0
    assert payment.txid in chain.mempool  # ödeme kaybolmadı, havuza döndü
    clock.advance(5)
    chain.mine_block(m.address)
    assert chain.balance(bob.address) == 3 * COIN


def test_double_spend_via_reorg_drops_conflicting_tx(chain, clock, alice, bob):
    """Saldırgan önce Bob'a öder, sonra aynı parayı kendine gönderen bir dalı
    daha uzun yapar. Bob'un ödemesi geçersiz hale gelir ve havuzdan atılır."""
    g = chain.genesis.hash
    clock.advance(10)
    a1 = mine_on(chain, g, alice, clock.t)
    chain.add_block(a1)
    to_bob = tx(chain, alice, bob, REWARD - 1, nonce=0)
    chain.add_block(mine_on(chain, a1.hash, alice, clock.t + 1, [to_bob]))
    assert chain.balance(bob.address) == REWARD - 1

    accomplice = Wallet.create()
    to_self = tx(chain, alice, accomplice, REWARD - 1, nonce=0)
    s2 = mine_on(chain, a1.hash, alice, clock.t + 2, [to_self])
    assert chain.add_block(s2) == "side"
    assert chain.add_block(mine_on(chain, s2.hash, alice, clock.t + 3)) == "reorg"
    assert chain.balance(bob.address) == 0
    assert chain.balance(accomplice.address) == REWARD - 1
    assert to_bob.txid not in chain.mempool


def test_self_chosen_difficulty_rejected(clock, alice, bob):
    params = dataclasses.replace(P, retarget_interval=1000)
    chain = Blockchain(params, clock=clock)
    g = chain.genesis.hash
    # Normal dal: zorluk 8 ile iki blok -> iş 2*256
    clock.advance(10)
    x1 = mine_on(chain, g, alice, clock.t)
    chain.add_block(x1)
    chain.add_block(mine_on(chain, x1.hash, alice, clock.t + 1))
    # Zorluğu kendi kafasına göre yükselten blok kural dışıdır
    cb = create_coinbase(bob.address, REWARD, 1, clock.t + 2, params.name)
    heavy = mine(build_block(1, g, [cb], clock.t + 2, 12))
    with pytest.raises(BlockError, match="Zorluk"):
        chain.add_block(heavy)
    assert chain.height == 2


def test_orphan_and_duplicate_rejected(chain, clock, alice):
    clock.advance(10)
    b1 = mine_on(chain, chain.genesis.hash, alice, clock.t)
    chain.add_block(b1)
    with pytest.raises(BlockError, match="zaten"):
        chain.add_block(b1)
    orphan = dataclasses.replace(b1, header=dataclasses.replace(b1.header, prev_hash="ab" * 32))
    with pytest.raises(BlockError, match="yetim"):
        chain.add_block(mine(orphan))


def test_invalid_side_block_rejected(chain, clock, alice, bob):
    clock.advance(10)
    a1 = mine_on(chain, chain.genesis.hash, alice, clock.t)
    chain.add_block(a1)
    chain.mine_block(alice.address)
    # Yan dalda, o dalın durumuna göre geçersiz (bakiyesiz) işlem
    bad = tx(chain, bob, alice, COIN, nonce=0)
    with pytest.raises(BlockError, match="bakiye"):
        chain.add_block(mine_on(chain, a1.hash, bob, clock.t + 1, [bad]))


def test_reorg_persisted(tmp_path, clock, alice, bob):
    db = tmp_path / "c.db"
    with SQLiteBlockStore(db) as store:
        chain = Blockchain(P, store=store, clock=clock)
        g = chain.genesis.hash
        clock.advance(10)
        chain.add_block(mine_on(chain, g, alice, clock.t))
        b1 = mine_on(chain, g, bob, clock.t + 1)
        chain.add_block(b1)
        chain.add_block(mine_on(chain, b1.hash, bob, clock.t + 2))
        tip = chain.tip.hash
    with SQLiteBlockStore(db) as store:
        again = Blockchain(P, store=store, clock=clock)
        assert again.tip.hash == tip
        assert len(again.index) == 4
        assert again.balance(bob.address) == 2 * REWARD


# ---- ağlar arası tekrar koruması -----------------------------------------
def test_genesis_differs_per_network():
    assert make_genesis(P).hash != make_genesis(ChainParams()).hash


def test_cross_chain_replay_rejected(chain, clock, alice, bob):
    chain.mine_block(alice.address)
    mainnet_tx = tx(chain, alice, bob, COIN, chain_id="qsc-main")
    with pytest.raises(TransactionError, match="başka bir zincir"):
        chain.submit_transaction(mainnet_tx)
    clock.advance(1)
    tmpl = chain.create_block_template(alice.address)
    blk = build_block(tmpl.height, tmpl.header.prev_hash,
                      [tmpl.transactions[0], mainnet_tx], tmpl.header.timestamp, tmpl.header.difficulty)
    with pytest.raises(BlockError, match="başka bir zincir"):
        chain.add_block(mine(blk))


def test_chain_id_is_signed(chain, alice, bob):
    t = tx(chain, alice, bob, COIN)
    forged = dataclasses.replace(t, chain_id="qsc-main")
    with pytest.raises(TransactionError, match="İmza"):
        forged.validate_structure()


# ---- havuz politikası -----------------------------------------------------
@pytest.fixture
def strict_chain(clock):
    params = dataclasses.replace(P, min_fee=50, max_mempool_size=3, tx_max_age=600)
    return Blockchain(params, clock=clock)


def funded(chain, clock, *wallets):
    for w in wallets:
        clock.advance(1)
        chain.mine_block(w.address)


def test_min_fee(strict_chain, clock, alice, bob):
    funded(strict_chain, clock, alice)
    with pytest.raises(TransactionError, match="Ücret"):
        strict_chain.submit_transaction(tx(strict_chain, alice, bob, COIN, fee=10))
    strict_chain.submit_transaction(tx(strict_chain, alice, bob, COIN, fee=50))


def test_expired_and_future_tx(strict_chain, clock, alice, bob):
    funded(strict_chain, clock, alice)
    with pytest.raises(TransactionError, match="eski"):
        strict_chain.submit_transaction(tx(strict_chain, alice, bob, COIN, fee=50, timestamp=clock.t - 601))
    with pytest.raises(TransactionError, match="gelecekte"):
        strict_chain.submit_transaction(tx(strict_chain, alice, bob, COIN, fee=50, timestamp=clock.t + 3 * 3600))


def test_mempool_full_evicts_lowest_fee(strict_chain, clock, alice, bob):
    users = [Wallet.create() for _ in range(4)]
    funded(strict_chain, clock, *users)
    ids = [strict_chain.submit_transaction(tx(strict_chain, u, bob, COIN, fee=100 + i))
           for i, u in enumerate(users[:3])]
    with pytest.raises(TransactionError, match="dolu"):
        strict_chain.submit_transaction(tx(strict_chain, users[3], bob, COIN, fee=60))
    strict_chain.submit_transaction(tx(strict_chain, users[3], bob, COIN, fee=500))
    assert ids[0] not in strict_chain.mempool
    assert len(strict_chain.mempool) == 3


def test_fee_priority_and_nonce_order(clock, alice, bob):
    params = dataclasses.replace(P, max_block_transactions=3)  # coinbase + 2 işlem
    chain = Blockchain(params, clock=clock)
    carol = Wallet.create()
    funded(chain, clock, alice, carol)
    low = tx(chain, alice, bob, COIN, fee=1)
    chain.submit_transaction(low)
    high_after_low = tx(chain, alice, bob, COIN, fee=1000)  # nonce 1, low'a bağlı
    chain.submit_transaction(high_after_low)
    mid = tx(chain, carol, bob, COIN, fee=500)
    chain.submit_transaction(mid)
    selected = chain.select_transactions()
    # alice'in nonce 1'i, nonce 0'dan önce seçilemez; en iyi ikili: mid + low
    assert [t.txid for t in selected] == [mid.txid, low.txid]
    clock.advance(1)
    chain.mine_block(bob.address)
    assert list(chain.mempool) == [high_after_low.txid]


def test_block_size_limit(chain, clock, alice):
    params = dataclasses.replace(P, max_block_bytes=1000)
    small = Blockchain(params, clock=clock)
    clock.advance(1)
    tmpl = small.create_block_template(alice.address)
    assert block_size(tmpl) < 1000
    small.add_block(mine(tmpl))
    bob = Wallet.create()
    small.submit_transaction(tx(small, alice, bob, COIN))
    clock.advance(1)
    with pytest.raises(BlockError, match="boyut"):
        small.add_block(mine(small.create_block_template(alice.address)))
