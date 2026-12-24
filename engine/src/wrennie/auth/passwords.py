"""Password hashes: scrypt, with its parameters stored alongside so they can be raised later.

A hash reads ``scrypt$<n>$<r>$<p>$<salt>$<key>``. Signing in with a password hashed under older,
weaker parameters rehashes it with the current ones. Comparisons take constant time, and signing in
as someone who doesn't exist does the same work, so neither the timing nor the answer gives away
who has an account.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import threading

N, R, P = 2**15, 8, 1  # 32 MB and about a tenth of a second on a Raspberry Pi 4
AT_ONCE = 2  # passwords worked on at the same moment: a burst of them can't use up the memory
KEY_BYTES = 32
MIN_LENGTH = 8
MAX_LENGTH = 1024


class PasswordRejected(ValueError):
    """The password can't be used; the message says why, in plain words."""


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


_turn = threading.BoundedSemaphore(AT_ONCE)


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    with _turn:
        return hashlib.scrypt(
            password.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=KEY_BYTES, maxmem=256 * 1024 * 1024
        )


def check_policy(password: str, name: str = "") -> None:
    """Refuse passwords too short to be safe, or the same as the account's name."""
    if len(password) < MIN_LENGTH:
        raise PasswordRejected(f"Use at least {MIN_LENGTH} characters.")
    if len(password) > MAX_LENGTH:
        raise PasswordRejected(f"Use at most {MAX_LENGTH} characters.")
    if name and password.strip().lower() == name.strip().lower():
        raise PasswordRejected("Use something other than the name you sign in with.")


def hash_password(password: str, *, n: int = N, r: int = R, p: int = P) -> str:
    salt = secrets.token_bytes(16)
    return f"scrypt${n}${r}${p}${_b64(salt)}${_b64(_scrypt(password, salt, n, r, p))}"


def verify_password(password: str, stored: str) -> tuple[bool, bool]:
    """(the password matches, it should be rehashed with the current parameters)."""
    try:
        algo, n, r, p, salt, key = stored.split("$")
        if algo != "scrypt":
            return False, False
        n_, r_, p_ = int(n), int(r), int(p)
        candidate = _scrypt(password, _unb64(salt), n_, r_, p_)
    except (ValueError, TypeError):
        return False, False
    ok = hmac.compare_digest(candidate, _unb64(key))
    return ok, ok and (n_, r_, p_) != (N, R, P)


_dummy: str | None = None


def burn_time(password: str) -> None:
    """Do the work of checking a password against nothing: signing in as nobody takes as long."""
    global _dummy
    if _dummy is None:
        _dummy = hash_password(secrets.token_urlsafe(12))
    verify_password(password, _dummy)
