"""Cüzdanları diske parola ile şifrelenmiş olarak kaydetme ve yükleme.

Gizli anahtarlar asla düz metin yazılmaz:

* Paroladan anahtar türetme: scrypt (n=2^17, r=8, p=1), 16 baytlık rastgele tuz
* Şifreleme: AES-256-GCM; açık alanlar (adres, algoritmalar) ek doğrulanmış
  veri (AAD) olarak bağlanır, böylece dosyadaki açık bilgiler de değiştirilemez.
"""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from ..crypto import KemKeyPair, SignatureKeyPair
from ..crypto.errors import CryptoError
from .address import derive_address
from .wallet import Wallet

KEYSTORE_VERSION = 1
DEFAULT_SCRYPT = {"n": 2**17, "r": 8, "p": 1}
MIN_PASSWORD_LEN = 8


class KeystoreError(CryptoError):
    """Cüzdan dosyası okunamadı, bozuk ya da parola yanlış."""


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def _unb64(text: str) -> bytes:
    return base64.b64decode(text, validate=True)


def _kdf(password: str, salt: bytes, params: dict) -> bytes:
    return Scrypt(salt=salt, length=32, n=params["n"], r=params["r"], p=params["p"]).derive(
        password.encode("utf-8")
    )


def _aad(header: dict) -> bytes:
    return json.dumps(header, sort_keys=True, separators=(",", ":")).encode()


def encrypt_wallet(wallet: Wallet, password: str, scrypt_params: dict | None = None) -> dict:
    if len(password) < MIN_PASSWORD_LEN:
        raise KeystoreError(f"Parola en az {MIN_PASSWORD_LEN} karakter olmalı")
    params = dict(scrypt_params or DEFAULT_SCRYPT)
    salt = os.urandom(16)
    nonce = os.urandom(12)
    header = {
        "version": KEYSTORE_VERSION,
        "label": wallet.label,
        "address": wallet.address,
        "signature_algorithm": wallet.signing.algorithm,
        "signing_public_key": _b64(wallet.signing.public_key),
        "kem_algorithm": wallet.encryption.algorithm,
        "kem_public_key": _b64(wallet.encryption.public_key),
        "kdf": {"name": "scrypt", "salt": _b64(salt), **params},
        "cipher": {"name": "aes-256-gcm", "nonce": _b64(nonce)},
    }
    secrets = json.dumps(
        {
            "signing_secret_key": _b64(wallet.signing.secret_key),
            "kem_secret_key": _b64(wallet.encryption.secret_key),
        }
    ).encode()
    key = _kdf(password, salt, params)
    ciphertext = AESGCM(key).encrypt(nonce, secrets, _aad(header))
    return {**header, "ciphertext": _b64(ciphertext)}


def decrypt_wallet(data: dict, password: str) -> Wallet:
    try:
        if data.get("version") != KEYSTORE_VERSION:
            raise KeystoreError("Desteklenmeyen cüzdan sürümü")
        header = {k: v for k, v in data.items() if k != "ciphertext"}
        kdf = data["kdf"]
        if kdf.get("name") != "scrypt" or data["cipher"].get("name") != "aes-256-gcm":
            raise KeystoreError("Desteklenmeyen KDF veya şifre")
        key = _kdf(password, _unb64(kdf["salt"]), kdf)
        plaintext = AESGCM(key).decrypt(
            _unb64(data["cipher"]["nonce"]), _unb64(data["ciphertext"]), _aad(header)
        )
        secrets = json.loads(plaintext)
        signing = SignatureKeyPair(
            data["signature_algorithm"],
            _unb64(data["signing_public_key"]),
            _unb64(secrets["signing_secret_key"]),
        )
        encryption = KemKeyPair(
            data["kem_algorithm"],
            _unb64(data["kem_public_key"]),
            _unb64(secrets["kem_secret_key"]),
        )
    except InvalidTag as exc:
        raise KeystoreError("Parola yanlış veya dosya değiştirilmiş") from exc
    except KeystoreError:
        raise
    except (KeyError, ValueError, TypeError, CryptoError) as exc:
        raise KeystoreError(f"Bozuk cüzdan dosyası: {exc}") from exc

    wallet = Wallet(signing, encryption, data.get("label", ""))
    if wallet.address != data["address"] or derive_address(
        signing.public_key, signing.algorithm
    ) != data["address"]:
        raise KeystoreError("Adres anahtarla eşleşmiyor")
    return wallet


def save_wallet(wallet: Wallet, path: str | os.PathLike, password: str,
                scrypt_params: dict | None = None) -> Path:
    """Cüzdanı şifreli JSON olarak kaydeder. Var olan dosyanın üzerine yazmaz."""
    path = Path(path)
    data = encrypt_wallet(wallet, password, scrypt_params)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    return path


def load_wallet(path: str | os.PathLike, password: str) -> Wallet:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise KeystoreError(f"Cüzdan dosyası okunamadı: {exc}") from exc
    if not isinstance(data, dict):
        raise KeystoreError("Bozuk cüzdan dosyası")
    return decrypt_wallet(data, password)
