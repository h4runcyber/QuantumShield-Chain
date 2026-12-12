"""``qsc-node``: P2P düğümü çalıştırır.

Örnek (üç terminalde yerel ağ)::

    qsc-node --dev --db data/a.db --port 9001 --mine-address QSC01... --web 8001
    qsc-node --dev --db data/b.db --port 9002 --peer 127.0.0.1:9001 --web 8002
    qsc-node --dev --db data/c.db --port 9003 --peer 127.0.0.1:9002

Docker test ağı için bkz. ``docker-compose.yml`` ve ``docs/TESTNET.md``.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import threading

from ..blockchain import Blockchain, SQLiteBlockStore
from ..consensus.params import DEV_PARAMS, ChainParams
from ..wallet import Wallet, is_valid_address
from .node import P2PNode


def parse_peer(text: str) -> tuple[str, int]:
    host, _, port = text.rpartition(":")
    if not host or not port.isdigit():
        raise argparse.ArgumentTypeError(f"host:port bekleniyor: {text}")
    return host, int(port)


async def run(args) -> None:
    params = DEV_PARAMS if args.dev else ChainParams()
    store = SQLiteBlockStore(args.db)
    chain = Blockchain(params, store=store)
    node = P2PNode(chain, host=args.host, port=args.port, target_peers=args.target_peers)
    await node.start()
    print(f"Düğüm kimliği: {node.node_id}")
    print(f"Dinleme: {node.host}:{node.port}  ağ: {params.name}  yükseklik: {chain.height}")

    if args.web is not None:
        from ..web import Node as WebNode, create_app

        app = create_app(WebNode(chain, p2p=node))
        threading.Thread(
            target=lambda: app.run(host=args.web_host, port=args.web, threaded=True, use_reloader=False),
            daemon=True,
        ).start()
        print(f"Panel: http://{args.web_host}:{args.web}")

    for host, port in args.peer:
        await node.connect(host, port)

    async def keep_connected():
        # Başlangıç eşleri henüz açık değilse veya tüm eşler düştüyse yeniden dene.
        while True:
            await asyncio.sleep(args.reconnect)
            if not node.peers:
                for host, port in args.peer:
                    await node.connect(host, port)

    tasks = []
    if args.peer and args.reconnect > 0:
        tasks.append(asyncio.create_task(keep_connected()))
    if args.mine_address:
        tasks.append(asyncio.create_task(node.mine_forever(args.mine_address, args.mine_pause)))

    async def report():
        while True:
            await asyncio.sleep(args.report)
            with node.chain_lock:
                h, tip = chain.height, chain.tip.hash
            print(f"yükseklik={h} uç={tip[:16]}… eş={len(node.peers)} havuz={len(chain.mempool)}")

    tasks.append(asyncio.create_task(report()))
    try:
        await asyncio.gather(*tasks)
    finally:
        await node.stop()
        store.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="qsc-node", description="Quantum Shield Chain P2P düğümü")
    parser.add_argument("--db", default="data/node.db")
    parser.add_argument("--dev", action="store_true", help="Düşük zorluklu geliştirme ağı")
    parser.add_argument("--host", default="127.0.0.1", help="Dinleme adresi (dışarıya açmak için 0.0.0.0)")
    parser.add_argument("--port", type=int, default=9333)
    parser.add_argument("--peer", type=parse_peer, action="append", default=[], help="Bağlanılacak eş (host:port)")
    parser.add_argument("--target-peers", type=int, default=8)
    parser.add_argument("--mine-address", help="Sürekli kaz; ödüller bu adrese ('auto': geçici adres üret)")
    parser.add_argument("--mine-pause", type=float, default=1.0, help="Bloklar arası bekleme (sn)")
    parser.add_argument("--web", type=int, metavar="PORT", help="Web panelini de başlat")
    parser.add_argument("--web-host", default="127.0.0.1", help="Panel dinleme adresi (Docker'da 0.0.0.0)")
    parser.add_argument("--reconnect", type=float, default=5.0,
                        help="Hiç eş kalmadığında --peer adreslerine yeniden bağlanma aralığı (sn, 0: kapalı)")
    parser.add_argument("--report", type=float, default=10.0, help="Durum yazdırma aralığı (sn)")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)
    if args.mine_address == "auto":
        args.mine_address = Wallet.create(label="miner").address
        print(f"Kazım adresi (geçici): {args.mine_address}")
    if args.mine_address and not is_valid_address(args.mine_address):
        parser.error("--mine-address geçersiz")
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING,
                        format="%(asctime)s %(name)s %(message)s")
    try:
        asyncio.run(run(args))
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
