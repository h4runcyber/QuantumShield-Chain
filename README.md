# Quantum Shield Chain

Kafes (lattice) tabanlı kriptografi ile korunan, kendi bloklarını oluşturan,
işlemleri doğrulayan ve zincir bütünlüğünü denetleyen bağımsız bir blok zinciri.

Kuantum bilgisayarlar RSA ve eliptik eğri (ECDSA) gibi klasik algoritmaları
kırabilecek. Quantum Shield Chain bu yüzden NIST'in kuantum sonrası
standartlarını kullanır:

| Amaç | Algoritma | Standart | Varsayılan |
|------|-----------|----------|------------|
| Dijital imza (cüzdan, işlem, blok) | ML-DSA | FIPS 204 | ML-DSA-65 (seviye 3) |
| Anahtar kapsülleme (düğümler arası şifreleme) | ML-KEM | FIPS 203 | ML-KEM-768 (seviye 3) |
| Özet | SHA3-256 | FIPS 202 | |

Kriptografik çekirdek sıfırdan yazılmaz; [Open Quantum Safe](https://openquantumsafe.org/)
projesinin `liboqs` kütüphanesi kullanılır.

## Durum

| Aşama | Konu | Durum |
|-------|------|-------|
| 1 | Lattice kriptografi altyapısı | ✅ |
| 2 | Kullanıcı anahtarları ve dijital imzalar (Wallet) | ✅ |
| 3 | Blok zinciri (bloklar, PoW, SQLite) | ⏳ |
| 4 | İşlem doğrulama ve güvenlik kontrolleri | ⏳ |
| 5 | Saldırı simülasyonları | ⏳ |
| 6 | Web arayüzü ve performans testleri | ⏳ |
| 7 | Teknik dokümantasyon | ⏳ |

## Modüller

```
src/qsc/
├── crypto/        ML-DSA imza, ML-KEM anahtar kapsülleme, ML-KEM + AES-GCM şifreleme
├── wallet/        Cüzdan, adres türetme, parola ile şifreli anahtar deposu, CLI
├── transactions/  İşlem oluşturma ve doğrulama            (Aşama 3-4)
├── blockchain/    Blok ve zincir yönetimi, SQLite          (Aşama 3)
├── consensus/     Blok kabul kuralları, Proof of Work      (Aşama 3-4)
├── security/      Saldırı simülasyonu, bütünlük denetimi   (Aşama 5)
├── network/       P2P katmanı, ML-KEM ile şifreli kanal    (sonraki aşamalar)
└── web/           Web Dashboard                            (Aşama 6)
```

Her modül bağımsızdır ve yalnızca altındaki katmanlara bağımlıdır
(`crypto` → `wallet` → `transactions` → `blockchain` → `consensus` → ...).

## Kurulum

Gereksinimler: Python 3.10+, `cmake`, bir C derleyicisi (`liboqs` ilk
kullanımda otomatik derlenir, birkaç dakika sürer).

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest
```

## Kullanım

### Cüzdan (komut satırı)

```bash
qsc-wallet create wallets/ali.wallet.json --label ali
qsc-wallet info   wallets/ali.wallet.json
qsc-wallet sign   wallets/ali.wallet.json "merhaba"
```

### Python

```python
from qsc.wallet import Wallet, save_wallet, load_wallet, is_valid_address
from qsc.crypto import seal

ali = Wallet.create(label="ali")
print(ali.address)                     # QSC01a3f...

sig = ali.sign(b"10 QSC gonder")
assert ali.verify(b"10 QSC gonder", sig)

# Ali'ye yalnızca onun açabileceği şifreli bir mesaj gönder (ML-KEM + AES-256-GCM)
paket = seal(ali.encryption.public_key, b"gizli mesaj")
assert ali.decrypt(paket) == b"gizli mesaj"

save_wallet(ali, "wallets/ali.wallet.json", "guclu-bir-parola")
ali2 = load_wallet("wallets/ali.wallet.json", "guclu-bir-parola")
```

## Güvenlik tasarımı

- **İmza bağlamı:** Her ML-DSA imzası bir bağlam dizesi ile atılır (varsayılan
  `QSC-v1`). Bir amaç için atılan imza başka bir mesaj türünde geçerli olmaz.
- **Adres:** `"QSC"` + hex(sürüm | SHA3-256(algoritma | açık anahtar)[:20] | 4 baytlık sağlama).
  Sağlama yazım hatalarını yakalar.
- **Anahtar deposu:** Gizli anahtarlar scrypt (n=2^17) ile paroladan türetilen
  anahtarla AES-256-GCM kullanılarak şifrelenir. Adres, algoritmalar ve açık
  anahtarlar da ek doğrulanmış veri olarak bağlıdır, dosyada değiştirilemez.
  Dosya `0600` izniyle yazılır ve var olan dosyanın üzerine yazılmaz.
- **Hibrit şifreleme:** ML-KEM ortak sırrı HKDF-SHA3-256 ile AES-256-GCM
  anahtarına dönüştürülür. Bozuk paketler bütünlük kontrolünde reddedilir.

> Bu proje eğitim ve araştırma amaçlıdır; bağımsız bir güvenlik denetiminden
> geçmeden gerçek değer taşıyan sistemlerde kullanılmamalıdır.
