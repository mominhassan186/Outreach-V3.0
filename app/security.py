import hashlib, hmac, os
from cryptography.fernet import Fernet
from app.config import settings

# scrypt is provided by Python's standard library and is suitable for password hashing.
def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"scrypt${salt.hex()}${digest.hex()}"

def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, salt_hex, digest_hex = stored.split("$", 2)
        if scheme != "scrypt": return False
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
        actual = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False

def _fernet():
    key = settings.encryption_key.strip()
    if not key:
        raise RuntimeError("ENCRYPTION_KEY is missing. Generate one and add it to .env")
    return Fernet(key.encode())

def encrypt(value: str | None) -> str | None:
    return _fernet().encrypt(value.encode()).decode() if value else None

def decrypt(value: str | None) -> str | None:
    return _fernet().decrypt(value.encode()).decode() if value else None


def encrypt_bytes(value: bytes | None) -> bytes | None:
    return _fernet().encrypt(value) if value else None

def decrypt_bytes(value: bytes | None) -> bytes | None:
    return _fernet().decrypt(value) if value else None
