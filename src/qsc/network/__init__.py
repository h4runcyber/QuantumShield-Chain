"""Network modülü: kuantum dayanıklı şifreli P2P katmanı.

* ``secure``: ML-KEM ile anahtar değişimi + ML-DSA ile karşılıklı kimlik
  doğrulama, AES-256-GCM ile şifreli kanal.
* ``node``: asyncio tabanlı düğüm; blok/işlem yayma, zincir senkronizasyonu,
  çatallanma çözümü, eş keşfi ve kötü davranan eşlerin yasaklanması.
"""

from .node import P2PNode, Peer
from .protocol import ProtocolError
from .secure import SecureChannel, handshake

__all__ = ["P2PNode", "Peer", "ProtocolError", "SecureChannel", "handshake"]
