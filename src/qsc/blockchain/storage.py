"""SQLite ile kalıcı blok depolama.

Ana zincirdeki ve yan dallardaki tüm bloklar özetleriyle saklanır; zincir
açılırken bloklar yükseklik sırasıyla yeniden doğrulanarak eklenir ve en çok
işe sahip dal yeniden seçilir. Veritabanı elle değiştirilse bile bozuk blok
kabul edilmez.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from .block import Block

_SCHEMA = """
CREATE TABLE IF NOT EXISTS blocks (
    seq       INTEGER PRIMARY KEY AUTOINCREMENT,
    hash      TEXT NOT NULL UNIQUE,
    prev_hash TEXT NOT NULL,
    height    INTEGER NOT NULL,
    data      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS blocks_height ON blocks(height);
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
        # Web sunucusu gibi çok iş parçacıklı kullanımda erişim dışarıdan bir
        # kilitle sıraya sokulur (bkz. qsc.web.node.Node).
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        if self.path != ":memory:":
            self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.executescript(_SCHEMA)

    def append(self, block: Block) -> None:
        with self._conn:
            self._conn.execute(
                "INSERT INTO blocks (hash, prev_hash, height, data) VALUES (?, ?, ?, ?)",
                (
                    block.hash,
                    block.header.prev_hash,
                    block.height,
                    json.dumps(block.to_dict(), separators=(",", ":")),
                ),
            )

    def load_all(self) -> list[dict]:
        """Tüm bloklar, yükseklik ve eklenme sırasına göre."""
        rows = self._conn.execute("SELECT data FROM blocks ORDER BY height, seq").fetchall()
        return [json.loads(d) for (d,) in rows]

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
