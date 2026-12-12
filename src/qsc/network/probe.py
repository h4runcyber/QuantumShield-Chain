"""Uzaktaki düğümleri yoklama (``qsc-netstatus``).

Her düğüme geçici bir kimlikle şifreli kanal açılır ve düğümün bağlanınca
gönderdiği ``status`` mesajı okunur. Böylece düğümün HTTP arayüzü olmasa da
yüksekliği ve zincir ucu öğrenilir. ``--wait-converge`` ile tüm düğümler
aynı uca gelene kadar beklenir (test ağının sağlık denetimi).

Örnek::

    qsc-netstatus --dev node1:9333 node2:9333 node3:9333 --wait-converge 60
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from ..blockchain.chain import make_genesis
from ..consensus.params import DEV_PARAMS, ChainParams
from ..wallet import Wallet
from . import protocol as P
from .protocol import ProtocolError
from .secure import SecureChannel, handshake

CONNECT_ERRORS = (OSError, ProtocolError, asyncio.IncompleteReadError, asyncio.TimeoutError)


def parse_target(text: str) -> tuple[str, int]:
    host, _, port = text.strip().rpartition(":")
    if not host or not port.isdigit():
        raise ValueError(f"host:port bekleniyor: {text}")
    return host, int(port)


async def open_channel(
    target: tuple[str, int],
    params: ChainParams,
    identity: Wallet | None = None,
    timeout: float = 5.0,
) -> SecureChannel:
    """Hedefe geçici (veya verilen) kimlikle şifreli kanal açar."""
    reader, writer = await asyncio.wait_for(asyncio.open_connection(*target), timeout)
    try:
        return await handshake(
            reader, writer, identity or Wallet.create(label="probe"),
            params.name, make_genesis(params).hash, initiator=True,
        )
    except BaseException:
        writer.close()
        raise


async def fetch_status(target: tuple[str, int], params: ChainParams, timeout: float = 5.0) -> dict:
    """Düğümün yüksekliğini, ucunu ve toplam işini döndürür."""
    channel = await open_channel(target, params, timeout=timeout)
    try:
        while True:
            msg = await asyncio.wait_for(channel.recv(), timeout)
            if msg.get("type") == P.STATUS:
                return {"height": int(msg["height"]), "tip": msg["tip"], "work": int(msg["work"])}
    finally:
        channel.close()


async def snapshot(targets: list[tuple[str, int]], params: ChainParams) -> list[dict | Exception]:
    async def one(t):
        try:
            return await fetch_status(t, params)
        except CONNECT_ERRORS as exc:
            return exc

    return await asyncio.gather(*(one(t) for t in targets))


def converged(results: list[dict | Exception], min_height: int = 0) -> bool:
    if any(isinstance(r, Exception) for r in results):
        return False
    return len({r["tip"] for r in results}) == 1 and results[0]["height"] >= min_height


async def wait_converge(
    targets: list[tuple[str, int]], params: ChainParams, timeout: float, min_height: int = 0
) -> tuple[bool, list[dict | Exception]]:
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while True:
        results = await snapshot(targets, params)
        if converged(results, min_height) or loop.time() > end:
            return converged(results, min_height), results
        await asyncio.sleep(1.0)


def format_table(targets: list[tuple[str, int]], results: list[dict | Exception]) -> str:
    lines = [f"{'düğüm':24} {'yükseklik':>9}  uç"]
    for (host, port), r in zip(targets, results):
        name = f"{host}:{port}"
        if isinstance(r, Exception):
            lines.append(f"{name:24} {'-':>9}  ulaşılamadı ({type(r).__name__}: {r})")
        else:
            lines.append(f"{name:24} {r['height']:>9}  {r['tip'][:24]}…")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="qsc-netstatus", description="Düğümlerin zincir durumunu yokla")
    parser.add_argument("targets", nargs="+", help="host:port (virgülle de ayrılabilir)")
    parser.add_argument("--dev", action="store_true", help="Geliştirme ağı")
    parser.add_argument("--wait-converge", type=float, metavar="SN",
                        help="Tüm düğümler aynı uca gelene kadar en fazla bu kadar bekle")
    parser.add_argument("--min-height", type=int, default=0, help="Yakınsama için en düşük yükseklik")
    args = parser.parse_args(argv)
    params = DEV_PARAMS if args.dev else ChainParams()
    try:
        targets = [parse_target(t) for arg in args.targets for t in arg.split(",") if t.strip()]
    except ValueError as exc:
        parser.error(str(exc))

    if args.wait_converge is None:
        results = asyncio.run(snapshot(targets, params))
        print(format_table(targets, results))
        return 0 if not any(isinstance(r, Exception) for r in results) else 1

    ok, results = asyncio.run(wait_converge(targets, params, args.wait_converge, args.min_height))
    print(format_table(targets, results))
    print("Ağ yakınsadı: tüm düğümler aynı uçta." if ok else "Ağ belirtilen sürede yakınsamadı.")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
