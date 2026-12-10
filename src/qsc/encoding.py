"""Kanonik (deterministik) serileştirme yardımcıları.

İmzalanan ve özetlenen her yapı aynı baytlara dönüşmelidir; aksi halde farklı
düğümler aynı işlem için farklı özet hesaplar. Bu yüzden anahtarları sıralı,
boşluksuz JSON kullanılır. Bayt alanları hex olarak yazılır.
"""

from __future__ import annotations

import json
from typing import Any


def canonical_json(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
