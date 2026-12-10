"""Zincir komut satırı arayüzü.

Örnekler::

    qsc-chain --db data/chain.db mine wallets/ali.wallet.json --count 3
    qsc-chain --db data/chain.db send wallets/ali.wallet.json QSC01... 2.5 --fee 0.001
    qsc-chain --db data/chain.db balance QSC01...
    qsc-chain --db data/chain.db info
    qsc-chain --db data/chain.db verify

``--dev`` hızlı test parametrelerini (düşük zorluk) kullanır.
"""

from __future__ import annotations

import argparse
import getpass
import json
import sys
from decimal import Decimal, InvalidOperation

from ..consensus.params import DEV_PARAMS, ChainParams
from ..transactions import COIN, TransactionError, create_transaction
from ..wallet import KeystoreError, is_valid_address, load_wallet
from .block import BlockError
from .chain import Blockchain
from .storage import SQLiteBlockStore


def parse_amount(text: str) -> int:
    try:
        value = Decimal(text) * COIN
    except InvalidOperation as exc:
        raise argparse.ArgumentTypeError(f"Geçersiz miktar: {text}") from exc
    if value != value.to_integral_value() or value < 0:
        raise argparse.ArgumentTypeError("Miktar en fazla 6 ondalık basamak olabilir")
    return int(value)


def fmt(units: int) -> str:
    return f"{Decimal(units) / COIN:f} QSC"


def _load(path: str):
    return load_wallet(path, getpass.getpass("Parola: "))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="qsc-chain", description="Quantum Shield Chain düğümü")
    parser.add_argument("--db", default="data/chain.db", help="SQLite veritabanı yolu")
    parser.add_argument("--dev", action="store_true", help="Düşük zorluklu geliştirme zinciri")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("mine", help="Blok üret")
    p.add_argument("wallet")
    p.add_argument("--count", type=int, default=1)

    p = sub.add_parser("send", help="İşlem oluştur ve havuza ekle")
    p.add_argument("wallet")
    p.add_argument("to")
    p.add_argument("amount", type=parse_amount)
    p.add_argument("--fee", type=parse_amount, default=0)
    p.add_argument("--memo", default="")

    p = sub.add_parser("balance", help="Adres bakiyesi")
    p.add_argument("address")

    sub.add_parser("info", help="Zincir özeti")
    sub.add_parser("verify", help="Tüm zinciri yeniden doğrula")
    sub.add_parser("audit", help="Bütünlük ve ekonomik değişmez denetimi")

    args = parser.parse_args(argv)
    params = DEV_PARAMS if args.dev else ChainParams()
    try:
        with SQLiteBlockStore(args.db) as store:
            chain = Blockchain(params, store=store)
            if args.cmd == "mine":
                wallet = _load(args.wallet)
                for _ in range(args.count):
                    b = chain.mine_block(wallet.address)
                    print(f"#{b.height} {b.hash[:16]}… işlem={len(b.transactions)} zorluk={b.header.difficulty}")
            elif args.cmd == "send":
                if not is_valid_address(args.to):
                    print("Hata: alıcı adresi geçersiz", file=sys.stderr)
                    return 1
                wallet = _load(args.wallet)
                tx = create_transaction(
                    wallet, args.to, args.amount, args.fee,
                    chain.next_nonce(wallet.address), memo=args.memo,
                    chain_id=params.name,
                )
                print(f"Havuza eklendi: {chain.submit_transaction(tx)}")
            elif args.cmd == "balance":
                print(fmt(chain.balance(args.address)))
            elif args.cmd == "info":
                print(json.dumps({
                    "network": params.name,
                    "height": chain.height,
                    "tip": chain.tip.hash,
                    "difficulty": chain.tip.header.difficulty,
                    "pending_transactions": len(chain.mempool),
                }, indent=2, ensure_ascii=False))
            elif args.cmd == "audit":
                from ..security.audit import audit_chain

                report = audit_chain(chain)
                print(json.dumps({
                    "ok": report.ok,
                    "height": report.height,
                    "transactions": report.transactions,
                    "total_supply": fmt(report.total_supply),
                    "max_supply": fmt(report.max_supply),
                    "side_blocks": report.side_blocks,
                    "problems": report.problems,
                }, indent=2, ensure_ascii=False))
                return 0 if report.ok else 1
            elif args.cmd == "verify":
                chain.verify_integrity()
                print(f"Zincir geçerli: {chain.height + 1} blok")
    except (BlockError, TransactionError, KeystoreError) as exc:
        print(f"Hata: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
