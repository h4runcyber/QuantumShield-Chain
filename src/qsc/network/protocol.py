"""Kablo protokolü: çerçeveleme ve mesaj türleri.

Her çerçeve ``uzunluk(4 bayt, big-endian) || yük`` biçimindedir. El sıkışma
mesajlarının yükü düz JSON'dur; el sıkışmadan sonra her yük AES-256-GCM ile
şifrelenmiş JSON'dur (bkz. ``secure.py``).

Mesajlar ``{"type": ..., ...}`` sözlükleridir.
"""

from __future__ import annotations

import asyncio
import json
import struct

PROTOCOL_VERSION = 1
MAX_FRAME = 8 * 1024 * 1024  # bir blok en fazla 6 MB; pay bırakıldı

# El sıkışma
HELLO = "hello"
KEX = "kex"
AUTH = "auth"

# Oturum
STATUS = "status"  # {height, tip, work}
GET_BLOCKS = "get_blocks"  # {locator: [hash...]}
BLOCKS = "blocks"  # {blocks: [...], more: bool}
NEW_BLOCK = "new_block"  # {block}
NEW_TX = "new_tx"  # {tx}
GET_PEERS = "get_peers"
PEERS = "peers"  # {peers: ["host:port", ...]}
PING = "ping"
PONG = "pong"

MAX_BLOCKS_PER_MESSAGE = 200


class ProtocolError(Exception):
    """Karşı taraf protokole uymadı; bağlantı kapatılmalı."""


async def read_frame(reader: asyncio.StreamReader) -> bytes:
    header = await reader.readexactly(4)
    (length,) = struct.unpack(">I", header)
    if length == 0 or length > MAX_FRAME:
        raise ProtocolError(f"Geçersiz çerçeve boyutu: {length}")
    return await reader.readexactly(length)


async def write_frame(writer: asyncio.StreamWriter, payload: bytes) -> None:
    if len(payload) > MAX_FRAME:
        raise ProtocolError("Çerçeve çok büyük")
    writer.write(struct.pack(">I", len(payload)) + payload)
    await writer.drain()


def encode(msg: dict) -> bytes:
    return json.dumps(msg, separators=(",", ":")).encode()


def decode(data: bytes) -> dict:
    try:
        msg = json.loads(data)
    except (ValueError, UnicodeDecodeError) as exc:
        raise ProtocolError("Bozuk JSON") from exc
    if not isinstance(msg, dict) or not isinstance(msg.get("type"), str):
        raise ProtocolError("Mesaj türü yok")
    return msg
