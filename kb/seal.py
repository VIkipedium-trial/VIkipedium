"""Sealed fields: a project (and commit) encrypted with the repository's public key.

Anyone can seal with `seal-key.pub`; only the workflows, which hold the private key in
`KB_SEAL_KEY`, can read a sealed value. Encryption is randomized, so two seals of the same
project never match.
"""

import base64
import binascii
import json
import os
from pathlib import Path

from nacl.exceptions import CryptoError
from nacl.public import PrivateKey, PublicKey, SealedBox

from kb.private import project_id

PUBLIC_KEY_FILE = "seal-key.pub"
ENV_KEY = "KB_SEAL_KEY"
_MIN_BYTES, _MAX_BYTES = 49, 512  # a sealed box adds 48 bytes to the payload
_KEY_BYTES = 32


class SealError(ValueError):
    pass


def _decode(text: str) -> bytes:
    try:
        return base64.b64decode(str(text).strip(), validate=True)
    except (binascii.Error, ValueError) as exc:
        raise SealError("not base64") from exc


def seal(payload: dict[str, str], public_key: bytes) -> str:
    data = json.dumps(payload, sort_keys=True).encode("utf-8")
    return base64.b64encode(SealedBox(PublicKey(public_key)).encrypt(data)).decode("ascii")


def unseal(token: str, private_key: bytes) -> dict[str, str]:
    """The payload with a normalized `project`; SealError when it cannot be read."""
    try:
        data = SealedBox(PrivateKey(private_key)).decrypt(_decode(token))
        payload = json.loads(data.decode("utf-8"))
    except (CryptoError, ValueError, UnicodeDecodeError) as exc:
        raise SealError("the sealed value cannot be read") from exc
    if not isinstance(payload, dict):
        raise SealError("the sealed value holds no object")
    project = project_id(str(payload.get("project", "")))
    if project is None:
        raise SealError("the sealed value holds no valid project")
    return {**{str(k): str(v) for k, v in payload.items()}, "project": project}


def looks_sealed(token: str) -> bool:
    """Shape only: standard base64 of a size a sealed payload can have."""
    try:
        size = len(_decode(token))
    except SealError:
        return False
    return _MIN_BYTES <= size <= _MAX_BYTES


def generate_keypair() -> tuple[str, str]:
    """(private, public), both base64."""
    key = PrivateKey.generate()
    return (base64.b64encode(bytes(key)).decode("ascii"),
            base64.b64encode(bytes(key.public_key)).decode("ascii"))


def load_public_key(root: Path) -> bytes:
    path = Path(root) / PUBLIC_KEY_FILE
    if not path.is_file():
        raise SealError(f"{PUBLIC_KEY_FILE} is missing")
    return _decode(path.read_text(encoding="utf-8"))


def private_key_from_env() -> bytes | None:
    """The private key in KB_SEAL_KEY; SealError when it is not a 32-byte base64 key."""
    value = os.environ.get(ENV_KEY, "").strip()
    if not value:
        return None
    key = _decode(value)
    if len(key) != _KEY_BYTES:
        raise SealError(f"{ENV_KEY} is not a key")
    return key


def item_project(project: str, sealed: str | None, key: bytes | None, account: str) -> str | None:
    """The shown project id, or the sealed one; None when it is sealed and no key is given.

    A sealed value must have been sealed by `account` (the item's account): a value copied from
    someone else's file raises SealError, so the gate never answers questions about it.
    """
    if sealed:
        if key is None:
            return None
        payload = unseal(sealed, key)
        if payload.get("account", "").lower() != account.lower():
            raise SealError("the sealed value was sealed for another account")
        return payload["project"]
    return project_id(project)
