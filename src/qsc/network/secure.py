"""Kuantum dayanıklı, karşılıklı kimlik doğrulamalı güvenli kanal.

Her düğümün bir kimliği vardır: ML-DSA imza anahtarı + ML-KEM anahtarı
(``Wallet`` yapısı yeniden kullanılır). Düğüm kimliği = imza anahtarından
türetilen adres.

El sıkışma (A bağlanan, B dinleyen)::

    A → B  HELLO_A  {version, chain_id, genesis, sig_alg, sig_pk, kem_alg, kem_pk, nonce, port}
    B → A  HELLO_B  {aynı alanlar}
    A → B  KEX_A    {ct_A = ML-KEM.Encaps(kem_pk_B)}
    B → A  KEX_B    {ct_B = ML-KEM.Encaps(kem_pk_A)}
    transcript = SHA3-256(HELLO_A || HELLO_B || ct_A || ct_B)
    A → B  AUTH_A   {sig = ML-DSA.Sign(sk_A, "A" || transcript, ctx="QSC-v1/p2p")}
    B → A  AUTH_B   {sig = ML-DSA.Sign(sk_B, "B" || transcript, ctx="QSC-v1/p2p")}

Oturum anahtarları::

    ikm   = ss_A || ss_B          (ss_A: ct_A'nın sırrı, B açar; ss_B: ct_B'nin sırrı, A açar)
    k_AB, k_BA = HKDF-SHA3-256(ikm, salt = transcript, info = "QSC-v1 p2p keys")

* Gizlilik: Saldırgan oturum anahtarını bulmak için her iki ML-KEM sırrını da
  çözmelidir; biri bile kuantum sonrası güvenliği korur.
* Kimlik doğrulama: Her taraf, tüm el sıkışmayı kapsayan transkripti imzalar;
  aradaki adam (MITM) kendi KEM anahtarını koyarsa transkript değişir ve imza
  tutmaz. Rol öneki ("A"/"B") yansıtma saldırısını önler.
* Bütünlük ve tekrar koruması: Her yön için ayrı anahtar ve 64 bitlik sayaçtan
  türetilen nonce; tekrar edilen, sırası değişen veya değiştirilen çerçeve
  AES-GCM etiket kontrolünde reddedilir.
"""

from __future__ import annotations

import asyncio
import os
import struct
from dataclasses import dataclass

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from ..crypto import SUPPORTED_KEM_ALGS, SUPPORTED_SIG_ALGS, decapsulate, encapsulate, sha3_256, verify
from ..crypto.errors import CryptoError
from ..wallet import Wallet, derive_address
from .protocol import AUTH, HELLO, KEX, PROTOCOL_VERSION, ProtocolError, decode, encode, read_frame, write_frame

P2P_CONTEXT = b"QSC-v1/p2p"
HANDSHAKE_TIMEOUT = 10.0


@dataclass
class PeerIdentity:
    node_id: str
    sig_alg: str
    sig_pk: bytes
    listen_port: int | None


class SecureChannel:
    def __init__(self, reader, writer, send_key: bytes, recv_key: bytes, peer: PeerIdentity):
        self.reader = reader
        self.writer = writer
        self._send = AESGCM(send_key)
        self._recv = AESGCM(recv_key)
        self._send_ctr = 0
        self._recv_ctr = 0
        self.peer = peer
        self._lock = asyncio.Lock()

    @staticmethod
    def _nonce(counter: int) -> bytes:
        return b"\x00" * 4 + struct.pack(">Q", counter)

    async def send(self, msg: dict) -> None:
        async with self._lock:
            ct = self._send.encrypt(self._nonce(self._send_ctr), encode(msg), None)
            self._send_ctr += 1
            await write_frame(self.writer, ct)

    async def recv(self) -> dict:
        data = await read_frame(self.reader)
        try:
            pt = self._recv.decrypt(self._nonce(self._recv_ctr), data, None)
        except InvalidTag as exc:
            raise ProtocolError("Şifreli çerçeve doğrulanamadı (değiştirilmiş veya tekrar)") from exc
        self._recv_ctr += 1
        return decode(pt)

    def close(self) -> None:
        if not self.writer.is_closing():
            self.writer.close()


def _hello(identity: Wallet, chain_id: str, genesis: str, port: int | None) -> dict:
    return {
        "type": HELLO,
        "version": PROTOCOL_VERSION,
        "chain_id": chain_id,
        "genesis": genesis,
        "sig_alg": identity.signing.algorithm,
        "sig_pk": identity.signing.public_key.hex(),
        "kem_alg": identity.encryption.algorithm,
        "kem_pk": identity.encryption.public_key.hex(),
        "nonce": os.urandom(16).hex(),
        "port": port,
    }


def _check_hello(h: dict, chain_id: str, genesis: str) -> tuple[bytes, bytes]:
    if h.get("type") != HELLO:
        raise ProtocolError("HELLO bekleniyordu")
    if h.get("version") != PROTOCOL_VERSION:
        raise ProtocolError("Protokol sürümü uyumsuz")
    if h.get("chain_id") != chain_id or h.get("genesis") != genesis:
        raise ProtocolError("Karşı düğüm başka bir zincirde")
    if h.get("sig_alg") not in SUPPORTED_SIG_ALGS or h.get("kem_alg") not in SUPPORTED_KEM_ALGS:
        raise ProtocolError("Desteklenmeyen algoritma")
    port = h.get("port")
    if port is not None and (type(port) is not int or not 0 < port < 65536):
        raise ProtocolError("Geçersiz port")
    try:
        return bytes.fromhex(h["sig_pk"]), bytes.fromhex(h["kem_pk"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ProtocolError("Bozuk anahtar") from exc


async def handshake(
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
    identity: Wallet,
    chain_id: str,
    genesis: str,
    initiator: bool,
    listen_port: int | None = None,
) -> SecureChannel:
    async def run() -> SecureChannel:
        async def send(msg):
            await write_frame(writer, encode(msg))

        async def recv(expected):
            msg = decode(await read_frame(reader))
            if msg["type"] != expected:
                raise ProtocolError(f"{expected} bekleniyordu, {msg['type']} geldi")
            return msg

        mine = _hello(identity, chain_id, genesis, listen_port)
        if initiator:
            await send(mine)
            theirs = await recv(HELLO)
        else:
            theirs = await recv(HELLO)
            await send(mine)
        peer_sig_pk, peer_kem_pk = _check_hello(theirs, chain_id, genesis)
        if peer_sig_pk == identity.signing.public_key:
            raise ProtocolError("Kendine bağlantı")

        try:
            my_ct, my_ss = encapsulate(theirs["kem_alg"], peer_kem_pk)
        except CryptoError as exc:
            raise ProtocolError(f"KEM anahtarı geçersiz: {exc}") from exc
        if initiator:
            await send({"type": KEX, "ct": my_ct.hex()})
            their_ct = bytes.fromhex((await recv(KEX))["ct"])
        else:
            their_ct = bytes.fromhex((await recv(KEX))["ct"])
            await send({"type": KEX, "ct": my_ct.hex()})
        try:
            their_ss = decapsulate(identity.encryption.algorithm, identity.encryption.secret_key, their_ct)
        except CryptoError as exc:
            raise ProtocolError(f"KEM şifreli metni geçersiz: {exc}") from exc

        hello_a, hello_b = (mine, theirs) if initiator else (theirs, mine)
        ct_a, ct_b = (my_ct, their_ct) if initiator else (their_ct, my_ct)
        ss_a, ss_b = (my_ss, their_ss) if initiator else (their_ss, my_ss)
        transcript = sha3_256(encode(hello_a) + encode(hello_b) + ct_a + ct_b)

        my_role, their_role = (b"A", b"B") if initiator else (b"B", b"A")
        my_sig = identity.signing.sign(my_role + transcript, P2P_CONTEXT)
        if initiator:
            await send({"type": AUTH, "sig": my_sig.hex()})
            their_sig = bytes.fromhex((await recv(AUTH))["sig"])
        else:
            their_sig = bytes.fromhex((await recv(AUTH))["sig"])
            await send({"type": AUTH, "sig": my_sig.hex()})
        if not verify(theirs["sig_alg"], peer_sig_pk, their_role + transcript, their_sig, P2P_CONTEXT):
            raise ProtocolError("Karşı düğümün kimlik imzası geçersiz")

        okm = HKDF(algorithm=hashes.SHA3_256(), length=64, salt=transcript,
                   info=b"QSC-v1 p2p keys").derive(ss_a + ss_b)
        k_ab, k_ba = okm[:32], okm[32:]
        send_key, recv_key = (k_ab, k_ba) if initiator else (k_ba, k_ab)
        peer = PeerIdentity(
            node_id=derive_address(peer_sig_pk, theirs["sig_alg"]),
            sig_alg=theirs["sig_alg"],
            sig_pk=peer_sig_pk,
            listen_port=theirs.get("port"),
        )
        return SecureChannel(reader, writer, send_key, recv_key, peer)

    try:
        return await asyncio.wait_for(run(), HANDSHAKE_TIMEOUT)
    except (KeyError, TypeError, ValueError) as exc:
        raise ProtocolError(f"Bozuk el sıkışma mesajı: {exc}") from exc
