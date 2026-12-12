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
| 3 | Blok zinciri (bloklar, PoW, SQLite) | ✅ |
| 4 | İşlem doğrulama ve güvenlik kontrolleri | ✅ |
| 5 | Saldırı simülasyonları | ✅ |
| 6 | Web arayüzü ve performans testleri | ✅ |
| 7 | GitHub ve teknik dokümantasyon | ✅ |
| + | Şifreli P2P ağ (ML-KEM + ML-DSA) | ✅ |
| + | Docker ile 5 düğümlü test ağı ve canlı ağ saldırıları | ✅ |
| + | Blok gezgini ve REST API (`/api/v1`) | ✅ |

## Dokümantasyon

| Belge | İçerik |
|-------|--------|
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Modüller, bağımlılıklar, işlem yaşam döngüsü, depolama |
| [docs/CRYPTOGRAPHY.md](docs/CRYPTOGRAPHY.md) | Neden kafes tabanlı kripto, ML-DSA/ML-KEM parametreleri, adres ve cüzdan biçimi |
| [docs/PROTOCOL.md](docs/PROTOCOL.md) | Veri biçimleri, blok kabul kuralları, zorluk ayarı, fork seçimi |
| [docs/NETWORK.md](docs/NETWORK.md) | P2P el sıkışma, mesajlar, senkronizasyon, ceza sistemi |
| [docs/TESTNET.md](docs/TESTNET.md) | Docker ile 5 düğümlü test ağı, canlı ağ saldırıları, qsc-netstatus |
| [docs/API.md](docs/API.md) | REST API (`/api/v1`) uç noktaları, sayfalama, arama, blok gezgini |
| [docs/SECURITY.md](docs/SECURITY.md) | Tehdit modeli, saldırı sonuçları, çift harcama olasılıkları, sınırlamalar |

## Modüller

```
src/qsc/
├── crypto/        ML-DSA imza, ML-KEM anahtar kapsülleme, ML-KEM + AES-GCM şifreleme
├── wallet/        Cüzdan, adres türetme, parola ile şifreli anahtar deposu, CLI
├── transactions/  İmzalı işlemler, coinbase, yapısal doğrulama
├── blockchain/    Blok, Merkle ağacı, hesap durumu, mempool, SQLite, CLI
├── consensus/     Proof of Work, zorluk ayarı, blok kabul kuralları
├── security/      Saldırı senaryoları, çift harcama olasılığı, bütünlük denetimi
├── network/       P2P düğüm, ML-KEM + ML-DSA şifreli kanal, senkronizasyon, qsc-node
├── web/           Web paneli (Flask API + tek sayfa arayüz)
└── bench.py       Performans ölçümleri (qsc-bench)
```

Her modül bağımsızdır ve yalnızca altındaki katmanlara bağımlıdır
(`crypto` → `wallet` → `transactions` → `blockchain` → `consensus` → ...).

## Kurulum

Gereksinimler: Python 3.10+, `cmake`, bir C derleyicisi (`liboqs` ilk
kullanımda otomatik derlenir, birkaç dakika sürer).

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"     # web paneli olmadan: pip install -e .
pytest
```

### Docker ile test ağı

```bash
docker compose up -d --build        # 5 düğüm (2 madenci), şifreli P2P
docker compose run --rm attacker    # saldırıları canlı ağa uygula
docker compose run --rm status      # düğümler aynı zincir ucunda mı?
```

Ayrıntılar: [docs/TESTNET.md](docs/TESTNET.md).

## Kullanım

### Cüzdan (komut satırı)

```bash
qsc-wallet create wallets/ali.wallet.json --label ali
qsc-wallet info   wallets/ali.wallet.json
qsc-wallet sign   wallets/ali.wallet.json "merhaba"
```

### Zincir (komut satırı)

```bash
# --dev: düşük zorluk, hızlı denemeler için
qsc-chain --dev --db data/chain.db mine    wallets/ali.wallet.json --count 3
qsc-chain --dev --db data/chain.db send    wallets/ali.wallet.json QSC01... 2.5 --fee 0.001
qsc-chain --dev --db data/chain.db mine    wallets/ali.wallet.json
qsc-chain --dev --db data/chain.db balance QSC01...
qsc-chain --dev --db data/chain.db verify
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

### Zincir (Python)

```python
from qsc.blockchain import Blockchain, SQLiteBlockStore
from qsc.consensus.params import DEV_PARAMS
from qsc.transactions import COIN, create_transaction

zincir = Blockchain(DEV_PARAMS, store=SQLiteBlockStore("data/chain.db"))
zincir.mine_block(ali.address)                       # Ali 50 QSC ödül alır

veli = Wallet.create(label="veli")
tx = create_transaction(ali, veli.address, 10 * COIN, fee=1000,
                        nonce=zincir.next_nonce(ali.address))
zincir.submit_transaction(tx)                       # havuza eklenir
zincir.mine_block(ali.address)                       # bloğa girer
print(zincir.balance(veli.address) / COIN)           # 10.0
zincir.verify_integrity()                            # tüm zinciri yeniden doğrula
```

## Blok zinciri tasarımı

- **Hesap modeli:** Her adresin bakiyesi ve `nonce` sayacı vardır. İşlem
  nonce'u sıradaki değere eşit olmalıdır; bu, aynı işlemin tekrar gönderilmesini
  (replay) ve aynı paranın iki kez harcanmasını engeller.
- **Miktarlar:** Tamsayı birim, 1 QSC = 1.000.000 birim. Kayan nokta yok.
- **İşlem:** Kanonik JSON gövdesi, gönderenin ML-DSA anahtarı ile `QSC-v1/tx`
  bağlamında imzalanır. Adres açık anahtardan türetildiği için başka birinin
  anahtarı konulamaz. İşlem kimliği = SHA3-256(gövde + imza).
- **Blok başlığı:** yükseklik, önceki blok özeti, Merkle kökü, zaman damgası,
  zorluk, nonce. Blok özeti SHA3-256.
- **Merkle ağacı:** Yaprak ve iç düğümler ayrı öneklerle özetlenir, tek kalan
  düğüm kopyalanmaz (Bitcoin CVE-2012-2459 tipi değişikliklere karşı).
- **Proof of Work:** Blok özetinin ilk `zorluk` biti sıfır olmalı. Ana ağda
  başlangıç zorluğu 22 bit, hedef blok süresi 30 sn. Her 10 blokta bir zorluk
  ±1 bit ayarlanır.
- **Blok kabul kuralları** (`qsc/consensus/rules.py`): doğru yükseklik ve önceki
  özet, beklenen zorluk ve geçerli PoW, son 11 bloğun medyanından yeni ve
  gelecekte 2 saatten ileri olmayan zaman damgası, tek ve ilk sırada coinbase,
  Merkle kökü, tekrar eden işlem yok, tüm imzalar/nonce'lar/bakiyeler geçerli,
  coinbase ≤ blok ödülü + ücretler.
- **Kalıcılık:** Bloklar ve bekleyen işlemler SQLite'ta saklanır. Açılışta tüm
  bloklar genesis'ten itibaren yeniden doğrulanır; veritabanı elle değiştirilirse
  `ChainIntegrityError` verilir.
- **Çatallanma seçimi:** Düğüm bildiği tüm geçerli blokları saklar. Ana zincir
  toplam işi (blok başına `2^zorluk`) en büyük daldır; yan dal daha fazla iş
  biriktirirse zincir ona geçer (reorg). Terk edilen bloklardaki işlemler,
  hâlâ geçerliyse havuza geri döner. Bilinmeyen ebeveynli (yetim) bloklar reddedilir.
- **Ağlar arası tekrar koruması:** Her işlem imzalı bir `chain_id` taşır ve
  genesis bloğu zincir adına bağlıdır; test ağında imzalanan işlem ana ağda
  geçmez.
- **Blok boyutu:** Serileştirilmiş blok en fazla 6 MB, en fazla 500 işlem.
- **Havuz politikası:** En düşük ücret (0.0001 QSC), 24 saatten eski veya
  gelecekteki işlemler reddedilir, havuz en fazla 5000 işlem tutar ve doluyken
  en düşük ücretli işlemi çıkarır. Madenci, nonce sırasını bozmadan en yüksek
  ücretli işlemleri seçer.
- **P2P ağ:** Düğümler ML-KEM + ML-DSA ile kurulan şifreli kanallarda blok ve
  işlem yayar, zinciri senkronize eder; ayrıntılar [docs/NETWORK.md](docs/NETWORK.md).

## Düğüm ağı

```bash
qsc-node --dev --db data/a.db --port 9001 --mine-address QSC01... --web 8001
qsc-node --dev --db data/b.db --port 9002 --peer 127.0.0.1:9001 --web 8002
qsc-node --dev --db data/c.db --port 9003 --peer 127.0.0.1:9002
```

Her bağlantı ML-KEM ile anahtar değişimi ve ML-DSA ile karşılıklı kimlik
doğrulamasından geçer, sonra AES-256-GCM ile şifrelenir. Düğümler yeni blok ve
işlemleri yayar, eksik blokları ister, ağ bölünmesinden sonra en çok işe sahip
dala geçer, birbirlerinin adreslerini paylaşır ve geçersiz veri gönderen eşi
yasaklar. Ayrıntılar: [docs/NETWORK.md](docs/NETWORK.md).

## Web paneli

```bash
pip install -e ".[web]"
qsc-web --dev --demo --db data/dev.db     # http://127.0.0.1:8000
```

`--demo` örnek cüzdanlar oluşturup birkaç blok kazar. Panelden cüzdan
oluşturabilir, ML-DSA ile imzalı işlem gönderebilir, blok kazabilir, blok ve
işlem ayrıntılarını görebilir, bütünlük denetimi ve saldırı simülasyonlarını
çalıştırabilirsiniz.

![Web paneli](docs/img/dashboard.png)

Panel yerel kullanım içindir: varsayılan olarak yalnızca `127.0.0.1`'e bağlanır,
cüzdanlar bellekte tutulur ve kimlik doğrulama yoktur. Arayüz kullanıcı verisini
yalnızca `textContent` ile yazar ve sıkı bir Content-Security-Policy gönderir.

### Blok gezgini

Üstteki arama kutusuna blok yüksekliği, blok özeti, işlem kimliği, adres ya da
en az 8 karakterlik bir önek yazın. Sonuç sayfadaki gezgin kartında açılır ve
`#/block/…`, `#/tx/…`, `#/address/…` biçiminde paylaşılabilir bir bağlantı olur.
Blok görünümünde önceki/sonraki bloğa geçilir; adres görünümü bakiye, alınan ve
gönderilen toplamlar, kazım ödülleri ve işlem geçmişini gösterir. Son bloklar,
son işlemler ve en yüksek bakiyeler canlı güncellenir.

![Blok gezgini](docs/img/explorer.png)

### REST API

Salt okunur, sürümlü API `/api/v1` altındadır (CORS açık):

```bash
curl -s localhost:8000/api/v1/stats
curl -s "localhost:8000/api/v1/blocks?limit=5"
curl -s localhost:8000/api/v1/transactions/<txid>
curl -s localhost:8000/api/v1/addresses/<adres>/transactions
curl -s "localhost:8000/api/v1/search?q=42"
```

Tüm uç noktalar ve yanıt biçimleri: [docs/API.md](docs/API.md).

Panelin kendi uç noktaları (`/api`): `GET /api/status`, `/api/blocks`,
`/api/blocks/<yükseklik|özet>`, `/api/tx/<txid>`, `/api/mempool`,
`/api/address/<adres>`, `/api/wallets`, `/api/audit`; `POST /api/wallets`,
`/api/transactions`, `/api/mine`, `/api/attacks`.

## Performans

```bash
qsc-bench            # tam ölçüm (~10 sn)
qsc-bench --quick    # kısa ölçüm
qsc-bench --json     # makine tarafından okunabilir çıktı
```

Örnek sonuçlar (tek çekirdek, liboqs 0.16, Python 3.13; makineye göre değişir):

| Ölçüm | Sonuç |
|-------|-------|
| ML-DSA-65 imzalama / doğrulama | ~13.000 / ~33.000 işlem/sn |
| ML-DSA-65 açık anahtar / imza boyutu | 1952 B / 3309 B (Ed25519: 32 B / 64 B) |
| ML-KEM-768 kapsülleme / açma | ~71.000 / ~62.000 işlem/sn |
| İşlem oluşturma + imzalama | ~6.000 işlem/sn |
| İşlem doğrulama | ~18.000 işlem/sn |
| 100 işlemli blok doğrulama | ~15 ms (işlem başına ~0,15 ms) |
| Madencilik (saf Python SHA3-256) | ~1 milyon hash/sn |
| 200 bloklu zinciri SQLite'tan yükleyip doğrulama | ~15 ms |

Kafes tabanlı imzalar hız açısından klasik imzalarla yarışır; asıl maliyet
boyuttur. Bir ML-DSA-65 işlemi serileştirildiğinde ~10,8 KB tutar (hex
kodlama dahil). Bu yüzden blok boyutu sınırı 6 MB tutuldu.

## Saldırı simülasyonları

```bash
qsc-attack                 # tüm senaryolar + olasılık tablosu
qsc-chain --dev audit      # kayıtlı zincirin bütünlük denetimi
```

Her senaryo izole bir zincir kurar ve saldırıyı gerçek işlem/bloklarla dener:

| # | Saldırı | Sonuç | Engelleyen kural |
|---|---------|-------|------------------|
| 1 | İmza sahteciliği (miktarı değiştirme) | Engellendi | ML-DSA imza doğrulaması |
| 2 | Başkasının parasını harcama | Engellendi | Adres = açık anahtarın özeti, imza |
| 3 | Aynı zincirde tekrar (replay) | Engellendi | Nonce |
| 4 | Ağlar arası tekrar | Engellendi | İmzalı `chain_id` |
| 5 | Havuzda / blokta çift harcama | Engellendi | Nonce + bakiye |
| 6 | Enflasyon (şişirilmiş coinbase) | Engellendi | Coinbase ≤ ödül + ücret |
| 7 | Sahte Proof of Work | Engellendi | PoW kontrolü |
| 8 | Zorluk hilesi | Engellendi | Beklenen zorluk |
| 9 | Gelecek zaman damgası | Engellendi | 2 saat toleransı |
| 10 | Bloğa aynı işlemi iki kez koyma | Engellendi | Tekrar eden işlem kontrolü |
| 11 | SQLite'ta geçmişi değiştirme | Engellendi | Açılışta tam yeniden doğrulama |
| 12 | Bellekte geçmişi değiştirme | Engellendi | `audit_chain` |
| 13 | %30 hash gücüyle çift harcama | Engellendi | En çok iş kuralı |
| 14 | %70 hash gücüyle çift harcama (%51) | **Başarılı** | Hiçbiri: PoW'un doğal sınırı |

14 numara bilerek başarılı olan bir senaryodur: hash gücünün çoğunluğuna
sahip bir saldırgan her PoW zincirinde geçmişi yeniden yazabilir. Bunun
olasılığı `qsc.security.simulation` içinde hem Nakamoto (2008) formülüyle hem
Monte Carlo benzetimiyle hesaplanır; örneğin %10 hash gücündeki bir saldırganın
6 onaydan sonra başarı şansı yaklaşık %0,02'dir.

`audit_chain` konsensüs kurallarını yeniden çalıştırır ve ayrıca para arzının
`blok ödülü × yükseklik` sınırını aşmadığını, negatif bakiye olmadığını ve
blokların özetle birbirine bağlı olduğunu denetler.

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

## Lisans

[MIT](LICENSE)
