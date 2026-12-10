"""Security modülü: saldırı simülasyonları ve zincir bütünlük denetimi (Aşama 5)."""

from .attacks import ALL_ATTACKS, run_all_attacks
from .audit import AuditReport, audit_chain
from .report import AttackResult, format_report
from .simulation import nakamoto_probability, simulate_double_spend

__all__ = [
    "ALL_ATTACKS",
    "run_all_attacks",
    "AuditReport",
    "audit_chain",
    "AttackResult",
    "format_report",
    "nakamoto_probability",
    "simulate_double_spend",
]
