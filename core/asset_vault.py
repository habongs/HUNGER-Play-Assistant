"""Authenticated In-Memory Encrypted Asset Vault (`assets.pak`, `v3.1.0`).

Protects static JSON game datasets (`games/*/data/*.json`, `games/*/game_spec.json`) and
obfuscated Web UI assets (`web_ui/*`) in `--hardened` distribution builds so plaintext
source/data files do not sit in `_internal/` for trivial extraction or AI scraping.

Design properties:
  - Zero extra third-party runtime DLLs (uses Python's C-accelerated `hashlib.blake2b`,
    `hashlib.pbkdf2_hmac`, `hmac`, and `zlib`).
  - Encrypt-then-MAC (`PAKV1` header + 16B salt + 16B nonce + BLAKE2b-512 CTR stream +
    32B `HMAC-SHA256` verified via `hmac.compare_digest` prior to decompression).
  - Decrypted once into RAM on first access (~1-3 ms total for ~250 KB); 0.0 ms overhead
    during real-time vision / overlay loops.
  - Per-build ephemeral 256-bit key injection: `build_tools/harden_build.py` replaces
    `_BUILD_KEY_WORDS` in the staged copy before compiling `asset_vault` to native `.pyd`
    machine code, so every hardened release binary carries a unique non-public key.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
from pathlib import Path
import struct
from typing import Any
import zlib

from core.paths import resolve_resource

VAULT_MAGIC = b"PAKV1\x00\x01\x00"
VAULT_FILENAME = "assets.vault"

# Replaced with per-build random 32-byte material in staged hardened builds before Cython `.pyd` compilation.
_BUILD_KEY_WORDS: tuple[int, ...] = (
    0x73, 0xA9, 0x4E, 0x1D, 0xC2, 0x88, 0x5B, 0xF0,
    0x39, 0x64, 0xD7, 0x2A, 0x91, 0xE3, 0x0C, 0x7F,
    0xB5, 0x42, 0x6E, 0x9C, 0x18, 0xFA, 0x53, 0x87,
    0x2E, 0xD1, 0x76, 0xA4, 0x09, 0xCB, 0x61, 0xE8,
)

_VAULT_CACHE: dict[str, bytes] | None = None
_VAULT_LOADED_PATH: str | None = None


def _normalize_key(rel_path: str) -> str:
    clean = str(rel_path or "").replace("\\", "/").strip("/")
    parts = [p for p in clean.split("/") if p and p != "."]
    if any(p == ".." for p in parts):
        raise ValueError(f"Invalid vault asset path: {rel_path!r}")
    return "/".join(parts)


def _default_master_key() -> bytes:
    # Derive 32-byte key from split word table via non-trivial mixing (avoids plain ASCII literals in binary).
    mixed = bytearray(32)
    for idx, w in enumerate(_BUILD_KEY_WORDS[:32]):
        mixed[idx] = ((int(w) ^ ((idx * 0x5D + 0x37) & 0xFF)) & 0xFF)
    return hashlib.sha256(bytes(mixed)).digest()


def _derive_enc_and_mac_keys(master_key: bytes, salt: bytes) -> tuple[bytes, bytes]:
    dk = hashlib.pbkdf2_hmac("sha256", master_key, salt, 12_000, dklen=64)
    return dk[:32], dk[32:64]


def _xor_blake2b_keystream(data: bytes, enc_key: bytes, nonce: bytes) -> bytes:
    """Fast C-accelerated 64-byte block keystream XOR using stdlib `hashlib.blake2b`."""
    total = len(data)
    if total == 0:
        return b""
    blocks = (total + 63) // 64
    ks_chunks: list[bytes] = []
    pack_u64 = struct.Struct("<Q").pack
    for counter in range(blocks):
        blk = hashlib.blake2b(
            nonce + pack_u64(counter),
            key=enc_key,
            digest_size=64,
        ).digest()
        ks_chunks.append(blk)
    keystream = b"".join(ks_chunks)[:total]
    # Single arbitrary-precision C integer XOR is ~50x faster than Python byte loops!
    a_int = int.from_bytes(data, "little")
    b_int = int.from_bytes(keystream, "little")
    return (a_int ^ b_int).to_bytes(total, "little")


def pack_asset_vault(
    entries: dict[str, bytes],
    out_path: str | Path,
    *,
    build_key: bytes | None = None,
) -> dict[str, Any]:
    """Compress, encrypt, and MAC-authenticate an asset dictionary into ``assets.pak``."""
    normalized: dict[str, bytes] = {}
    total_raw = 0
    for k, raw in sorted(entries.items()):
        nk = _normalize_key(k)
        if not nk:
            continue
        b = bytes(raw)
        normalized[nk] = b
        total_raw += len(b)

    # Binary table encoding: uint32 count, then [uint16 key_len, key_utf8, uint32 data_len, data_bytes]...
    buf = bytearray()
    buf.extend(struct.pack("<I", len(normalized)))
    for nk, raw in normalized.items():
        kb = nk.encode("utf-8")
        if len(kb) > 65535:
            raise ValueError(f"Asset key too long: {nk}")
        buf.extend(struct.pack("<HI", len(kb), len(raw)))
        buf.extend(kb)
        buf.extend(raw)

    compressed = zlib.compress(bytes(buf), level=9)
    salt = os.urandom(16)
    nonce = os.urandom(16)
    master = build_key if build_key is not None else _default_master_key()
    enc_key, mac_key = _derive_enc_and_mac_keys(master, salt)
    ciphertext = _xor_blake2b_keystream(compressed, enc_key, nonce)

    header_and_body = bytearray()
    header_and_body.extend(VAULT_MAGIC)
    header_and_body.extend(salt)
    header_and_body.extend(nonce)
    header_and_body.extend(struct.pack("<I", len(ciphertext)))
    header_and_body.extend(ciphertext)
    tag = hmac.new(mac_key, bytes(header_and_body), hashlib.sha256).digest()
    final_blob = bytes(header_and_body) + tag

    dest = Path(out_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(final_blob)
    return {
        "vault_path": str(dest),
        "entry_count": len(normalized),
        "raw_bytes": total_raw,
        "vault_bytes": len(final_blob),
    }


def unpack_asset_vault_bytes(
    blob: bytes,
    *,
    build_key: bytes | None = None,
) -> dict[str, bytes]:
    """Authenticate and decrypt a ``PAKV1`` vault blob in memory."""
    min_size = 8 + 16 + 16 + 4 + 32
    if len(blob) < min_size or blob[:8] != VAULT_MAGIC:
        raise ValueError("유효하지 않은 리소스 볼트 헤더입니다.")

    salt = blob[8:24]
    nonce = blob[24:40]
    (ct_len,) = struct.unpack("<I", blob[40:44])
    if 44 + ct_len + 32 != len(blob):
        raise ValueError("손상된 리소스 볼트 크기입니다.")

    signed_part = blob[: 44 + ct_len]
    given_tag = blob[44 + ct_len :]
    master = build_key if build_key is not None else _default_master_key()
    enc_key, mac_key = _derive_enc_and_mac_keys(master, salt)
    expected_tag = hmac.new(mac_key, signed_part, hashlib.sha256).digest()
    if not hmac.compare_digest(given_tag, expected_tag):
        raise ValueError("리소스 볼트 무결성 검증(HMAC)에 실패했습니다.")

    ciphertext = blob[44 : 44 + ct_len]
    compressed = _xor_blake2b_keystream(ciphertext, enc_key, nonce)
    table = zlib.decompress(compressed)

    if len(table) < 4:
        raise ValueError("손상된 리소스 테이블입니다.")
    (count,) = struct.unpack("<I", table[:4])
    pos = 4
    out: dict[str, bytes] = {}
    for _ in range(count):
        if pos + 6 > len(table):
            raise ValueError("잘린 리소스 엔트리 헤더입니다.")
        k_len, d_len = struct.unpack("<HI", table[pos : pos + 6])
        pos += 6
        if pos + k_len + d_len > len(table):
            raise ValueError("잘린 리소스 엔트리 본문입니다.")
        key = table[pos : pos + k_len].decode("utf-8")
        pos += k_len
        data = table[pos : pos + d_len]
        pos += d_len
        out[key] = data
    return out


def default_vault_path() -> Path:
    return resolve_resource(VAULT_FILENAME)


def reset_vault_cache() -> None:
    global _VAULT_CACHE, _VAULT_LOADED_PATH
    _VAULT_CACHE = None
    _VAULT_LOADED_PATH = None


def ensure_vault_loaded(
    vault_path: str | Path | None = None,
    *,
    build_key: bytes | None = None,
) -> dict[str, bytes]:
    """Lazily load and decrypt ``assets.vault`` into RAM once if present."""
    global _VAULT_CACHE, _VAULT_LOADED_PATH
    if vault_path is None and _VAULT_CACHE is not None:
        return _VAULT_CACHE
    target = Path(vault_path) if vault_path is not None else default_vault_path()
    target_str = str(target)
    if _VAULT_CACHE is not None and _VAULT_LOADED_PATH == target_str:
        return _VAULT_CACHE
    if not target.is_file():
        if vault_path is None:
            _VAULT_CACHE = {}
            _VAULT_LOADED_PATH = target_str
            return _VAULT_CACHE
        return {}
    decrypted = unpack_asset_vault_bytes(target.read_bytes(), build_key=build_key)
    _VAULT_CACHE = decrypted
    _VAULT_LOADED_PATH = target_str
    return _VAULT_CACHE


def is_vault_active() -> bool:
    return len(ensure_vault_loaded()) > 0


def has_vault_asset(rel_path: str) -> bool:
    nk = _normalize_key(rel_path)
    return nk in ensure_vault_loaded()


def get_vault_bytes(rel_path: str) -> bytes | None:
    nk = _normalize_key(rel_path)
    return ensure_vault_loaded().get(nk)


def get_vault_text(rel_path: str) -> str | None:
    raw = get_vault_bytes(rel_path)
    return raw.decode("utf-8") if raw is not None else None


def get_vault_json(rel_path: str) -> Any | None:
    txt = get_vault_text(rel_path)
    return json.loads(txt) if txt is not None else None


def list_vault_keys(prefix: str = "") -> list[str]:
    vault = ensure_vault_loaded()
    if not prefix:
        return sorted(vault.keys())
    clean_p = _normalize_key(prefix)
    return sorted(k for k in vault if k == clean_p or k.startswith(clean_p + "/"))
