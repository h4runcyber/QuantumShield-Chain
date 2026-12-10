"""Blok kabul kuralları.

Yeni bir blok zincirin ucuna eklenmeden önce şu kontrollerden geçer:

1. Yükseklik ve önceki blok özeti zincirin ucuyla eşleşir.
2. Zorluk, zincir geçmişine göre beklenen değerdir ve PoW geçerlidir.
3. Zaman damgası son blokların medyanından büyük, gelecekte çok uzak değil.
4. İşlem sayısı sınırı aşmaz, ilk işlem (ve yalnızca ilki) coinbase'dir.
5. Merkle kökü işlemlerle eşleşir, aynı işlem iki kez yer almaz, blok boyutu
   sınırı aşılmaz.
6. Her işlemin ``chain_id``'si bu zincire aittir; imzası, nonce'u ve bakiyesi
   geçerlidir.
7. Coinbase miktarı en fazla blok ödülü + toplam ücrettir.
"""

from __future__ import annotations

import statistics
import time
from typing import Sequence

from ..blockchain.block import Block, BlockError, block_size
from ..blockchain.state import State
from ..transactions import TransactionError
from .params import ChainParams
from .pow import check_pow


def median_time_past(chain: Sequence[Block], params: ChainParams) -> int:
    recent = [b.header.timestamp for b in chain[-params.median_time_span:]]
    return int(statistics.median(recent))


def block_work(difficulty: int) -> int:
    """Bir bloğun temsil ettiği ortalama hash denemesi sayısı."""
    return 1 << difficulty


def expected_difficulty(chain: Sequence[Block], params: ChainParams) -> int:
    """Bir sonraki blok için gereken zorluk.

    Her ``retarget_interval`` blokta bir, son aralıktaki blokların ne kadar
    sürede üretildiğine bakılır. Hedefin yarısından hızlıysa zorluk 1 bit
    artar, iki katından yavaşsa 1 bit azalır.
    """
    tip = chain[-1]
    next_height = tip.height + 1
    current = tip.header.difficulty if tip.height > 0 else params.initial_difficulty
    # Genesis zaman damgası sabit olduğu için ilk aralık hesaba katılmaz.
    if next_height % params.retarget_interval != 0 or next_height <= params.retarget_interval:
        return current
    first = chain[-params.retarget_interval]
    actual = tip.header.timestamp - first.header.timestamp
    expected = params.target_block_time * (params.retarget_interval - 1)
    if actual < expected // 2:
        current += 1
    elif actual > expected * 2:
        current -= 1
    return max(params.min_difficulty, min(params.max_difficulty, current))


def validate_block(
    block: Block,
    chain: Sequence[Block],
    state: State,
    params: ChainParams,
    now: int | None = None,
) -> State:
    """Bloğu doğrular ve uygulandıktan sonraki yeni durumu döndürür.

    ``state`` değiştirilmez. Geçersiz blokta ``BlockError`` fırlatılır.
    """
    tip = chain[-1]
    h = block.header
    now = int(time.time()) if now is None else now

    if h.version != 1:
        raise BlockError("Desteklenmeyen blok sürümü")
    if h.height != tip.height + 1:
        raise BlockError(f"Yükseklik hatalı: beklenen {tip.height + 1}, gelen {h.height}")
    if h.prev_hash != tip.hash:
        raise BlockError("Önceki blok özeti zincirin ucuyla eşleşmiyor")
    if h.difficulty != expected_difficulty(chain, params):
        raise BlockError("Zorluk değeri hatalı")
    if not check_pow(block):
        raise BlockError("Proof of Work geçersiz")
    if h.timestamp <= median_time_past(chain, params):
        raise BlockError("Zaman damgası çok eski")
    if h.timestamp > now + params.max_future_drift:
        raise BlockError("Zaman damgası gelecekte")

    txs = block.transactions
    if not txs or not txs[0].is_coinbase:
        raise BlockError("İlk işlem coinbase olmalı")
    if len(txs) > params.max_block_transactions:
        raise BlockError("Blokta çok fazla işlem var")
    if block.compute_merkle_root() != h.merkle_root:
        raise BlockError("Merkle kökü eşleşmiyor")
    txids = [tx.txid for tx in txs]
    if len(set(txids)) != len(txids):
        raise BlockError("Blokta tekrar eden işlem var")
    if block_size(block) > params.max_block_bytes:
        raise BlockError("Blok boyutu sınırı aşıyor")
    for tx in txs:
        if tx.chain_id != params.name:
            raise BlockError(f"İşlem başka bir zincire ait: {tx.chain_id}")

    coinbase = txs[0]
    new_state = state.copy()
    total_fees = 0
    try:
        coinbase.validate_structure()
        if coinbase.nonce != h.height:
            raise BlockError("Coinbase nonce'u blok yüksekliğine eşit olmalı")
        for tx in txs[1:]:
            if tx.is_coinbase:
                raise BlockError("Blokta birden fazla coinbase var")
            tx.validate_structure()
            if tx.timestamp > h.timestamp + params.max_future_drift:
                raise BlockError("İşlem zaman damgası bloktan çok ileride")
            new_state.apply_transaction(tx)
            total_fees += tx.fee
    except BlockError:
        raise
    except TransactionError as exc:
        raise BlockError(f"Geçersiz işlem: {exc}") from exc

    if coinbase.amount > params.block_reward + total_fees:
        raise BlockError("Coinbase ödülü izin verilenden fazla")
    new_state.credit(coinbase.recipient, coinbase.amount)
    return new_state
