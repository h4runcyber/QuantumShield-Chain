"""``qsc-web``: paneli yerel olarak başlatır."""

from __future__ import annotations

import argparse

from ..blockchain import Blockchain, SQLiteBlockStore
from ..consensus.params import DEV_PARAMS, ChainParams
from .app import create_app
from .node import Node


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="qsc-web", description="Quantum Shield Chain paneli")
    parser.add_argument("--db", default="data/chain.db")
    parser.add_argument("--dev", action="store_true", help="Düşük zorluklu geliştirme zinciri")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--demo", action="store_true", help="Örnek cüzdanlar oluştur ve birkaç blok kaz")
    args = parser.parse_args(argv)

    params = DEV_PARAMS if args.dev else ChainParams()
    store = SQLiteBlockStore(args.db)
    node = Node(Blockchain(params, store=store))
    if args.demo:
        for label in ("ali", "ayse", "madenci"):
            node.create_wallet(label)
        node.mine("ali", 2)
        node.send("ali", node.wallet("ayse").address, "12.5", "0.001", "demo")
        node.mine("madenci", 1)
    print(f"Panel: http://{args.host}:{args.port}  (ağ: {params.name})")
    create_app(node).run(host=args.host, port=args.port, threaded=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
