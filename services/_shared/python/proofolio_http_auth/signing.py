"""Version 1 internal HTTP signing; canonical form is in contracts/README.md."""

import hashlib
import hmac
import time


def canonical_request(
    method: str,
    path_with_query: str,
    timestamp: str,
    body: bytes,
    actor_user_id: str = "",
) -> bytes:
    body_hash = hashlib.sha256(body).hexdigest()
    return (
        f"{method.upper()}\n{path_with_query}\n{timestamp}\n{actor_user_id}\n{body_hash}"
    ).encode()


def sign_request(
    secret: str,
    method: str,
    path_with_query: str,
    timestamp: str,
    body: bytes,
    actor_user_id: str = "",
) -> str:
    digest = hmac.new(
        secret.encode(),
        canonical_request(method, path_with_query, timestamp, body, actor_user_id),
        hashlib.sha256,
    ).hexdigest()
    return f"v1={digest}"


def verify_request(
    secret: str,
    method: str,
    path_with_query: str,
    timestamp: str,
    body: bytes,
    signature: str,
    actor_user_id: str = "",
    now: int | None = None,
) -> bool:
    try:
        issued = int(timestamp)
    except ValueError:
        return False
    if (
        str(issued) != timestamp
        or abs((now if now is not None else int(time.time())) - issued) > 60
    ):
        return False
    expected = sign_request(secret, method, path_with_query, timestamp, body, actor_user_id)
    return hmac.compare_digest(signature, expected)
