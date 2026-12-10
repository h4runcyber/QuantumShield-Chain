"""Merkle ağacı: bloktaki işlemleri tek bir 32 baytlık köke bağlar.

* Yaprak ve iç düğümler farklı öneklerle özetlenir (0x00 / 0x01); böylece
  bir iç düğüm yaprak gibi gösterilemez (ikinci ön-görüntü saldırısı).
* Tek kalan düğüm kopyalanmaz, bir üst seviyeye aynen taşınır. Bitcoin'deki
  son elemanı kopyalama yöntemi, aynı köke sahip farklı işlem listeleri
  üretilmesine izin veriyordu (CVE-2012-2459).
"""

from __future__ import annotations

from ..crypto import sha3_256

EMPTY_ROOT = sha3_256(b"")


def _leaf(data: bytes) -> bytes:
    return sha3_256(b"\x00" + data)


def _node(left: bytes, right: bytes) -> bytes:
    return sha3_256(b"\x01" + left + right)


def merkle_root(leaves: list[bytes]) -> bytes:
    if not leaves:
        return EMPTY_ROOT
    level = [_leaf(x) for x in leaves]
    while len(level) > 1:
        nxt = [_node(level[i], level[i + 1]) for i in range(0, len(level) - 1, 2)]
        if len(level) % 2:
            nxt.append(level[-1])
        level = nxt
    return level[0]


def merkle_proof(leaves: list[bytes], index: int) -> list[tuple[str, bytes]]:
    """``index`` numaralı yaprağın kanıtı: (yön, kardeş_özet) listesi."""
    if not 0 <= index < len(leaves):
        raise IndexError("Yaprak indeksi aralık dışında")
    level = [_leaf(x) for x in leaves]
    proof: list[tuple[str, bytes]] = []
    while len(level) > 1:
        sibling = index ^ 1
        if sibling < len(level):
            proof.append(("L" if sibling < index else "R", level[sibling]))
        nxt = [_node(level[i], level[i + 1]) for i in range(0, len(level) - 1, 2)]
        if len(level) % 2:
            nxt.append(level[-1])
        level = nxt
        index //= 2
    return proof


def verify_merkle_proof(leaf: bytes, proof: list[tuple[str, bytes]], root: bytes) -> bool:
    h = _leaf(leaf)
    for side, sibling in proof:
        h = _node(sibling, h) if side == "L" else _node(h, sibling)
    return h == root
