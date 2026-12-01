"""
Database operations and Fernet encryption for QuickBooks Online OAuth tokens.
Provides secure at-rest token encryption, retrieval, decryption, and migration
for connected QuickBooks companies (realms).
"""

import logging
import os
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Union

from cryptography.fernet import Fernet, InvalidToken

logger = logging.getLogger("aquafoods.database.quickbooks")

__all__ = [
    "save_tokens",
    "get_tokens",
    "delete_tokens",
    "encrypt_token",
    "decrypt_token",
    "is_encrypted",
    "migrate_unencrypted_tokens",
]


def _get_encryption_key() -> str:
    """
    Retrieve QBO_TOKEN_ENCRYPTION_KEY from environment.
    Fails safely if missing; never allows silent plain-text storage.
    """
    key = os.getenv("QBO_TOKEN_ENCRYPTION_KEY")
    if not key or not key.strip():
        raise RuntimeError(
            "QBO_TOKEN_ENCRYPTION_KEY is not configured in the environment. "
            "Plain-text token storage is strictly prohibited."
        )
    return key.strip()


def _get_fernet() -> Fernet:
    """Instantiate a Fernet cipher instance from the configured environment key."""
    key = _get_encryption_key()
    try:
        return Fernet(key.encode("utf-8"))
    except Exception:
        raise RuntimeError(
            "QBO_TOKEN_ENCRYPTION_KEY is invalid. "
            "It must be a 32-byte URL-safe base64-encoded Fernet key."
        ) from None


def is_encrypted(token: Optional[str]) -> bool:
    """
    Determine whether a token string is a valid Fernet ciphertext encrypted with the current key.
    Validates ciphertext structure, payload and HMAC signature directly via Fernet decryption.
    Safely handles empty, malformed, invalid, or plain-text tokens without leaking errors.
    """
    if not token or not isinstance(token, str):
        return False
    # Fernet tokens are URL-safe base64 strings of at least 76 characters
    if len(token.strip()) < 76:
        return False
    try:
        fernet = _get_fernet()
        fernet.decrypt(token.strip().encode("utf-8"))
        return True
    except Exception:
        return False


def encrypt_token(raw_token: Optional[str]) -> Optional[str]:
    """
    Encrypt a plaintext token using Fernet.
    Prevents double-encryption: if the token is already encrypted, returns it directly.
    """
    if not raw_token:
        return raw_token
    if is_encrypted(raw_token):
        return raw_token

    fernet = _get_fernet()
    encrypted_bytes = fernet.encrypt(raw_token.encode("utf-8"))
    return encrypted_bytes.decode("utf-8")


def decrypt_token(cipher_token: Optional[str], safe: bool = True) -> Optional[str]:
    """
    Decrypt a Fernet-encrypted token.
    If safe=True and the token is unencrypted plaintext (e.g. pre-migration legacy record),
    returns it without raising an exception to avoid catastrophic failures.
    """
    if not cipher_token:
        return cipher_token

    try:
        fernet = _get_fernet()
        decrypted_bytes = fernet.decrypt(cipher_token.encode("utf-8"))
        return decrypted_bytes.decode("utf-8")
    except InvalidToken:
        if safe:
            logger.warning("Retrieved unencrypted legacy token from storage.")
            return cipher_token
        raise RuntimeError(
            "Failed to decrypt token: invalid ciphertext or mismatched encryption key."
        ) from None


def _normalize_datetime(dt: Union[datetime, str, int, float]) -> datetime:
    """Normalize input datetime, epoch timestamp, or ISO string to UTC timezone-aware datetime."""
    if isinstance(dt, datetime):
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    if isinstance(dt, (int, float)):
        return datetime.fromtimestamp(dt, tz=timezone.utc)
    if isinstance(dt, str):
        cleaned = dt.strip().replace("Z", "+00:00")
        parsed = datetime.fromisoformat(cleaned)
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    raise ValueError(f"Unsupported datetime format: {type(dt)}")


def save_tokens(
    connection,
    realm_id: str,
    access_token: str,
    refresh_token: str,
    access_expires_at: Union[datetime, str, int, float],
    refresh_expires_at: Union[datetime, str, int, float],
    token_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Save or update QuickBooks OAuth tokens for a given realm/company ID.
    Always encrypts access_token and refresh_token before writing to PostgreSQL.
    Performs an atomic upsert on conflict with realm_id.
    Returns the record with decrypted tokens for immediate caller use.
    """
    if not realm_id or not realm_id.strip():
        raise ValueError("realm_id is required to save QuickBooks tokens")
    if not access_token:
        raise ValueError("access_token is required")
    if not refresh_token:
        raise ValueError("refresh_token is required")

    # Securely encrypt tokens prior to PostgreSQL insertion
    encrypted_access = encrypt_token(access_token)
    encrypted_refresh = encrypt_token(refresh_token)

    tid = token_id or f"QBO-{uuid.uuid4().hex[:10].upper()}"
    norm_realm_id = realm_id.strip()
    norm_access_expires = _normalize_datetime(access_expires_at)
    norm_refresh_expires = _normalize_datetime(refresh_expires_at)
    now = datetime.now(timezone.utc)

    try:
        cursor = connection.execute(
            """
            INSERT INTO quickbooks_tokens (
                id,
                realm_id,
                access_token,
                refresh_token,
                access_expires_at,
                refresh_expires_at,
                created_at,
                updated_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (realm_id) DO UPDATE SET
                access_token = EXCLUDED.access_token,
                refresh_token = EXCLUDED.refresh_token,
                access_expires_at = EXCLUDED.access_expires_at,
                refresh_expires_at = EXCLUDED.refresh_expires_at,
                updated_at = EXCLUDED.updated_at
            RETURNING id, realm_id, access_token, refresh_token, access_expires_at, refresh_expires_at, created_at, updated_at
            """,
            (
                tid,
                norm_realm_id,
                encrypted_access,
                encrypted_refresh,
                norm_access_expires,
                norm_refresh_expires,
                now,
                now,
            ),
        )
        row = cursor.fetchone()
        connection.commit()
    except Exception:
        connection.rollback()
        raise

    if not row:
        raise RuntimeError("Database query did not return stored QuickBooks token row.")

    # Return record with decrypted tokens so caller can use them directly
    result = dict(row)
    decrypted_at = decrypt_token(result.get("access_token"))
    decrypted_rt = decrypt_token(result.get("refresh_token"))
    result["access_token"] = decrypted_at or ""
    result["refresh_token"] = decrypted_rt or ""
    return result


def get_tokens(
    connection,
    realm_id: Optional[str] = None,
    decrypt: bool = True,
) -> Optional[Dict[str, Any]]:
    """
    Retrieve saved QuickBooks tokens.
    If decrypt is True (default), decrypts access_token and refresh_token.
    If decrypt is False, returns the raw stored ciphertext values.
    """
    if realm_id:
        row = connection.execute(
            """
            SELECT id, realm_id, access_token, refresh_token, access_expires_at, refresh_expires_at, created_at, updated_at
            FROM quickbooks_tokens
            WHERE realm_id = %s
            LIMIT 1
            """,
            (realm_id.strip(),),
        ).fetchone()
    else:
        row = connection.execute(
            """
            SELECT id, realm_id, access_token, refresh_token, access_expires_at, refresh_expires_at, created_at, updated_at
            FROM quickbooks_tokens
            ORDER BY updated_at DESC
            LIMIT 1
            """
        ).fetchone()

    if not row:
        return None

    data = dict(row)
    if decrypt:
        data["access_token"] = decrypt_token(data.get("access_token")) or ""
        data["refresh_token"] = decrypt_token(data.get("refresh_token")) or ""
    return data


def delete_tokens(connection, realm_id: Optional[str] = None) -> int:
    """
    Delete QuickBooks tokens upon disconnect.
    If realm_id is provided, deletes tokens for that company.
    If realm_id is omitted, deletes all stored tokens.
    Returns the count of deleted records.
    """
    try:
        if realm_id:
            cursor = connection.execute(
                """
                DELETE FROM quickbooks_tokens
                WHERE realm_id = %s
                """,
                (realm_id.strip(),),
            )
        else:
            cursor = connection.execute(
                """
                DELETE FROM quickbooks_tokens
                """
            )
        rowcount = int(cursor.rowcount) if cursor.rowcount is not None and cursor.rowcount >= 0 else 0
        connection.commit()
        return rowcount
    except Exception:
        connection.rollback()
        raise


def migrate_unencrypted_tokens(connection) -> Dict[str, Any]:
    """
    Inspect all existing records in quickbooks_tokens and migrate any plain-text
    tokens to Fernet-encrypted format.
    Checks is_encrypted() on each field to guarantee no double-encryption and no data loss.
    Wraps updates in a transaction: rolls back and re-raises on any database failure.
    Returns a summary dictionary: {"scanned": int, "migrated": int, "already_encrypted": int}
    """
    try:
        # Check if key is configured before attempting migration
        _get_encryption_key()
    except RuntimeError:
        logger.warning(
            "Skipping QuickBooks token migration: QBO_TOKEN_ENCRYPTION_KEY is not set."
        )
        return {"scanned": 0, "migrated": 0, "already_encrypted": 0, "status": "skipped"}

    try:
        rows = connection.execute(
            """
            SELECT id, realm_id, access_token, refresh_token
            FROM quickbooks_tokens
            """
        ).fetchall()

        scanned = 0
        migrated = 0
        already_encrypted = 0

        for row in rows:
            scanned += 1
            tid = row["id"]
            raw_at = row["access_token"]
            raw_rt = row["refresh_token"]

            at_is_enc = is_encrypted(raw_at)
            rt_is_enc = is_encrypted(raw_rt)

            if at_is_enc and rt_is_enc:
                already_encrypted += 1
                continue

            new_at = encrypt_token(raw_at) if not at_is_enc else raw_at
            new_rt = encrypt_token(raw_rt) if not rt_is_enc else raw_rt
            now = datetime.now(timezone.utc)

            connection.execute(
                """
                UPDATE quickbooks_tokens
                SET access_token = %s,
                    refresh_token = %s,
                    updated_at = %s
                WHERE id = %s
                """,
                (new_at, new_rt, now, tid),
            )
            migrated += 1

        connection.commit()

        return {
            "scanned": scanned,
            "migrated": migrated,
            "already_encrypted": already_encrypted,
        }
    except Exception as error:
        connection.rollback()
        logger.error(
            "QuickBooks token migration failed and transaction was rolled back: %s",
            type(error).__name__,
        )
        raise
