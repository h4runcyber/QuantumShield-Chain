"""liboqs içe aktarımını tek bir yerde toplar.

``liboqs-python`` ilk içe aktarmada C kütüphanesini bulamazsa onu kaynaktan
derlemeye çalışır; bu yüzden içe aktarma sadece burada yapılır.
"""

import oqs  # noqa: F401  (yeniden dışa aktarılıyor)

__all__ = ["oqs"]
