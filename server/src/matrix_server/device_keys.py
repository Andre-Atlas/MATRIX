"""Sign-in keys of the Mac app (ADR-025): a P-256 key that never leaves the Secure Enclave and signs only after Touch ID.

The server keeps the public half. To log in, the app signs a one-time challenge. What gets signed names its purpose, so a
signature made to register a key never logs in, and one made for a challenge never registers.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import secrets
from datetime import timedelta

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.hashes import SHA256
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from matrix_server.storage.db import utcnow
from matrix_server.storage.models import DeviceKey, User, WebSession

CHALLENGE_TTL = timedelta(minutes=2)
MAX_KEYS_PER_USER = 10
POINT_BYTES = 65  # 0x04 || x || y (ANSI X9.63), what CryptoKit exports


class DeviceKeyError(ValueError):
    """Safe to show to the user."""


def register_message(public_key: str) -> bytes:
    return f"matrix-touch-id-register-v1\n{public_key}".encode()


def login_message(key_id: str, challenge: str) -> bytes:
    return f"matrix-touch-id-login-v1\n{key_id}\n{challenge}".encode()


def _verify(public_key: str, message: bytes, signature: str) -> bool:
    """ECDSA P-256 with SHA-256; `public_key` is a base64 X9.63 point, `signature` a base64 DER one."""
    try:
        point = base64.b64decode(public_key, validate=True)
        if len(point) != POINT_BYTES:
            return False
        key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), point)
        key.verify(base64.b64decode(signature, validate=True), message, ec.ECDSA(SHA256()))
    except (binascii.Error, ValueError, InvalidSignature):
        return False
    return True


def keys_of(db: Session, user_id: str) -> list[DeviceKey]:
    return list(
        db.scalars(
            select(DeviceKey).where(DeviceKey.user_id == user_id).order_by(DeviceKey.created_at.desc(), DeviceKey.id)
        )
    )


def add(db: Session, user: User, name: str, public_key: str, signature: str) -> DeviceKey:
    name = " ".join(name.split())
    if not name or not name.isprintable():
        raise DeviceKeyError("name must be printable text")
    if not _verify(public_key, register_message(public_key), signature):
        raise DeviceKeyError("invalid public key or signature")
    if db.scalar(select(DeviceKey.id).where(DeviceKey.public_key == public_key)) is not None:
        raise DeviceKeyError("this key is already registered")
    count = db.scalar(select(func.count()).select_from(DeviceKey).where(DeviceKey.user_id == user.id)) or 0
    if count >= MAX_KEYS_PER_USER:
        raise DeviceKeyError(f"at most {MAX_KEYS_PER_USER} Touch ID keys per user; remove one first")
    row = DeviceKey(user_id=user.id, name=name, public_key=public_key)
    db.add(row)
    db.flush()
    return row


def new_challenge(db: Session, key_id: str) -> str | None:
    """Open a challenge for the key, in place of the one before it; None when the key does not exist."""
    challenge = secrets.token_urlsafe(32)
    result = db.execute(
        update(DeviceKey)
        .where(DeviceKey.id == key_id)
        .values(challenge_hash=_hash(challenge), challenge_expires_at=utcnow() + CHALLENGE_TTL)
        .execution_options(synchronize_session=False)
    )
    return challenge if result.rowcount else None


def take_challenge(db: Session, key_id: str, challenge: str) -> DeviceKey | None:
    """The key whose open challenge is this one. In the same statement the challenge is spent, so of two requests with
    it at the same time only one gets the key."""
    result = db.execute(
        update(DeviceKey)
        .where(
            DeviceKey.id == key_id,
            DeviceKey.challenge_hash == _hash(challenge),
            DeviceKey.challenge_expires_at > utcnow(),
        )
        .values(challenge_hash=None, challenge_expires_at=None)
        .execution_options(synchronize_session=False)
    )
    return db.get(DeviceKey, key_id, populate_existing=True) if result.rowcount else None


def verify_login(row: DeviceKey, challenge: str, signature: str) -> bool:
    return _verify(row.public_key, login_message(row.id, challenge), signature)


def revoke_sessions(db: Session, key_id: str, *, except_id: str | None = None) -> int:
    stmt = update(WebSession).where(WebSession.device_key_id == key_id, WebSession.revoked_at.is_(None))
    if except_id is not None:
        stmt = stmt.where(WebSession.id != except_id)
    return db.execute(stmt.values(revoked_at=utcnow()).execution_options(synchronize_session=False)).rowcount or 0


def remove(db: Session, row: DeviceKey, *, except_session: str | None = None) -> None:
    revoke_sessions(db, row.id, except_id=except_session)
    db.execute(
        update(WebSession)
        .where(WebSession.device_key_id == row.id)
        .values(device_key_id=None)
        .execution_options(synchronize_session=False)
    )
    db.delete(row)
    db.flush()


def remove_all(db: Session, user_id: str, *, except_id: str | None = None) -> int:
    """Remove every key of the user but `except_id`. Their sessions are the caller's to revoke."""
    keys = [k for k in keys_of(db, user_id) if k.id != except_id]
    for key in keys:
        remove(db, key)
    return len(keys)


def _hash(challenge: str) -> str:
    return hashlib.sha256(challenge.encode()).hexdigest()
