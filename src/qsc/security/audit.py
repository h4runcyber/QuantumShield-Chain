"""Zincir bütünlük denetimi.

``verify_integrity`` tüm konsensüs kurallarını yeniden çalıştırır; bunun
üstüne ekonomik değişmezler kontrol edilir:

* Toplam para arzı = blok ödülü × ana zincir yüksekliği (ücretler sadece el
  değiştirir, yeni para yaratmaz; madenci ödülün altında alabilir).
* Hiçbir bakiye negatif değildir.
* Her blok bir öncekine özetle bağlıdır ve yükseklikler ardışıktır.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..blockchain import Blockchain, BlockError


@dataclass
class AuditReport:
    ok: bool
    height: int
    blocks: int
    transactions: int
    total_supply: int
    max_supply: int
    side_blocks: int
    problems: list[str] = field(default_factory=list)


def audit_chain(chain: Blockchain) -> AuditReport:
    problems: list[str] = []
    try:
        chain.verify_integrity()
    except BlockError as exc:
        problems.append(f"Konsensüs doğrulaması başarısız: {exc}")

    for i, block in enumerate(chain.blocks):
        if block.height != i:
            problems.append(f"{i}. konumdaki blok yüksekliği {block.height}")
        if i and block.header.prev_hash != chain.blocks[i - 1].hash:
            problems.append(f"{i}. blok önceki bloğa bağlı değil")

    supply = sum(chain.state.balances.values())
    max_supply = chain.params.block_reward * chain.height
    if supply > max_supply:
        problems.append(f"Para arzı sınırı aşıldı: {supply} > {max_supply}")
    negative = [a for a, b in chain.state.balances.items() if b < 0]
    if negative:
        problems.append(f"Negatif bakiye: {len(negative)} adres")

    tx_count = sum(len(b.transactions) for b in chain.blocks)
    return AuditReport(
        ok=not problems,
        height=chain.height,
        blocks=len(chain.blocks),
        transactions=tx_count,
        total_supply=supply,
        max_supply=max_supply,
        side_blocks=len(chain.index) - len(chain.blocks),
        problems=problems,
    )
