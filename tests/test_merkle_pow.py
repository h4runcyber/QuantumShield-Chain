import os

import pytest

from qsc.blockchain import build_block, merkle_proof, merkle_root, verify_merkle_proof
from qsc.blockchain.merkle import EMPTY_ROOT
from qsc.consensus import check_pow, mine, target_for


def leaves(n):
    return [os.urandom(32) for _ in range(n)]


def test_empty_root():
    assert merkle_root([]) == EMPTY_ROOT


@pytest.mark.parametrize("n", [1, 2, 3, 4, 5, 7, 8, 13])
def test_proofs(n):
    ls = leaves(n)
    root = merkle_root(ls)
    for i in range(n):
        assert verify_merkle_proof(ls[i], merkle_proof(ls, i), root)
    assert not verify_merkle_proof(os.urandom(32), merkle_proof(ls, 0), root)


def test_order_matters():
    ls = leaves(4)
    assert merkle_root(ls) != merkle_root(list(reversed(ls)))


def test_no_duplication_mutation():
    # CVE-2012-2459: [a,b,c] ile [a,b,c,c] aynı kökü vermemeli
    a, b, c = leaves(3)
    assert merkle_root([a, b, c]) != merkle_root([a, b, c, c])


def test_single_leaf_not_identity():
    (a,) = leaves(1)
    assert merkle_root([a]) != a


def test_target():
    assert target_for(0) == 2**256
    assert target_for(8) == 2**248
    with pytest.raises(ValueError):
        target_for(300)


def test_mine_and_check():
    blk = build_block(1, "00" * 32, [], 100, difficulty=10)
    mined = mine(blk)
    assert check_pow(mined)
    assert mined.hash.startswith("00")  # en az 8 sıfır bit
    assert int(mined.hash, 16) < 2 ** 246


def test_mine_gives_up():
    blk = build_block(1, "00" * 32, [], 100, difficulty=200)
    assert mine(blk, max_tries=100) is None


def test_changing_header_changes_hash():
    import dataclasses

    mined = mine(build_block(1, "00" * 32, [], 100, difficulty=12))
    changed = dataclasses.replace(mined, header=dataclasses.replace(mined.header, timestamp=101))
    assert changed.hash != mined.hash
