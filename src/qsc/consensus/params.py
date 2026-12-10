"""Zincir parametreleri. Tüm düğümler aynı parametreleri kullanmalıdır."""

from __future__ import annotations

from dataclasses import dataclass

from ..transactions import COIN, DEFAULT_CHAIN_ID


@dataclass(frozen=True)
class ChainParams:
    name: str = DEFAULT_CHAIN_ID  # işlemlerdeki chain_id ile aynı olmalı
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
    max_block_bytes: int = 6_000_000  # serileştirilmiş blok boyutu üst sınırı

    # Mempool politikası (konsensüs kuralı değil; düğüm kendi belirler)
    min_fee: int = 100  # 0.0001 QSC
    max_mempool_size: int = 5_000
    tx_max_age: int = 24 * 60 * 60  # bu süreden eski işlemler havuza alınmaz


# Testler ve yerel denemeler için hızlı parametreler
DEV_PARAMS = ChainParams(name="qsc-dev", initial_difficulty=8, target_block_time=1, min_fee=0)
