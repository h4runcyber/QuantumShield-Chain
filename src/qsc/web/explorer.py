"""Blok gezgini dizini: işlem ve adres aramaları için ana zincir üzerinde indeks.

Zincirin kendisi yalnızca blok listesini ve hesap durumunu tutar. Gezgin bir
işlemi kimliğinden ya da bir adresin geçmişini bulabilmek için ana zincirdeki
her işlemin konumunu ve adres başına özet sayaçları saklar.

İndeks tembel güncellenir: her sorguda ``sync()`` ana zincirin ucuna bakar.
Zincir yalnızca uzadıysa yeni bloklar eklenir; yeniden düzenleme (reorg)
olduysa indeks çatallanma noktasından sonrası atılarak yeniden kurulur.
Çağıran taraf düğüm kilidini tutmalıdır.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..blockchain import Block, Blockchain
from ..transactions import Transaction
from ..wallet.address import is_valid_address

HEX = re.compile(r"^[0-9a-f]+$")
MIN_PREFIX = 8  # kısa hex önekleriyle arama için en az karakter


@dataclass
class AddressStats:
    received: int = 0
    sent: int = 0
    fees_paid: int = 0
    mined: int = 0  # coinbase ödülleri (ücretler dahil)
    blocks_mined: int = 0
    tx_count: int = 0
    first_height: int | None = None
    last_height: int | None = None
    txs: list[tuple[int, int]] = field(default_factory=list)  # (yükseklik, sıra)


class ExplorerIndex:
    def __init__(self, chain: Blockchain):
        self.chain = chain
        self._hashes: list[str] = []
        self.tx_loc: dict[str, tuple[int, int]] = {}
        self.addresses: dict[str, AddressStats] = {}
        self.tx_total = 0  # coinbase hariç
        self.fees_total = 0

    # ---- senkronizasyon ---------------------------------------------------
    def sync(self) -> None:
        blocks = self.chain.blocks
        n = len(self._hashes)
        if n and (n > len(blocks) or blocks[n - 1].hash != self._hashes[-1]):
            self._reset()  # reorg: yeniden kur (basit ve her zaman doğru)
            n = 0
        for b in blocks[n:]:
            self._add(b)

    def _reset(self) -> None:
        self._hashes.clear()
        self.tx_loc.clear()
        self.addresses.clear()
        self.tx_total = 0
        self.fees_total = 0

    def _stats(self, address: str, height: int) -> AddressStats:
        s = self.addresses.get(address)
        if s is None:
            s = self.addresses[address] = AddressStats(first_height=height)
        s.last_height = height
        return s

    def _add(self, b: Block) -> None:
        self._hashes.append(b.hash)
        for i, tx in enumerate(b.transactions):
            self.tx_loc[tx.txid] = (b.height, i)
            r = self._stats(tx.recipient, b.height)
            r.txs.append((b.height, i))
            r.tx_count += 1
            if tx.is_coinbase:
                r.mined += tx.amount
                r.blocks_mined += 1
                continue
            r.received += tx.amount
            s = self._stats(tx.sender, b.height)
            s.txs.append((b.height, i))
            s.tx_count += 1
            s.sent += tx.amount
            s.fees_paid += tx.fee
            self.tx_total += 1
            self.fees_total += tx.fee

    # ---- sorgular ---------------------------------------------------------
    def tx_at(self, loc: tuple[int, int]) -> tuple[Transaction, Block]:
        b = self.chain.blocks[loc[0]]
        return b.transactions[loc[1]], b

    def find_tx(self, txid: str) -> tuple[Transaction, Block] | None:
        self.sync()
        loc = self.tx_loc.get(txid)
        return self.tx_at(loc) if loc else None

    def address_txs(self, address: str, offset: int, limit: int) -> list[tuple[Transaction, Block]]:
        """Adresin işlemleri, en yeniden eskiye."""
        self.sync()
        s = self.addresses.get(address)
        if s is None:
            return []
        locs = s.txs[::-1][offset:offset + limit]
        return [self.tx_at(loc) for loc in locs]

    def recent_txs(self, limit: int, include_coinbase: bool = False) -> list[tuple[Transaction, Block]]:
        out: list[tuple[Transaction, Block]] = []
        for b in reversed(self.chain.blocks):
            for tx in reversed(b.transactions):
                if tx.is_coinbase and not include_coinbase:
                    continue
                out.append((tx, b))
                if len(out) >= limit:
                    return out
        return out

    def richlist(self, limit: int) -> list[tuple[str, int]]:
        balances = self.chain.state.balances
        top = sorted(((a, v) for a, v in balances.items() if v > 0), key=lambda x: (-x[1], x[0]))
        return top[:limit]

    def search(self, query: str) -> dict | None:
        """Sorgunun türünü bulur: yükseklik, blok özeti, işlem kimliği,
        adres ya da (en az 8 karakterlik) blok/işlem öneki."""
        self.sync()
        q = query.strip()
        if not q:
            return None
        c = self.chain
        if q.isdigit():
            h = int(q)
            return {"type": "block", "id": c.blocks[h].hash, "height": h} if h <= c.height else None
        if q.upper().startswith("QSC"):
            q = "QSC" + q[3:].lower()
            if is_valid_address(q):
                return {"type": "address", "id": q}
            return None
        q = q.lower().removeprefix("0x")
        if not HEX.match(q):
            return None
        b = c.find_block(q)
        if b is not None:
            return {"type": "block", "id": b.hash, "height": b.height}
        if q in self.tx_loc:
            return {"type": "transaction", "id": q}
        if q in c.mempool:
            return {"type": "transaction", "id": q}
        if len(q) < MIN_PREFIX:
            return None
        # Önek araması: yalnızca tek eşleşme varsa sonuç döner
        matches = [("block", h) for h in c.index if h.startswith(q)]
        matches += [("transaction", t) for t in self.tx_loc if t.startswith(q)]
        matches += [("transaction", t) for t in c.mempool if t.startswith(q) and t not in self.tx_loc]
        if len(matches) == 1:
            kind, ident = matches[0]
            res = {"type": kind, "id": ident}
            if kind == "block":
                res["height"] = c.find_block(ident).height
            return res
        if len(matches) > 1:
            return {"type": "ambiguous", "matches": [{"type": k, "id": i} for k, i in matches[:10]]}
        return None
