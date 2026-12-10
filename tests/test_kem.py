import pytest

from qsc.crypto import (
    SUPPORTED_KEM_ALGS,
    DecryptionError,
    InvalidKeyError,
    decapsulate,
    encapsulate,
    generate_kem_keypair,
    open_sealed,
    seal,
)


@pytest.mark.parametrize("alg", SUPPORTED_KEM_ALGS)
def test_shared_secret_agreement(alg):
    kp = generate_kem_keypair(alg)
    ct, ss_sender = encapsulate(alg, kp.public_key)
    assert len(ss_sender) == 32
    assert kp.decapsulate(ct) == ss_sender


@pytest.fixture(scope="module")
def kp():
    return generate_kem_keypair()


def test_wrong_secret_key_gives_different_secret(kp):
    other = generate_kem_keypair()
    ct, ss = encapsulate(kp.algorithm, kp.public_key)
    assert decapsulate(other.algorithm, other.secret_key, ct) != ss


def test_bad_ciphertext_length(kp):
    with pytest.raises(DecryptionError):
        kp.decapsulate(b"\x00" * 10)


def test_bad_public_key(kp):
    with pytest.raises(InvalidKeyError):
        encapsulate(kp.algorithm, b"\x00" * 10)


def test_seal_roundtrip(kp):
    pkg = seal(kp.public_key, b"dugumler arasi gizli mesaj", b"baslik")
    assert open_sealed(kp, pkg, b"baslik") == b"dugumler arasi gizli mesaj"


def test_seal_is_randomized(kp):
    assert seal(kp.public_key, b"ayni") != seal(kp.public_key, b"ayni")


def test_seal_tampering_detected(kp):
    pkg = bytearray(seal(kp.public_key, b"mesaj"))
    pkg[-1] ^= 0x01
    with pytest.raises(DecryptionError):
        open_sealed(kp, bytes(pkg))


def test_seal_kem_tampering_detected(kp):
    pkg = bytearray(seal(kp.public_key, b"mesaj"))
    pkg[5] ^= 0x01
    with pytest.raises(DecryptionError):
        open_sealed(kp, bytes(pkg))


def test_seal_wrong_aad(kp):
    pkg = seal(kp.public_key, b"mesaj", b"a")
    with pytest.raises(DecryptionError):
        open_sealed(kp, pkg, b"b")


def test_seal_wrong_recipient(kp):
    pkg = seal(kp.public_key, b"mesaj")
    with pytest.raises(DecryptionError):
        open_sealed(generate_kem_keypair(), pkg)


def test_open_truncated(kp):
    with pytest.raises(DecryptionError):
        open_sealed(kp, b"\x01abc")
