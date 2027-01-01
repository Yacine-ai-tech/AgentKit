"""Signed approval receipts for destructive tool calls.

An approver holds an Ed25519 private key; the server holds only the public key, so it can
verify an approval but never create one. A receipt covers one tool with one exact set of
arguments, expires, and is accepted once.

    agentkit-approve keygen approver.key            # prints the public key for the server
    agentkit-approve sign approver.key retract_annotation '{"annotation_id": 7}'
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import threading
import time
import uuid
from typing import Any, Dict, Optional

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

PREFIX = "akr1"


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def args_hash(args: Optional[Dict[str, Any]]) -> str:
    canonical = json.dumps(args or {}, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


def generate_key() -> tuple[bytes, str]:
    """A new private key as PEM, and the matching public key as one line of text."""
    key = Ed25519PrivateKey.generate()
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption())
    public = key.public_key().public_bytes(serialization.Encoding.Raw,
                                           serialization.PublicFormat.Raw)
    return pem, _b64(public)


def sign(private_pem: bytes, tool: str, args: Optional[Dict[str, Any]], *,
         approver: str = "operator", ttl_seconds: int = 300) -> str:
    key = serialization.load_pem_private_key(private_pem, password=None)
    payload = json.dumps({
        "tool": tool,
        "args": args_hash(args),
        "by": approver,
        "exp": int(time.time()) + ttl_seconds,
        "id": uuid.uuid4().hex,
    }, sort_keys=True, separators=(",", ":")).encode()
    return f"{PREFIX}.{_b64(payload)}.{_b64(key.sign(payload))}"


class ReceiptVerifier:
    """Verifies receipts and remembers the used ones until they expire.

    The memory is per process: with several server processes, a receipt could be accepted
    once by each within its lifetime.
    """

    def __init__(self) -> None:
        self._used: Dict[str, int] = {}
        self._lock = threading.Lock()

    def verify(self, receipt: str, public_key: str, tool: str,
               args: Optional[Dict[str, Any]]) -> Optional[str]:
        """None when the receipt authorises this call, otherwise why it does not."""
        try:
            prefix, payload_text, signature = receipt.split(".")
            if prefix != PREFIX:
                return "not a receipt"
            payload = _unb64(payload_text)
            Ed25519PublicKey.from_public_bytes(_unb64(public_key)).verify(
                _unb64(signature), payload)
            claims = json.loads(payload)
        except InvalidSignature:
            return "signature does not match"
        except (ValueError, TypeError):
            return "not a receipt"
        now = int(time.time())
        if claims.get("exp", 0) <= now:
            return "receipt expired"
        if claims.get("tool") != tool:
            return "receipt is for another tool"
        if claims.get("args") != args_hash(args):
            return "receipt is for other arguments"
        with self._lock:
            self._used = {k: exp for k, exp in self._used.items() if exp > now}
            if claims["id"] in self._used:
                return "receipt already used"
            self._used[claims["id"]] = claims["exp"]
        return None


def main() -> None:
    parser = argparse.ArgumentParser(description="Create approval keys and receipts.")
    sub = parser.add_subparsers(dest="command", required=True)
    keygen = sub.add_parser("keygen", help="write a new private key and print the public key")
    keygen.add_argument("path")
    signer = sub.add_parser("sign", help="approve one call")
    signer.add_argument("key")
    signer.add_argument("tool")
    signer.add_argument("args", help="the tool arguments as a JSON object")
    signer.add_argument("--approver", default="operator")
    signer.add_argument("--ttl", type=int, default=300, help="lifetime in seconds")
    options = parser.parse_args()
    if options.command == "keygen":
        pem, public = generate_key()
        # Owner-only, and never overwrite an existing key.
        fd = os.open(options.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(pem)
        print(f"AGENTKIT_APPROVAL_PUBLIC_KEY={public}")
        return
    with open(options.key, "rb") as handle:
        print(sign(handle.read(), options.tool, json.loads(options.args),
                   approver=options.approver, ttl_seconds=options.ttl))


if __name__ == "__main__":
    main()
