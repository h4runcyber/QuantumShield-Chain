"""Saldırı sonuçlarının ortak biçimi."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class AttackResult:
    name: str
    category: str
    blocked: bool  # True: sistem saldırıyı engelledi
    detail: str
    expected_blocked: bool = True  # False: bu saldırının başarılı olması beklenir (ör. %51)

    @property
    def as_expected(self) -> bool:
        return self.blocked == self.expected_blocked


def format_report(results: list[AttackResult]) -> str:
    lines = []
    width = max(len(r.name) for r in results)
    for r in results:
        mark = "ENGELLENDİ" if r.blocked else "BAŞARILI  "
        flag = "✓" if r.as_expected else "✗ BEKLENMEYEN SONUÇ"
        lines.append(f"{flag} [{mark}] {r.name.ljust(width)}  {r.detail}")
    ok = sum(r.as_expected for r in results)
    lines.append("")
    lines.append(f"{ok}/{len(results)} senaryo beklendiği gibi sonuçlandı.")
    return "\n".join(lines)
