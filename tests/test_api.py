"""REST API (/api/v1) ve blok gezgini indeksi testleri."""

import pytest

flask = pytest.importorskip("flask")

from qsc.blockchain import Blockchain  # noqa: E402
from qsc.consensus.params import DEV_PARAMS  # noqa: E402
from qsc.web import Node, create_app  # noqa: E402


@pytest.fixture
def env(clock):
    node = Node(Blockchain(DEV_PARAMS, clock=clock))
    app = create_app(node)
    app.testing = True
    c = app.test_client()
    ali = node.create_wallet("ali")
    ayse = node.create_wallet("ayse")
    clock.advance(1)
    node.mine("ali", 2)
    tx = node.send("ali", ayse.address, "12.5", "0.001", "kira")
    clock.advance(1)
    node.mine("ayse", 1)
    pend = node.send("ali", ayse.address, "1", "0.002")
    return c, node, ali, ayse, tx, pend


def test_root_and_cors(env):
    c, *_ = env
    r = c.get("/api/v1")
    assert r.status_code == 200 and r.json["version"] == "1"
    assert r.headers["Access-Control-Allow-Origin"] == "*"
    assert any("search" in e for e in r.json["endpoints"])


def test_stats(env):
    c, *_ = env
    s = c.get("/api/v1/stats").json
    assert s["height"] == 3 and s["network"] == "qsc-dev"
    assert s["transactions"] == 1 and s["total_fees"] == "0.001"
    assert s["mempool"] == 1 and s["total_supply"] == "150"
    assert s["addresses"] == 2 and s["side_blocks"] == 0


def test_blocks_pagination(env):
    c, *_ = env
    r = c.get("/api/v1/blocks?limit=2").json
    assert [b["height"] for b in r["items"]] == [3, 2] and r["next_before"] == 2
    r = c.get(f"/api/v1/blocks?limit=2&before={r['next_before']}").json
    assert [b["height"] for b in r["items"]] == [1, 0] and r["next_before"] is None
    assert c.get("/api/v1/blocks?before=0").json["items"] == []


def test_block_detail(env):
    c, node, *_ = env
    b = c.get("/api/v1/blocks/latest").json
    assert b["height"] == 3 and b["confirmations"] == 1 and b["next_hash"] is None
    assert b["total_amount"] == "12.5" and b["total_fees"] == "0.001" and b["reward"] == "50.001"
    by_hash = c.get(f"/api/v1/blocks/{b['hash'].upper()}").json
    assert by_hash["hash"] == b["hash"]
    b1 = c.get("/api/v1/blocks/1").json
    assert b1["next_hash"] == node.chain.blocks[2].hash and b1["confirmations"] == 3
    txs = c.get("/api/v1/blocks/3/transactions").json
    assert len(txs) == 2 and txs[0]["coinbase"] and txs[1]["memo"] == "kira"
    assert c.get("/api/v1/blocks/99").status_code == 404
    assert c.get("/api/v1/blocks/zz").status_code == 404


def test_transactions(env):
    c, _, ali, ayse, tx, pend = env
    t = c.get(f"/api/v1/transactions/{tx.txid}").json
    assert t["status"] == "confirmed" and t["block_height"] == 3 and t["confirmations"] == 1
    assert t["sender"] == ali.address and t["recipient"] == ayse.address
    assert t["algorithm"] == "ML-DSA-65"
    p = c.get(f"/api/v1/transactions/{pend.txid}").json
    assert p["status"] == "pending" and p["confirmations"] == 0
    assert c.get("/api/v1/transactions/" + "0" * 64).status_code == 404

    recent = c.get("/api/v1/transactions").json
    assert [x["txid"] for x in recent] == [tx.txid]
    with_cb = c.get("/api/v1/transactions?coinbase=true&limit=3").json
    assert len(with_cb) == 3 and with_cb[1]["coinbase"] and with_cb[2]["coinbase"]
    assert [x["txid"] for x in c.get("/api/v1/mempool").json] == [pend.txid]


def test_address(env):
    c, _, ali, ayse, tx, pend = env
    a = c.get(f"/api/v1/addresses/{ali.address}").json
    assert a["label"] == "ali" and a["balance"] == "87.499"
    assert a["mined"] == "100" and a["blocks_mined"] == 2 and a["sent"] == "12.5"
    assert a["fees_paid"] == "0.001" and a["tx_count"] == 3 and a["pending"] == 1
    assert a["nonce"] == 1 and a["next_nonce"] == 2
    b = c.get(f"/api/v1/addresses/{ayse.address}").json
    assert b["received"] == "12.5" and b["mined"] == "50.001" and b["balance"] == "62.501"

    h = c.get(f"/api/v1/addresses/{ali.address}/transactions").json
    assert h["total"] == 3 and h["next_offset"] is None
    assert [x["direction"] for x in h["items"]] == ["out", "out", "mined", "mined"]
    assert h["items"][0]["status"] == "pending"
    page = c.get(f"/api/v1/addresses/{ali.address}/transactions?limit=1&offset=1").json
    assert len(page["items"]) == 1 and page["items"][0]["direction"] == "mined"
    assert page["next_offset"] == 2

    assert c.get("/api/v1/addresses/QSC00").status_code == 400
    assert c.get("/api/v1/addresses/QSC00/transactions").status_code == 400
    rich = c.get("/api/v1/addresses").json
    assert [r["label"] for r in rich] == ["ali", "ayse"] and rich[0]["rank"] == 1


def test_unknown_address_is_empty(env, wallet):
    c, *_ = env
    a = c.get(f"/api/v1/addresses/{wallet.address}").json
    assert a["balance"] == "0" and a["tx_count"] == 0 and a["first_seen_height"] is None
    assert c.get(f"/api/v1/addresses/{wallet.address}/transactions").json["items"] == []


def test_search(env):
    c, node, ali, _, tx, pend = env
    s = lambda q: c.get("/api/v1/search", query_string={"q": q})  # noqa: E731
    assert s("2").json == {"type": "block", "id": node.chain.blocks[2].hash, "height": 2}
    assert s("99").status_code == 404
    tip = node.chain.tip.hash
    assert s(tip).json["type"] == "block"
    assert s(tip[:12]).json == {"type": "block", "id": tip, "height": 3}
    assert s(tx.txid).json == {"type": "transaction", "id": tx.txid}
    assert s(tx.txid[:10].upper()).json["id"] == tx.txid
    assert s(pend.txid).json["type"] == "transaction"
    assert s(ali.address).json == {"type": "address", "id": ali.address}
    assert s("qsc" + ali.address[3:]).json["id"] == ali.address
    assert s(tip[:4]).status_code == 404  # çok kısa önek
    assert s("merhaba").status_code == 404
    assert s("").status_code == 404
    assert s("a" * 300).status_code == 400


def test_index_follows_reorg(clock, alice, bob):
    """Yan dal ağır basınca indeks terk edilen blokların işlemlerini unutur."""
    chain = Blockchain(DEV_PARAMS, clock=clock)
    node = Node(chain)
    ex = node.explorer
    clock.advance(1)
    chain.mine_block(alice.address)
    fork_parent = chain.tip
    clock.advance(1)
    a2 = chain.mine_block(alice.address)
    ex.sync()
    assert a2.transactions[0].txid in ex.tx_loc

    # Aynı ebeveynden daha uzun bir dal (bob) kur ve ekle
    side = Blockchain(DEV_PARAMS, clock=clock)
    side.add_block(fork_parent)
    for _ in range(2):
        clock.advance(1)
        side.mine_block(bob.address)
    for b in side.blocks[2:]:
        chain.add_block(b)
    assert chain.tip.hash == side.tip.hash

    ex.sync()
    assert a2.transactions[0].txid not in ex.tx_loc
    assert ex.addresses[bob.address].blocks_mined == 2
    assert ex.addresses[alice.address].blocks_mined == 1
    assert ex.find_tx(side.tip.transactions[0].txid)[1].hash == side.tip.hash


def test_explorer_page_assets(env):
    c, *_ = env
    html = c.get("/").data.decode()
    assert 'id="search"' in html and 'id="explorer"' in html
    js = c.get("/static/app.js").data.decode()
    assert "/api/v1/search" in js and ".innerHTML" not in js
