"""Gerçek TCP bağlantılarıyla çok düğümlü testler (127.0.0.1)."""

import asyncio
import dataclasses

import pytest

from qsc.blockchain import Blockchain
from qsc.consensus import mine
from qsc.consensus.params import DEV_PARAMS
from qsc.network import P2PNode, ProtocolError, handshake
from qsc.network.protocol import encode, read_frame, write_frame
from qsc.transactions import COIN, create_transaction
from qsc.wallet import Wallet

P = DEV_PARAMS


def run(coro):
    return asyncio.run(asyncio.wait_for(coro, 60))


async def wait_until(cond, timeout=10.0):
    end = asyncio.get_running_loop().time() + timeout
    while not cond():
        if asyncio.get_running_loop().time() > end:
            raise AssertionError("Koşul zamanında sağlanmadı")
        await asyncio.sleep(0.02)


async def make_nodes(n, params=P):
    nodes = [P2PNode(Blockchain(params)) for _ in range(n)]
    for node in nodes:
        await node.start()
    return nodes


async def stop(*nodes):
    for n in nodes:
        await n.stop()


# ---- güvenli kanal --------------------------------------------------------
def test_handshake_and_encrypted_messages():
    async def main():
        a, b = Wallet.create(), Wallet.create()
        got = asyncio.get_running_loop().create_future()

        async def server(reader, writer):
            ch = await handshake(reader, writer, b, "net", "g" * 64, initiator=False)
            got.set_result((ch.peer.node_id, await ch.recv()))
            await ch.send({"type": "pong"})

        srv = await asyncio.start_server(server, "127.0.0.1", 0)
        port = srv.sockets[0].getsockname()[1]
        r, w = await asyncio.open_connection("127.0.0.1", port)
        ch = await handshake(r, w, a, "net", "g" * 64, initiator=True)
        assert ch.peer.node_id == b.address
        await ch.send({"type": "ping", "secret": "gizli veri"})
        node_id, msg = await got
        assert node_id == a.address and msg["secret"] == "gizli veri"
        assert (await ch.recv())["type"] == "pong"
        ch.close()
        srv.close()

    run(main())


def test_wire_is_encrypted():
    """Kanal üzerinden geçen baytlarda düz metin görünmemeli."""
    async def main():
        a, b = Wallet.create(), Wallet.create()
        captured = bytearray()
        done = asyncio.get_running_loop().create_future()

        async def server(reader, writer):
            ch = await handshake(reader, writer, b, "net", "g" * 64, initiator=False)
            await ch.recv()
            done.set_result(True)

        srv = await asyncio.start_server(server, "127.0.0.1", 0)
        port = srv.sockets[0].getsockname()[1]
        r, w = await asyncio.open_connection("127.0.0.1", port)
        orig = w.write
        w.write = lambda data: (captured.extend(data), orig(data))[1]
        ch = await handshake(r, w, a, "net", "g" * 64, initiator=True)
        await ch.send({"type": "ping", "secret": "COK-GIZLI-ICERIK"})
        await done
        assert b"COK-GIZLI-ICERIK" not in captured
        ch.close()
        srv.close()

    run(main())


@pytest.mark.parametrize("field,value,match", [
    ("chain_id", "baska-ag", "başka bir zincir"),
    ("genesis", "f" * 64, "başka bir zincir"),
])
def test_handshake_rejects_other_chain(field, value, match):
    async def main():
        a, b = Wallet.create(), Wallet.create()
        errors = []

        async def server(reader, writer):
            try:
                await handshake(reader, writer, b, "net", "g" * 64, initiator=False)
            except ProtocolError as exc:
                errors.append(str(exc))
            writer.close()

        srv = await asyncio.start_server(server, "127.0.0.1", 0)
        port = srv.sockets[0].getsockname()[1]
        r, w = await asyncio.open_connection("127.0.0.1", port)
        kwargs = {"chain_id": "net", "genesis": "g" * 64}
        kwargs[field] = value
        with pytest.raises((ProtocolError, asyncio.IncompleteReadError)):
            await handshake(r, w, a, kwargs["chain_id"], kwargs["genesis"], initiator=True)
        await asyncio.sleep(0.1)
        assert errors and match in errors[0]
        srv.close()

    run(main())


def test_mitm_key_substitution_detected():
    """Aradaki adam HELLO'daki KEM anahtarını kendi anahtarıyla değiştirir.
    Transkript değiştiği için kimlik imzası tutmaz."""
    async def main():
        alice, bob, mallory = Wallet.create(), Wallet.create(), Wallet.create()
        errors = []

        async def bob_server(reader, writer):
            try:
                await handshake(reader, writer, bob, "net", "g" * 64, initiator=False)
            except (ProtocolError, asyncio.IncompleteReadError) as exc:
                errors.append(str(exc))
            writer.close()

        bob_srv = await asyncio.start_server(bob_server, "127.0.0.1", 0)
        bob_port = bob_srv.sockets[0].getsockname()[1]

        async def proxy(reader, writer):  # Alice ↔ Mallory ↔ Bob
            br, bw = await asyncio.open_connection("127.0.0.1", bob_port)
            import json
            first = json.loads(await read_frame(reader))
            first["kem_pk"] = mallory.encryption.public_key.hex()  # anahtarı değiştir
            await write_frame(bw, encode(first))

            async def pipe(src, dst):
                with __import__("contextlib").suppress(Exception):
                    while True:
                        await write_frame(dst, await read_frame(src))
                dst.close()

            await asyncio.gather(pipe(reader, bw), pipe(br, writer))

        mitm = await asyncio.start_server(proxy, "127.0.0.1", 0)
        port = mitm.sockets[0].getsockname()[1]
        r, w = await asyncio.open_connection("127.0.0.1", port)
        with pytest.raises((ProtocolError, asyncio.IncompleteReadError)):
            await handshake(r, w, alice, "net", "g" * 64, initiator=True)
        await asyncio.sleep(0.1)
        assert any("imza" in e for e in errors)
        bob_srv.close()
        mitm.close()

    run(main())


def test_tampered_or_replayed_frame_rejected():
    async def main():
        a, b = Wallet.create(), Wallet.create()
        results = []

        async def server(reader, writer):
            ch = await handshake(reader, writer, b, "net", "g" * 64, initiator=False)
            results.append(await ch.recv())
            try:
                await ch.recv()
            except ProtocolError as exc:
                results.append(str(exc))

        srv = await asyncio.start_server(server, "127.0.0.1", 0)
        port = srv.sockets[0].getsockname()[1]
        r, w = await asyncio.open_connection("127.0.0.1", port)
        frames = []
        orig = w.write
        w.write = lambda data: (frames.append(bytes(data)), orig(data))[1]
        ch = await handshake(r, w, a, "net", "g" * 64, initiator=True)
        await ch.send({"type": "ping"})
        orig(frames[-1])  # aynı şifreli çerçeveyi tekrar gönder
        await w.drain()
        await asyncio.sleep(0.2)
        assert results[0]["type"] == "ping"
        assert "doğrulanamadı" in results[1]
        srv.close()

    run(main())


# ---- düğümler -------------------------------------------------------------
def test_block_propagation_line_topology():
    """A - B - C: A'nın kazdığı blok B üzerinden C'ye ulaşır."""
    async def main():
        a, b, c = await make_nodes(3)
        await a.connect("127.0.0.1", b.port)
        await c.connect("127.0.0.1", b.port)
        await wait_until(lambda: len(b.peers) == 2)
        miner = Wallet.create()
        for _ in range(3):
            await a.mine_block(miner.address)
        await wait_until(lambda: c.chain.height == 3 and b.chain.height == 3)
        assert c.chain.tip.hash == a.chain.tip.hash
        assert c.chain.balance(miner.address) == 3 * P.block_reward
        await stop(a, b, c)

    run(main())


def test_transaction_propagation_and_mining_elsewhere():
    async def main():
        a, b = await make_nodes(2)
        alice, bob = Wallet.create(), Wallet.create()
        await a.connect("127.0.0.1", b.port)
        await a.mine_block(alice.address)
        await wait_until(lambda: b.chain.height == 1)
        tx = create_transaction(alice, bob.address, 5 * COIN, 0, 0, chain_id=P.name)
        await a.submit_transaction(tx)
        await wait_until(lambda: tx.txid in b.chain.mempool)
        await b.mine_block(bob.address)  # işlemi B kazıyor
        await wait_until(lambda: a.chain.height == 2)
        assert a.chain.balance(bob.address) == 5 * COIN + P.block_reward
        assert tx.txid not in a.chain.mempool
        await stop(a, b)

    run(main())


def test_new_node_syncs_long_chain():
    async def main():
        # Hızlı kazımda zorluk her 10 blokta artmasın diye ayar kapatılır
        params = dataclasses.replace(P, retarget_interval=10_000)
        a, = await make_nodes(1, params)
        miner = Wallet.create()
        for _ in range(250):  # tek mesaj sınırını (200) aşar
            with a.chain_lock:
                a.chain.mine_block(miner.address)
        b, = await make_nodes(1, params)
        await b.connect("127.0.0.1", a.port)
        await wait_until(lambda: b.chain.height == 250, timeout=30)
        assert b.chain.tip.hash == a.chain.tip.hash
        b.chain.verify_integrity()
        await stop(a, b)

    run(main())


def test_fork_resolution_on_reconnect():
    """İki düğüm ayrıyken farklı dallar kazar; bağlanınca ikisi de daha
    fazla işe sahip dala geçer ve kaybeden daldaki işlem havuza döner."""
    async def main():
        a, b = await make_nodes(2)
        alice, bob, m1, m2 = (Wallet.create() for _ in range(4))
        await a.connect("127.0.0.1", b.port)
        await a.mine_block(alice.address)
        await wait_until(lambda: b.chain.height == 1)
        for p in list(a.peers.values()):
            await a._disconnect(p, "test: ağ bölünmesi")
        await wait_until(lambda: not b.peers)

        tx = create_transaction(alice, bob.address, 7 * COIN, 0, 0, chain_id=P.name)
        await a.submit_transaction(tx)
        await a.mine_block(m1.address)  # A: 2 blok (işlem içerir)
        for _ in range(3):
            await b.mine_block(m2.address)  # B: 4 blok
        assert a.chain.height == 2 and b.chain.height == 4

        await a.connect("127.0.0.1", b.port)
        await wait_until(lambda: a.chain.tip.hash == b.chain.tip.hash)
        assert a.chain.height == 4
        assert a.chain.balance(bob.address) == 0
        assert tx.txid in a.chain.mempool  # kaybolmadı, yeniden kazılmayı bekliyor
        await a.mine_block(m1.address)
        await wait_until(lambda: b.chain.balance(bob.address) == 7 * COIN)
        await stop(a, b)

    run(main())


def test_invalid_block_gets_peer_banned():
    async def main():
        honest, = await make_nodes(1)
        evil = P2PNode(Blockchain(P))
        await evil.start()
        await evil.connect("127.0.0.1", honest.port)
        await wait_until(lambda: len(honest.peers) == 1)
        with evil.chain_lock:
            tmpl = evil.chain.create_block_template(Wallet.create().address)
        cb = dataclasses.replace(tmpl.transactions[0], amount=10**6 * COIN)  # enflasyon
        from qsc.blockchain import build_block
        h = tmpl.header
        bad = mine(build_block(h.height, h.prev_hash, [cb], h.timestamp, h.difficulty))
        await evil.announce_block(bad)
        await wait_until(lambda: not honest.peers)
        assert evil.node_id in honest.banned
        assert honest.chain.height == 0
        # Yasaklı düğüm yeniden bağlanamaz
        await evil.connect("127.0.0.1", honest.port)
        await asyncio.sleep(0.2)
        assert not honest.peers
        await stop(honest, evil)

    run(main())


def test_invalid_tx_penalized_but_not_relayed():
    async def main():
        a, b, c = await make_nodes(3)
        await a.connect("127.0.0.1", b.port)
        await c.connect("127.0.0.1", b.port)
        await wait_until(lambda: len(b.peers) == 2)
        alice, bob = Wallet.create(), Wallet.create()
        tx = create_transaction(alice, bob.address, COIN, 0, 0, chain_id=P.name)
        forged = dataclasses.replace(tx, amount=99 * COIN)
        from qsc.network import protocol as Pr
        await a._broadcast({"type": Pr.NEW_TX, "tx": forged.to_dict()})
        await wait_until(lambda: any(p.score > 0 for p in b.peers.values()))
        await asyncio.sleep(0.2)
        assert forged.txid not in c.chain.mempool and not c.seen_txs
        await stop(a, b, c)

    run(main())


def test_peer_discovery():
    async def main():
        hub, x, y = await make_nodes(3)
        await x.connect("127.0.0.1", hub.port)
        await wait_until(lambda: len(hub.peers) == 1)
        await y.connect("127.0.0.1", hub.port)
        # y, hub'dan x'in adresini öğrenip ona da bağlanmalı
        await wait_until(lambda: x.node_id in y.peers, timeout=10)
        await stop(hub, x, y)

    run(main())


def test_wrong_network_nodes_do_not_connect():
    async def main():
        main_node = P2PNode(Blockchain(dataclasses.replace(P, name="qsc-other")))
        dev, = await make_nodes(1)
        await main_node.start()
        assert await dev.connect("127.0.0.1", main_node.port) is None
        assert not dev.peers and not main_node.peers
        await stop(main_node, dev)

    run(main())
