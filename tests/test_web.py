import pytest

flask = pytest.importorskip("flask")

from qsc.blockchain import Blockchain, SQLiteBlockStore  # noqa: E402
from qsc.consensus.params import DEV_PARAMS  # noqa: E402
from qsc.web import Node, create_app  # noqa: E402


@pytest.fixture
def client(clock):
    node = Node(Blockchain(DEV_PARAMS, clock=clock))
    app = create_app(node)
    app.testing = True
    c = app.test_client()
    c.clock = clock
    return c


def make(client, label):
    r = client.post("/api/wallets", json={"label": label})
    assert r.status_code == 201, r.json
    return r.json


def test_index_and_static(client):
    r = client.get("/")
    assert r.status_code == 200 and b"Quantum Shield Chain" in r.data
    assert "default-src 'self'" in r.headers["Content-Security-Policy"]
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/static/style.css").status_code == 200


def test_full_flow(client):
    ali = make(client, "ali")
    ayse = make(client, "ayse")
    client.clock.advance(1)
    r = client.post("/api/mine", json={"miner": "ali", "count": 2})
    assert r.status_code == 200 and len(r.json["blocks"]) == 2
    assert r.json["stats"]["hashes"] >= 2

    r = client.post("/api/transactions", json={
        "from": "ali", "to": ayse["address"], "amount": "12.5", "fee": "0.001", "memo": "kira"})
    assert r.status_code == 201
    txid = r.json["txid"]
    assert client.get("/api/mempool").json[0]["txid"] == txid
    assert client.get(f"/api/tx/{txid}").json["status"] == "pending"

    client.clock.advance(1)
    client.post("/api/mine", json={"miner": "ayse"})
    wallets = {w["label"]: w for w in client.get("/api/wallets").json}
    assert wallets["ayse"]["balance"] == "62.501"
    assert wallets["ali"]["balance"] == "87.499"
    assert client.get(f"/api/tx/{txid}").json["status"] == "confirmed"

    status = client.get("/api/status").json
    assert status["height"] == 3 and status["network"] == "qsc-dev"
    assert status["total_supply"] == "150"

    blocks = client.get("/api/blocks").json
    assert [b["height"] for b in blocks] == [3, 2, 1, 0]
    detail = client.get(f"/api/blocks/{blocks[0]['hash']}").json
    assert detail["main_chain"] and len(detail["txs"]) == 2
    assert detail["txs"][1]["algorithm"] == "ML-DSA-65"
    assert client.get("/api/blocks/1").json["height"] == 1

    assert client.get(f"/api/address/{ali['address']}").json["balance"] == "87.499"
    assert client.get("/api/audit").json["ok"]


@pytest.mark.parametrize("payload,msg", [
    ({"from": "yok", "to": "x", "amount": "1"}, "bulunamadı"),
    ({"from": "ali", "to": "QSC00", "amount": "1"}, "adres"),
    ({"from": "ali", "to": None, "amount": "1.0000001"}, "ondalık"),
    ({"from": "ali", "to": None, "amount": "-1"}, "negatif"),
    ({"from": "ali", "to": None, "amount": "abc"}, "Geçersiz"),
    ({"from": "ali", "to": None, "amount": "1000"}, "bakiye"),
])
def test_send_errors(client, payload, msg):
    make(client, "ali")
    other = make(client, "veli")
    client.clock.advance(1)
    client.post("/api/mine", json={"miner": "ali"})
    if payload.get("to") is None:
        payload = {**payload, "to": other["address"]}
    r = client.post("/api/transactions", json=payload)
    assert r.status_code == 400
    assert msg.lower() in r.json["error"].lower()


def test_wallet_errors(client):
    make(client, "ali")
    assert client.post("/api/wallets", json={"label": "ali"}).status_code == 400
    assert client.post("/api/wallets", json={"label": ""}).status_code == 400
    assert client.post("/api/wallets", data="bozuk", content_type="application/json").status_code == 400


def test_mine_limits(client):
    make(client, "ali")
    assert client.post("/api/mine", json={"miner": "ali", "count": 50}).status_code == 400
    assert client.post("/api/mine", json={"miner": "kimse"}).status_code == 400


def test_not_found(client):
    assert client.get("/api/blocks/999").status_code == 404
    assert client.get("/api/blocks/abcd").status_code == 404
    assert client.get("/api/tx/abcd").status_code == 404


def test_attacks_endpoint(client):
    r = client.post("/api/attacks", json={})
    assert r.status_code == 200
    assert all(x["as_expected"] for x in r.json) and len(r.json) == 14


def test_persistent_node(tmp_path, clock):
    db = tmp_path / "w.db"
    with SQLiteBlockStore(db) as store:
        node = Node(Blockchain(DEV_PARAMS, store=store, clock=clock))
        node.create_wallet("ali")
        clock.advance(1)
        node.mine("ali", 3)
    with SQLiteBlockStore(db) as store:
        assert Blockchain(DEV_PARAMS, store=store, clock=clock).height == 3


def test_bench_quick(capsys):
    from qsc.bench import main

    assert main(["--quick"]) == 0
    out = capsys.readouterr().out
    assert "ML-DSA-65" in out and "ML-KEM-768" in out and "SHA3-256" in out
