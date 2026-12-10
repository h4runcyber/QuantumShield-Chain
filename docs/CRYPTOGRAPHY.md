# Kriptografi

## Neden kafes (lattice) tabanlı kriptografi?

RSA ve eliptik eğri kriptografisi (ECDSA, Ed25519, ECDH) tam sayı çarpanlarına
ayırma ve ayrık logaritma problemlerine dayanır. Yeterince büyük bir kuantum
bilgisayar Shor algoritmasıyla bu problemleri verimli şekilde çözer. Bir blok
zincirinde bu, açık anahtarı görünen her hesabın parasının çalınabilmesi demektir.

Kafes tabanlı şemalar Module-LWE / Module-SIS gibi problemlere dayanır ve bilinen
bir kuantum saldırısı yoktur. NIST 2024'te bunları standartlaştırdı:

| Standart | Şema | Amaç | Bu projede |
|----------|------|------|------------|
| FIPS 204 | ML-DSA (Dilithium) | Dijital imza | Cüzdan, işlem imzaları |
| FIPS 203 | ML-KEM (Kyber) | Anahtar kapsülleme | Cüzdana şifreli mesaj, ileride P2P kanal |
| FIPS 202 | SHA3-256 | Özet | Blok, işlem, Merkle, adres, PoW |

SHA3-256 gibi özet fonksiyonları kuantum bilgisayara karşı yalnızca Grover
algoritmasıyla (karekök hızlanma) zayıflar; 256 bit çıktı ~128 bit kuantum
güvenliği sağlar.

## Uygulama

Kriptografik çekirdek **sıfırdan yazılmadı**. Open Quantum Safe projesinin
`liboqs` C kütüphanesi `liboqs-python` ile kullanılır. Bu kütüphane NIST
referans uygulamalarını ve sabit zamanlı, AVX2 optimizasyonlu sürümleri içerir.
`qsc.crypto` yalnızca güvenli varsayılanlar, boyut kontrolleri ve hata
türleri ekleyen ince bir katmandır.

### Parametre seçimi

| Şema | Varsayılan | NIST seviyesi | Açık anahtar | İmza / şifreli metin |
|------|-----------|---------------|--------------|----------------------|
| ML-DSA | ML-DSA-65 | 3 (≈ AES-192) | 1952 B | 3309 B |
| ML-KEM | ML-KEM-768 | 3 (≈ AES-192) | 1184 B | 1088 B |

Seviye 3, NIST'in genel kullanım için önerdiği dengedir. `ML-DSA-44/87` ve
`ML-KEM-512/1024` de desteklenir.

### İmza bağlamı (domain separation)

FIPS 204, imzaya 255 bayta kadar bir bağlam dizesi eklenmesine izin verir.
Varsayılan bağlam `QSC-v1`, işlemler için `QSC-v1/tx`. Böylece bir amaçla
atılmış imza başka bir mesaj türü için geçerli sayılmaz (bkz.
`test_signature_from_other_context_rejected`).

### Hibrit şifreleme (`seal` / `open_sealed`)

```
(kem_ct, ss) = ML-KEM.Encaps(alıcı_açık_anahtar)
k            = HKDF-SHA3-256(ss, salt = kem_ct, info = "QSC-v1 hybrid ML-KEM AES-256-GCM")
paket        = 0x01 | kem_ct | nonce(12) | AES-256-GCM(k, nonce, mesaj, ek_veri)
```

ML-KEM bozuk şifreli metinde hata vermez (örtük reddetme), farklı bir sır
döndürür; bozulma AES-GCM etiket kontrolünde yakalanır.

## Adres biçimi

```
özet     = SHA3-256(algoritma_adı | 0x00 | açık_anahtar)[0:20]
gövde    = 0x01 (sürüm) | özet
sağlama  = SHA3-256(gövde)[0:4]
adres    = "QSC" + hex(gövde | sağlama)          # 3 + 50 karakter
```

Algoritma adı özete dahildir; aynı anahtar baytları farklı bir algoritmayla
yorumlanarak başka adres üretilemez.

## Anahtar deposu (cüzdan dosyası)

- KDF: scrypt, n = 2^17, r = 8, p = 1, 16 bayt rastgele tuz (~0,5 sn/deneme)
- Şifre: AES-256-GCM, 12 bayt rastgele nonce
- Açık başlık (adres, algoritmalar, açık anahtarlar, KDF parametreleri) ek
  doğrulanmış veri olarak bağlanır; dosyada değiştirilirse çözme başarısız olur.
- Yüklemeden sonra adres, anahtardan yeniden türetilip kontrol edilir.
- Dosya `0600` izniyle ve `O_EXCL` ile yazılır (var olan dosyanın üzerine yazmaz).

## Bilinen sınırlamalar

- Gizli anahtarlar Python `bytes` nesnelerinde tutulur; bellekten güvenli
  silme garanti edilemez.
- liboqs'un kendisi bağımsız bir güvenlik denetiminden geçmiş değildir;
  proje eğitim ve araştırma amaçlıdır.
