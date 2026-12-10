import json

import pytest

from qsc.crypto import seal
from qsc.wallet import (
    KeystoreError,
    Wallet,
    derive_address,
    is_valid_address,
    load_wallet,
    save_wallet,
)
from qsc.wallet.cli import main as cli_main

PW = "guclu-parola-123"


def test_address_format(wallet):
    addr = wallet.address
    assert addr.startswith("QSC")
    assert len(addr) == 3 + 2 * 25
    assert is_valid_address(addr)


def test_address_deterministic(wallet):
    assert derive_address(wallet.public_key, "ML-DSA-65") == wallet.address


def test_address_depends_on_algorithm(wallet):
    assert derive_address(wallet.public_key, "ML-DSA-87") != wallet.address


def test_different_wallets_different_addresses(wallet):
    assert Wallet.create().address != wallet.address


@pytest.mark.parametrize(
    "bad",
    ["", "QSC", "BTC" + "00" * 25, "QSCzz", 123, None],
)
def test_invalid_addresses(bad):
    assert not is_valid_address(bad)


def test_address_typo_detected(wallet):
    addr = wallet.address
    i = 10
    typo = addr[:i] + ("0" if addr[i] != "0" else "1") + addr[i + 1:]
    assert not is_valid_address(typo)


def test_wallet_sign_verify(wallet):
    sig = wallet.sign(b"tx")
    assert wallet.verify(b"tx", sig)
    assert not wallet.verify(b"tx2", sig)


def test_wallet_decrypt(wallet):
    pkg = seal(wallet.encryption.public_key, b"sadece sana")
    assert wallet.decrypt(pkg) == b"sadece sana"


def test_public_info_has_no_secrets(wallet):
    # Not: ML-DSA gizli anahtarının ilk baytları (rho, tr) açık anahtardan
    # türetilir; bu yüzden gerçekten gizli olan orta kısım kontrol edilir.
    text = json.dumps(wallet.public_info())
    assert wallet.signing.secret_key[200:240].hex() not in text
    assert wallet.encryption.secret_key[:40].hex() not in text


def test_save_and_load_roundtrip(tmp_path, wallet, fast_scrypt):
    path = save_wallet(wallet, tmp_path / "w.json", PW, fast_scrypt)
    loaded = load_wallet(path, PW)
    assert loaded == wallet
    assert loaded.address == wallet.address


def test_file_contains_no_plain_secret(tmp_path, wallet, fast_scrypt):
    path = save_wallet(wallet, tmp_path / "w.json", PW, fast_scrypt)
    raw = path.read_bytes()
    secret_part = wallet.signing.secret_key[200:240]
    assert secret_part not in raw
    assert secret_part.hex().encode() not in raw
    data = json.loads(raw)
    assert "signing_secret_key" not in data and "kem_secret_key" not in data


def test_file_permissions(tmp_path, wallet, fast_scrypt):
    path = save_wallet(wallet, tmp_path / "w.json", PW, fast_scrypt)
    assert path.stat().st_mode & 0o777 == 0o600


def test_does_not_overwrite(tmp_path, wallet, fast_scrypt):
    path = save_wallet(wallet, tmp_path / "w.json", PW, fast_scrypt)
    with pytest.raises(FileExistsError):
        save_wallet(wallet, path, PW, fast_scrypt)


def test_wrong_password(tmp_path, wallet, fast_scrypt):
    path = save_wallet(wallet, tmp_path / "w.json", PW, fast_scrypt)
    with pytest.raises(KeystoreError):
        load_wallet(path, "yanlis-parola")


def test_short_password_rejected(tmp_path, wallet):
    with pytest.raises(KeystoreError):
        save_wallet(wallet, tmp_path / "w.json", "kisa")


@pytest.mark.parametrize("field", ["address", "label", "signing_public_key", "kem_algorithm"])
def test_header_tampering_detected(tmp_path, wallet, fast_scrypt, field):
    path = save_wallet(wallet, tmp_path / "w.json", PW, fast_scrypt)
    data = json.loads(path.read_text())
    if field == "address":
        data[field] = Wallet.create().address
    elif field == "label":
        data[field] = "saldirgan"
    elif field == "kem_algorithm":
        data[field] = "ML-KEM-1024"
    else:
        data[field] = data[field][:-4] + ("AAAA" if not data[field].endswith("AAAA") else "BBBB")
    path.write_text(json.dumps(data))
    with pytest.raises(KeystoreError):
        load_wallet(path, PW)


def test_corrupt_file(tmp_path):
    p = tmp_path / "bozuk.json"
    p.write_text("{bozuk")
    with pytest.raises(KeystoreError):
        load_wallet(p, PW)
    p.write_text("[]")
    with pytest.raises(KeystoreError):
        load_wallet(p, PW)
    with pytest.raises(KeystoreError):
        load_wallet(tmp_path / "yok.json", PW)


def test_cli_create_info_sign(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("getpass.getpass", lambda prompt="": PW)
    monkeypatch.setattr("qsc.wallet.keystore.DEFAULT_SCRYPT", {"n": 2**10, "r": 8, "p": 1})
    path = tmp_path / "cli.wallet.json"
    assert cli_main(["create", str(path), "--label", "ali"]) == 0
    out = capsys.readouterr().out
    assert "QSC" in out
    assert cli_main(["info", str(path)]) == 0
    info = json.loads(capsys.readouterr().out)
    assert info["label"] == "ali" and is_valid_address(info["address"])
    assert cli_main(["sign", str(path), "merhaba"]) == 0
    sig = bytes.fromhex(capsys.readouterr().out.strip())
    assert load_wallet(path, PW).verify(b"merhaba", sig)
    assert cli_main(["create", str(path)]) == 1
