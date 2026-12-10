"""Kriptografi modülüne ait hata türleri."""


class CryptoError(Exception):
    """Tüm kriptografi hatalarının temel sınıfı."""


class InvalidKeyError(CryptoError):
    """Anahtar boyutu veya algoritması geçersiz."""


class DecryptionError(CryptoError):
    """Şifre çözme veya bütünlük doğrulaması başarısız."""
