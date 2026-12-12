# P2P ağ katmanı

`qsc.network`, düğümlerin TCP üzerinden blok ve işlem paylaştığı, kuantum
dayanıklı şifreli bir eşler arası (P2P) katmandır.

## Çalıştırma

```bash
# Madenci düğüm + web paneli
qsc-node --dev --db data/a.db --port 9001 --mine-address QSC01... --web 8001
# İkinci düğüm A'ya bağlanır
qsc-node --dev --db data/b.db --port 9002 --peer 127.0.0.1:9001 --web 8002
# Üçüncü düğüm B'ye bağlanır, A'yı eş keşfiyle bulur
qsc-node --dev --db data/c.db --port 9003 --peer 127.0.0.1:9002
```

Farklı makinelerde çalıştırmak için `--host 0.0.0.0` kullanın ve portu açın.
Docker ile 5 düğümlü hazır test ağı için bkz. [TESTNET.md](TESTNET.md).
Düğümlerin zincir ucunu yoklamak için `qsc-netstatus --dev HOST:PORT ...`
kullanılabilir.
`--web` ile başlatılan panelde "Ağ" bölümü bağlı eşleri gösterir; panelden
gönderilen işlemler ve kazılan bloklar ağa yayılır.

## Güvenli kanal

Her bağlantı önce bir el sıkışmadan geçer (`network/secure.py`):

```
A → B  HELLO  {sürüm, chain_id, genesis, ML-DSA açık anahtarı, ML-KEM açık anahtarı, nonce, port}
B → A  HELLO  {aynı alanlar}
A → B  KEX    ct_A = ML-KEM.Encaps(B'nin KEM anahtarı)
B → A  KEX    ct_B = ML-KEM.Encaps(A'nın KEM anahtarı)
       transkript = SHA3-256(HELLO_A || HELLO_B || ct_A || ct_B)
A → B  AUTH   ML-DSA.Sign("A" || transkript, bağlam "QSC-v1/p2p")
B → A  AUTH   ML-DSA.Sign("B" || transkript, bağlam "QSC-v1/p2p")
       k_AB || k_BA = HKDF-SHA3-256(ss_A || ss_B, salt = transkript)
```

Sonrasında her mesaj, yöne özel anahtar ve 64 bit sayaçtan türetilen nonce ile
AES-256-GCM şifrelenir.

| Özellik | Nasıl sağlanıyor |
|---------|------------------|
| Gizlilik (kuantum sonrası) | Oturum anahtarı iki ML-KEM sırrından türetilir |
| Karşılıklı kimlik doğrulama | Her taraf tüm transkripti ML-DSA ile imzalar |
| MITM koruması | Araya giren anahtarı değiştirirse transkript ve imza tutmaz |
| Yansıtma koruması | İmzalarda rol öneki ("A"/"B") |
| Bütünlük, tekrar ve sıra koruması | AES-GCM + sayaç nonce; tekrar edilen çerçeve reddedilir |
| Ağ ayrımı | `chain_id` ve genesis özeti eşleşmeyen düğüm reddedilir |

Düğüm kimliği, imza anahtarından türetilen `QSC…` adresidir.

## Mesajlar

Çerçeve: `uzunluk (4 bayt) || yük`, en fazla 8 MB.

| Mesaj | Alanlar | Davranış |
|-------|---------|----------|
| `status` | height, tip, work | Bağlanınca ve zincir değişince gönderilir; karşı taraf daha fazla işe sahipse senkronizasyon başlar |
| `get_blocks` | locator | Uç, uç-1, …, uç-2^k, genesis özetleri; karşı taraf ortak atadan sonrasını yollar |
| `blocks` | blocks, more | En fazla 200 blok; `more` ise istek tekrarlanır |
| `new_block` | block | Doğrulanır; ana zinciri uzatır veya değiştirirse diğer eşlere yayılır; ebeveyn bilinmiyorsa senkronizasyon |
| `new_tx` | tx | Doğrulanıp havuza girerse yayılır |
| `get_peers` / `peers` | peers | Eş adresleri paylaşılır, hedef eş sayısına kadar yeni bağlantı açılır |
| `ping` / `pong` | — | Canlılık |

## Çatallanma ve senkronizasyon

Ağ bölündüğünde her taraf kendi dalını kazar. Bağlantı geri geldiğinde
`status` mesajındaki toplam iş karşılaştırılır; daha az işe sahip düğüm
eksik blokları ister ve zincirin kendi reorg mantığıyla daha ağır dala geçer.
Kaybeden daldaki geçerli işlemler havuza döner ve yeniden kazılır
(`tests/test_network.py::test_fork_resolution_on_reconnect`).

## Kötü davranış

| Davranış | Ceza |
|----------|------|
| Geçersiz blok | 100 (anında yasak) |
| Protokol ihlali, bozuk şifreli çerçeve | 100 |
| Bozuk mesaj | 50 |
| Geçersiz imzalı işlem | 20 |
| Bilinmeyen mesaj türü | 10 |

100 puanda bağlantı kesilir ve düğüm kimliği (yerel olmayan bağlantılarda IP
adresi de) oturum boyunca yasaklanır. Nonce yarışı gibi kötü niyet
göstermeyen işlem retleri cezalandırılmaz.

## Testler

`tests/test_network.py` gerçek TCP soketleriyle çalışır: şifreli kanal, hattaki
baytlarda düz metin olmaması, başka ağın reddi, MITM anahtar değişikliği,
tekrar edilen çerçeve, üç düğümde blok yayılımı, işlem yayılımı, 250 blokluk
senkronizasyon, ağ bölünmesi sonrası fork çözümü, geçersiz blokta yasaklama,
sahte işlemin yayılmaması ve eş keşfi.

## Sınırlamalar

- Düğüm kimliği her açılışta yeniden üretilir (kalıcı kimlik yok).
- Yasak listesi bellekte tutulur, yeniden başlatmada sıfırlanır.
- Mesaj hızı sınırlaması yok; yan dal doğrulaması genesis'ten yeniden
  oynatıldığı için çok sayıda yan dal bloğu CPU tüketebilir.
- NAT geçişi yok; düğümlerin birbirine doğrudan ulaşabilmesi gerekir.
