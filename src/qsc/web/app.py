"""Flask uygulaması: JSON API + tek sayfalık panel."""

from __future__ import annotations

from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory

from ..blockchain import BlockError
from ..transactions import TransactionError
from .api import create_api
from .node import Node, block_summary, block_view, fmt, tx_view

STATIC = Path(__file__).parent / "static"


def create_app(node: Node) -> Flask:
    app = Flask(__name__, static_folder=None)
    app.config["JSON_AS_ASCII"] = False
    app.json.ensure_ascii = False
    app.json.sort_keys = False

    def body() -> dict:
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            raise ValueError("JSON gövdesi bekleniyor")
        return data

    @app.errorhandler(ValueError)
    @app.errorhandler(TransactionError)
    @app.errorhandler(BlockError)
    def bad_request(exc):
        return jsonify(error=str(exc)), 400

    @app.after_request
    def security_headers(resp):
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; object-src 'none'"
        )
        return resp

    app.register_blueprint(create_api(node))

    @app.get("/")
    def index():
        return send_from_directory(STATIC, "index.html")

    @app.get("/static/<path:name>")
    def static_files(name):
        return send_from_directory(STATIC, name)

    @app.get("/api/status")
    def status():
        with node.lock:
            return jsonify(node.status())

    @app.get("/api/blocks")
    def blocks():
        limit = min(max(request.args.get("limit", 20, type=int), 1), 100)
        with node.lock:
            return jsonify([block_summary(b) for b in reversed(node.chain.blocks[-limit:])])

    @app.get("/api/blocks/<ref>")
    def block(ref: str):
        with node.lock:
            c = node.chain
            if ref.isdigit():
                h = int(ref)
                if h > c.height:
                    return jsonify(error="Blok bulunamadı"), 404
                b = c.get_block(h)
            else:
                b = c.find_block(ref)
                if b is None:
                    return jsonify(error="Blok bulunamadı"), 404
            return jsonify(block_view(b, c.is_main_chain(b.hash)))

    @app.get("/api/tx/<txid>")
    def tx(txid: str):
        with node.lock:
            if txid in node.chain.mempool:
                return jsonify({**tx_view(node.chain.mempool[txid]), "status": "pending"})
            found = node.explorer.find_tx(txid)
            if found is not None:
                t, b = found
                return jsonify({**tx_view(t), "status": "confirmed", "block": b.height})
        return jsonify(error="İşlem bulunamadı"), 404

    @app.get("/api/mempool")
    def mempool():
        with node.lock:
            return jsonify([tx_view(t) for t in node.chain.mempool.values()])

    @app.get("/api/address/<address>")
    def address(address: str):
        with node.lock:
            return jsonify({
                "address": address,
                "balance": fmt(node.chain.balance(address)),
                "nonce": node.chain.state.nonce(address),
            })

    @app.get("/api/network")
    def network():
        if node.p2p is None:
            return jsonify({"enabled": False, "peers": []})
        return jsonify({"enabled": True, **node.p2p.info()})

    @app.get("/api/wallets")
    def wallets():
        with node.lock:
            return jsonify([node.wallet_info(w) for w in node.wallets.values()])

    @app.post("/api/wallets")
    def create_wallet():
        w = node.create_wallet(str(body().get("label", "")))
        with node.lock:
            return jsonify(node.wallet_info(w)), 201

    @app.post("/api/transactions")
    def send():
        d = body()
        tx = node.send(
            str(d.get("from", "")),
            str(d.get("to", "")),
            d.get("amount", "0"),
            d.get("fee", "0"),
            str(d.get("memo", "")),
        )
        return jsonify(tx_view(tx)), 201

    @app.post("/api/mine")
    def mine():
        d = body()
        blocks = node.mine(str(d.get("miner", "")), int(d.get("count", 1)))
        return jsonify({"blocks": [block_summary(b) for b in blocks], "stats": node.last_mining})

    @app.get("/api/audit")
    def audit():
        from ..security import audit_chain

        with node.lock:
            r = audit_chain(node.chain)
        return jsonify({
            "ok": r.ok,
            "height": r.height,
            "transactions": r.transactions,
            "side_blocks": r.side_blocks,
            "problems": r.problems,
        })

    @app.post("/api/attacks")
    def attacks():
        from ..security import run_all_attacks

        results = run_all_attacks()  # her senaryo kendi izole zincirinde çalışır
        return jsonify([
            {
                "name": r.name,
                "category": r.category,
                "blocked": r.blocked,
                "expected_blocked": r.expected_blocked,
                "as_expected": r.as_expected,
                "detail": r.detail,
            }
            for r in results
        ])

    return app
