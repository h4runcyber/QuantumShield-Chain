import pytest

from qsc.wallet import Wallet

# Testlerde scrypt'i hızlandır (üretimde varsayılan n=2^17 kullanılır).
FAST_SCRYPT = {"n": 2**10, "r": 8, "p": 1}


@pytest.fixture
def fast_scrypt():
    return dict(FAST_SCRYPT)


@pytest.fixture(scope="session")
def wallet():
    return Wallet.create(label="test")
