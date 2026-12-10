"""SQLite ile kalıcı blok depolama.

Bloklar JSON olarak saklanır. Zincir açılırken her blok baştan doğrulanır;
yani veritabanı dosyası elle değiştirilse bile bozuk blok kabul edilmez.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from .block import Block

_SCHEMA = """
CREATE TABLE IF NOT EXISTS blocks (
    height INTEGER PRIMARY KEY,
    hash   TEXT NOT NULL UNIQUE,
    data   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS mempool (
    txid TEXT PRIMARY KEY,
    data TEXT NOT NULL
);
"""


class SQLiteBlockStore:
    def __init__(self, path: str | Path):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.path)
        self._conn.execute("PRAGMA journal_mode=WAL" if self.path != ":memory:" else "PRAGMA journal_mode=MEMORY")
        self._conn.executescript(_SCHEMA)

    def append(self, block: Block) -> None:
        with self._conn:
            self._conn.execute(
                "INSERT INTO blocks (height, hash, data) VALUES (?, ?, ?)",
                (block.height, block.hash, json.dumps(block.to_dict(), separators=(",", ":"))),
            )

    def load_all(self) -> list[dict]:
        rows = self._conn.execute("SELECT height, data FROM blocks ORDER BY height").fetchall()
        result = []
        for expected, (height, data) in enumerate(rows):
            if height != expected:
                raise ValueError(f"Depoda eksik blok: {expected}")
            result.append(json.loads(data))
        return result

    def save_mempool(self, transactions) -> None:
        """Bekleyen işlemleri kaydeder (eskileri silinir)."""
        with self._conn:
            self._conn.execute("DELETE FROM mempool")
            self._conn.executemany(
                "INSERT INTO mempool (txid, data) VALUES (?, ?)",
                [(tx.txid, json.dumps(tx.to_dict(), separators=(",", ":"))) for tx in transactions],
            )

    def load_mempool(self) -> list[dict]:
        return [json.loads(d) for (d,) in self._conn.execute("SELECT data FROM mempool ORDER BY rowid")]

    def count(self) -> int:
        return self._conn.execute("SELECT COUNT(*) FROM blocks").fetchone()[0]

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "SQLiteBlockStore":
        return self

    def __exit__(self, *exc) -> None:
        self.close()
