# REST API ve blok gezgini

`qsc-web` (veya `qsc-node --web PORT`) iki JSON arayüzü sunar:

| Önek | Amaç | Yöntemler |
|------|------|-----------|
| `/api/v1` | Sürümlü, **salt okunur** REST API. Blok gezgini ve dış araçlar içindir. | `GET` |
| `/api` | Yerel panelin kendi uç noktaları (cüzdan, işlem gönderme, kazma, denetim). | `GET`, `POST` |

`/api/v1` hiçbir durumu değiştirmez. Bu yüzden başka kökenlerden okunabilmesi
için `Access-Control-Allow-Origin: *` başlığı eklenir ve yanıtlar önbelleğe
alınmaz (`Cache-Control: no-store`). Yazma işlemleri yalnızca `/api` altındadır
ve CORS başlığı taşımaz.

## Ortak kurallar

* Miktarlar QSC cinsinden **metin** olarak döner (`"12.5"`); kayan nokta hatası olmaz.
  1 QSC = 1 000 000 birim.
* Zaman damgaları Unix saniyesidir.
* Blok özetleri ve işlem kimlikleri 64 karakterlik küçük harfli hex'tir
  (SHA3-256). Büyük harfle gönderilenler küçültülür.
* Adresler `QSC01…` biçimindedir ve sağlama toplamı doğrulanır; geçersiz adres `400` döner.
* `limit` 1-100 arasına sıkıştırılır (varsayılan 20).
* Hatalar: `{"error": "..."}` ve uygun HTTP kodu (`400`, `404`).

## Uç noktalar

### `GET /api/v1`
API sürümü, ağ adı ve uç nokta listesi.

### `GET /api/v1/stats`
Zincir istatistikleri.

```json
{
  "network": "qsc-dev", "height": 3, "tip": "002d82…", "difficulty": 8,
  "mempool": 0, "known_blocks": 4, "side_blocks": 0,
  "total_supply": "150", "block_reward": "50", "avg_block_time": 0.5,
  "target_block_time": 2, "peers": null,
  "transactions": 1, "total_fees": "0.001",
  "addresses": 3, "seen_addresses": 3, "tip_time": 1765550005
}
```

`transactions` coinbase hariç onaylı işlem sayısıdır. `addresses` bakiyesi
sıfırdan büyük adres sayısı, `seen_addresses` zincirde en az bir kez görünen
adres sayısıdır.

### `GET /api/v1/blocks?limit=&before=`
Ana zincirdeki bloklar, en yeniden eskiye. Sayfalama yükseklik imleciyle yapılır:
bir sonraki sayfa için yanıttaki `next_before` değerini `before` olarak gönderin
(`null` ise son sayfadasınız).

```json
{"items": [{"height": 3, "hash": "…", "timestamp": 1765550005, "difficulty": 8,
            "nonce": 45, "transactions": 2, "miner": "QSC01…"}],
 "next_before": 3}
```

### `GET /api/v1/blocks/{ref}`
`ref`: yükseklik (`12`), blok özeti ya da `latest`. Yan daldaki bloklar da
özetle bulunur (`main_chain: false`, `confirmations: 0`).

Ek alanlar: `prev_hash`, `next_hash`, `merkle_root`, `main_chain`,
`confirmations`, `total_amount`, `total_fees`, `reward`.

### `GET /api/v1/blocks/{ref}/transactions`
Bloktaki işlemler (ilk işlem coinbase).

### `GET /api/v1/transactions?limit=&coinbase=`
Son onaylı işlemler. `coinbase=true` kazım ödüllerini de ekler.

### `GET /api/v1/transactions/{txid}`
Onaylı ya da havuzdaki işlem.

```json
{
  "txid": "bc5a32…", "coinbase": false,
  "sender": "QSC01ddcd…", "recipient": "QSC01e487…",
  "amount": "12.5", "fee": "0.001", "nonce": 0, "timestamp": 1765550004,
  "memo": "demo", "algorithm": "ML-DSA-65",
  "signature_bytes": 3309, "public_key_bytes": 1952,
  "status": "confirmed", "block_height": 3, "block_hash": "002d82…",
  "block_time": 1765550005, "confirmations": 1
}
```

`status`: `confirmed` ya da `pending` (havuzda, `confirmations: 0`).

### `GET /api/v1/mempool`
Bekleyen işlemler, ücrete göre azalan sırada.

### `GET /api/v1/addresses?limit=`
En yüksek bakiyeli adresler (`rank`, `address`, `balance`, toplam arzdaki
yüzde payı `share`, yerel cüzdansa `label`).

### `GET /api/v1/addresses/{address}`
Adres özeti: `balance`, `nonce`, `next_nonce` (bekleyenler dahil),
`tx_count`, `received`, `sent`, `fees_paid`, `mined`, `blocks_mined`,
`first_seen_height`, `last_seen_height`, `pending`. Hiç görülmemiş geçerli bir
adres sıfır değerlerle döner.

### `GET /api/v1/addresses/{address}/transactions?limit=&offset=`
Adresin işlem geçmişi, en yeniden eskiye. İlk sayfanın başında havuzdaki
işlemler de yer alır. Her öğede `direction`: `in`, `out` ya da `mined`.
Sonraki sayfa için `next_offset` kullanılır.

### `GET /api/v1/search?q=`
Sorgunun neye karşılık geldiğini bulur:

| Sorgu | Sonuç |
|-------|-------|
| `42` | `{"type": "block", "id": "<özet>", "height": 42}` |
| 64 hex blok özeti | `{"type": "block", ...}` |
| 64 hex işlem kimliği (onaylı ya da bekleyen) | `{"type": "transaction", "id": "..."}` |
| `QSC01…` adres | `{"type": "address", "id": "..."}` |
| En az 8 hex karakterlik önek | Tek eşleşmede yukarıdakilerden biri, birden fazlasında `{"type": "ambiguous", "matches": [...]}` |

Eşleşme yoksa `404`. `0x` öneki ve büyük harf kabul edilir.

## Örnekler

```bash
curl -s localhost:8000/api/v1/stats
curl -s "localhost:8000/api/v1/blocks?limit=5"
curl -s localhost:8000/api/v1/blocks/latest/transactions
curl -s "localhost:8000/api/v1/search?q=002d82bc"
```

```python
import json, urllib.request

def get(path):
    with urllib.request.urlopen(f"http://127.0.0.1:8000/api/v1{path}") as r:
        return json.load(r)

print(get("/stats")["height"])
page = get("/blocks?limit=50")
while page["next_before"] is not None:
    page = get(f"/blocks?limit=50&before={page['next_before']}")
```

## Gezgin indeksi

Zincir yalnızca blokları ve hesap durumunu tutar. Gezgin, işlem kimliğinden ve
adresten arama yapabilmek için bellekte bir indeks kurar
(`qsc.web.explorer.ExplorerIndex`): her işlemin `(yükseklik, sıra)` konumu ve
adres başına sayaçlar. İndeks her sorguda ana zincirin ucuyla karşılaştırılır;
zincir uzadıysa yalnızca yeni bloklar eklenir, yeniden düzenleme (reorg)
olduysa baştan kurulur. Böylece terk edilen bloklardaki işlemler aramada
görünmez. İndeks diske yazılmaz; düğüm açılışında SQLite'tan yüklenen zincirden
ilk sorguda kurulur.

## Panelde gezgin

Panelin üstündeki arama kutusu `/api/v1/search` kullanır. Sonuç, sayfadaki
gezgin kartında açılır ve adres çubuğuna paylaşılabilir bir bağlantı yazılır:
`#/block/<özet>`, `#/tx/<txid>`, `#/address/<adres>`. Blok görünümünde önceki ve
sonraki bloğa geçilebilir; tüm adres, işlem ve blok bağlantıları tıklanabilir.
"Son bloklar", "Son işlemler" ve açık gezgin görünümü her 4 saniyede güncellenir.
