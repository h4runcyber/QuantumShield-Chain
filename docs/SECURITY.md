# Güvenlik modeli

## Tehdit modeli

| Saldırgan | Yetenek | Korunma |
|-----------|---------|---------|
| Kuantum bilgisayarlı saldırgan | Shor ile RSA/ECC kırma | İmzalar ML-DSA, şifreleme ML-KEM; özetler SHA3-256 |
| Ağdaki kötü niyetli kullanıcı | Sahte, değiştirilmiş veya tekrar edilmiş işlem gönderme | İmza, adres = anahtar özeti, nonce, `chain_id` |
| Kötü niyetli madenci (< %50 hash) | Kural dışı blok, enflasyon, zorluk/zaman hilesi, çift harcama | Blok kabul kuralları, en çok iş kuralı |
| Kötü niyetli madenci (> %50 hash) | Geçmişi yeniden yazma | **Korunmaz** (tüm PoW zincirlerinin sınırı); onay sayısıyla risk azaltılır |
| Ağı dinleyen / araya giren saldırgan | Trafiği okuma, değiştirme, kimlik taklidi | ML-KEM + ML-DSA el sıkışma, AES-256-GCM |
| Kötü niyetli eş | Geçersiz blok/işlem yayma | Doğrulama + ceza puanı ve yasaklama |
| Diske erişen saldırgan | SQLite'ta blok/işlem değiştirme | Açılışta tam yeniden doğrulama |
| Cüzdan dosyasını çalan saldırgan | Çevrimdışı parola deneme | scrypt (n=2^17), AES-GCM, başlık bütünlüğü |

## Saldırı simülasyonu sonuçları

`qsc-attack` ile çalıştırılır; her senaryo testlerde de doğrulanır
(`tests/test_security.py`).

| # | Saldırı | Sonuç | Kural |
|---|---------|-------|-------|
| 1 | İmzalı işlemin miktarını değiştirme | Engellendi | İmza doğrulaması |
| 2 | Kurbanın açık anahtarıyla, kendi imzasıyla işlem | Engellendi | İmza doğrulaması |
| 3 | Onaylanmış işlemi tekrar gönderme | Engellendi | Nonce |
| 4 | Başka ağın işlemini gönderme | Engellendi | İmzalı `chain_id` |
| 5 | Aynı nonce ile iki ödeme | Engellendi | Nonce, bakiye |
| 6 | Şişirilmiş coinbase | Engellendi | Ödül + ücret sınırı |
| 7 | Geçersiz PoW | Engellendi | PoW kontrolü |
| 8 | Kendi seçtiği düşük zorluk | Engellendi | Beklenen zorluk |
| 9 | 3 saat ileri zaman damgası | Engellendi | 2 saat toleransı |
| 10 | Aynı işlemi bloğa iki kez koyma | Engellendi | Benzersiz işlem kimliği |
| 11 | SQLite'ta işlem miktarını değiştirme | Engellendi | Açılışta yeniden doğrulama (Merkle) |
| 12 | Bellekte coinbase ve bakiyeyi değiştirme | Engellendi | `audit_chain` |
| 13 | %30 hash gücüyle gizli dal | Engellendi | En çok iş kuralı |
| 14 | %70 hash gücüyle gizli dal | **Başarılı** | — |

### Canlı ağda

`qsc-attack --network ...` aynı türden saldırıları çalışan düğümlere, şifreli
P2P kanalları üzerinden uygular (`src/qsc/security/netattacks.py`,
`tests/test_netattacks.py`). Docker test ağıyla kullanımı
[TESTNET.md](TESTNET.md) belgesindedir.

| # | Saldırı | Sonuç | Kural |
|---|---------|-------|-------|
| 1 | Başka ağdan el sıkışma | Engellendi | `chain_id` + genesis denetimi |
| 2 | Sahte imzalı işlem yayma | Engellendi | İmza doğrulaması, 20 ceza puanı, yayılmaz |
| 3 | Aynı nonce'u iki düğüme aynı anda gönderme | Engellendi | Nonce; ağ tek işlemi onaylar |
| 4 | 6 blok geriden 2 bloklu gizli dal | Engellendi | En çok iş kuralı |
| 5 | Sahte PoW bloğu | Engellendi | PoW kontrolü, kimlik + IP yasağı |
| 6 | Şişirilmiş coinbase bloğu | Engellendi | Ödül sınırı, kimlik + IP yasağı |
| 7 | Şifreli çerçeve tekrarı | Engellendi | AES-GCM sayaç nonce'u, yasak |
| 8 | Bilinmeyen mesaj seli | Engellendi | Mesaj başına 10 puan, 100'de yasak |

## Çift harcama olasılığı

`z` onaydan sonra `q` hash gücüne sahip saldırganın başarı olasılığı
(Nakamoto 2008, ve bu zincirin "geçme" kuralıyla Monte Carlo):

| q | z = 1 | z = 3 | z = 6 |
|---|-------|-------|-------|
| 0,10 | %20,5 / %2,7 | %1,3 / %0,3 | %0,02 / %0,04 |
| 0,30 | %62,8 / %31,5 | %32,5 / %16,7 | %13,2 / %9,2 |
| 0,45 | %92,0 / %77,3 | %84,4 / %71,2 | %76,6 / %64,4 |

(Formül / benzetim. Benzetim değerleri `--trials 5000 --seed 1` ile.)

**Öneri:** Önemli ödemeler için en az 6 onay beklenmeli.

## Bilinen sınırlamalar ve gelecek iş

- **P2P ağ** şifreli ve kimlik doğrulamalıdır (bkz. [NETWORK.md](NETWORK.md)),
  ancak eclipse, Sybil ve bencil madencilik (selfish mining) senaryoları henüz
  simüle edilmedi; mesaj hızı sınırlaması yok.
- **Yan dal doğrulaması** genesis'ten yeniden oynatır; uzun zincirlerde bir
  saldırgan çok sayıda yan dal bloğu göndererek CPU tüketebilir (DoS). Ağ
  katmanında en düşük iş eşiği ve durum anlık görüntüleri gerekir.
- **Yetim blok havuzu yok.** Sırasız gelen bloklar reddedilir.
- **Zaman damgası** yalnızca ±2 saat toleransıyla sınırlı; düğüm saati
  manipülasyonuna karşı ağdan zaman ortalaması kullanılmıyor.
- **Web paneli** kimlik doğrulama içermez; yalnızca yerel kullanım içindir.
- **Bellekte gizli anahtar** Python nesnelerinde durur; güvenli silme yok.
- Proje eğitim/araştırma amaçlıdır ve bağımsız bir güvenlik denetiminden
  geçmemiştir.
