import pytest

from qsc.crypto import (
    SUPPORTED_SIG_ALGS,
    InvalidKeyError,
    SignatureKeyPair,
    generate_signing_keypair,
    sign,
    verify,
)


@pytest.mark.parametrize("alg", SUPPORTED_SIG_ALGS)
def test_sign_and_verify_all_levels(alg):
    kp = generate_signing_keypair(alg)
    sig = kp.sign(b"islem verisi")
    assert kp.verify(b"islem verisi", sig)


@pytest.fixture(scope="module")
def kp():
    return generate_signing_keypair()


def test_default_is_ml_dsa_65(kp):
    assert kp.algorithm == "ML-DSA-65"
    assert len(kp.public_key) == 1952


def test_tampered_message_fails(kp):
    sig = kp.sign(b"10 QSC gonder")
    assert not kp.verify(b"99 QSC gonder", sig)


def test_tampered_signature_fails(kp):
    sig = bytearray(kp.sign(b"mesaj"))
    sig[10] ^= 0x01
    assert not kp.verify(b"mesaj", bytes(sig))


def test_wrong_public_key_fails(kp):
    other = generate_signing_keypair()
    sig = kp.sign(b"mesaj")
    assert not verify(kp.algorithm, other.public_key, b"mesaj", sig)


def test_context_separation(kp):
    sig = kp.sign(b"mesaj", context=b"QSC-v1/tx")
    assert kp.verify(b"mesaj", sig, context=b"QSC-v1/tx")
    assert not kp.verify(b"mesaj", sig, context=b"QSC-v1/block")
    assert not kp.verify(b"mesaj", sig)


def test_verify_rejects_garbage_input(kp):
    assert not verify(kp.algorithm, b"kisa", b"m", b"s")
    assert not verify("RSA-2048", kp.public_key, b"m", b"s")
    assert not kp.verify(b"m", b"")
    assert not kp.verify(b"m", b"\x00" * 10000)


def test_sign_with_function_api(kp):
    sig = sign(kp.algorithm, kp.secret_key, b"x")
    assert verify(kp.algorithm, kp.public_key, b"x", sig)


def test_unsupported_algorithm():
    with pytest.raises(InvalidKeyError):
        generate_signing_keypair("Falcon-512")


def test_wrong_key_length_rejected(kp):
    with pytest.raises(InvalidKeyError):
        SignatureKeyPair(kp.algorithm, kp.public_key[:-1], kp.secret_key)


def test_secret_key_not_in_repr(kp):
    assert kp.secret_key.hex()[:32] not in repr(kp)
    assert "secret_key" not in repr(kp)
