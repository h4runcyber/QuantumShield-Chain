# Docker ile çok düğümlü test ağı

Tek komutla 5 düğümlü, şifreli P2P bağlantılı bir geliştirme ağı başlatılır ve
saldırı senaryoları bu canlı ağa uygulanır.

## Gereksinimler

Docker ve Docker Compose v2 (`docker compose`). İmaj `liboqs`'u kaynaktan
derler; ilk derleme birkaç dakika sürer, sonrası önbellekten gelir.

## Hızlı başlangıç

```bash
docker compose up -d --build        # 5 düğümü başlat
docker compose run --rm status      # tüm düğümler aynı zincir ucunda mı?
docker compose run --rm attacker    # 8 ağ saldırısını uygula
docker compose run --rm status      # saldırılardan sonra ağ hâlâ yakınsıyor mu?
docker compose logs -f node2        # bir düğümün günlüğü (cezalar, yasaklar)
docker compose down -v              # durdur ve zincir verilerini sil
```

Web panelleri: <http://127.0.0.1:8001> … <http://127.0.0.1:8005>
(yalnızca bu makineden erişilebilir).

## Topoloji

| Düğüm | Rol | Başlangıç eşleri | Panel |
|-------|-----|------------------|-------|
| node1 | Tohum + madenci (1 sn ara) | — | 8001 |
| node2 | Madenci (2 sn ara) | node1 | 8002 |
| node3 | Tam düğüm | node2, node1 | 8003 |
| node4 | Tam düğüm | node3, node1 | 8004 |
| node5 | Tam düğüm | node4, node1 | 8005 |

Düğümler eş keşfiyle (`get_peers`) birbirini bulur ve tam bağlı bir ağ
oluşturur. İki madenci olduğu için zaman zaman aynı yükseklikte iki blok
çıkar; ağ daha ağır dala geçerek çatallanmayı kendisi çözer. Tüm düğümler
`--dev` (düşük zorluk) parametreleriyle çalışır ve verilerini kendi
`/data` biriminde (SQLite) tutar; `docker compose restart` sonrası zincir
kaldığı yerden devam eder.

Kazım ödülleri `--mine-address auto` ile her açılışta üretilen geçici bir
adrese gider. Kendi adresinizi kullanmak için `docker-compose.yml` içindeki
`auto` değerini `QSC01...` adresinizle değiştirin.

## Saldırı senaryoları

`attacker` servisi `qsc-attack --network node1:9333,...,node5:9333` çalıştırır
(kod: `src/qsc/security/netattacks.py`). Saldırgan node1'e gerçek bir düğüm gibi
bağlanıp zinciri senkronize eder ve ağı buradan gözler; kötü niyetli mesajları
diğer düğümlere ayrı şifreli kanallardan gönderir.

| # | Saldırı | Hedef | Beklenen sonuç |
|---|---------|-------|----------------|
| 1 | Başka ağdan bağlantı (yanlış chain_id/genesis) | node1 | El sıkışma kesilir |
| 2 | Sahte imzalı işlem | node2 | İşlem reddedilir, yayılmaz, gönderen 20 ceza puanı alır |
| 3 | Ağda çift harcama: saldırgan blok kazıp para kazanır, aynı nonce ile iki ödemeyi aynı anda node2 ve node5'e yollar | node2, node5 | Ağ yalnızca birini onaylar |
| 4 | 6 blok geriden 2 bloklu geçerli gizli dal (geçmişi yeniden yazma) | node3 | Düğüm daha ağır zincirde kalır |
| 5 | Sahte Proof of Work bloğu | node2 | Blok reddedilir, saldırgan kimliği ve IP'si yasaklanır |
| 6 | Enflasyon bloğu (şişirilmiş coinbase) | node3 | Aynı şekilde yasaklanır |
| 7 | Şifreli çerçeve tekrarı (replay) | node4 | AES-GCM sayaç denetimi yakalar, yasaklanır |
| 8 | Bilinmeyen mesaj seli | node5 | Her mesaj 10 puan, 100'de yasak |

Son satırda gözlemci düğümün saldırı süresince blok üretmeye devam ettiği
yazdırılır. Tüm senaryolar beklendiği gibi sonuçlanırsa komut 0 ile çıkar.

Örnek çıktı:

```
✓ [ENGELLENDİ] Başka ağdan bağlantı              node1:9333 chain_id/genesis uyuşmazlığında bağlantıyı kesti
✓ [ENGELLENDİ] Sahte imzalı işlem yayma          node2:9333 işlemi reddetti, gözlemciye yayılmadı; gönderen ceza puanı aldı (20)
✓ [ENGELLENDİ] Ağda çift harcama yarışı          Aynı nonce node2:9333 ve node5:9333 düğümlerine aynı anda gönderildi; ağ yalnızca birini onayladı (satıcıya ödeme, 3+ onay)
✓ [ENGELLENDİ] Eski bloktan gizli dal            6 blok geriden 2 bloklu geçerli dal yayınlandı; node3:9333 daha ağır zincirde kaldı
✓ [ENGELLENDİ] Sahte Proof of Work bloğu         node2:9333 bloğu reddetti, bağlantıyı kesti; yeni kimlikle tekrar bağlanma da reddedildi (IP yasağı)
...
8/8 senaryo beklendiği gibi sonuçlandı.
Gözlemci düğüm node1:9333: yükseklik 28 → 49, saldırı süresince 21 blok
```

### Neden iki Docker ağı var?

Düğümler, yasakladıkları saldırganın IP adresini de oturum boyunca engeller.
Docker bir konteyner kapanınca IP adresini sonraki konteynere verebilir; bu
yüzden saldırgan ayrı bir ağda (`attack`) çalışır ve `status` gibi araçlar
`qsc` ağından adres alır. Saldırıyı ikinci kez çalıştırmadan önce yasakları
sıfırlamak için düğümleri yeniden başlatın:

```bash
docker compose restart node1 node2 node3 node4 node5
```

## Docker olmadan

Aynı saldırılar yerel düğümlere de uygulanabilir:

```bash
qsc-node --dev --db data/a.db --port 9001 --mine-address auto &
qsc-node --dev --db data/b.db --port 9002 --peer 127.0.0.1:9001 &
qsc-node --dev --db data/c.db --port 9003 --peer 127.0.0.1:9002 &
qsc-netstatus --dev 127.0.0.1:9001 127.0.0.1:9002 127.0.0.1:9003 --wait-converge 60
qsc-attack --network 127.0.0.1:9001,127.0.0.1:9002,127.0.0.1:9003
```

127.0.0.1 üzerinde IP yasağı uygulanmaz (tüm düğümler aynı adreste), yalnızca
düğüm kimliği yasaklanır. `tests/test_netattacks.py` aynı senaryoları 5 gerçek
düğüme karşı pytest içinde çalıştırır.

## Araçlar

| Komut | Açıklama |
|-------|----------|
| `qsc-netstatus --dev HOST:PORT ...` | Her düğüme geçici kimlikle şifreli kanal açar, yüksekliği ve ucu yazdırır |
| `qsc-netstatus ... --wait-converge 60 --min-height 5` | Tüm düğümler aynı uca gelene kadar bekler; gelmezse 1 ile çıkar |
| `qsc-attack --network HOST:PORT,...` | Ağ saldırıları; ilk hedef gözlemci olarak kalır, en az 5 hedef önerilir |
| `qsc-node --mine-address auto` | Geçici adresle kazım |
| `qsc-node --web-host 0.0.0.0` | Paneli konteyner dışına aç |
| `qsc-node --reconnect 5` | Hiç eş kalmazsa başlangıç eşlerine yeniden bağlan |

## CI

`.github/workflows/testnet.yml` her PR'da imajı derler, ağı başlatır,
yakınsamayı bekler, saldırıları çalıştırır ve ağın saldırılardan sonra da
yakınsadığını doğrular. Hata olursa düğüm günlükleri iş çıktısına basılır.
