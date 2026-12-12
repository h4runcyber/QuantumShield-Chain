"""Canlı ağ saldırıları: 5 gerçek düğüm (127.0.0.1, gerçek TCP) üzerinde."""

import asyncio

from qsc.blockchain import Blockchain
from qsc.consensus.params import DEV_PARAMS
from qsc.network import P2PNode
from qsc.network.probe import converged, snapshot, wait_converge
from qsc.security.netattacks import run_network_attacks
from qsc.wallet import Wallet


async def start_testnet(n=5):
    nodes = [P2PNode(Blockchain(DEV_PARAMS)) for _ in range(n)]
    for node in nodes:
        await node.start()
    for a, b in zip(nodes, nodes[1:]):  # hat topolojisi, gerisi eş keşfiyle
        await b.connect("127.0.0.1", a.port)
    miner = asyncio.create_task(nodes[0].mine_forever(Wallet.create().address, 0.3))
    return nodes, miner


async def stop_testnet(nodes, miner):
    miner.cancel()
    for node in nodes:
        await node.stop()


def test_network_attacks_against_live_nodes():
    async def main():
        nodes, miner = await start_testnet()
        targets = [("127.0.0.1", n.port) for n in nodes]
        try:
            ok, _ = await wait_converge(targets, DEV_PARAMS, timeout=30, min_height=3)
            assert ok
            results, summary = await run_network_attacks(targets, settle=1.5, timeout=60)
            failed = [r for r in results if not r.as_expected]
            assert not failed, failed
            assert len(results) == 8 and all(r.blocked for r in results)
            assert "yükseklik" in summary
            # Saldırılardan sonra düğümler hâlâ aynı zincirde
            ok, results = await wait_converge(targets, DEV_PARAMS, timeout=30)
            assert ok, results
        finally:
            await stop_testnet(nodes, miner)

    asyncio.run(asyncio.wait_for(main(), 240))


def test_snapshot_reports_unreachable_node():
    async def main():
        node = P2PNode(Blockchain(DEV_PARAMS))
        await node.start()
        try:
            results = await snapshot([("127.0.0.1", node.port), ("127.0.0.1", 1)], DEV_PARAMS)
            assert results[0]["height"] == 0
            assert isinstance(results[1], Exception)
            assert not converged(results)
            assert converged(results[:1])
        finally:
            await node.stop()

    asyncio.run(main())
