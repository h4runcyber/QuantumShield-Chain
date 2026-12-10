"""Çift harcama yarışının olasılık analizi.

Saldırgan toplam hash gücünün ``q`` kadarına sahip olsun (dürüst taraf
``p = 1 - q``). Satıcı ödemeyi ``z`` onaydan sonra kabul eder. Saldırgan bu
sırada gizlice kendi dalını kazar ve dürüst zinciri geçerse ödeme geri alınır.

* ``nakamoto_probability``: Bitcoin makalesindeki (Nakamoto 2008, bölüm 11)
  kapalı form.
* ``simulate_double_spend``: Aynı yarışın Monte Carlo benzetimi; her adımda
  bir sonraki bloğu ``q`` olasılıkla saldırgan bulur.

Benzetim formülden biraz düşük çıkar, çünkü (1) formül saldırganın dürüst
zinciri *yakalamasını* (eşitlemesini) yeterli sayar, oysa bu zincirde eşit işte
ilk görülen dal korunduğu için saldırganın *geçmesi* gerekir; (2) formül
saldırganın onay süresindeki ilerlemesini Poisson ile yaklaşık hesaplar.
"""

from __future__ import annotations

import math
import random


def nakamoto_probability(q: float, z: int) -> float:
    if not 0 <= q <= 1:
        raise ValueError("q 0 ile 1 arasında olmalı")
    p = 1 - q
    if q >= p:
        return 1.0
    lam = z * q / p
    total = 1.0
    for k in range(z + 1):
        poisson = math.exp(-lam) * lam**k / math.factorial(k)
        total -= poisson * (1 - (q / p) ** (z - k))
    return max(0.0, min(1.0, total))


def simulate_double_spend(
    q: float,
    z: int,
    trials: int = 10_000,
    max_deficit: int = 50,
    seed: int | None = None,
    must_overtake: bool = True,
) -> float:
    """Saldırganın başarı oranı (Monte Carlo).

    Dürüst zincir ``z`` onaya ulaşana kadar iki taraf blok bulur. Sonra
    saldırgan, açığı ``max_deficit`` bloğu aşmadan dürüst zinciri geçmeye
    (daha uzun dal = daha çok iş) çalışır. ``must_overtake=False`` ise
    eşitlemek yeterli sayılır (Nakamoto formülünün varsayımı).
    """
    lead = 1 if must_overtake else 0
    rng = random.Random(seed)
    wins = 0
    for _ in range(trials):
        honest = attacker = 0
        while honest < z:
            if rng.random() < q:
                attacker += 1
            else:
                honest += 1
        while True:
            if attacker - honest >= lead:
                wins += 1
                break
            if honest - attacker > max_deficit:
                break
            if rng.random() < q:
                attacker += 1
            else:
                honest += 1
    return wins / trials
