# Mimari

Quantum Shield Chain, birbirine yalnızca alt katmanlar üzerinden bağımlı
modüllerden oluşur. Her modülün kendi testleri vardır.

```
                ┌───────────────┐   ┌──────────────┐
                │  web (panel)  │   │ bench (ölçüm)│
                └──────┬────────┘   └──────┬───────┘
                       │                   │
                ┌──────▼───────────────────▼──────┐
                │ network (şifreli P2P, senkron)  │
                │ security (saldırı, denetim)     │
                └──────┬──────────────────────────┘
                ┌──────▼──────────────────────────┐
                │ blockchain (zincir, mempool,    │
                │ SQLite, reorg)  ◄──► consensus   │
                │                 (PoW, kurallar)  │
                └──────┬──────────────────────────┘
                ┌──────▼──────────────────────────┐
                │ transactions (imzalı işlemler)  │
                └──────┬──────────────────────────┘
                ┌──────▼──────────────────────────┐
                │ wallet (anahtar, adres, depo)   │
                └──────┬──────────────────────────┘
                ┌──────▼──────────────────────────┐
                │ crypto (ML-DSA, ML-KEM, SHA3)   │
                │        └─ liboqs (C)            │
                └─────────────────────────────────┘
```

## Modüller

| Modül | Dosyalar | Sorumluluk |
|-------|----------|------------|
| `qsc.crypto` | `signatures.py`, `kem.py`, `hybrid.py`, `hashing.py` | liboqs üzerinden ML-DSA ve ML-KEM, ML-KEM + AES-256-GCM, SHA3-256 |
| `qsc.wallet` | `wallet.py`, `address.py`, `keystore.py`, `cli.py` | Anahtar çiftleri, adres türetme, parola ile şifreli depo, `qsc-wallet` |
| `qsc.transactions` | `transaction.py` | İşlem yapısı, kanonik serileştirme, imzalama, yapısal doğrulama |
| `qsc.blockchain` | `block.py`, `merkle.py`, `state.py`, `chain.py`, `storage.py`, `cli.py` | Blok ve başlık, Merkle ağacı, hesap durumu, zincir ve mempool, reorg, SQLite, `qsc-chain` |
| `qsc.consensus` | `params.py`, `pow.py`, `rules.py` | Zincir parametreleri, Proof of Work, zorluk ayarı, blok kabul kuralları |
| `qsc.security` | `attacks.py`, `simulation.py`, `audit.py`, `cli.py` | 14 saldırı senaryosu, çift harcama olasılığı, bütünlük denetimi, `qsc-attack` |
| `qsc.web` | `app.py`, `api.py`, `explorer.py`, `node.py`, `static/` | Flask panel API'si, salt okunur REST API (`/api/v1`), gezgin indeksi, tek sayfalık panel ve blok gezgini, `qsc-web` |
| `qsc.bench` | `bench.py` | Performans ölçümleri, `qsc-bench` |
| `qsc.network` | `protocol.py`, `secure.py`, `node.py`, `cli.py` | Şifreli P2P kanal, blok/işlem yayma, senkronizasyon, `qsc-node` |

`consensus.rules` blok yapısını (`blockchain.block`, `blockchain.state`)
kullanır; `blockchain.chain` ise kuralları çağırır. Döngüsel içe aktarmayı
önlemek için `blockchain/__init__.py` önce veri yapılarını, sonra zinciri
yükler.

## Bir işlemin yaşam döngüsü

1. **Oluşturma** (`create_transaction`): Cüzdan işlem gövdesini kanonik JSON'a
   çevirir ve ML-DSA ile `QSC-v1/tx` bağlamında imzalar.
2. **Havuza giriş** (`Blockchain.submit_transaction`): yapısal doğrulama (imza,
   alanlar, adres), `chain_id`, zaman damgası, en düşük ücret, bekleyen
   işlemler dahil nonce ve bakiye kontrolü. Havuz doluysa ücret karşılaştırılır.
3. **Seçim** (`select_transactions`): Madenci her adımda o an uygulanabilir en
   yüksek ücretli işlemi seçer; aynı göndericinin nonce sırası korunur.
4. **Blok** (`create_block_template` → `mine`): coinbase + seçilen işlemler,
   Merkle kökü, beklenen zorluk; nonce PoW sağlanana kadar aranır.
5. **Kabul** (`add_block` → `validate_block`): tüm blok kuralları; geçerse durum
   güncellenir, SQLite'a yazılır, onaylanan işlemler havuzdan çıkar.
6. **Reorg**: Daha fazla işe sahip bir dal gelirse ana zincir değişir, terk
   edilen bloklardaki işlemler hâlâ geçerliyse havuza döner.

## Durum ve depolama

- Hesap durumu (`State`): `bakiye[adres]`, `nonce[adres]`. Bellekte tutulur ve
  açılışta bloklardan yeniden hesaplanır; diske ayrıca yazılmaz. Bu, durum ile
  zincirin ayrışmasını imkânsız kılar.
- SQLite tabloları: `blocks(seq, hash, prev_hash, height, data)` yan dallar
  dahil tüm bloklar; `mempool(txid, data)` bekleyen işlemler.
- Yan dal blokları doğrulanırken dalın durumu genesis'ten yeniden oynatılır.
  Basit ve güvenli, ancak uzun zincirlerde maliyetli; ileride durum anlık
  görüntüleri eklenebilir.

## Komut satırı araçları

| Komut | Amaç |
|-------|------|
| `qsc-wallet create/info/sign` | Şifreli cüzdan dosyası yönetimi |
| `qsc-chain mine/send/balance/info/verify/audit` | SQLite zinciri üzerinde düğüm işlemleri |
| `qsc-attack` | Saldırı senaryoları ve olasılık tablosu |
| `qsc-web` | Web paneli |
| `qsc-bench` | Performans ölçümleri |
| `qsc-node` | P2P düğümü (isteğe bağlı madencilik ve web paneli) |

Tüm zincir komutları `--dev` ile düşük zorluklu geliştirme ağında çalışır.
