import dataclasses

import pytest

from qsc.transactions import COIN, Transaction, TransactionError, create_coinbase, create_transaction


@pytest.fixture(scope="module")
def tx(alice, bob):
    return create_transaction(alice, bob.address, 5 * COIN, 100, nonce=0, memo="kira", timestamp=1000)


def test_valid_transaction(tx, alice, bob):
    tx.validate_structure()
    assert tx.sender == alice.address
    assert tx.recipient == bob.address
    assert len(tx.txid) == 64


def test_txid_deterministic(tx):
    assert Transaction.from_dict(tx.to_dict()).txid == tx.txid


def test_roundtrip(tx):
    again = Transaction.from_dict(tx.to_dict())
    assert again == tx
    again.validate_structure()


@pytest.mark.parametrize(
    "field,value",
    [("amount", 500 * COIN), ("fee", 0), ("nonce", 1), ("recipient", None), ("memo", "baska"), ("timestamp", 1)],
)
def test_any_tampering_breaks_signature(tx, alice, field, value):
    if field == "recipient":
        from qsc.wallet import Wallet

        value = Wallet.create().address  # alıcıyı saldırgan adresine çevir
    forged = dataclasses.replace(tx, **{field: value})
    with pytest.raises(TransactionError, match="İmza"):
        forged.validate_structure()


def test_key_substitution_fails(tx):
    from qsc.wallet import Wallet
    mallory = Wallet.create()
    forged = dataclasses.replace(tx, sender_public_key=mallory.public_key)
    with pytest.raises(TransactionError):
        forged.validate_structure()


def test_signature_from_other_context_rejected(alice, bob, tx):
    # Aynı baytlar varsayılan bağlamla imzalanırsa işlem imzası olarak geçmez
    sig = alice.sign(tx.signing_bytes())
    with pytest.raises(TransactionError, match="İmza"):
        dataclasses.replace(tx, signature=sig).validate_structure()


@pytest.mark.parametrize(
    "kwargs,msg",
    [
        ({"amount": 0}, "sıfır"),
        ({"amount": -1}, "negatif"),
        ({"fee": -5}, "negatif"),
        ({"amount": 1.5}, "tamsayı"),
        ({"amount": 10**20}, "üst sınır"),
        ({"memo": "x" * 300}, "uzun"),
    ],
)
def test_invalid_fields(alice, bob, kwargs, msg):
    base = dict(recipient=bob.address, amount=COIN, fee=0, nonce=0, memo="", timestamp=1)
    base.update(kwargs)
    with pytest.raises(TransactionError, match=msg):
        create_transaction(alice, **base)


def test_invalid_recipient(alice):
    with pytest.raises(TransactionError, match="Alıcı"):
        create_transaction(alice, "QSC1234", COIN, 0, 0)


def test_self_send_rejected(alice):
    with pytest.raises(TransactionError, match="Kendine"):
        create_transaction(alice, alice.address, COIN, 0, 0)


def test_coinbase(alice):
    cb = create_coinbase(alice.address, 50 * COIN, height=3, timestamp=1)
    assert cb.is_coinbase and cb.sender is None
    cb.validate_structure()
    with pytest.raises(TransactionError):
        dataclasses.replace(cb, fee=1).validate_structure()


def test_from_dict_rejects_garbage():
    with pytest.raises(TransactionError):
        Transaction.from_dict({"amount": 1})
    with pytest.raises(TransactionError):
        Transaction.from_dict({"version": 1, "sender_public_key": "zz", "sender_algorithm": "",
                               "recipient": "", "amount": 1, "fee": 0, "nonce": 0,
                               "timestamp": 0, "signature": ""})
