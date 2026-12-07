"""Versioned scrypt verifier shared by the server and the provisioning script."""
import base64
import binascii
import hashlib
import secrets

MAX_PASSWORD_BYTES = 1024
PREFIX = "scrypt-v1"


def derive(password, salt):
    return hashlib.scrypt(password, salt=salt, n=2**17, r=8, p=1,
                          maxmem=192 * 1024**2, dklen=32)


def hash_password(password):
    encoded = password.encode("utf-8")
    if len(password) < 16 or len(encoded) > MAX_PASSWORD_BYTES:
        raise ValueError("Use at least 16 characters and at most 1024 UTF-8 bytes.")
    salt = secrets.token_bytes(16)
    digest = derive(encoded, salt)
    return ":".join((PREFIX, base64.urlsafe_b64encode(salt).decode(),
                     base64.urlsafe_b64encode(digest).decode()))


def parse_verifier(value):
    try:
        prefix, salt, digest = value.split(":")
        salt = base64.b64decode(salt, altchars=b"-_", validate=True)
        digest = base64.b64decode(digest, altchars=b"-_", validate=True)
        if prefix == PREFIX and len(salt) == 16 and len(digest) == 32:
            return salt, digest
    except (ValueError, binascii.Error):
        pass
    raise ValueError("Generate RELEASERELAY_ADMIN_PASSWORD_HASH with scripts/hash-admin-password.py.")
