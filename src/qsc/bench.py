"""``qsc-bench``: performans ölçümleri.

Kriptografik işlemler, işlem/blok doğrulama, madencilik hızı ve SQLite'tan
zincir yükleme süresi ölçülür. Karşılaştırma için klasik (kuantuma dayanıksız)
Ed25519 imzası da ölçülür.
"""

from __future__ import annotations

import argparse
import json
import statistics
import tempfile
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from .blockchain import Blockchain, SQLiteBlockStore
from .consensus import mine
from .consensus.params import DEV_PARAMS
from .crypto import (
    SUPPORTED_KEM_ALGS,
    SUPPORTED_SIG_ALGS,
    decapsulate,
    encapsulate,
    generate_kem_keypair,
    generate_signing_keypair,
    open_sealed,
    seal,
)
from .blockchain.block import build_block
from .transactions import COIN, create_coinbase, create_transaction
from .wallet import Wallet


@dataclass
class Measurement:
    group: str
    name: str
    ops_per_sec: float
    ms_per_op: float
    note: str = ""


def measure(fn: Callable[[], object], min_time: float, min_runs: int = 3) -> float:
    """Ortalama süreyi (saniye) döndürür; en az ``min_time`` boyunca çalışır."""
    fn()  # ısınma
    times = []
    total = 0.0
    while total < min_time or len(times) < min_runs:
        t = time.perf_counter()
        fn()
        d = time.perf_counter() - t
        times.append(d)
        total += d
    return statistics.median(times)


def _m(group, name, secs, note="") -> Measurement:
    return Measurement(group, name, round(1 / secs, 1), round(secs * 1000, 4), note)


def bench_signatures(min_time: float) -> list[Measurement]:
    out = []
    msg = b"x" * 256
    for alg in SUPPORTED_SIG_ALGS:
        kp = generate_signing_keypair(alg)
        sig = kp.sign(msg)
        note = f"açık anahtar {len(kp.public_key)} B, imza {len(sig)} B"
        out.append(_m(alg, "anahtar üretimi", measure(lambda: generate_signing_keypair(alg), min_time)))
        out.append(_m(alg, "imzalama", measure(lambda: kp.sign(msg), min_time), note))
        out.append(_m(alg, "doğrulama", measure(lambda: kp.verify(msg, sig), min_time)))
    ed = Ed25519PrivateKey.generate()
    ed_sig = ed.sign(msg)
    pub = ed.public_key()
    out.append(_m("Ed25519 (klasik)", "imzalama", measure(lambda: ed.sign(msg), min_time),
                  "açık anahtar 32 B, imza 64 B; kuantuma dayanıksız"))
    out.append(_m("Ed25519 (klasik)", "doğrulama", measure(lambda: pub.verify(ed_sig, msg), min_time)))
    return out


def bench_kem(min_time: float) -> list[Measurement]:
    out = []
    for alg in SUPPORTED_KEM_ALGS:
        kp = generate_kem_keypair(alg)
        ct, _ = encapsulate(alg, kp.public_key)
        note = f"açık anahtar {len(kp.public_key)} B, şifreli metin {len(ct)} B"
        out.append(_m(alg, "anahtar üretimi", measure(lambda: generate_kem_keypair(alg), min_time)))
        out.append(_m(alg, "kapsülleme", measure(lambda: encapsulate(alg, kp.public_key), min_time), note))
        out.append(_m(alg, "açma", measure(lambda: decapsulate(alg, kp.secret_key, ct), min_time)))
    kp = generate_kem_keypair()
    data = b"y" * 1024
    pkg = seal(kp.public_key, data)
    out.append(_m("ML-KEM-768 + AES-GCM", "1 KB şifreleme", measure(lambda: seal(kp.public_key, data), min_time)))
    out.append(_m("ML-KEM-768 + AES-GCM", "1 KB çözme", measure(lambda: open_sealed(kp, pkg), min_time)))
    return out


def bench_chain(min_time: float, block_txs: int, chain_blocks: int) -> list[Measurement]:
    out = []
    alice, bob = Wallet.create(), Wallet.create()
    params = replace(DEV_PARAMS, min_fee=0, max_block_transactions=block_txs + 1)

    tx = create_transaction(alice, bob.address, COIN, 0, 0, chain_id=params.name)
    out.append(_m("İşlem", "oluşturma + imzalama", measure(
        lambda: create_transaction(alice, bob.address, COIN, 0, 0, chain_id=params.name), min_time)))
    out.append(_m("İşlem", "yapısal doğrulama", measure(tx.validate_structure, min_time),
                  f"serileştirilmiş boyut {len(json.dumps(tx.to_dict()))} B"))

    # Çok işlemli blok doğrulaması
    clock = [params.genesis_timestamp + 10]
    chain = Blockchain(params, clock=lambda: clock[0])
    senders = [Wallet.create() for _ in range(block_txs)]
    for s in senders:
        clock[0] += 1
        chain.mine_block(s.address)
    for s in senders:
        chain.submit_transaction(create_transaction(s, bob.address, COIN, 0, 0, timestamp=clock[0], chain_id=params.name))
    clock[0] += 1
    block = mine(chain.create_block_template(alice.address))

    def validate():
        from .consensus import validate_block
        validate_block(block, chain.blocks, chain.state, params, now=clock[0])

    secs = measure(validate, min_time, min_runs=2)
    out.append(_m("Blok", f"{block_txs} işlemli blok doğrulama", secs,
                  f"işlem başına {secs / block_txs * 1000:.3f} ms"))

    # Madencilik hızı (zorluk yüksek, sınırlı deneme)
    template = build_block(1, "00" * 32, [create_coinbase(alice.address, 1, 1, 1, params.name)], 1, 255)
    tries = 50_000
    secs = measure(lambda: mine(template, max_tries=tries), min_time, min_runs=1)
    out.append(Measurement("Madencilik", "SHA3-256 hash hızı", round(tries / secs), round(secs / tries * 1000, 6),
                           f"ana ağ zorluğu 22 bit için ortalama {2**22 / (tries / secs):.1f} sn/blok"))

    # SQLite'tan zincir yükleme
    with tempfile.TemporaryDirectory() as d:
        db = Path(d) / "c.db"
        with SQLiteBlockStore(db) as store:
            c = Blockchain(params, store=store, clock=lambda: clock[0])
            for _ in range(chain_blocks):
                clock[0] += 1
                c.mine_block(alice.address)
        def load():
            with SQLiteBlockStore(db) as st:
                Blockchain(params, store=st, clock=lambda: clock[0])
        secs = measure(load, min_time, min_runs=2)
        out.append(_m("Depolama", f"{chain_blocks} bloklu zinciri yükle + doğrula", secs))
    return out


def run(min_time: float = 0.3, block_txs: int = 100, chain_blocks: int = 200) -> list[Measurement]:
    return bench_signatures(min_time) + bench_kem(min_time) + bench_chain(min_time, block_txs, chain_blocks)


def format_table(results: list[Measurement]) -> str:
    rows = [("Grup", "İşlem", "işlem/sn", "ms/işlem", "Not")]
    rows += [(m.group, m.name, f"{m.ops_per_sec:,.0f}", f"{m.ms_per_op:.4f}", m.note) for m in results]
    widths = [max(len(r[i]) for r in rows) for i in range(4)]
    lines = []
    for i, r in enumerate(rows):
        lines.append("  ".join([r[0].ljust(widths[0]), r[1].ljust(widths[1]),
                                r[2].rjust(widths[2]), r[3].rjust(widths[3]), r[4]]))
        if i == 0:
            lines.append("-" * len(lines[0]))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="qsc-bench", description="Performans ölçümleri")
    parser.add_argument("--quick", action="store_true", help="Kısa ve küçük ölçüm")
    parser.add_argument("--json", action="store_true", help="JSON çıktı")
    args = parser.parse_args(argv)
    results = run(0.05, 20, 30) if args.quick else run()
    if args.json:
        print(json.dumps([m.__dict__ for m in results], indent=2, ensure_ascii=False))
    else:
        print(format_table(results))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
