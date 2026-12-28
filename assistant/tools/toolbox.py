"""Local toolbox: compression, encryption, randomness, encodings and metadata.

These are the Aira tools the assistant can run without any network call:
SHA/MD5 hashing (in texttools), gzip/zlib/bz2/lzma compression, Fernet
encryption with a password, random numbers and UUIDs, base64/hex/url codecs,
and image/file metadata.

Every function is plain synchronous Python returning a dict, so the pipeline
and the MCP server share the same implementations.
"""

from __future__ import annotations

import base64
import binascii
import bz2
import gzip
import hashlib
import lzma
import os
import re
import secrets
import urllib.parse
import uuid
import zlib
from typing import Any

_ALGOS = ("gzip", "zlib", "bz2", "lzma")
_MAX_PAYLOAD = 2 * 1024 * 1024  # 2 MB guard for compress/encrypt inputs


class ToolboxError(ValueError):
    """A toolbox operation was given bad input."""


# ------------------------------------------------------------------ hashing


def hash_text(algo: str, text: str) -> dict[str, Any]:
    """Hash text with md5/sha1/sha256/sha512 and report the digest."""
    raw = algo.casefold().replace("-", "").replace("_", "")
    key = {"sha256": "sha256", "sha1": "sha1", "sha512": "sha512", "md5": "md5"}.get(raw)
    if key is None:
        raise ToolboxError(f"Unknown hash algorithm: {algo}")
    digest = hashlib.new(key, text.encode("utf-8")).hexdigest()
    return {"algo": key, "digest": digest, "length": len(digest) * 4, "input_bytes": len(text.encode("utf-8"))}


# -------------------------------------------------------------- compression


def compress(data: bytes, algo: str = "gzip") -> dict[str, Any]:
    """Compress bytes with gzip/zlib/bz2/lzma, returning base64 + sizes."""
    if len(data) > _MAX_PAYLOAD:
        raise ToolboxError("Input is too large to compress here (2 MB limit)")
    name = algo.casefold()
    if name not in _ALGOS:
        raise ToolboxError(f"Unknown compression: {algo}. Use one of {', '.join(_ALGOS)}")
    if name == "gzip":
        out = gzip.compress(data)
    elif name == "zlib":
        out = zlib.compress(data)
    elif name == "bz2":
        out = bz2.compress(data)
    else:
        out = lzma.compress(data)
    return {
        "algo": name,
        "input_bytes": len(data),
        "output_bytes": len(out),
        "ratio": round(len(out) / max(1, len(data)), 4),
        "base64": base64.b64encode(out).decode("ascii"),
    }


def decompress(payload_b64: str, algo: str = "gzip") -> dict[str, Any]:
    """Reverse compress(): base64 payload back to text/bytes."""
    name = algo.casefold()
    if name not in _ALGOS:
        raise ToolboxError(f"Unknown compression: {algo}. Use one of {', '.join(_ALGOS)}")
    try:
        raw = base64.b64decode(payload_b64.strip(), validate=False)
    except (binascii.Error, ValueError) as exc:
        raise ToolboxError("That is not valid base64") from exc
    try:
        if name == "gzip":
            out = gzip.decompress(raw)
        elif name == "zlib":
            out = zlib.decompress(raw)
        elif name == "bz2":
            out = bz2.decompress(raw)
        else:
            out = lzma.decompress(raw)
    except Exception as exc:  # noqa: BLE001 - any codec error means wrong algo/data
        raise ToolboxError(f"Could not decompress with {name}: {exc}") from exc
    try:
        text = out.decode("utf-8")
    except UnicodeDecodeError:
        text = base64.b64encode(out).decode("ascii")
    return {"algo": name, "bytes": len(out), "text": text}


# --------------------------------------------------------------- encryption


def _fernet(password: str, salt: bytes) -> Any:
    """Build a Fernet key from a password with PBKDF2-HMAC-SHA256."""
    try:
        from cryptography.fernet import Fernet  # type: ignore[import-not-found]
        from cryptography.hazmat.primitives import hashes  # type: ignore[import-not-found]
        from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC  # type: ignore[import-not-found]
    except Exception as exc:  # noqa: BLE001
        raise ToolboxError("Encryption needs the 'cryptography' package") from exc
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=200_000)
    key = base64.urlsafe_b64encode(kdf.derive(password.encode("utf-8")))
    return Fernet(key)


def encrypt_text(text: str, password: str) -> dict[str, Any]:
    """Encrypt text with Fernet (AES-128-CBC + HMAC), key derived by PBKDF2."""
    if not password:
        raise ToolboxError("A password is required to encrypt")
    if len(text) > _MAX_PAYLOAD:
        raise ToolboxError("Input is too large to encrypt here (2 MB limit)")
    salt = secrets.token_bytes(16)
    token = _fernet(password, salt).encrypt(text.encode("utf-8"))
    blob = base64.urlsafe_b64encode(salt + token).decode("ascii")
    return {"algo": "fernet-pbkdf2-sha256", "token": blob, "bytes": len(text.encode("utf-8"))}


def decrypt_text(token: str, password: str) -> dict[str, Any]:
    """Reverse encrypt_text()."""
    if not password:
        raise ToolboxError("A password is required to decrypt")
    try:
        raw = base64.urlsafe_b64decode(token.strip().encode("ascii"))
    except (binascii.Error, ValueError) as exc:
        raise ToolboxError("That is not a valid encrypted token") from exc
    if len(raw) < 17:
        raise ToolboxError("That token is too short to be valid")
    salt, body = raw[:16], raw[16:]
    try:
        text = _fernet(password, salt).decrypt(body).decode("utf-8")
    except Exception as exc:  # noqa: BLE001 - wrong password or corrupt token
        raise ToolboxError("Could not decrypt — wrong password or damaged token") from exc
    return {"algo": "fernet-pbkdf2-sha256", "text": text}


# ---------------------------------------------------------------- randomness


def random_int(low: int, high: int) -> dict[str, Any]:
    """Uniform random integer in [low, high] using secrets."""
    if low > high:
        low, high = high, low
    return {"value": secrets.randbelow(high - low + 1) + low, "low": low, "high": high}


def random_bytes(n: int) -> dict[str, Any]:
    """n cryptographically random bytes, hex + base64 encoded."""
    n = max(1, min(1024, n))
    raw = secrets.token_bytes(n)
    return {"bytes": n, "hex": raw.hex(), "base64": base64.b64encode(raw).decode("ascii")}


def random_uuid() -> dict[str, Any]:
    return {"uuid": str(uuid.uuid4())}


# ----------------------------------------------------------------- codecs


def encode_text(kind: str, text: str) -> dict[str, Any]:
    """base64 / hex / url encode."""
    if kind == "base64":
        return {"encoding": kind, "result": base64.b64encode(text.encode("utf-8")).decode("ascii")}
    if kind == "hex":
        return {"encoding": kind, "result": text.encode("utf-8").hex()}
    if kind == "url":
        return {"encoding": kind, "result": urllib.parse.quote(text, safe="")}
    raise ToolboxError(f"Unknown encoding: {kind}")


def decode_text(kind: str, text: str) -> dict[str, Any]:
    """Reverse encode_text()."""
    try:
        if kind == "base64":
            return {"encoding": kind, "result": base64.b64decode(text.strip()).decode("utf-8")}
        if kind == "hex":
            return {"encoding": kind, "result": bytes.fromhex(text.strip()).decode("utf-8")}
        if kind == "url":
            return {"encoding": kind, "result": urllib.parse.unquote(text.strip())}
    except Exception as exc:  # noqa: BLE001 - any decode error is bad input
        raise ToolboxError(f"Could not decode as {kind}: {exc}") from exc
    raise ToolboxError(f"Unknown encoding: {kind}")


# ----------------------------------------------------------------- metadata


def file_metadata(path: str) -> dict[str, Any]:
    """Size, timestamps and permissions of a local file."""
    p = os.path.expanduser(path.strip())
    if not os.path.exists(p):
        raise ToolboxError(f"No such file: {path}")
    st = os.stat(p)
    import datetime as dt

    return {
        "path": p,
        "name": os.path.basename(p),
        "size_bytes": st.st_size,
        "modified": dt.datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
        "created": dt.datetime.fromtimestamp(st.st_ctime).isoformat(timespec="seconds"),
        "is_dir": os.path.isdir(p),
        "mode": oct(st.st_mode & 0o777),
    }


def image_metadata(data: bytes | str) -> dict[str, Any]:
    """Width, height, format and mode of an image (path or raw bytes)."""
    try:
        from PIL import Image  # type: ignore[import-not-found]
    except Exception as exc:  # noqa: BLE001
        raise ToolboxError("Image metadata needs Pillow") from exc
    import io

    source: Any = data
    if isinstance(data, (bytes, bytearray)):
        source = io.BytesIO(bytes(data))
    elif isinstance(data, str) and data.startswith("data:"):
        header, _, b64 = data.partition(",")
        source = io.BytesIO(base64.b64decode(b64))
    try:
        with Image.open(source) as img:
            return {
                "format": img.format,
                "width": img.width,
                "height": img.height,
                "mode": img.mode,
                "frames": getattr(img, "n_frames", 1),
                "megapixels": round(img.width * img.height / 1_000_000, 2),
            }
    except Exception as exc:  # noqa: BLE001 - not an image or unreadable
        raise ToolboxError(f"Could not read image metadata: {exc}") from exc


# ------------------------------------------------------------------ parsing

_COMPRESS_RE = re.compile(
    r'^(?:compress|zip)\s+(?:this\s+)?(?:text\s+)?(?:[:"]\s*)?(.+?)(?:\s+(?:with|using|as)\s+(gzip|zlib|bz2|lzma))?$',
    re.IGNORECASE | re.DOTALL,
)
_DECOMPRESS_RE = re.compile(
    r"^decompress\s+(.+?)(?:\s+(?:with|using|as)\s+(gzip|zlib|bz2|lzma))?$", re.IGNORECASE | re.DOTALL
)
_ENCRYPT_RE = re.compile(
    r"^encrypt\s+(.+?)\s+(?:with\s+)?(?:password|key|passphrase)\s*[:=]?\s*(.+)$", re.IGNORECASE | re.DOTALL
)
_DECRYPT_RE = re.compile(
    r"^decrypt\s+(.+?)\s+(?:with\s+)?(?:password|key|passphrase)\s*[:=]?\s*(.+)$", re.IGNORECASE | re.DOTALL
)
_RANDOM_RE = re.compile(
    r"(?:random|generate)\s+(?:a\s+)?(?:random\s+)?(?:number|int(?:eger)?)\s*(?:between\s+(-?\d+)\s+and\s+(-?\d+)|(-?\d+)\s*(?:to|-|and)\s*(-?\d+))?",
    re.IGNORECASE,
)
_RANDOM_BYTES_RE = re.compile(r"(?:random|generate)\s+(\d+)\s+(?:random\s+)?bytes?", re.IGNORECASE)
_UUID_RE = re.compile(r"\b(?:random\s+)?(?:uuid|guid)(?:\s*4)?\b", re.IGNORECASE)
_CODEC_RE = re.compile(
    r"^(base64|hex|url)\s+(encode|decode)\s+(.+)$", re.IGNORECASE | re.DOTALL
)
_FILE_META_RE = re.compile(r"^(?:file\s+)?metadata\s+(?:of|for)\s+(.+)$", re.IGNORECASE)
_IMAGE_META_RE = re.compile(r"^image\s+metadata\s+(?:of|for)\s+(.+)$", re.IGNORECASE)


def parse_toolbox(text: str) -> dict[str, Any] | None:
    """Turn a plain-English toolbox request into {op, ...} or None."""
    t = text.strip().strip('"')
    m = _ENCRYPT_RE.match(t)
    if m:
        return {"op": "encrypt", "text": m.group(1).strip().strip('"'), "password": m.group(2).strip()}
    m = _DECRYPT_RE.match(t)
    if m:
        return {"op": "decrypt", "token": m.group(1).strip().strip('"'), "password": m.group(2).strip()}
    m = _COMPRESS_RE.match(t)
    if m and not t.lower().startswith("decompress"):
        return {"op": "compress", "text": m.group(1).strip().strip('"'), "algo": (m.group(2) or "gzip").lower()}
    m = _DECOMPRESS_RE.match(t)
    if m:
        return {"op": "decompress", "base64": m.group(1).strip().strip('"'), "algo": (m.group(2) or "gzip").lower()}
    m = _CODEC_RE.match(t)
    if m:
        return {"op": f"{m.group(1).lower()}_{m.group(2).lower()}", "text": m.group(3).strip().strip('"')}
    m = _RANDOM_BYTES_RE.search(t)
    if m:
        return {"op": "random_bytes", "n": int(m.group(1))}
    m = _RANDOM_RE.search(t)
    if m:
        lo = m.group(1) or m.group(3)
        hi = m.group(2) or m.group(4)
        if lo is not None and hi is not None:
            return {"op": "random_int", "low": int(lo), "high": int(hi)}
        return {"op": "random_int", "low": 1, "high": 100}
    if _UUID_RE.search(t):
        return {"op": "uuid"}
    m = _IMAGE_META_RE.match(t)
    if m:
        return {"op": "image_metadata", "path": m.group(1).strip()}
    m = _FILE_META_RE.match(t)
    if m:
        return {"op": "file_metadata", "path": m.group(1).strip()}
    return None


def run_toolbox(parsed: dict[str, Any]) -> dict[str, Any]:
    """Execute a parsed toolbox request and return a uniform result dict."""
    op = str(parsed.get("op") or "")
    if op == "compress":
        return {"kind": "toolbox", "op": op, **compress(str(parsed.get("text") or "").encode("utf-8"), str(parsed.get("algo") or "gzip"))}
    if op == "decompress":
        return {"kind": "toolbox", "op": op, **decompress(str(parsed.get("base64") or ""), str(parsed.get("algo") or "gzip"))}
    if op == "encrypt":
        return {"kind": "toolbox", "op": op, **encrypt_text(str(parsed.get("text") or ""), str(parsed.get("password") or ""))}
    if op == "decrypt":
        return {"kind": "toolbox", "op": op, **decrypt_text(str(parsed.get("token") or ""), str(parsed.get("password") or ""))}
    if op == "random_int":
        return {"kind": "toolbox", "op": op, **random_int(int(parsed.get("low", 1)), int(parsed.get("high", 100)))}
    if op == "random_bytes":
        return {"kind": "toolbox", "op": op, **random_bytes(int(parsed.get("n", 16)))}
    if op == "uuid":
        return {"kind": "toolbox", "op": op, **random_uuid()}
    if op in {"base64_encode", "hex_encode", "url_encode"}:
        return {"kind": "toolbox", "op": op, **encode_text(op.split("_")[0], str(parsed.get("text") or ""))}
    if op in {"base64_decode", "hex_decode", "url_decode"}:
        return {"kind": "toolbox", "op": op, **decode_text(op.split("_")[0], str(parsed.get("text") or ""))}
    if op == "file_metadata":
        return {"kind": "toolbox", "op": op, **file_metadata(str(parsed.get("path") or ""))}
    if op == "image_metadata":
        return {"kind": "toolbox", "op": op, **image_metadata(str(parsed.get("path") or ""))}
    raise ToolboxError(f"Unknown toolbox operation: {op}")
