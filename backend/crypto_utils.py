"""Crypto utilities for BYOK key storage."""
import os
import base64
from cryptography.fernet import Fernet
import hashlib

_secret = os.environ.get("JWT_SECRET", "default-key-please-change")
# Derive a 32-byte fernet key from the JWT secret
_key = base64.urlsafe_b64encode(hashlib.sha256(_secret.encode()).digest())
_fernet = Fernet(_key)


def encrypt(plain: str) -> str:
    if not plain:
        return ""
    return _fernet.encrypt(plain.encode()).decode()


def decrypt(token: str) -> str:
    if not token:
        return ""
    return _fernet.decrypt(token.encode()).decode()
