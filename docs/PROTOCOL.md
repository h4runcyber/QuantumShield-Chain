# Protokol belirtimi (v1)

Bu belge, iki bağımsız uygulamanın aynı zinciri üretmesi için gereken veri
biçimlerini ve kuralları tanımlar.

## Kanonik serileştirme

İmzalanan ve özetlenen her yapı, anahtarları sıralı, boşluksuz, ASCII JSON'a
çevrilir (`json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True)`).
Bayt alanları küçük harf hex olarak yazılır. Tüm sayılar tamsayıdır.

## Birimler

`1 QSC = 1 000 000 birim`. Miktarlar, ücretler ve bakiyeler birim cinsinden
negatif olmayan tamsayıdır. Tek bir alan en fazla `21 000 000 QSC` olabilir.

## İşlem

| Alan | Tür | Açıklama |
|------|-----|----------|
| `version` | int | `1` |
| `chain_id` | str | Ağ adı (`qsc-main`, `qsc-dev`), 1-32 karakter |
| `sender_public_key` | hex | ML-DSA açık anahtarı; coinbase'de boş |
| `sender_algorithm` | str | `ML-DSA-44/65/87`; coinbase'de boş |
| `recipient` | str | Geçerli `QSC…` adresi |
| `amount` | int | > 0 (coinbase hariç) |
| `fee` | int | ≥ 0; coinbase'de 0 |
| `nonce` | int | Göndericinin sıradaki nonce'u; coinbase'de blok yüksekliği |
| `timestamp` | int | Unix saniye |
| `memo` | str | En fazla 256 bayt UTF-8 |
| `signature` | hex | ML-DSA imzası; coinbase'de boş |

- **İmzalanan baytlar:** `signature` hariç tüm alanların kanonik JSON'u.
- **İmza bağlamı:** `QSC-v1/tx`.
- **Gönderici adresi:** `sender_public_key` ve `sender_algorithm`'dan türetilir.
- **İşlem kimliği:** `SHA3-256(imzalanan_baytlar || imza_baytları)`, hex.

## Blok başlığı

| Alan | Tür | Açıklama |
|------|-----|----------|
| `version` | int | `1` |
| `height` | int | Genesis = 0 |
| `prev_hash` | hex(32) | Önceki bloğun özeti |
| `merkle_root` | hex(32) | İşlem kimliklerinin Merkle kökü |
| `timestamp` | int | Unix saniye |
| `difficulty` | int | Özetin başındaki sıfır bit sayısı |
| `nonce` | int | 0 ≤ nonce < 2^64 |

**Blok özeti:** `SHA3-256(kanonik_JSON(nonce hariç başlık) || nonce_8_bayt_big_endian)`.
Nonce sona eklendiği için madencilikte başlığın geri kalanı bir kez serileştirilir.

**Proof of Work:** `int(özet) < 2^(256 - difficulty)`.

## Merkle ağacı

```
yaprak(x)   = SHA3-256(0x00 || x)        x = işlem kimliği (32 bayt)
düğüm(l, r) = SHA3-256(0x01 || l || r)
```

Her seviyede çiftler birleştirilir, tek kalan düğüm **kopyalanmadan** üst
seviyeye taşınır. Boş liste için kök `SHA3-256("")`.

## Genesis

`height = 0`, `prev_hash = 00…00`, işlem yok, `difficulty = 0`, `nonce = 0`,
`timestamp = params.genesis_timestamp` ve
`merkle_root = SHA3-256("QSC genesis:" || chain_id)`. Böylece her ağın
genesis'i (ve tüm zinciri) farklıdır.

## Ağ parametreleri

| Parametre | `qsc-main` | `qsc-dev` |
|-----------|-----------|-----------|
| Başlangıç zorluğu | 22 bit | 8 bit |
| Hedef blok süresi | 30 sn | 1 sn |
| Zorluk ayarı aralığı | 10 blok | 10 blok |
| Blok ödülü | 50 QSC | 50 QSC |
| En fazla işlem / blok | 500 | 500 |
| En fazla blok boyutu | 6 000 000 B | 6 000 000 B |
| Gelecek zaman toleransı | 2 saat | 2 saat |
| Medyan zaman penceresi | 11 blok | 11 blok |
| En düşük ücret (havuz) | 100 birim | 0 |

## Zorluk ayarı

Yükseklik `h` için, `h % 10 == 0` ve `h > 10` ise son 10 bloğun ilki ile
sonuncusu arasındaki süre `t` ölçülür, beklenen süre `T = 9 × hedef`:

- `t < T/2` → zorluk +1 bit
- `t > 2T` → zorluk −1 bit
- aksi halde değişmez; sınırlar `[1, 255]`.

Diğer yüksekliklerde zorluk önceki blokla aynıdır.

## Blok kabul kuralları

Bir blok, ebeveyni bilinen ve ebeveynine kadar olan dalı geçerli ise şu
kurallarla doğrulanır:

1. `version == 1`
2. `height == ebeveyn.height + 1`, `prev_hash == ebeveyn.hash`
3. `difficulty == beklenen_zorluk(dal)` ve PoW geçerli
4. `timestamp > medyan(son 11 blok)` ve `timestamp ≤ şimdi + 2 saat`
5. İşlem listesi boş değil, ilk işlem coinbase, başka coinbase yok
6. İşlem sayısı ≤ sınır, serileştirilmiş blok ≤ boyut sınırı
7. `merkle_root` işlemlerle eşleşir, işlem kimlikleri benzersiz
8. Tüm işlemlerin `chain_id`'si ağ adına eşit
9. Coinbase yapısal olarak geçerli ve `nonce == height`
10. Diğer işlemler sırayla: yapısal doğrulama (imza dahil), zaman damgası blok
    zamanından en fazla 2 saat ileri, `nonce == durum.nonce(gönderen)`,
    `bakiye ≥ amount + fee`
11. `coinbase.amount ≤ blok_ödülü + toplam_ücret`

## Çatallanma seçimi

`iş(blok) = 2^difficulty`; dalın toplam işi bloklarının toplamıdır. Ana zincir
en fazla toplam işe sahip daldır. Eşitlikte ilk görülen dal korunur. Ebeveyni
bilinmeyen bloklar reddedilir (yetim blok havuzu yok).

## Havuz politikası (konsensüs kuralı değildir)

- `fee ≥ min_fee`, `şimdi − 24 saat ≤ timestamp ≤ şimdi + 2 saat`
- Bekleyen işlemler dahil nonce ve bakiye kontrolü
- En fazla 5000 işlem; doluyken yeni işlem en düşük ücretliden fazla ödemeli
- Her blokta ve reorg'da uygulanamayan işlemler atılır
