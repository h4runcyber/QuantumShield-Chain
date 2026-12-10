"""P2P düğümü (asyncio).

Her bağlantı ``secure.handshake`` ile kurulan şifreli ve kimliği doğrulanmış
bir kanaldır. Düğüm:

* Bağlanınca durumunu (yükseklik, uç, toplam iş) gönderir. Karşı taraf daha
  fazla işe sahipse blok konumlayıcı (locator) ile eksik blokları ister.
* Yeni blok ve işlemleri doğrular, geçerliyse diğer eşlere yayar (gossip).
  Ebeveyni bilinmeyen blok gelirse senkronizasyon başlatır.
* Geçersiz veri gönderen eşe ceza puanı verir; 100 puanda bağlantıyı keser
  ve eşi oturum boyunca yasaklar.
* Eş adreslerini paylaşır ve hedef eş sayısına kadar yeni eşlere bağlanır.

Zincir nesnesi iş parçacığı güvenli değildir; tüm erişimler ``chain_lock``
ile yapılır. Böylece web paneli aynı zinciri başka bir iş parçacığından
kullanabilir.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import threading
import time
from dataclasses import dataclass, field

from ..blockchain import Block, BlockError, Blockchain
from ..consensus import mine
from ..transactions import Transaction, TransactionError
from ..wallet import Wallet
from . import protocol as P
from .protocol import ProtocolError
from .secure import SecureChannel, handshake

log = logging.getLogger("qsc.network")

BAN_THRESHOLD = 100
PENALTY_INVALID_BLOCK = 100
PENALTY_INVALID_TX = 20
PENALTY_BAD_MESSAGE = 50
SEEN_TX_LIMIT = 50_000


@dataclass
class Peer:
    channel: SecureChannel
    host: str
    inbound: bool
    score: int = 0
    connected_at: float = field(default_factory=time.time)
    remote_height: int = 0
    task: asyncio.Task | None = None

    @property
    def node_id(self) -> str:
        return self.channel.peer.node_id

    @property
    def listen_addr(self) -> str | None:
        port = self.channel.peer.listen_port
        return f"{self.host}:{port}" if port else None

    def info(self) -> dict:
        return {
            "node_id": self.node_id,
            "address": self.listen_addr or self.host,
            "direction": "gelen" if self.inbound else "giden",
            "height": self.remote_height,
            "score": self.score,
            "connected_for": round(time.time() - self.connected_at),
        }


class P2PNode:
    def __init__(
        self,
        chain: Blockchain,
        identity: Wallet | None = None,
        host: str = "127.0.0.1",
        port: int = 0,
        target_peers: int = 8,
        max_peers: int = 32,
        chain_lock: threading.RLock | None = None,
    ):
        self.chain = chain
        self.identity = identity or Wallet.create(label="node")
        self.host = host
        self.port = port
        self.target_peers = target_peers
        self.max_peers = max_peers
        self.chain_lock = chain_lock or threading.RLock()
        self.peers: dict[str, Peer] = {}
        self.known_addrs: set[str] = set()
        self.banned: set[str] = set()
        self.seen_txs: set[str] = set()
        self._server: asyncio.base_events.Server | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._syncing: set[str] = set()
        self._connecting: set[str] = set()

    # ---- yaşam döngüsü ----------------------------------------------------
    @property
    def node_id(self) -> str:
        return self.identity.address

    async def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._server = await asyncio.start_server(self._on_inbound, self.host, self.port)
        self.port = self._server.sockets[0].getsockname()[1]
        log.info("Düğüm %s dinlemede: %s:%s", self.node_id[:12], self.host, self.port)

    async def stop(self) -> None:
        if self._server:
            self._server.close()
        for peer in list(self.peers.values()):
            await self._disconnect(peer, "kapanış")
        if self._server:
            if hasattr(self._server, "close_clients"):  # Python 3.13+
                self._server.close_clients()
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self._server.wait_closed(), 2)

    def _genesis(self) -> str:
        return self.chain.genesis.hash

    # ---- bağlantılar ------------------------------------------------------
    async def connect(self, host: str, port: int) -> Peer | None:
        addr = f"{host}:{port}"
        if addr in self._connecting or len(self.peers) >= self.max_peers:
            return None
        self._connecting.add(addr)
        try:
            reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), 5)
            try:
                channel = await handshake(
                    reader, writer, self.identity, self.chain.params.name, self._genesis(),
                    initiator=True, listen_port=self.port,
                )
            except (ProtocolError, asyncio.IncompleteReadError, asyncio.TimeoutError, ConnectionError) as exc:
                writer.close()
                log.info("El sıkışma başarısız %s: %s", addr, exc)
                return None
            self.known_addrs.add(addr)
            return await self._register(channel, host, inbound=False)
        except (OSError, asyncio.TimeoutError) as exc:
            log.info("Bağlanılamadı %s: %s", addr, exc)
            return None
        finally:
            self._connecting.discard(addr)

    async def _on_inbound(self, reader, writer) -> None:
        host = writer.get_extra_info("peername")[0]
        if host in self.banned or len(self.peers) >= self.max_peers:
            writer.close()
            return
        try:
            channel = await handshake(
                reader, writer, self.identity, self.chain.params.name, self._genesis(),
                initiator=False, listen_port=self.port,
            )
        except (ProtocolError, asyncio.IncompleteReadError, asyncio.TimeoutError, ConnectionError) as exc:
            log.info("Gelen el sıkışma reddedildi (%s): %s", host, exc)
            writer.close()
            return
        await self._register(channel, host, inbound=True)

    async def _register(self, channel: SecureChannel, host: str, inbound: bool) -> Peer | None:
        nid = channel.peer.node_id
        if nid in self.banned or nid in self.peers:
            channel.close()
            return None
        peer = Peer(channel, host, inbound)
        self.peers[nid] = peer
        if peer.listen_addr:
            self.known_addrs.add(peer.listen_addr)
        peer.task = asyncio.create_task(self._peer_loop(peer))
        await self._send(peer, self._status())
        await self._send(peer, {"type": P.GET_PEERS})
        log.info("Eş bağlandı: %s (%s)", nid[:12], "gelen" if inbound else "giden")
        return peer

    async def _disconnect(self, peer: Peer, reason: str) -> None:
        if self.peers.get(peer.node_id) is peer:
            del self.peers[peer.node_id]
        peer.channel.close()
        if peer.task and peer.task is not asyncio.current_task():
            peer.task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await peer.task
        log.info("Eş ayrıldı: %s (%s)", peer.node_id[:12], reason)

    async def _peer_loop(self, peer: Peer) -> None:
        try:
            while True:
                msg = await peer.channel.recv()
                await self._handle(peer, msg)
        except (asyncio.IncompleteReadError, ConnectionError):
            await self._disconnect(peer, "bağlantı kapandı")
        except ProtocolError as exc:
            await self._penalize(peer, BAN_THRESHOLD, f"protokol hatası: {exc}")
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # beklenmeyen hata: eşi düşür, düğümü çökertme
            log.exception("Eş döngüsünde hata")
            await self._disconnect(peer, f"iç hata: {exc}")

    async def _send(self, peer: Peer, msg: dict) -> None:
        try:
            await peer.channel.send(msg)
        except (ConnectionError, ProtocolError, RuntimeError):
            await self._disconnect(peer, "gönderim hatası")

    async def _broadcast(self, msg: dict, exclude: Peer | None = None) -> None:
        await asyncio.gather(*(self._send(p, msg) for p in list(self.peers.values()) if p is not exclude))

    async def _penalize(self, peer: Peer, points: int, reason: str) -> None:
        peer.score += points
        log.warning("Eş %s cezalandırıldı (+%d → %d): %s", peer.node_id[:12], points, peer.score, reason)
        if peer.score >= BAN_THRESHOLD:
            self.banned.add(peer.node_id)
            if peer.host not in ("127.0.0.1", "::1"):  # yerel testlerde tüm düğümler aynı IP'de
                self.banned.add(peer.host)
            await self._disconnect(peer, f"yasaklandı: {reason}")

    # ---- zincir yardımcıları ----------------------------------------------
    def _status(self) -> dict:
        with self.chain_lock:
            tip = self.chain.tip
            return {
                "type": P.STATUS,
                "height": tip.height,
                "tip": tip.hash,
                "work": str(self.chain.total_work[tip.hash]),
            }

    def _locator(self) -> list[str]:
        """Ana zincirden seyrek özet listesi: uç, uç-1, uç-2, uç-4, ... genesis."""
        with self.chain_lock:
            hashes, step, h = [], 1, self.chain.height
            while h > 0:
                hashes.append(self.chain.get_block(h).hash)
                if len(hashes) >= 10:
                    step *= 2
                h -= step
            hashes.append(self.chain.genesis.hash)
            return hashes

    async def _request_sync(self, peer: Peer) -> None:
        if peer.node_id in self._syncing:
            return
        self._syncing.add(peer.node_id)
        await self._send(peer, {"type": P.GET_BLOCKS, "locator": self._locator()})

    def _add_block(self, block: Block) -> str:
        with self.chain_lock:
            return self.chain.add_block(block)

    # ---- mesaj işleme -----------------------------------------------------
    async def _handle(self, peer: Peer, msg: dict) -> None:
        t = msg["type"]
        try:
            if t == P.STATUS:
                await self._on_status(peer, msg)
            elif t == P.GET_BLOCKS:
                await self._on_get_blocks(peer, msg)
            elif t == P.BLOCKS:
                await self._on_blocks(peer, msg)
            elif t == P.NEW_BLOCK:
                await self._on_new_block(peer, msg)
            elif t == P.NEW_TX:
                await self._on_new_tx(peer, msg)
            elif t == P.GET_PEERS:
                addrs = sorted(a for a in self.known_addrs if a != peer.listen_addr)[:100]
                await self._send(peer, {"type": P.PEERS, "peers": addrs})
            elif t == P.PEERS:
                await self._on_peers(msg)
            elif t == P.PING:
                await self._send(peer, {"type": P.PONG})
            elif t == P.PONG:
                pass
            else:
                await self._penalize(peer, 10, f"bilinmeyen mesaj: {t}")
        except (KeyError, TypeError, ValueError) as exc:
            await self._penalize(peer, PENALTY_BAD_MESSAGE, f"bozuk {t} mesajı: {exc}")

    async def _on_status(self, peer: Peer, msg: dict) -> None:
        peer.remote_height = int(msg["height"])
        their_work = int(msg["work"])
        with self.chain_lock:
            our_work = self.chain.total_work[self.chain.tip.hash]
            known = msg["tip"] in self.chain.index
        if their_work > our_work and not known:
            await self._request_sync(peer)

    async def _on_get_blocks(self, peer: Peer, msg: dict) -> None:
        locator = msg["locator"]
        if not isinstance(locator, list) or len(locator) > 200:
            raise ValueError("geçersiz konumlayıcı")
        with self.chain_lock:
            start = 0
            for h in locator:
                if isinstance(h, str) and self.chain.is_main_chain(h):
                    start = self.chain.index[h].height + 1
                    break
            end = min(self.chain.height + 1, start + P.MAX_BLOCKS_PER_MESSAGE)
            blocks = [self.chain.get_block(i).to_dict() for i in range(start, end)]
            more = end <= self.chain.height
        await self._send(peer, {"type": P.BLOCKS, "blocks": blocks, "more": more})

    async def _on_blocks(self, peer: Peer, msg: dict) -> None:
        self._syncing.discard(peer.node_id)
        blocks = msg["blocks"]
        if not isinstance(blocks, list) or len(blocks) > P.MAX_BLOCKS_PER_MESSAGE:
            raise ValueError("geçersiz blok listesi")
        changed = False
        for data in blocks:
            block = Block.from_dict(data)
            with self.chain_lock:
                if block.hash in self.chain.index:
                    continue
            try:
                result = self._add_block(block)
                changed |= result in ("extended", "reorg")
            except BlockError as exc:
                await self._penalize(peer, PENALTY_INVALID_BLOCK, f"geçersiz blok: {exc}")
                return
        if msg.get("more"):
            await self._request_sync(peer)
        elif changed:
            await self._broadcast(self._status(), exclude=peer)

    async def _on_new_block(self, peer: Peer, msg: dict) -> None:
        block = Block.from_dict(msg["block"])
        peer.remote_height = max(peer.remote_height, block.height)
        with self.chain_lock:
            if block.hash in self.chain.index:
                return
            parent_known = block.header.prev_hash in self.chain.index
        if not parent_known:
            await self._request_sync(peer)
            return
        try:
            result = self._add_block(block)
        except BlockError as exc:
            await self._penalize(peer, PENALTY_INVALID_BLOCK, f"geçersiz blok: {exc}")
            return
        if result in ("extended", "reorg"):
            await self._broadcast({"type": P.NEW_BLOCK, "block": msg["block"]}, exclude=peer)

    async def _on_new_tx(self, peer: Peer, msg: dict) -> None:
        tx = Transaction.from_dict(msg["tx"])
        if tx.txid in self.seen_txs:
            return
        self._remember_tx(tx.txid)
        try:
            tx.validate_structure()
        except TransactionError as exc:
            await self._penalize(peer, PENALTY_INVALID_TX, f"geçersiz işlem: {exc}")
            return
        try:
            with self.chain_lock:
                self.chain.submit_transaction(tx)
        except TransactionError:
            return  # nonce yarışı, havuz dolu vb.: ceza yok, yayma yok
        await self._broadcast({"type": P.NEW_TX, "tx": msg["tx"]}, exclude=peer)

    async def _on_peers(self, msg: dict) -> None:
        addrs = msg["peers"]
        if not isinstance(addrs, list):
            raise ValueError("geçersiz eş listesi")
        own = f"{self.host}:{self.port}"
        connected = {p.listen_addr for p in self.peers.values()}
        for a in addrs[:100]:
            if not isinstance(a, str) or a.count(":") != 1:
                continue
            host, _, port = a.partition(":")
            if not port.isdigit() or a == own or host in self.banned:
                continue
            self.known_addrs.add(a)
            if a not in connected and len(self.peers) < self.target_peers:
                asyncio.create_task(self.connect(host, int(port)))

    def _remember_tx(self, txid: str) -> None:
        if len(self.seen_txs) > SEEN_TX_LIMIT:
            self.seen_txs.clear()
        self.seen_txs.add(txid)

    # ---- yerel işlemler ---------------------------------------------------
    async def submit_transaction(self, tx: Transaction) -> str:
        with self.chain_lock:
            txid = self.chain.submit_transaction(tx)
        self._remember_tx(txid)
        await self._broadcast({"type": P.NEW_TX, "tx": tx.to_dict()})
        return txid

    async def announce_block(self, block: Block) -> None:
        await self._broadcast({"type": P.NEW_BLOCK, "block": block.to_dict()})

    async def mine_block(self, miner_address: str) -> Block | None:
        """Bloğu ayrı bir iş parçacığında kazar, ekler ve yayar.

        Kazım sırasında başka bir blok gelirse şablon eskimiş olur; bu durumda
        ``None`` döner.
        """
        with self.chain_lock:
            template = self.chain.create_block_template(miner_address)
        block = await asyncio.to_thread(mine, template)
        if block is None:
            return None
        try:
            result = self._add_block(block)
        except BlockError:
            return None
        if result in ("extended", "reorg"):
            await self.announce_block(block)
        return block

    async def mine_forever(self, miner_address: str, pause: float = 0.0) -> None:
        while True:
            await self.mine_block(miner_address)
            await asyncio.sleep(pause)

    # ---- başka iş parçacıklarından çağrı (web paneli) ----------------------
    def call_soon(self, coro) -> None:
        if self._loop is not None:
            asyncio.run_coroutine_threadsafe(coro, self._loop)

    def info(self) -> dict:
        return {
            "node_id": self.node_id,
            "listen": f"{self.host}:{self.port}",
            "peers": [p.info() for p in self.peers.values()],
            "known_addresses": sorted(self.known_addrs),
            "banned": len(self.banned),
        }
