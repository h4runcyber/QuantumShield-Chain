"""Canlı ağa karşı saldırı senaryoları (``qsc-attack --network ...``).

``attacks.py`` saldırıları izole bir zincir üzerinde dener. Bu modül aynı
türden saldırıları çalışan düğümlere, gerçek ML-KEM + ML-DSA şifreli P2P
kanalları üzerinden yapar. Saldırgan:

* Kendi zincir kopyasını ilk hedeften (gözlemci düğüm) senkronize eder,
  ağdaki blok ve işlemleri bu bağlantı üzerinden izler.
* Gerektiğinde gerçek blok kazarak para kazanır, sonra bu parayı çift
  harcamaya çalışır.
* Kötü niyetli mesajları ayrı kanallardan diğer hedeflere gönderir ve
  düğümün bağlantıyı kesip kesmediğini, verinin ağa yayılıp yayılmadığını
  ölçer.

Yasaklanmaya yol açan saldırılar farklı düğümlere yöneltilir; çünkü düğümler
yerel olmayan adreslerden gelen saldırganın IP adresini de yasaklar. İlk hedef
hiç saldırıya uğramaz ve gözlemci olarak kalır. En az 5 hedef önerilir.

Senaryolar:

1. Başka ağdan bağlantı (yanlış chain_id/genesis ile el sıkışma)
2. Sahte imzalı işlem yayma
3. Ağda çift harcama yarışı (aynı nonce iki farklı düğüme)
4. Eski bloktan gizli kısa dal yayınlama (geçmişi yeniden yazma)
5. Sahte Proof of Work bloğu
6. Enflasyon bloğu (şişirilmiş coinbase)
7. Şifreli çerçeve tekrarı (replay)
8. Bilinmeyen mesaj seli
"""

from __future__ import annotations

import asyncio
import dataclasses
import time
from typing import Awaitable, Callable

from ..blockchain import Block, Blockchain, build_block
from ..blockchain.chain import make_genesis
from ..consensus import expected_difficulty, mine
from ..consensus.params import DEV_PARAMS, ChainParams
from ..consensus.rules import median_time_past
from ..crypto.kem import encapsulate
from ..network import protocol as P
from ..network.node import P2PNode
from ..network.probe import CONNECT_ERRORS, fetch_status, open_channel
from ..network.protocol import ProtocolError, decode, encode, read_frame, write_frame
from ..network.secure import SecureChannel, _hello
from ..transactions import COIN, create_coinbase, create_transaction
from ..wallet import Wallet
from .report import AttackResult

CATEGORY = "ağ"
Target = tuple[str, int]


class NetworkAttacker:
    def __init__(
        self,
        targets: list[Target],
        params: ChainParams = DEV_PARAMS,
        settle: float = 4.0,
        timeout: float = 120.0,
    ):
        if not targets:
            raise ValueError("En az bir hedef gerekli")
        self.targets = targets
        self.params = params
        self.settle = settle
        self.timeout = timeout
        self.wallet = Wallet.create(label="mallory")
        # Gözlemci: ilk hedefe bağlı gerçek bir düğüm (dinleme portu yok,
        # kendiliğinden başka eşlere bağlanmaz).
        self.node = P2PNode(Blockchain(params), target_peers=0)
        self.start_height = 0

    def target(self, i: int) -> Target:
        return self.targets[i % len(self.targets)]

    @staticmethod
    def name(t: Target) -> str:
        return f"{t[0]}:{t[1]}"

    # ---- yardımcılar ------------------------------------------------------
    async def _wait(self, cond: Callable[[], bool], timeout: float) -> bool:
        loop = asyncio.get_running_loop()
        end = loop.time() + timeout
        while not cond():
            if loop.time() > end:
                return False
            await asyncio.sleep(0.1)
        return True

    async def start(self) -> None:
        self.node._loop = asyncio.get_running_loop()
        self.node.port = None  # dinlemiyoruz; HELLO'da port bildirilmez
        peer = await self.node.connect(*self.targets[0])
        if peer is None:
            raise ConnectionError(f"Gözlemci {self.name(self.targets[0])} hedefine bağlanamadı")
        # Önce hedefin durumu gelsin, sonra en az o yüksekliğe kadar senkronize ol.
        await self._wait(lambda: peer.remote_height > 0, 10)
        goal = peer.remote_height
        if not await self._wait(lambda: self.node.chain.height >= goal, self.timeout):
            raise TimeoutError("Gözlemci zinciri senkronize edemedi")
        self.start_height = self.node.chain.height

    async def stop(self) -> None:
        await self.node.stop()

    async def open(self, target: Target, identity: Wallet | None = None) -> SecureChannel:
        return await open_channel(target, self.params, identity)

    async def dropped(self, channel: SecureChannel, timeout: float | None = None) -> bool:
        """Karşı taraf bağlantıyı ``timeout`` içinde kapattı mı?"""
        loop = asyncio.get_running_loop()
        end = loop.time() + (self.settle if timeout is None else timeout)
        try:
            while (remaining := end - loop.time()) > 0:
                await asyncio.wait_for(channel.recv(), remaining)
        except asyncio.TimeoutError:
            return False
        except (asyncio.IncompleteReadError, ConnectionError, ProtocolError):
            return True
        return False

    async def reconnect_note(self, target: Target) -> str:
        """Yasaktan sonra yeni bir kimlikle tekrar bağlanmayı dener."""
        try:
            ch = await self.open(target)
        except CONNECT_ERRORS:
            return "yeni kimlikle tekrar bağlanma da reddedildi (IP yasağı)"
        ch.close()
        return "düğüm kimliği yasaklandı (yerel adreste IP yasağı uygulanmaz)"

    def on_main_chain(self, block_hash: str) -> bool:
        with self.node.chain_lock:
            return block_hash in self.node.chain.index and self.node.chain.is_main_chain(block_hash)

    def find_tx(self, txid: str) -> int | None:
        """İşlemin ana zincirdeki blok yüksekliği (yoksa None)."""
        with self.node.chain_lock:
            chain = self.node.chain
            for h in range(chain.height, self.start_height - 1, -1):
                if any(tx.txid == txid for tx in chain.get_block(h).transactions):
                    return h
        return None

    def template(self) -> Block:
        with self.node.chain_lock:
            return self.node.chain.create_block_template(self.wallet.address)

    async def send_block(self, target: Target, block: Block) -> tuple[bool, bool]:
        """Bloğu hedefe gönderir; (bağlantı kesildi mi, blok ağa yayıldı mı)."""
        ch = await self.open(target)
        try:
            await ch.send({"type": P.NEW_BLOCK, "block": block.to_dict()})
            cut = await self.dropped(ch)
        finally:
            ch.close()
        with self.node.chain_lock:
            spread = block.hash in self.node.chain.index
        return cut, spread

    # ---- 1: el sıkışma ----------------------------------------------------
    async def wrong_network(self) -> AttackResult:
        name = "Başka ağdan bağlantı"
        target = self.target(0)
        other = ChainParams()  # ana ağ parametreleri
        reader, writer = await asyncio.wait_for(asyncio.open_connection(*target), 5)
        try:
            # Karşı tarafın HELLO'sunu kontrol etmeden el sıkışmayı sürdür:
            # reddetme kararını hedef düğüm vermeli.
            me = Wallet.create(label="intruder")
            await write_frame(writer, encode(_hello(me, other.name, make_genesis(other).hash, None)))
            theirs = decode(await asyncio.wait_for(read_frame(reader), 5))
            ct, _ = encapsulate(theirs["kem_alg"], bytes.fromhex(theirs["kem_pk"]))
            try:
                await write_frame(writer, encode({"type": P.KEX, "ct": ct.hex()}))
                msg = decode(await asyncio.wait_for(read_frame(reader), self.settle))
            except (asyncio.IncompleteReadError, ConnectionError):
                return AttackResult(name, CATEGORY, True,
                                    f"{self.name(target)} chain_id/genesis uyuşmazlığında bağlantıyı kesti")
            except asyncio.TimeoutError:
                return AttackResult(name, CATEGORY, True, "Düğüm el sıkışmayı sürdürmedi")
            return AttackResult(name, CATEGORY, False, f"Düğüm el sıkışmayı sürdürdü ({msg.get('type')})")
        finally:
            writer.close()

    # ---- 2: sahte imza ----------------------------------------------------
    async def forged_transaction(self) -> AttackResult:
        name = "Sahte imzalı işlem yayma"
        target = self.target(1)
        victim = Wallet.create(label="victim")
        tx = create_transaction(victim, self.wallet.address, 1 * COIN, 0, 0, chain_id=self.params.name)
        forged = dataclasses.replace(tx, amount=1_000 * COIN)
        ch = await self.open(target)
        try:
            await ch.send({"type": P.NEW_TX, "tx": forged.to_dict()})
            cut = await self.dropped(ch)
        finally:
            ch.close()
        relayed = forged.txid in self.node.seen_txs
        detail = (
            f"{self.name(target)} işlemi reddetti, gözlemciye yayılmadı; "
            + ("bağlantı kesildi" if cut else "gönderen ceza puanı aldı (20)")
        )
        if relayed:
            detail = "Sahte işlem ağa yayıldı"
        return AttackResult(name, CATEGORY, not relayed, detail)

    # ---- 3: çift harcama --------------------------------------------------
    async def earn_coins(self) -> int:
        """Ağa geçerli blok kazar ve 2 onay alana kadar bekler; bakiyeyi döndürür."""
        addr = self.wallet.address
        loop = asyncio.get_running_loop()
        end = loop.time() + self.timeout
        while loop.time() < end:
            block = await self.node.mine_block(addr)
            if block is None:
                continue
            await self._wait(lambda: self.node.chain.height >= block.height + 2, 30)
            if self.on_main_chain(block.hash):
                with self.node.chain_lock:
                    return self.node.chain.balance(addr)
        raise TimeoutError("Saldırgan ağda blok kazanamadı")

    async def network_double_spend(self) -> AttackResult:
        name = "Ağda çift harcama yarışı"
        balance = await self.earn_coins()
        merchant, accomplice = Wallet.create(label="merchant"), Wallet.create(label="accomplice")
        with self.node.chain_lock:
            nonce = self.node.chain.next_nonce(self.wallet.address)
        pay = create_transaction(self.wallet, merchant.address, balance, 0, nonce, chain_id=self.params.name)
        steal = create_transaction(self.wallet, accomplice.address, balance, 0, nonce, chain_id=self.params.name)
        ta, tb = self.target(1), self.target(-1)
        ca, cb = await asyncio.gather(self.open(ta), self.open(tb))
        try:
            await asyncio.gather(
                ca.send({"type": P.NEW_TX, "tx": pay.to_dict()}),
                cb.send({"type": P.NEW_TX, "tx": steal.to_dict()}),
            )

            def settled():
                found = [h for h in (self.find_tx(pay.txid), self.find_tx(steal.txid)) if h is not None]
                return bool(found) and self.node.chain.height >= max(found) + 3

            if not await self._wait(settled, self.timeout):
                return AttackResult(name, CATEGORY, False, "İşlemler zamanında kazılmadı")
        finally:
            ca.close()
            cb.close()
        a, b = self.find_tx(pay.txid), self.find_tx(steal.txid)
        if a is not None and b is not None:
            return AttackResult(name, CATEGORY, False, "Aynı para iki kez onaylandı")
        winner = "satıcıya ödeme" if a is not None else "saldırganın kendine ödemesi"
        return AttackResult(
            name, CATEGORY, True,
            f"Aynı nonce {self.name(ta)} ve {self.name(tb)} düğümlerine aynı anda gönderildi; "
            f"ağ yalnızca birini onayladı ({winner}, 3+ onay)",
        )

    # ---- 4: gizli kısa dal ------------------------------------------------
    async def stale_fork(self, depth: int = 6, length: int = 2) -> AttackResult:
        name = "Eski bloktan gizli dal (geçmişi yeniden yazma)"
        target = self.target(2)
        await self._wait(lambda: self.node.chain.height > depth, self.timeout)
        with self.node.chain_lock:
            parent = self.node.chain.get_block(self.node.chain.height - depth)
            branch = self.node.chain.branch(parent.hash)
        fork: list[Block] = []
        for _ in range(length):
            ts = max(int(time.time()), median_time_past(branch, self.params) + 1)
            cb = create_coinbase(self.wallet.address, self.params.block_reward, parent.height + 1,
                                 ts, self.params.name)
            blk = await asyncio.to_thread(mine, build_block(
                parent.height + 1, parent.hash, [cb], ts, expected_difficulty(branch, self.params)))
            fork.append(blk)
            branch = [*branch, blk]
            parent = blk
        ch = await self.open(target)
        try:
            for blk in fork:
                await ch.send({"type": P.NEW_BLOCK, "block": blk.to_dict()})
            await asyncio.sleep(self.settle)
            await ch.send({"type": P.PING})  # bağlantı hâlâ açık mı?
            cut = await self.dropped(ch, 1.0)
        finally:
            ch.close()
        status = await fetch_status(target, self.params)
        rewritten = status["tip"] in {b.hash for b in fork} or any(self.on_main_chain(b.hash) for b in fork)
        if rewritten:
            return AttackResult(name, CATEGORY, False, "Kısa dal ana zincirin yerini aldı")
        return AttackResult(
            name, CATEGORY, True,
            f"{depth} blok geriden {length} bloklu geçerli dal yayınlandı; {self.name(target)} "
            f"daha ağır zincirde kaldı (yükseklik {status['height']})"
            + ("" if not cut else ", bağlantı kesildi"),
        )

    # ---- 5-6: geçersiz bloklar --------------------------------------------
    async def fake_pow(self) -> AttackResult:
        name = "Sahte Proof of Work bloğu"
        target = self.target(1)
        blk = self.template()
        nonce = 0
        while mine(blk.with_nonce(nonce), max_tries=1) is not None:
            nonce += 1
        blk = blk.with_nonce(nonce)
        cut, spread = await self.send_block(target, blk)
        return await self._ban_result(name, target, cut and not spread, spread)

    async def inflation(self) -> AttackResult:
        name = "Enflasyon bloğu (şişirilmiş coinbase)"
        target = self.target(2)
        tmpl = self.template()
        cb = dataclasses.replace(tmpl.transactions[0], amount=1_000_000 * COIN)
        h = tmpl.header
        blk = await asyncio.to_thread(
            mine, build_block(h.height, h.prev_hash, [cb], h.timestamp, h.difficulty))
        cut, spread = await self.send_block(target, blk)
        return await self._ban_result(name, target, cut and not spread, spread)

    async def _ban_result(self, name: str, target: Target, blocked: bool, spread: bool) -> AttackResult:
        if spread:
            return AttackResult(name, CATEGORY, False, "Geçersiz blok ağa yayıldı")
        if not blocked:
            return AttackResult(name, CATEGORY, False, "Düğüm saldırganı cezalandırmadı")
        note = await self.reconnect_note(target)
        return AttackResult(name, CATEGORY, True,
                            f"{self.name(target)} bloğu reddetti, bağlantıyı kesti; {note}")

    # ---- 7-8: kanal ve protokol -------------------------------------------
    async def frame_replay(self) -> AttackResult:
        name = "Şifreli çerçeve tekrarı (replay)"
        target = self.target(3)
        ch = await self.open(target)
        try:
            frame = ch._send.encrypt(ch._nonce(ch._send_ctr), encode({"type": P.PING}), None)
            ch._send_ctr += 1
            await write_frame(ch.writer, frame)
            await write_frame(ch.writer, frame)  # aynı bayt dizisi ikinci kez
            cut = await self.dropped(ch)
        finally:
            ch.close()
        if not cut:
            return AttackResult(name, CATEGORY, False, "Tekrar edilen çerçeve kabul edildi")
        note = await self.reconnect_note(target)
        return AttackResult(name, CATEGORY, True,
                            f"{self.name(target)} AES-GCM sayaç denetimiyle tekrarı yakaladı; {note}")

    async def unknown_flood(self, count: int = 12) -> AttackResult:
        name = "Bilinmeyen mesaj seli"
        target = self.target(4)
        ch = await self.open(target)
        try:
            for i in range(count):
                await ch.send({"type": f"spam-{i}"})
            cut = await self.dropped(ch)
        except (ConnectionError, ProtocolError, RuntimeError):
            cut = True
        finally:
            ch.close()
        if not cut:
            return AttackResult(name, CATEGORY, False, "Düğüm sele rağmen bağlantıyı açık tuttu")
        note = await self.reconnect_note(target)
        return AttackResult(name, CATEGORY, True,
                            f"{self.name(target)} her mesaja 10 puan verdi, 100'de kesti; {note}")

    def scenarios(self) -> list[Callable[[], Awaitable[AttackResult]]]:
        # Yasaklanmaya yol açmayanlar önce; yasaklananlar ayrı düğümlere.
        return [
            self.wrong_network,
            self.forged_transaction,
            self.network_double_spend,
            self.stale_fork,
            self.fake_pow,
            self.inflation,
            self.frame_replay,
            self.unknown_flood,
        ]

    async def health(self) -> str:
        """Saldırılardan sonra ağ blok üretmeye devam ediyor mu?"""
        before = self.node.chain.height
        await self._wait(lambda: self.node.chain.height > before, 30)
        status = await fetch_status(self.targets[0], self.params)
        return (
            f"Gözlemci düğüm {self.name(self.targets[0])}: yükseklik {self.start_height} → "
            f"{status['height']}, saldırı süresince {status['height'] - self.start_height} blok"
        )


async def run_network_attacks(
    targets: list[Target],
    params: ChainParams = DEV_PARAMS,
    settle: float = 4.0,
    timeout: float = 120.0,
    log: Callable[[str], None] | None = None,
) -> tuple[list[AttackResult], str]:
    attacker = NetworkAttacker(targets, params, settle, timeout)
    await attacker.start()
    results: list[AttackResult] = []
    try:
        for scenario in attacker.scenarios():
            try:
                result = await scenario()
            except Exception as exc:  # senaryo hatası raporda görünsün
                result = AttackResult(scenario.__name__, CATEGORY, False,
                                      f"senaryo hatası: {type(exc).__name__}: {exc}")
            results.append(result)
            if log:
                log(f"  {'✓' if result.as_expected else '✗'} {result.name}")
        summary = await attacker.health()
    finally:
        await attacker.stop()
    return results, summary
