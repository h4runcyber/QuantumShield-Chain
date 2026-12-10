import dataclasses

import pytest

from qsc.blockchain import Block, BlockError, Blockchain, ChainIntegrityError, SQLiteBlockStore
from qsc.consensus import expected_difficulty, mine
from qsc.consensus.params import DEV_PARAMS
from qsc.transactions import COIN, TransactionError, create_coinbase, create_transaction
from qsc.wallet import Wallet

REWARD = DEV_PARAMS.block_reward


def mine_next(chain, clock, miner):
    clock.advance(1)
    return chain.mine_block(miner.address)


def send(chain, sender, recipient, amount, fee=0):
    tx = create_transaction(
        sender, recipient.address, amount, fee, chain.next_nonce(sender.address),
        timestamp=chain.now(), chain_id=chain.params.name,
    )
    chain.submit_transaction(tx)
    return tx


def test_genesis(chain):
    assert chain.height == 0
    assert chain.tip.header.prev_hash == "00" * 32
    chain.verify_integrity()


def test_mining_reward(chain, clock, alice):
    mine_next(chain, clock, alice)
    assert chain.height == 1
    assert chain.balance(alice.address) == REWARD


def test_transfer_and_fees(chain, clock, alice, bob):
    mine_next(chain, clock, alice)
    send(chain, alice, bob, 10 * COIN, fee=500)
    assert len(chain.mempool) == 1
    miner = Wallet.create()
    mine_next(chain, clock, miner)
    assert chain.mempool == {}
    assert chain.balance(alice.address) == REWARD - 10 * COIN - 500
    assert chain.balance(bob.address) == 10 * COIN
    assert chain.balance(miner.address) == REWARD + 500
    chain.verify_integrity()


def test_multiple_pending_from_same_sender(chain, clock, alice, bob):
    mine_next(chain, clock, alice)
    for _ in range(3):
        send(chain, alice, bob, COIN)
    assert chain.next_nonce(alice.address) == 3
    mine_next(chain, clock, bob)
    assert chain.balance(bob.address) == 3 * COIN + REWARD


def test_insufficient_balance(chain, clock, alice, bob):
    mine_next(chain, clock, alice)
    with pytest.raises(TransactionError, match="bakiye"):
        send(chain, alice, bob, REWARD + 1)


def test_double_spend_in_mempool(chain, clock, alice, bob):
    mine_next(chain, clock, alice)
    send(chain, alice, bob, REWARD - 10)
    with pytest.raises(TransactionError):
        send(chain, alice, bob, REWARD - 10)


def test_replay_rejected(chain, clock, alice, bob):
    mine_next(chain, clock, alice)
    tx = send(chain, alice, bob, COIN)
    mine_next(chain, clock, alice)
    with pytest.raises(TransactionError, match="Nonce"):
        chain.submit_transaction(tx)


def test_duplicate_submission(chain, clock, alice, bob):
    mine_next(chain, clock, alice)
    tx = send(chain, alice, bob, COIN)
    with pytest.raises(TransactionError, match="zaten"):
        chain.submit_transaction(tx)


def test_unfunded_sender(chain, alice, bob):
    with pytest.raises(TransactionError):
        send(chain, bob, alice, COIN)


# ---- blok doğrulama -------------------------------------------------------
def remine(block):
    return mine(block.with_nonce(0))


def tamper(block, **header_changes):
    header = dataclasses.replace(block.header, **header_changes)
    return remine(dataclasses.replace(block, header=header))


@pytest.fixture
def template(chain, clock, alice):
    mine_next(chain, clock, alice)
    clock.advance(1)
    return chain.create_block_template(alice.address)


def test_valid_template(chain, template):
    chain.add_block(mine(template))
    assert chain.height == 2


def test_reject_bad_pow(chain, template):
    blk = mine(template)
    bad = blk.with_nonce(blk.header.nonce + 1)
    while bad.hash.startswith("00"):  # tesadüfen geçerli olmasın
        bad = bad.with_nonce(bad.header.nonce + 1)
    with pytest.raises(BlockError, match="Proof of Work"):
        chain.add_block(bad)


@pytest.mark.parametrize(
    "changes,msg",
    [
        ({"height": 5}, "Yükseklik"),
        ({"prev_hash": "11" * 32}, "Önceki blok"),
        ({"difficulty": 1}, "Zorluk"),
        ({"merkle_root": "22" * 32}, "Merkle"),
        ({"version": 2}, "sürüm"),
    ],
)
def test_reject_bad_header(chain, template, changes, msg):
    with pytest.raises(BlockError, match=msg):
        chain.add_block(tamper(template, **changes))


def test_reject_old_timestamp(chain, template):
    with pytest.raises(BlockError, match="eski"):
        chain.add_block(tamper(template, timestamp=chain.genesis.header.timestamp))


def test_reject_future_timestamp(chain, template, clock):
    with pytest.raises(BlockError, match="gelecekte"):
        chain.add_block(tamper(template, timestamp=clock.t + 3 * 3600))


def rebuild(chain, template, txs):
    from qsc.blockchain import build_block

    h = template.header
    return mine(build_block(h.height, h.prev_hash, txs, h.timestamp, h.difficulty))


def test_reject_excess_coinbase(chain, template, alice):
    cb = create_coinbase(alice.address, REWARD + 1, template.height, template.header.timestamp, DEV_PARAMS.name)
    with pytest.raises(BlockError, match="Coinbase ödülü"):
        chain.add_block(rebuild(chain, template, [cb]))


def test_reject_missing_coinbase(chain, template):
    with pytest.raises(BlockError, match="coinbase"):
        chain.add_block(rebuild(chain, template, []))


def test_reject_two_coinbases(chain, template, alice):
    cb = template.transactions[0]
    cb2 = create_coinbase(alice.address, 1, template.height + 1, template.header.timestamp, DEV_PARAMS.name)
    with pytest.raises(BlockError, match="coinbase"):
        chain.add_block(rebuild(chain, template, [cb, cb2]))


def test_reject_coinbase_wrong_height(chain, template, alice):
    cb = create_coinbase(alice.address, REWARD, 99, template.header.timestamp, DEV_PARAMS.name)
    with pytest.raises(BlockError, match="yüksekliğine"):
        chain.add_block(rebuild(chain, template, [cb]))


def test_reject_double_spend_in_block(chain, clock, template, alice, bob):
    tx1 = create_transaction(alice, bob.address, REWARD - 5, 0, 0, timestamp=clock.t, chain_id=DEV_PARAMS.name)
    tx2 = create_transaction(alice, Wallet.create().address, REWARD - 5, 0, 0, timestamp=clock.t, chain_id=DEV_PARAMS.name)
    with pytest.raises(BlockError, match="Geçersiz işlem"):
        chain.add_block(rebuild(chain, template, [template.transactions[0], tx1, tx2]))


def test_reject_duplicate_tx_in_block(chain, clock, template, alice, bob):
    tx = create_transaction(alice, bob.address, COIN, 0, 0, timestamp=clock.t, chain_id=DEV_PARAMS.name)
    with pytest.raises(BlockError, match="tekrar"):
        chain.add_block(rebuild(chain, template, [template.transactions[0], tx, tx]))


def test_reject_forged_tx_in_block(chain, clock, template, alice, bob):
    tx = create_transaction(alice, bob.address, COIN, 0, 0, timestamp=clock.t, chain_id=DEV_PARAMS.name)
    forged = dataclasses.replace(tx, amount=40 * COIN)
    with pytest.raises(BlockError, match="İmza"):
        chain.add_block(rebuild(chain, template, [template.transactions[0], forged]))


def test_failed_block_does_not_change_state(chain, template, alice):
    before = (chain.height, dict(chain.state.balances))
    with pytest.raises(BlockError):
        chain.add_block(tamper(template, prev_hash="11" * 32))
    assert (chain.height, chain.state.balances) == before


# ---- zorluk ayarı ---------------------------------------------------------
def test_difficulty_increases_when_fast(clock, alice):
    params = dataclasses.replace(DEV_PARAMS, target_block_time=100, retarget_interval=5)
    chain = Blockchain(params, clock=clock)
    for _ in range(9):
        mine_next(chain, clock, alice)
    assert chain.tip.header.difficulty == params.initial_difficulty
    assert expected_difficulty(chain.blocks, params) == params.initial_difficulty + 1
    mine_next(chain, clock, alice)
    assert chain.tip.header.difficulty == params.initial_difficulty + 1


def test_difficulty_decreases_when_slow(clock, alice):
    params = dataclasses.replace(DEV_PARAMS, target_block_time=1, retarget_interval=5)
    chain = Blockchain(params, clock=clock)
    for _ in range(9):
        clock.advance(100)
        chain.mine_block(alice.address)
    assert expected_difficulty(chain.blocks, params) == params.initial_difficulty - 1


# ---- kalıcı depolama ------------------------------------------------------
def test_persistence(tmp_path, clock, alice, bob):
    db = tmp_path / "chain.db"
    with SQLiteBlockStore(db) as store:
        chain = Blockchain(DEV_PARAMS, store=store, clock=clock)
        mine_next(chain, clock, alice)
        send(chain, alice, bob, 7 * COIN)
        mine_next(chain, clock, alice)
        tip = chain.tip.hash
    with SQLiteBlockStore(db) as store:
        reloaded = Blockchain(DEV_PARAMS, store=store, clock=clock)
        assert reloaded.height == 2
        assert reloaded.tip.hash == tip
        assert reloaded.balance(bob.address) == 7 * COIN
        reloaded.verify_integrity()
        mine_next(reloaded, clock, bob)
        assert store.count() == 4


def test_tampered_database_detected(tmp_path, clock, alice, bob):
    import json
    import sqlite3

    db = tmp_path / "chain.db"
    with SQLiteBlockStore(db) as store:
        chain = Blockchain(DEV_PARAMS, store=store, clock=clock)
        mine_next(chain, clock, alice)
        send(chain, alice, bob, 7 * COIN)
        mine_next(chain, clock, alice)

    conn = sqlite3.connect(db)
    data = json.loads(conn.execute("SELECT data FROM blocks WHERE height=2").fetchone()[0])
    data["transactions"][1]["amount"] = 49 * COIN  # saldırgan miktarı değiştiriyor
    conn.execute("UPDATE blocks SET data=? WHERE height=2", (json.dumps(data),))
    conn.commit()
    conn.close()

    with SQLiteBlockStore(db) as store:
        with pytest.raises(ChainIntegrityError):
            Blockchain(DEV_PARAMS, store=store, clock=clock)


def test_wrong_genesis_detected(tmp_path, clock):
    db = tmp_path / "chain.db"
    with SQLiteBlockStore(db) as store:
        Blockchain(DEV_PARAMS, store=store, clock=clock)
    other = dataclasses.replace(DEV_PARAMS, genesis_timestamp=1)
    with SQLiteBlockStore(db) as store:
        with pytest.raises(ChainIntegrityError, match="genesis"):
            Blockchain(other, store=store, clock=clock)


def test_in_memory_tamper_detected(chain, clock, alice, bob):
    mine_next(chain, clock, alice)
    send(chain, alice, bob, COIN)
    mine_next(chain, clock, alice)
    blk = chain.blocks[1]
    chain.blocks[1] = Block.from_dict({**blk.to_dict()})  # aynı blok: sorun yok
    chain.verify_integrity()
    cb = dataclasses.replace(blk.transactions[0], amount=REWARD * 10)
    chain.blocks[1] = dataclasses.replace(blk, transactions=(cb,))
    with pytest.raises(ChainIntegrityError):
        chain.verify_integrity()


def test_block_serialization_roundtrip(chain, clock, alice, bob):
    mine_next(chain, clock, alice)
    send(chain, alice, bob, COIN)
    blk = mine_next(chain, clock, alice)
    again = Block.from_dict(blk.to_dict())
    assert again == blk and again.hash == blk.hash


def test_mempool_persisted(tmp_path, clock, alice, bob):
    db = tmp_path / "chain.db"
    with SQLiteBlockStore(db) as store:
        chain = Blockchain(DEV_PARAMS, store=store, clock=clock)
        mine_next(chain, clock, alice)
        tx = send(chain, alice, bob, COIN)
    with SQLiteBlockStore(db) as store:
        chain = Blockchain(DEV_PARAMS, store=store, clock=clock)
        assert list(chain.mempool) == [tx.txid]
        mine_next(chain, clock, alice)
        assert chain.balance(bob.address) == COIN
    with SQLiteBlockStore(db) as store:
        assert store.load_mempool() == []


def test_chain_cli(tmp_path, monkeypatch, capsys, alice, bob):
    from qsc.blockchain.cli import main
    from qsc.wallet import save_wallet

    pw = "guclu-parola-123"
    wpath = tmp_path / "a.json"
    save_wallet(alice, wpath, pw, {"n": 2**10, "r": 8, "p": 1})
    monkeypatch.setattr("getpass.getpass", lambda prompt="": pw)
    db = str(tmp_path / "c.db")
    base = ["--db", db, "--dev"]
    assert main(base + ["mine", str(wpath), "--count", "2"]) == 0
    assert main(base + ["send", str(wpath), bob.address, "2.5", "--fee", "0.001"]) == 0
    assert main(base + ["mine", str(wpath)]) == 0
    capsys.readouterr()
    assert main(base + ["balance", bob.address]) == 0
    assert capsys.readouterr().out.strip() == "2.5 QSC"
    assert main(base + ["verify"]) == 0
    assert "4 blok" in capsys.readouterr().out
    assert main(base + ["audit"]) == 0
    assert '"ok": true' in capsys.readouterr().out
    assert main(base + ["send", str(wpath), bob.address, "1000"]) == 1
    assert main(base + ["info"]) == 0
