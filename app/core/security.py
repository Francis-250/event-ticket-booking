import hashlib
import secrets

from pwdlib import PasswordHash

_password_hash = PasswordHash.recommended()


def hash_password(password: str) -> str:
    """Hash a plaintext password with Argon2id."""
    return _password_hash.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    """Verify a plaintext password against an Argon2 hash."""
    try:
        return _password_hash.verify(password, password_hash)
    except Exception:
        return False


def generate_refresh_token() -> str:
    """Return a random, unguessable opaque refresh token."""
    return secrets.token_urlsafe(48)


def hash_refresh_token(token: str) -> str:
    """Return the SHA-256 hash stored in the database for a refresh token."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
