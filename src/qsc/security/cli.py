"""``qsc-attack``: tüm saldırı senaryolarını çalıştırır ve rapor basar."""

from __future__ import annotations

import argparse
import sys

from .attacks import run_all_attacks
from .report import format_report
from .simulation import nakamoto_probability, simulate_double_spend


def probability_table(trials: int, seed: int) -> str:
    qs = (0.10, 0.20, 0.30, 0.40, 0.45)
    zs = (1, 3, 6)
    head = "q (saldırgan) | " + " | ".join(f"z={z}: formül / eşitleme / geçme" for z in zs)
    lines = [head, "-" * len(head)]
    for q in qs:
        cells = []
        for z in zs:
            f = nakamoto_probability(q, z)
            tie = simulate_double_spend(q, z, trials=trials, seed=seed, must_overtake=False)
            s = simulate_double_spend(q, z, trials=trials, seed=seed)
            cells.append(f"{f:.4f} / {tie:.4f} / {s:.4f}  ")
        lines.append(f"{q:13.2f} | " + " | ".join(cells))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="qsc-attack", description="Saldırı simülasyonları")
    parser.add_argument("--trials", type=int, default=20_000, help="Monte Carlo deneme sayısı")
    parser.add_argument("--seed", type=int, default=1)
    args = parser.parse_args(argv)

    print("== Saldırı senaryoları ==\n")
    results = run_all_attacks()
    print(format_report(results))
    print("\n== Çift harcama başarı olasılığı (z onaydan sonra) ==\n")
    print(probability_table(args.trials, args.seed))
    print(
        "\nformül: Nakamoto (2008); eşitleme: benzetim, eşit dal yeterli; "
        "geçme: benzetim, bu zincirin kuralı (eşit işte ilk görülen dal kalır)."
    )
    return 0 if all(r.as_expected for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
