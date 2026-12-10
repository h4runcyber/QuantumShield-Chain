"""Basit komut satırı arayüzü.

Örnekler::

    qsc-wallet create wallets/alice.wallet.json --label alice
    qsc-wallet info wallets/alice.wallet.json
    qsc-wallet sign wallets/alice.wallet.json "merhaba"
"""

from __future__ import annotations

import argparse
import getpass
import json
import sys

from .keystore import KeystoreError, load_wallet, save_wallet
from .wallet import Wallet


def _password(confirm: bool) -> str:
    pw = getpass.getpass("Parola: ")
    if confirm and getpass.getpass("Parola (tekrar): ") != pw:
        raise SystemExit("Parolalar eşleşmiyor")
    return pw


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="qsc-wallet", description="Quantum Shield Chain cüzdanı")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_create = sub.add_parser("create", help="Yeni cüzdan oluştur")
    p_create.add_argument("path")
    p_create.add_argument("--label", default="")

    p_info = sub.add_parser("info", help="Cüzdanın açık bilgilerini göster")
    p_info.add_argument("path")

    p_sign = sub.add_parser("sign", help="Bir mesajı imzala (hex çıktı)")
    p_sign.add_argument("path")
    p_sign.add_argument("message")

    args = parser.parse_args(argv)
    try:
        if args.cmd == "create":
            wallet = Wallet.create(label=args.label)
            save_wallet(wallet, args.path, _password(confirm=True))
            print(f"Cüzdan oluşturuldu: {wallet.address}")
        elif args.cmd == "info":
            wallet = load_wallet(args.path, _password(confirm=False))
            info = wallet.public_info()
            info["signing_public_key"] = info["signing_public_key"][:32] + "..."
            info["kem_public_key"] = info["kem_public_key"][:32] + "..."
            print(json.dumps(info, indent=2, ensure_ascii=False))
        elif args.cmd == "sign":
            wallet = load_wallet(args.path, _password(confirm=False))
            print(wallet.sign(args.message.encode()).hex())
    except (KeystoreError, FileExistsError) as exc:
        print(f"Hata: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
