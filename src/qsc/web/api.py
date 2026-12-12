"""Salt okunur REST API (``/api/v1``): bloklar, işlemler, adresler, istatistikler.

Blok gezgini paneli ve dış araçlar için kararlı, sürümlü bir arayüzdür. Tüm
uç noktalar ``GET`` ile çalışır ve durum değiştirmez; bu yüzden başka
kökenlerden okunabilmeleri için CORS başlığı eklenir. Cüzdan, işlem gönderme
ve kazma gibi yazma işlemleri yerel panele özgü ``/api`` altında kalır.

Ayrıntılar: docs/API.md
"""

from __future__ import annotations

from flask import Blueprint, jsonify, request

from ..blockchain import Block
from ..transactions import Transaction
from ..wallet.address import is_valid_address
from .node import Node, block_summary, fmt, tx_view

API_VERSION = "1"
MAX_LIMIT = 100


def _limit(default: int = 20) -> int:
    return min(max(request.args.get("limit", default, type=int), 1), MAX_LIMIT)


def _offset() -> int:
    return max(request.args.get("offset", 0, type=int), 0)


def not_found(what: str):
    return jsonify(error=f"{what} bulunamadı"), 404


def create_api(node: Node) -> Blueprint:
    api = Blueprint("api_v1", __name__, url_prefix="/api/v1")
    ex = node.explorer

    @api.after_request
    def cors(resp):
        resp.headers["Access-Control-Allow-Origin"] = "*"
        resp.headers["Cache-Control"] = "no-store"
        return resp

    def confirmed(tx: Transaction, b: Block) -> dict:
        c = node.chain
        return {
            **tx_view(tx),
            "status": "confirmed",
            "block_height": b.height,
            "block_hash": b.hash,
            "block_time": b.header.timestamp,
            "confirmations": c.height - b.height + 1,
        }

    def pending(tx: Transaction) -> dict:
        return {**tx_view(tx), "status": "pending", "block_height": None,
                "block_hash": None, "confirmations": 0}

    def resolve_block(ref: str) -> Block | None:
        c = node.chain
        if ref == "latest":
            return c.tip
        if ref.isdigit():
            h = int(ref)
            return c.get_block(h) if h <= c.height else None
        return c.find_block(ref.lower())

    def block_detail(b: Block) -> dict:
        c = node.chain
        main = c.is_main_chain(b.hash)
        nxt = c.blocks[b.height + 1].hash if main and b.height < c.height else None
        txs = b.transactions
        return {
            **block_summary(b),
            "prev_hash": b.header.prev_hash,
            "next_hash": nxt,
            "merkle_root": b.header.merkle_root,
            "main_chain": main,
            "confirmations": c.height - b.height + 1 if main else 0,
            "total_amount": fmt(sum(t.amount for t in txs if not t.is_coinbase)),
            "total_fees": fmt(sum(t.fee for t in txs)),
            "reward": fmt(txs[0].amount) if txs else "0",
        }

    # ---- genel ------------------------------------------------------------
    @api.get("")
    @api.get("/")
    def root():
        return jsonify({
            "name": "Quantum Shield Chain REST API",
            "version": API_VERSION,
            "network": node.chain.params.name,
            "endpoints": [
                "GET /api/v1/stats",
                "GET /api/v1/blocks?limit=&before=",
                "GET /api/v1/blocks/{height|hash|latest}",
                "GET /api/v1/blocks/{height|hash|latest}/transactions",
                "GET /api/v1/transactions?limit=&coinbase=",
                "GET /api/v1/transactions/{txid}",
                "GET /api/v1/mempool",
                "GET /api/v1/addresses?limit=",
                "GET /api/v1/addresses/{address}",
                "GET /api/v1/addresses/{address}/transactions?limit=&offset=",
                "GET /api/v1/search?q=",
            ],
        })

    @api.get("/stats")
    def stats():
        with node.lock:
            ex.sync()
            s = node.status()
            c = node.chain
            return jsonify({
                **{k: s[k] for k in (
                    "network", "height", "tip", "difficulty", "mempool", "known_blocks",
                    "total_supply", "block_reward", "avg_block_time", "target_block_time", "peers",
                )},
                "side_blocks": len(c.index) - len(c.blocks),
                "transactions": ex.tx_total,
                "total_fees": fmt(ex.fees_total),
                "addresses": sum(1 for v in c.state.balances.values() if v > 0),
                "seen_addresses": len(ex.addresses),
                "tip_time": c.tip.header.timestamp,
            })

    # ---- bloklar ----------------------------------------------------------
    @api.get("/blocks")
    def blocks():
        limit = _limit()
        with node.lock:
            c = node.chain
            before = request.args.get("before", type=int)
            top = c.height if before is None else min(before - 1, c.height)
            if top < 0:
                return jsonify({"items": [], "next_before": None})
            lo = max(top - limit + 1, 0)
            items = [block_summary(c.blocks[h]) for h in range(top, lo - 1, -1)]
            return jsonify({"items": items, "next_before": lo if lo > 0 else None})

    @api.get("/blocks/<ref>")
    def block(ref: str):
        with node.lock:
            b = resolve_block(ref)
            if b is None:
                return not_found("Blok")
            return jsonify(block_detail(b))

    @api.get("/blocks/<ref>/transactions")
    def block_txs(ref: str):
        with node.lock:
            b = resolve_block(ref)
            if b is None:
                return not_found("Blok")
            if node.chain.is_main_chain(b.hash):
                return jsonify([confirmed(t, b) for t in b.transactions])
            return jsonify([{**tx_view(t), "status": "orphaned", "block_hash": b.hash}
                            for t in b.transactions])

    # ---- işlemler ---------------------------------------------------------
    @api.get("/transactions")
    def transactions():
        limit = _limit()
        coinbase = request.args.get("coinbase", "false").lower() in ("1", "true", "yes")
        with node.lock:
            return jsonify([confirmed(t, b) for t, b in ex.recent_txs(limit, coinbase)])

    @api.get("/transactions/<txid>")
    def transaction(txid: str):
        txid = txid.lower()
        with node.lock:
            found = ex.find_tx(txid)
            if found is not None:
                return jsonify(confirmed(*found))
            tx = node.chain.mempool.get(txid)
            if tx is not None:
                return jsonify(pending(tx))
        return not_found("İşlem")

    @api.get("/mempool")
    def mempool():
        with node.lock:
            txs = sorted(node.chain.mempool.values(), key=lambda t: (-t.fee, t.timestamp))
            return jsonify([pending(t) for t in txs])

    # ---- adresler ---------------------------------------------------------
    @api.get("/addresses")
    def richlist():
        limit = _limit()
        with node.lock:
            supply = sum(node.chain.state.balances.values()) or 1
            return jsonify([
                {"rank": i + 1, "address": a, "balance": fmt(v),
                 "share": round(v / supply * 100, 4), "label": _label(a)}
                for i, (a, v) in enumerate(ex.richlist(limit))
            ])

    def _label(address: str) -> str | None:
        for w in node.wallets.values():
            if w.address == address:
                return w.label
        return None

    @api.get("/addresses/<address>")
    def address(address: str):
        if not is_valid_address(address):
            return jsonify(error="Geçersiz adres"), 400
        with node.lock:
            ex.sync()
            c = node.chain
            s = ex.addresses.get(address)
            pend = [t for t in c.mempool.values() if address in (t.sender, t.recipient)]
            return jsonify({
                "address": address,
                "label": _label(address),
                "balance": fmt(c.balance(address)),
                "nonce": c.state.nonce(address),
                "next_nonce": c.next_nonce(address),
                "tx_count": s.tx_count if s else 0,
                "received": fmt(s.received if s else 0),
                "sent": fmt(s.sent if s else 0),
                "fees_paid": fmt(s.fees_paid if s else 0),
                "mined": fmt(s.mined if s else 0),
                "blocks_mined": s.blocks_mined if s else 0,
                "first_seen_height": s.first_height if s else None,
                "last_seen_height": s.last_height if s else None,
                "pending": len(pend),
            })

    @api.get("/addresses/<address>/transactions")
    def address_txs(address: str):
        if not is_valid_address(address):
            return jsonify(error="Geçersiz adres"), 400
        limit, offset = _limit(), _offset()
        with node.lock:
            c = node.chain
            items = []
            if offset == 0:
                items = [pending(t) for t in c.mempool.values() if address in (t.sender, t.recipient)]
            items += [confirmed(t, b) for t, b in ex.address_txs(address, offset, limit)]
            for it in items:
                it["direction"] = (
                    "mined" if it["coinbase"] else "out" if it["sender"] == address else "in"
                )
            s = ex.addresses.get(address)
            total = s.tx_count if s else 0
            nxt = offset + limit if offset + limit < total else None
            return jsonify({"items": items, "total": total, "next_offset": nxt})

    # ---- arama ------------------------------------------------------------
    @api.get("/search")
    def search():
        q = request.args.get("q", "")
        if len(q) > 200:
            return jsonify(error="Sorgu çok uzun"), 400
        with node.lock:
            r = ex.search(q)
        if r is None:
            return jsonify(error="Sonuç bulunamadı", query=q), 404
        return jsonify(r)

    return api
