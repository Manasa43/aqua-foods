"""
Flask API routes for QuickBooks Online OAuth 2.0 integration and company status.
"""

import hashlib
import hmac
import json
import logging
import math
import os
import secrets
import time
from datetime import datetime, timedelta, timezone
from threading import Lock
from typing import Any, Dict, Tuple
from urllib.parse import parse_qs, urlencode, urlparse

import requests
from flask import Blueprint, jsonify, redirect, request

from ..database.quickbooks import delete_tokens, get_tokens, save_tokens
from ..database.repository import (
    _load_quickbooks_outbox,
    _load_quickbooks_sync_state,
    get_customer_by_id,
    get_product_by_id,
)
from ..services.auth import get_jwt_secret, require_role
from ..services.database import get_db_connection
from ..services.qbo_outbox_worker import run_worker_once
from ..services.quickbooks import (
    execute_qbo_request,
    get_client_credentials,
    get_company_info,
    list_qbo_items,
    map_product_to_qbo_item,
    sync_all_customers_to_qbo,
    sync_all_products_to_qbo,
    sync_customer_to_qbo,
    sync_product_to_qbo,
)

logger = logging.getLogger("aquafoods.api.quickbooks")

quickbooks_bp = Blueprint("quickbooks", __name__, url_prefix="/api/quickbooks")

OAUTH_STATE_COOKIE = "qbo_oauth_state"
OAUTH_STATE_TTL_SECONDS = 600  # 10 minutes
OAUTH_NONCE_LOCK_KEY = 728491036
INTUIT_OAUTH_AUTHORIZE_URL = "https://appcenter.intuit.com/connect/oauth2"
DEFAULT_LOCAL_QBO_REDIRECT_URI = "http://localhost:5000/api/quickbooks/callback"
DEFAULT_QBO_SCOPE = "com.intuit.quickbooks.accounting"

# In-memory tracking of consumed nonces for replay prevention
_consumed_oauth_states_lock = Lock()
_consumed_oauth_states: Dict[str, float] = {}


def _consume_oauth_nonce_in_db(nonce: str, now: float) -> Tuple[bool, str]:
    """
    Persistently and atomically record a consumed OAuth nonce in quickbooks_sync_state.
    Enforces cross-process worker replay protection, persistence across restarts,
    and concurrency safety even when no row exists yet.

    Returns (success, error_message).
    - If successful: returns (True, "").
    - If replayed: returns (False, "OAuth state has already been consumed. Replay attacks are prohibited.").
    - If database unavailable, query fails, or metadata corrupted: fails closed and
      returns (False, "OAuth authorization state verification failed. Please try connecting again.").
    """
    try:
        conn = get_db_connection()
        if getattr(conn, "autocommit", False):
            conn.autocommit = False
    except Exception as exc:
        logger.error("Database connection unavailable for OAuth replay protection: %s", exc)
        return False, "OAuth authorization state verification failed. Please try connecting again."

    try:
        with conn.cursor() as cur:
            # 1. Acquire transaction-scoped advisory lock to safely serialize concurrent initial-row creation
            cur.execute("SELECT pg_advisory_xact_lock(%s)", (OAUTH_NONCE_LOCK_KEY,))

            # 2. Ensure initial row exists using existing schema unique constraint
            cur.execute(
                """
                INSERT INTO quickbooks_sync_state (
                    id, realm_id, entity_type, last_synced_at, last_status, metadata, updated_at
                )
                VALUES (
                    'OAUTH-NONCES', 'SYSTEM', 'OAUTH_NONCE', CURRENT_TIMESTAMP, 'ACTIVE', '{}', CURRENT_TIMESTAMP
                )
                ON CONFLICT (realm_id, entity_type) DO NOTHING
                """
            )

            # 3. Lock the existing row for update
            cur.execute(
                """
                SELECT metadata FROM quickbooks_sync_state
                WHERE realm_id = 'SYSTEM' AND entity_type = 'OAUTH_NONCE'
                FOR UPDATE
                """
            )
            row = cur.fetchone()
            if not row:
                logger.error("Failed to acquire or locate OAuth nonce sync state row after initialization.")
                conn.rollback()
                return False, "OAuth authorization state verification failed. Please try connecting again."

            raw_meta = row.get("metadata") if isinstance(row, dict) else row[0]

            # 4. Strict metadata validation: Reject NULL, empty string, or non-dict/non-JSON data fail-closed
            if raw_meta is None:
                logger.error("OAuth nonce sync state metadata is NULL; failing closed.")
                conn.rollback()
                return False, "OAuth authorization state verification failed. Please try connecting again."

            consumed: Dict[str, Any] = {}

            if isinstance(raw_meta, dict):
                consumed = raw_meta
            elif isinstance(raw_meta, str):
                trimmed = raw_meta.strip()
                if not trimmed:
                    logger.error("OAuth nonce sync state metadata is an empty string; failing closed.")
                    conn.rollback()
                    return False, "OAuth authorization state verification failed. Please try connecting again."
                try:
                    parsed = json.loads(trimmed)
                    if not isinstance(parsed, dict):
                        logger.error("OAuth nonce sync state metadata is not a JSON object: %s", type(parsed).__name__)
                        conn.rollback()
                        return False, "OAuth authorization state verification failed. Please try connecting again."
                    consumed = parsed
                except Exception as exc:
                    logger.error("OAuth nonce sync state metadata contains malformed JSON: %s", exc)
                    conn.rollback()
                    return False, "OAuth authorization state verification failed. Please try connecting again."
            else:
                logger.error("OAuth nonce sync state metadata has unexpected type: %s", type(raw_meta).__name__)
                conn.rollback()
                return False, "OAuth authorization state verification failed. Please try connecting again."

            # 5. Prune expired nonces, strictly validating every stored timestamp with math.isfinite()
            cutoff = now - OAUTH_STATE_TTL_SECONDS
            active_consumed: Dict[str, float] = {}
            for k, v in consumed.items():
                try:
                    ts = float(v)
                    if not math.isfinite(ts):
                        logger.error("OAuth nonce sync state metadata contains non-finite timestamp (NaN/Inf) for key %s", k)
                        conn.rollback()
                        return False, "OAuth authorization state verification failed. Please try connecting again."
                    if ts > cutoff:
                        active_consumed[k] = ts
                except (ValueError, TypeError) as exc:
                    logger.error("OAuth nonce sync state metadata contains invalid timestamp entry for %s: %s", k, exc)
                    conn.rollback()
                    return False, "OAuth authorization state verification failed. Please try connecting again."

            # 6. Check for nonce replay
            if nonce in active_consumed:
                conn.rollback()
                return False, "OAuth state has already been consumed. Replay attacks are prohibited."

            # 7. Record new nonce
            if not math.isfinite(now):
                conn.rollback()
                return False, "OAuth authorization state verification failed. Please try connecting again."

            active_consumed[nonce] = now
            meta_json = json.dumps(active_consumed)

            cur.execute(
                """
                UPDATE quickbooks_sync_state
                SET metadata = %s,
                    last_synced_at = CURRENT_TIMESTAMP,
                    updated_at = CURRENT_TIMESTAMP
                WHERE realm_id = 'SYSTEM' AND entity_type = 'OAUTH_NONCE'
                """,
                (meta_json,)
            )

        # 8. Commit the transaction so nonce persistence is permanent BEFORE callback proceeds
        conn.commit()
        return True, ""
    except Exception as exc:
        try:
            conn.rollback()
        except Exception:
            pass
        logger.error("Database query failed during OAuth replay protection: %s", exc)
        return False, "OAuth authorization state verification failed. Please try connecting again."
    finally:
        try:
            conn.close()
        except Exception:
            pass


def _sign_oauth_state(nonce: str, timestamp: int) -> str:
    """Generate an HMAC-SHA256 signature for the OAuth state using JWT_SECRET_KEY."""
    secret = get_jwt_secret().encode("utf-8")
    data = f"{nonce}:{timestamp}".encode("utf-8")
    return hmac.new(secret, data, hashlib.sha256).hexdigest()


def generate_oauth_state() -> str:
    """Generate cryptographically random, timestamped, HMAC-signed OAuth state."""
    nonce = secrets.token_hex(16)
    timestamp = int(time.time())
    signature = _sign_oauth_state(nonce, timestamp)
    return f"{nonce}.{timestamp}.{signature}"


def validate_oauth_state(incoming_state: str | None, session_state: str | None) -> Tuple[bool, str]:
    """
    Validate OAuth state against session cookie state, signature, TTL, and replay.
    Returns (is_valid, error_message).
    """
    if not incoming_state or not incoming_state.strip():
        return False, "Missing OAuth state parameter."

    if not session_state or not session_state.strip():
        return False, "Missing OAuth state session cookie."

    # Constant-time comparison between incoming state and session cookie state
    if not hmac.compare_digest(incoming_state.strip(), session_state.strip()):
        return False, "OAuth state parameter does not match session cookie (CSRF protection)."

    parts = incoming_state.strip().split(".")
    if len(parts) != 3:
        return False, "Malformed OAuth state format."

    nonce, ts_str, signature = parts
    try:
        timestamp = int(ts_str)
    except ValueError:
        return False, "Invalid OAuth state timestamp."

    # Verify HMAC signature
    expected_sig = _sign_oauth_state(nonce, timestamp)
    if not hmac.compare_digest(signature, expected_sig):
        return False, "Invalid OAuth state signature."

    # Check expiration (10 minutes)
    now = time.time()
    if now - timestamp > OAUTH_STATE_TTL_SECONDS:
        return False, "OAuth state has expired. Please initiate authorization again."
    if timestamp > now + 60:
        return False, "OAuth state timestamp is in the future."

    # Check reuse / replay protection
    with _consumed_oauth_states_lock:
        cutoff = now - OAUTH_STATE_TTL_SECONDS
        to_del = [k for k, v in _consumed_oauth_states.items() if v < cutoff]
        for k in to_del:
            del _consumed_oauth_states[k]

        if nonce in _consumed_oauth_states:
            return False, "OAuth state has already been consumed. Replay attacks are prohibited."

        # Fail-closed persistent database check
        success, err = _consume_oauth_nonce_in_db(nonce, now)
        if not success:
            return False, err

        _consumed_oauth_states[nonce] = now

    return True, ""


def _mask_client_id(client_id: str) -> str:
    """Return a masked preview of QBO_CLIENT_ID safe for diagnostic logs."""
    cleaned = (client_id or "").strip()
    if len(cleaned) >= 8:
        return f"{cleaned[:4]}...{cleaned[-4:]}"
    return "***" if cleaned else "<missing>"


def _is_production_oauth_context(is_secure: bool) -> bool:
    """Return True when running over HTTPS or with APP_ENV=production."""
    return is_secure or os.getenv("APP_ENV", "").strip().lower() == "production"


def _get_qbo_redirect_uri(require_configured: bool = False) -> str:
    """Resolve and validate QBO_REDIRECT_URI, preventing blank or invalid fallback URIs."""
    redirect_uri = (os.getenv("QBO_REDIRECT_URI") or "").strip()
    if not redirect_uri:
        if require_configured:
            raise RuntimeError(
                "QBO_REDIRECT_URI must be configured in production/HTTPS environments."
            )
        redirect_uri = DEFAULT_LOCAL_QBO_REDIRECT_URI

    parsed = urlparse(redirect_uri)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise RuntimeError("QBO_REDIRECT_URI must be a valid http(s) URL.")
    return redirect_uri


def _get_qbo_scope() -> str:
    """Resolve non-empty Intuit OAuth scope string."""
    return (os.getenv("QBO_SCOPE") or "").strip() or DEFAULT_QBO_SCOPE


def _validate_intuit_auth_url(
    auth_url: str,
    expected_client_id: str,
    expected_redirect_uri: str,
    expected_scope: str,
    expected_state: str,
) -> Dict[str, Any]:
    """
    Parse and verify generated Intuit OAuth authorization URL parameters.
    Returns safe diagnostic flags without exposing client secrets, tokens, or OAuth state.
    """
    parsed = urlparse(auth_url)
    qs = parse_qs(parsed.query, strict_parsing=True)

    has_quotes_or_space = (
        expected_client_id.startswith(('"', "'"))
        or expected_client_id.endswith(('"', "'"))
        or any(ch.isspace() for ch in expected_client_id)
    )
    env_redirect_uri = (os.getenv("QBO_REDIRECT_URI") or "").strip()

    client_id_valid = bool(expected_client_id) and qs.get("client_id") == [expected_client_id] and not has_quotes_or_space
    redirect_uri_valid = bool(expected_redirect_uri) and qs.get("redirect_uri") == [expected_redirect_uri]
    redirect_uri_matches_env = (
        redirect_uri_valid if not env_redirect_uri else qs.get("redirect_uri") == [env_redirect_uri]
    )
    response_type_valid = qs.get("response_type") == ["code"]
    scope_valid = bool(expected_scope) and qs.get("scope") == [expected_scope]
    state_parts = (expected_state or "").split(".")
    state_valid = bool(expected_state) and len(state_parts) == 3 and qs.get("state") == [expected_state]

    all_valid = all(
        [
            parsed.scheme == "https",
            parsed.netloc == "appcenter.intuit.com",
            parsed.path == "/connect/oauth2",
            client_id_valid,
            redirect_uri_matches_env,
            response_type_valid,
            scope_valid,
            state_valid,
        ]
    )

    return {
        "valid": all_valid,
        "qbo_environment": os.getenv("QBO_ENVIRONMENT", "sandbox").strip().lower() or "sandbox",
        "client_id_present": bool(expected_client_id),
        "client_id_masked": _mask_client_id(expected_client_id),
        "client_id_length": len(expected_client_id),
        "client_id_has_quotes_or_whitespace": has_quotes_or_space,
        "client_id_param_valid": client_id_valid,
        "redirect_uri": expected_redirect_uri,
        "redirect_uri_configured_in_env": bool(env_redirect_uri),
        "redirect_uri_matches_env": redirect_uri_matches_env,
        "response_type_code_present": response_type_valid,
        "scope": expected_scope,
        "scope_encoded_valid": scope_valid,
        "state_valid": state_valid,
    }


@quickbooks_bp.get("/connect")
def connect():
    """
    Generate Intuit OAuth 2.0 authorization URL and redirect user to QuickBooks Online authorization page.
    Generates cryptographically secure, signed state bound to browser session cookie.
    """
    is_secure = request.is_secure or request.headers.get("X-Forwarded-Proto") == "https"
    require_configured = _is_production_oauth_context(is_secure)

    try:
        client_id, client_secret = get_client_credentials()
        redirect_uri = _get_qbo_redirect_uri(require_configured=require_configured)
    except RuntimeError as exc:
        raw_cid = (os.getenv("QBO_CLIENT_ID") or "").strip()
        raw_secret = (os.getenv("QBO_CLIENT_SECRET") or "").strip()
        raw_redirect = (os.getenv("QBO_REDIRECT_URI") or "").strip()
        logger.error(
            "QuickBooks OAuth connect configuration invalid: %s "
            "[qbo_env=%s, client_id_present=%s, client_id_masked=%s, client_id_length=%d, "
            "client_secret_present=%s, redirect_uri_configured=%s]",
            exc,
            os.getenv("QBO_ENVIRONMENT", "sandbox").strip().lower() or "sandbox",
            bool(raw_cid),
            _mask_client_id(raw_cid),
            len(raw_cid),
            bool(raw_secret),
            bool(raw_redirect),
        )
        raise

    scope = _get_qbo_scope()
    state = generate_oauth_state()

    query_string = urlencode(
        {
            "client_id": client_id,
            "response_type": "code",
            "scope": scope,
            "redirect_uri": redirect_uri,
            "state": state,
        }
    )
    auth_url = f"{INTUIT_OAUTH_AUTHORIZE_URL}?{query_string}"

    diag = _validate_intuit_auth_url(
        auth_url=auth_url,
        expected_client_id=client_id,
        expected_redirect_uri=redirect_uri,
        expected_scope=scope,
        expected_state=state,
    )

    if not logger.handlers and not logging.getLogger().handlers:
        _handler = logging.StreamHandler()
        _handler.setLevel(logging.INFO)
        logger.addHandler(_handler)
        logger.setLevel(logging.INFO)

    logger.info(
        "QuickBooks OAuth connect diagnostics: valid=%s, qbo_env=%s, client_id_present=%s, "
        "client_id_masked=%s, client_id_length=%d, client_secret_present=%s, "
        "redirect_uri=%s, redirect_uri_matches_env=%s, response_type_code=%s, "
        "scope=%s, scope_valid=%s, state_valid=%s",
        diag["valid"],
        diag["qbo_environment"],
        diag["client_id_present"],
        diag["client_id_masked"],
        diag["client_id_length"],
        bool(client_secret),
        diag["redirect_uri"],
        diag["redirect_uri_matches_env"],
        diag["response_type_code_present"],
        diag["scope"],
        diag["scope_encoded_valid"],
        diag["state_valid"],
    )

    if diag["client_id_length"] < 50:
        logger.warning(
            "QBO_CLIENT_ID length (%d, masked=%s) is shorter than standard 50-character Intuit Client ID; "
            "verify no trailing character was omitted in deployment environment variables.",
            diag["client_id_length"],
            diag["client_id_masked"],
        )

    if not diag["valid"]:
        logger.error("Generated QuickBooks authorization URL failed validation; aborting redirect.")
        raise RuntimeError("Invalid QuickBooks OAuth authorization URL parameters.")

    if request.args.get("format") == "json":
        resp = jsonify({"auth_url": auth_url, "state": state})
    else:
        resp = redirect(auth_url)

    resp.set_cookie(
        OAUTH_STATE_COOKIE,
        state,
        max_age=OAUTH_STATE_TTL_SECONDS,
        httponly=True,
        samesite="Lax",
        secure=is_secure,
        path="/api/quickbooks",
    )
    return resp


@quickbooks_bp.get("/callback")
def callback():
    """
    Handle OAuth 2.0 authorization callback from Intuit.
    Validates state token against session cookie before token exchange to prevent CSRF.
    Exchanges code for access and refresh tokens, encrypts them with Fernet,
    and stores them in PostgreSQL.
    """
    code = request.args.get("code")
    realm_id = request.args.get("realmId")
    state = request.args.get("state")
    error = request.args.get("error")

    if error:
        logger.error("Intuit OAuth authorization error: %s", error)
        return jsonify({"error": f"QuickBooks authorization denied: {error}"}), 400

    # Validate OAuth state BEFORE any token exchange
    session_state = request.cookies.get(OAUTH_STATE_COOKIE)
    is_valid, state_err = validate_oauth_state(state, session_state)
    if not is_valid:
        logger.warning("QuickBooks OAuth state validation rejected: %s", state_err)
        return jsonify({"error": state_err}), 400

    if not code or not realm_id:
        return jsonify({"error": "Missing authorization code or realmId parameter."}), 400

    client_id, client_secret = get_client_credentials()
    is_secure = request.is_secure or request.headers.get("X-Forwarded-Proto") == "https"
    redirect_uri = _get_qbo_redirect_uri(
        require_configured=_is_production_oauth_context(is_secure)
    )

    # Exchange authorization code for tokens
    resp = requests.post(
        "https://oauth.platform.intuit.com/oauth2/v1/tokens/bearer",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
        },
        auth=(client_id, client_secret),
        headers={"Accept": "application/json"},
        timeout=15,
    )

    if not resp.ok:
        logger.error("Token exchange failed with Intuit: HTTP %s", resp.status_code)
        return jsonify({
            "error": "Failed to exchange authorization code for tokens.",
            "status": resp.status_code,
        }), 400

    token_data = resp.json()
    access_token = token_data.get("access_token")
    refresh_token = token_data.get("refresh_token")
    expires_in = int(token_data.get("expires_in", 3600))
    x_refresh_expires_in = int(token_data.get("x_refresh_token_expires_in", 8726400))

    now = datetime.now(timezone.utc)
    access_expires_at = now + timedelta(seconds=expires_in)
    refresh_expires_at = now + timedelta(seconds=x_refresh_expires_in)

    conn = get_db_connection()
    try:
        # save_tokens automatically encrypts access_token and refresh_token with Fernet
        save_tokens(
            connection=conn,
            realm_id=realm_id,
            access_token=access_token,
            refresh_token=refresh_token,
            access_expires_at=access_expires_at,
            refresh_expires_at=refresh_expires_at,
        )
        logger.info("QuickBooks Sandbox connected successfully for realm: %s", realm_id)
    finally:
        conn.close()

    frontend_url = os.getenv("FRONTEND_URL", "http://localhost:5173").strip().rstrip("/")
    # If request was via browser, redirect to frontend with success
    if "text/html" in request.headers.get("Accept", ""):
        resp = redirect(f"{frontend_url}/?qbo_connected=true&realmId={realm_id}")
    else:
        resp = jsonify({
            "success": True,
            "message": "QuickBooks Online Sandbox successfully connected and tokens encrypted.",
            "realm_id": realm_id,
        })
    resp.delete_cookie(OAUTH_STATE_COOKIE, path="/api/quickbooks")
    return resp


@quickbooks_bp.get("/status")
def status():
    """
    Check current QuickBooks Online connection status and realm ID.
    Never exposes token values.
    """
    conn = get_db_connection()
    try:
        tokens = get_tokens(conn, decrypt=False)
        if not tokens:
            return jsonify({"connected": False}), 200

        return jsonify({
            "connected": True,
            "realm_id": tokens["realm_id"],
            "access_expires_at": tokens["access_expires_at"].isoformat() if tokens["access_expires_at"] else None,
            "updated_at": tokens["updated_at"].isoformat() if tokens["updated_at"] else None,
        }), 200
    finally:
        conn.close()


@quickbooks_bp.get("/company-info")
def company_info():
    """
    Fetch and display QuickBooks Online Company Info.
    Decrypted token is used in-memory for the Intuit API request.
    """
    conn = get_db_connection()
    try:
        info = get_company_info(conn)
        # Return sanitized company information without tokens
        safe_info = {
            "CompanyName": info.get("CompanyName"),
            "LegalName": info.get("LegalName"),
            "CompanyAddr": info.get("CompanyAddr"),
            "CustomerCommunicationEmailAddr": info.get("CustomerCommunicationEmailAddr"),
            "PrimaryPhone": info.get("PrimaryPhone"),
            "FiscalYearStartMonth": info.get("FiscalYearStartMonth"),
            "Country": info.get("Country"),
            "SupportedLanguages": info.get("SupportedLanguages"),
        }
        return jsonify({"success": True, "company_info": safe_info}), 200
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400
    finally:
        conn.close()


@quickbooks_bp.post("/disconnect")
def disconnect():
    """Disconnect QuickBooks Online by clearing stored tokens."""
    conn = get_db_connection()
    try:
        deleted = delete_tokens(conn)
        return jsonify({"success": True, "message": "QuickBooks disconnected.", "deleted": deleted}), 200
    finally:
        conn.close()


# ============================================================
# QUICKBOOKS CUSTOMER SYNCHRONIZATION ENDPOINTS (ADMIN-ONLY)
# ============================================================

@quickbooks_bp.post("/customers/sync")
@require_role("ADMIN")
def sync_all_customers():
    """
    Synchronize all AquaFoods customers to QuickBooks Online Sandbox.
    Admin-only endpoint.
    """
    conn = get_db_connection()
    try:
        tokens = get_tokens(conn, decrypt=False)
        if not tokens:
            return jsonify({
                "success": False,
                "error": "QuickBooks Online is not connected. Please connect QuickBooks first.",
            }), 400

        realm_id = tokens["realm_id"].strip()
        summary = sync_all_customers_to_qbo(connection=conn, realm_id=realm_id)

        return jsonify({
            "success": True,
            "data": summary,
        }), 200

    except Exception as exc:
        logger.error("Failed to run batch customer synchronization: %s", exc)
        return jsonify({
            "success": False,
            "error": f"Batch synchronization failed: {exc}",
        }), 500
    finally:
        conn.close()


@quickbooks_bp.post("/customers/<customer_id>/sync")
@require_role("ADMIN")
def sync_single_customer(customer_id: str):
    """
    Synchronize a single AquaFoods customer to QuickBooks Online Sandbox.
    Returns 404 if customer_id does not exist in AquaFoods.
    Admin-only endpoint.
    """
    clean_id = (customer_id or "").strip()
    if not clean_id:
        return jsonify({"success": False, "error": "Customer ID is required."}), 400

    conn = get_db_connection()
    try:
        # Check if customer exists in AquaFoods PostgreSQL
        customer = get_customer_by_id(conn, clean_id)
        if not customer:
            return jsonify({
                "success": False,
                "error": f"AquaFoods customer '{clean_id}' not found.",
            }), 404

        tokens = get_tokens(conn, decrypt=False)
        if not tokens:
            return jsonify({
                "success": False,
                "error": "QuickBooks Online is not connected. Please connect QuickBooks first.",
            }), 400

        realm_id = tokens["realm_id"].strip()
        result = sync_customer_to_qbo(
            connection=conn,
            customer=customer,
            realm_id=realm_id,
        )

        status_code = 200 if result.get("status") != "failed" else 400
        return jsonify({
            "success": result.get("status") != "failed",
            "data": result,
        }), status_code

    except Exception as exc:
        logger.error("Failed to sync customer %s to QuickBooks: %s", clean_id, exc)
        return jsonify({
            "success": False,
            "error": f"Synchronization failed: {exc}",
        }), 500
    finally:
        conn.close()


@quickbooks_bp.get("/customers")
@require_role("ADMIN")
def list_qbo_customers():
    """
    Retrieve customers from the connected QuickBooks Online Sandbox.
    Supports pagination via 'limit' (or 'max_results') and 'start_position' (or 'page').
    Admin-only endpoint.
    """
    conn = get_db_connection()
    try:
        tokens = get_tokens(conn, decrypt=False)
        if not tokens:
            return jsonify({
                "success": False,
                "error": "QuickBooks Online is not connected. Please connect QuickBooks first.",
            }), 400

        realm_id = tokens["realm_id"].strip()

        # Parse and validate pagination parameters
        try:
            limit = int(request.args.get("limit") or request.args.get("max_results") or 50)
            if limit < 1:
                limit = 50
            limit = min(limit, 1000)
        except (ValueError, TypeError):
            limit = 50

        try:
            start_pos = int(request.args.get("start_position") or request.args.get("page") or 1)
            if start_pos < 1:
                start_pos = 1
        except (ValueError, TypeError):
            start_pos = 1

        query = f"select * from Customer startPosition {start_pos} maxResults {limit}"
        resp = execute_qbo_request(
            connection=conn,
            endpoint=f"query?query={query}",
            method="GET",
            realm_id=realm_id,
        )

        raw_customers = resp.get("QueryResponse", {}).get("Customer", [])

        # Sanitize customer records to never expose private tokens or credentials
        safe_customers = []
        for c in raw_customers:
            safe_customers.append({
                "id": str(c.get("Id", "")),
                "sync_token": str(c.get("SyncToken", "")),
                "display_name": c.get("DisplayName", ""),
                "company_name": c.get("CompanyName", ""),
                "active": bool(c.get("Active", True)),
                "email": (c.get("PrimaryEmailAddr", {}) or {}).get("Address", ""),
                "phone": (c.get("PrimaryPhone", {}) or {}).get("FreeFormNumber", ""),
                "balance": float(c.get("Balance", 0.0) or 0.0),
                "created_time": (c.get("MetaData", {}) or {}).get("CreateTime", ""),
                "updated_time": (c.get("MetaData", {}) or {}).get("LastUpdatedTime", ""),
            })

        return jsonify({
            "success": True,
            "realm_id": realm_id,
            "count": len(safe_customers),
            "start_position": start_pos,
            "limit": limit,
            "customers": safe_customers,
        }), 200

    except Exception as exc:
        logger.error("Failed to list QuickBooks customers: %s", exc)
        return jsonify({
            "success": False,
            "error": f"Failed to retrieve QuickBooks customers: {exc}",
        }), 500
    finally:
        conn.close()


# ============================================================
# QUICKBOOKS PRODUCT / ITEM MAPPING & OUTBOX (ADMIN-ONLY)
# ============================================================

@quickbooks_bp.get("/items")
@require_role("ADMIN")
def list_items():
    """Retrieve active sellable Items from connected QuickBooks Online Sandbox."""
    conn = get_db_connection()
    try:
        try:
            limit = int(request.args.get("limit") or 100)
        except (ValueError, TypeError):
            limit = 100
        try:
            start_pos = int(request.args.get("start_position") or 1)
        except (ValueError, TypeError):
            start_pos = 1

        realm_id, items = list_qbo_items(conn, limit=limit, start_position=start_pos)
        return jsonify({
            "success": True,
            "realm_id": realm_id,
            "count": len(items),
            "items": items,
        }), 200
    except RuntimeError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    except Exception as exc:
        logger.error("Failed to list QuickBooks items: %s", exc)
        return jsonify({"success": False, "error": f"Failed to retrieve QuickBooks items: {exc}"}), 500
    finally:
        conn.close()


@quickbooks_bp.post("/products/sync")
@require_role("ADMIN")
def sync_all_products():
    """Synchronize all AquaFoods products to QuickBooks Online Items. Admin-only."""
    conn = get_db_connection()
    try:
        tokens = get_tokens(conn, decrypt=False)
        if not tokens:
            return jsonify({
                "success": False,
                "error": "QuickBooks Online is not connected. Please connect QuickBooks first.",
            }), 400
        realm_id = tokens["realm_id"].strip()
        summary = sync_all_products_to_qbo(conn, realm_id=realm_id)
        return jsonify({"success": True, "data": summary}), 200
    except Exception as exc:
        logger.error("Failed batch product QuickBooks sync: %s", exc)
        return jsonify({"success": False, "error": f"Product sync failed: {exc}"}), 500
    finally:
        conn.close()


@quickbooks_bp.post("/products/<product_id>/sync")
@require_role("ADMIN")
def sync_single_product(product_id: str):
    """Synchronize a single AquaFoods product to a QuickBooks Online Item. Admin-only."""
    clean_id = (product_id or "").strip()
    if not clean_id:
        return jsonify({"success": False, "error": "Product ID is required."}), 400

    conn = get_db_connection()
    try:
        product = get_product_by_id(conn, clean_id)
        if not product:
            return jsonify({"success": False, "error": f"AquaFoods product '{clean_id}' not found."}), 404
        tokens = get_tokens(conn, decrypt=False)
        if not tokens:
            return jsonify({
                "success": False,
                "error": "QuickBooks Online is not connected. Please connect QuickBooks first.",
            }), 400
        realm_id = tokens["realm_id"].strip()
        result = sync_product_to_qbo(conn, product=product, realm_id=realm_id)
        status_code = 200 if result.get("status") != "failed" else 400
        return jsonify({"success": result.get("status") != "failed", "data": result}), status_code
    except Exception as exc:
        logger.error("Failed to sync product %s to QuickBooks: %s", clean_id, exc)
        return jsonify({"success": False, "error": f"Product sync failed: {exc}"}), 500
    finally:
        conn.close()


@quickbooks_bp.put("/products/<product_id>/mapping")
@quickbooks_bp.post("/products/<product_id>/mapping")
@require_role("ADMIN")
def set_product_mapping(product_id: str):
    """Explicitly map or clear an AquaFoods product's QuickBooks Item ID. Admin-only."""
    clean_id = (product_id or "").strip()
    payload = request.get_json(silent=True) or {}
    qbo_item_id = payload.get("qbo_item_id")

    conn = get_db_connection()
    try:
        result = map_product_to_qbo_item(conn, clean_id, qbo_item_id=qbo_item_id)
        return jsonify({"success": True, "data": result}), 200
    except ValueError as exc:
        msg = str(exc)
        return jsonify({"success": False, "error": msg}), 404 if "AquaFoods product" in msg else 400
    except RuntimeError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    except Exception as exc:
        logger.error("Failed to map product %s: %s", clean_id, exc)
        return jsonify({"success": False, "error": f"Failed to map product: {exc}"}), 500
    finally:
        conn.close()


@quickbooks_bp.get("/outbox")
@require_role("ADMIN")
def get_outbox_jobs():
    """List QuickBooks outbox jobs and sync state for Admin monitoring."""
    status_filter = (request.args.get("status") or "").strip().upper() or None
    conn = get_db_connection()
    try:
        jobs = _load_quickbooks_outbox(conn, status=status_filter)
        sync_state = _load_quickbooks_sync_state(conn)
        return jsonify({
            "success": True,
            "count": len(jobs),
            "jobs": jobs,
            "sync_state": sync_state,
        }), 200
    finally:
        conn.close()


@quickbooks_bp.post("/invoices/sync-pending")
@require_role("ADMIN")
def sync_pending_invoices():
    """Run a single outbox worker batch for due QuickBooks invoice sync jobs. Admin-only."""
    payload = request.get_json(silent=True) or {}
    try:
        max_jobs = max(1, min(int(payload.get("max_jobs") or 25), 100))
    except (ValueError, TypeError):
        max_jobs = 25

    try:
        summary = run_worker_once(get_db_connection, worker_id="admin-api-batch", max_jobs=max_jobs)
        try:
            from .routes import refresh_runtime_data
            refresh_runtime_data()
        except Exception:
            pass
        return jsonify({"success": True, "data": summary}), 200
    except Exception as exc:
        logger.error("Failed pending invoice outbox pass: %s", exc)
        return jsonify({"success": False, "error": f"Outbox processing failed: {exc}"}), 500


@quickbooks_bp.post("/payments/sync")
@require_role("ADMIN")
def sync_payments():
    """
    Synchronize payments from connected QuickBooks Sandbox company.
    Admin-only endpoint. Supports ?full=true and ?payment_id=<id>.
    Acquires shared PostgreSQL advisory lock 847291038592 to prevent race conditions.
    """
    from ..services.qbo_payment_sync import sync_all_payments_from_qbo, sync_single_payment_by_id
    from ..services.qbo_outbox_worker import execute_with_payment_lock

    full_sync = (request.args.get("full") or "").strip().lower() in ("true", "1", "yes")
    specific_payment_id = (request.args.get("payment_id") or "").strip() or None

    def _run_sync():
        conn = get_db_connection()
        try:
            if specific_payment_id:
                return sync_single_payment_by_id(conn, specific_payment_id)
            else:
                return sync_all_payments_from_qbo(conn, full_sync=full_sync)
        finally:
            conn.close()

    try:
        summary = execute_with_payment_lock(_run_sync)
        if summary.get("locked"):
            return jsonify({
                "success": False,
                "error": "Payment synchronization is currently in progress by another worker.",
                "data": summary,
            }), 409

        try:
            from .routes import refresh_runtime_data
            refresh_runtime_data()
        except Exception:
            pass

        return jsonify({"success": True, "data": summary}), 200
    except Exception as exc:
        logger.error("Failed QuickBooks payment sync: %s", exc)
        return jsonify({"success": False, "error": f"Payment sync failed: {exc}"}), 500


@quickbooks_bp.get("/payments/sync-state")
@require_role("ADMIN")
def get_payment_sync_state():
    """Get latest payment synchronization state and progress."""
    conn = get_db_connection()
    try:
        rows = _load_quickbooks_sync_state(conn)
        pay_state = next((s for s in rows if s.get("entity_type") == "PAYMENT"), None)
        return jsonify({
            "success": True,
            "sync_state": pay_state,
        }), 200
    finally:
        conn.close()


@quickbooks_bp.post("/payments/<payment_id>/sync")
@require_role("ADMIN")
def sync_specific_payment(payment_id):
    """
    Reconcile or synchronize a single QuickBooks payment by ID. Admin-only.
    Acquires shared PostgreSQL advisory lock 847291038592 to prevent race conditions.
    """
    from ..services.qbo_payment_sync import sync_single_payment_by_id
    from ..services.qbo_outbox_worker import execute_with_payment_lock

    def _run_single_sync():
        conn = get_db_connection()
        try:
            return sync_single_payment_by_id(conn, payment_id)
        finally:
            conn.close()

    try:
        summary = execute_with_payment_lock(_run_single_sync)
        if summary.get("locked"):
            return jsonify({
                "success": False,
                "error": "Payment synchronization is currently in progress by another worker.",
                "data": summary,
            }), 409

        try:
            from .routes import refresh_runtime_data
            refresh_runtime_data()
        except Exception:
            pass
        return jsonify({"success": True, "data": summary}), 200
    except Exception as exc:
        logger.error("Failed to sync payment %s: %s", payment_id, exc)
        return jsonify({"success": False, "error": f"Failed to sync payment {payment_id}: {exc}"}), 500


