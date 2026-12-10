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


@pytest.fixture(scope="session")
def alice():
    return Wallet.create(label="alice")


@pytest.fixture(scope="session")
def bob():
    return Wallet.create(label="bob")


class FakeClock:
    """Testlerde zamanı kontrol etmek için."""

    def __init__(self, start: int = 1_765_324_800 + 1000):
        self.t = start

    def __call__(self) -> float:
        return self.t

    def advance(self, seconds: int = 1) -> None:
        self.t += seconds


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def chain(clock):
    from qsc.blockchain import Blockchain
    from qsc.consensus.params import DEV_PARAMS

    return Blockchain(DEV_PARAMS, clock=clock)
