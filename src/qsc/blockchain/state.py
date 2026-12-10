"""Hesap durumu: bakiyeler ve nonce sayaçları."""

from __future__ import annotations

from dataclasses import dataclass, field

from ..transactions import Transaction, TransactionError


@dataclass
class State:
    balances: dict[str, int] = field(default_factory=dict)
    nonces: dict[str, int] = field(default_factory=dict)

    def copy(self) -> "State":
        return State(dict(self.balances), dict(self.nonces))

    def balance(self, address: str) -> int:
        return self.balances.get(address, 0)

    def nonce(self, address: str) -> int:
        """Bu adresten beklenen bir sonraki işlem nonce'u."""
        return self.nonces.get(address, 0)

    def check_transaction(self, tx: Transaction) -> None:
        """İşlemin bu duruma uygulanabilir olduğunu kontrol eder (imza hariç)."""
        if tx.is_coinbase:
            raise TransactionError("Coinbase sadece bloğun ilk işlemi olabilir")
        sender = tx.sender
        if tx.nonce != self.nonce(sender):
            raise TransactionError(
                f"Nonce hatalı: beklenen {self.nonce(sender)}, gelen {tx.nonce}"
            )
        if self.balance(sender) < tx.amount + tx.fee:
            raise TransactionError("Yetersiz bakiye")

    def apply_transaction(self, tx: Transaction) -> None:
        self.check_transaction(tx)
        sender = tx.sender
        self.balances[sender] = self.balance(sender) - tx.amount - tx.fee
        self.balances[tx.recipient] = self.balance(tx.recipient) + tx.amount
        self.nonces[sender] = self.nonce(sender) + 1

    def credit(self, address: str, amount: int) -> None:
        self.balances[address] = self.balance(address) + amount
