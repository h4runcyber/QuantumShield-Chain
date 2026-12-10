"""Zincir parametreleri. Tüm düğümler aynı parametreleri kullanmalıdır."""

from __future__ import annotations

from dataclasses import dataclass

from ..transactions import COIN


@dataclass(frozen=True)
class ChainParams:
    name: str = "qsc-main"
    genesis_timestamp: int = 1_765_324_800  # 2025-12-10 00:00:00 UTC
    initial_difficulty: int = 22  # başlangıçta hash'in ilk 22 biti sıfır
    min_difficulty: int = 1
    max_difficulty: int = 255
    block_reward: int = 50 * COIN
    target_block_time: int = 30  # saniye
    retarget_interval: int = 10  # kaç blokta bir zorluk ayarlanır
    max_block_transactions: int = 500
    max_future_drift: int = 2 * 60 * 60  # gelecekteki zaman damgası toleransı
    median_time_span: int = 11


# Testler ve yerel denemeler için hızlı parametreler
DEV_PARAMS = ChainParams(name="qsc-dev", initial_difficulty=8, target_block_time=1)
