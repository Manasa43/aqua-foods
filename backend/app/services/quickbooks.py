"""
QuickBooks Online API client service.
Handles Intuit OAuth 2.0 token management, automatic token refresh,
and authenticated QuickBooks Online API calls (Company Info, Invoices, Customers).
"""

import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

import requests

from ..database.quickbooks import get_tokens, save_tokens
from ..database.repository import (
    _load_customers,
    _load_products,
    get_product_by_id,
    update_customer_qbo_mapping,
    update_product_qbo_mapping,
)

logger = logging.getLogger("aquafoods.services.quickbooks")

__all__ = [
    "get_api_base_url",
    "get_client_credentials",
    "refresh_qbo_tokens",
    "execute_qbo_request",
    "get_company_info",
    "find_qbo_customer",
    "create_qbo_customer",
    "sync_customer_to_qbo",
    "sync_all_customers_to_qbo",
    "list_qbo_items",
    "find_qbo_item",
    "create_qbo_item",
    "map_product_to_qbo_item",
    "sync_product_to_qbo",
    "sync_all_products_to_qbo",
]

INTUIT_TOKEN_URL = "https://oauth.platform.intuit.com/oauth2/v1/tokens/bearer"
SANDBOX_API_BASE_URL = "https://sandbox-quickbooks.api.intuit.com"
PRODUCTION_API_BASE_URL = "https://quickbooks.api.intuit.com"


def get_api_base_url() -> str:
    """Determine the Intuit API base URL based on QBO_ENVIRONMENT configuration."""
    env = os.getenv("QBO_ENVIRONMENT", "sandbox").strip().lower()
    return SANDBOX_API_BASE_URL if env != "production" else PRODUCTION_API_BASE_URL


def get_client_credentials() -> Tuple[str, str]:
    """Retrieve Client ID and Client Secret from environment."""
    client_id = os.getenv("QBO_CLIENT_ID", "").strip()
    client_secret = os.getenv("QBO_CLIENT_SECRET", "").strip()
    if not client_id or not client_secret:
        raise RuntimeError(
            "QuickBooks API credentials (QBO_CLIENT_ID / QBO_CLIENT_SECRET) are missing."
        )
    return client_id, client_secret


def _is_token_expired(expires_at: Any, buffer_seconds: int = 60) -> bool:
    """Safely check if an expiration timestamp is expired or within buffer_seconds of expiring."""
    if not expires_at:
        return True
    try:
        if isinstance(expires_at, str):
            cleaned = expires_at.strip().replace("Z", "+00:00")
            parsed = datetime.fromisoformat(cleaned)
            expires_at = parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        elif isinstance(expires_at, (int, float)):
            expires_at = datetime.fromtimestamp(expires_at, tz=timezone.utc)
        if isinstance(expires_at, datetime):
            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=timezone.utc)
            now = datetime.now(timezone.utc)
            return (expires_at - now).total_seconds() < buffer_seconds
    except Exception:
        return True
    return True


def refresh_qbo_tokens(connection, realm_id: Optional[str] = None) -> Dict[str, Any]:
    """
    Refresh expired QuickBooks Online OAuth tokens using the stored refresh token.
    The refreshed tokens are securely encrypted using Fernet before saving to PostgreSQL.
    Returns the updated record with decrypted tokens for immediate caller use.
    """
    token_record = get_tokens(connection, realm_id=realm_id, decrypt=True)
    if not token_record:
        raise RuntimeError(
            "Cannot refresh tokens: No QuickBooks token record found in PostgreSQL."
        )

    current_realm_id = token_record["realm_id"].strip()
    current_refresh_token = token_record["refresh_token"].strip()

    client_id, client_secret = get_client_credentials()

    headers = {
        "Accept": "application/json",
        "Content-Type": "application/x-www-form-urlencoded",
    }
    payload = {
        "grant_type": "refresh_token",
        "refresh_token": current_refresh_token,
    }

    logger.info("Requesting refreshed OAuth tokens from Intuit for realm: %s", current_realm_id)

    response = requests.post(
        INTUIT_TOKEN_URL,
        headers=headers,
        data=payload,
        auth=(client_id, client_secret),
        timeout=15,
    )

    if not response.ok:
        logger.error(
            "Failed to refresh QuickBooks OAuth tokens. HTTP %s: %s",
            response.status_code,
            response.text[:200],
        )
        raise RuntimeError(
            f"Intuit token refresh failed with HTTP {response.status_code}. "
            "Re-authorization may be required."
        )

    token_data = response.json()
    new_access_token = token_data.get("access_token")
    new_refresh_token = token_data.get("refresh_token")
    expires_in = int(token_data.get("expires_in", 3600))
    x_refresh_expires_in = int(token_data.get("x_refresh_token_expires_in", 8726400))

    if not new_access_token or not new_refresh_token:
        raise RuntimeError("Intuit refresh response missing required tokens.")

    now = datetime.now(timezone.utc)
    access_expires_at = now + timedelta(seconds=expires_in)
    refresh_expires_at = now + timedelta(seconds=x_refresh_expires_in)

    # Save to PostgreSQL - save_tokens() automatically encrypts tokens with Fernet
    updated_record = save_tokens(
        connection=connection,
        realm_id=current_realm_id,
        access_token=new_access_token.strip(),
        refresh_token=new_refresh_token.strip(),
        access_expires_at=access_expires_at,
        refresh_expires_at=refresh_expires_at,
        token_id=token_record.get("id"),
    )

    logger.info("QuickBooks tokens refreshed and re-encrypted successfully in PostgreSQL.")
    return updated_record


def execute_qbo_request(
    connection,
    endpoint: str,
    method: str = "GET",
    realm_id: Optional[str] = None,
    params: Optional[Dict[str, Any]] = None,
    json_data: Optional[Dict[str, Any]] = None,
    extra_headers: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """
    Execute an authenticated API request to QuickBooks Online.
    Handles token retrieval, decryption, auto-refresh if expired, and 401 retry.
    """
    token_record = get_tokens(connection, realm_id=realm_id, decrypt=True)
    if not token_record:
        raise RuntimeError(
            "QuickBooks Online is not connected. No tokens found in PostgreSQL. "
            "Please complete OAuth authorization first."
        )

    current_realm_id = token_record["realm_id"].strip()
    access_expires_at = token_record.get("access_expires_at")

    # If access token is expired or within 60 seconds of expiration, refresh proactively
    if _is_token_expired(access_expires_at, buffer_seconds=60):
        logger.info("Access token expired or near expiry. Proactively refreshing tokens.")
        token_record = refresh_qbo_tokens(connection, realm_id=current_realm_id)

    access_token = token_record.get("access_token")
    if not access_token:
        raise RuntimeError("Decrypted QuickBooks access token is missing or empty.")

    base_url = get_api_base_url()
    clean_endpoint = endpoint.lstrip("/")
    url = f"{base_url}/v3/company/{current_realm_id}/{clean_endpoint}"

    headers = {
        "Authorization": f"Bearer {access_token}",
        "Accept": "application/json",
        "Content-Type": "application/json",
    }
    if extra_headers:
        headers.update(extra_headers)

    req_kwargs: Dict[str, Any] = {
        "method": method,
        "url": url,
        "headers": headers,
        "params": params,
        "timeout": 20,
    }
    if json_data is not None:
        req_kwargs["json"] = json_data

    response = requests.request(**req_kwargs)

    # Handle expired access token 401 response with one-time retry
    if response.status_code == 401:
        logger.warning("Received 401 Unauthorized from Intuit. Attempting token refresh.")
        token_record = refresh_qbo_tokens(connection, realm_id=current_realm_id)
        refreshed_at = token_record.get("access_token")
        if not refreshed_at:
            raise RuntimeError("Refreshed access token is missing.")
        headers["Authorization"] = f"Bearer {refreshed_at}"
        response = requests.request(**req_kwargs)

    if not response.ok:
        logger.error(
            "QuickBooks API call failed: %s %s -> HTTP %s",
            method,
            endpoint,
            response.status_code,
        )
        raise RuntimeError(
            f"QuickBooks API call failed with HTTP {response.status_code}: {response.text[:200]}"
        )

    data = response.json()
    return data if isinstance(data, dict) else {}


def get_company_info(connection, realm_id: Optional[str] = None) -> Dict[str, Any]:
    """
    Fetch Company Information from QuickBooks Online Sandbox.
    Calls GET /v3/company/<realmId>/companyinfo/<realmId>.
    """
    token_record = get_tokens(connection, realm_id=realm_id, decrypt=True)
    if not token_record:
        raise RuntimeError("No QuickBooks tokens stored in PostgreSQL.")

    target_realm = token_record["realm_id"].strip()
    response = execute_qbo_request(
        connection=connection,
        endpoint=f"companyinfo/{target_realm}",
        method="GET",
        realm_id=target_realm,
    )
    company_info = response.get("CompanyInfo", {})
    return company_info if isinstance(company_info, dict) else {}


# ============================================================
# CUSTOMER SYNCHRONIZATION HELPERS & SERVICES
# ============================================================

def _escape_qbo_query_string(val: str) -> str:
    """Escape special characters in QuickBooks SQL query strings."""
    return val.replace("\\", "\\\\").replace("'", "\\'")


def find_qbo_customer(
    connection,
    name: str,
    email: Optional[str] = None,
    realm_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Search QuickBooks Online Sandbox for an existing customer matching by DisplayName or Email.
    Returns a dict with:
      status: 'exact_match' | 'none' | 'ambiguous' | 'inactive_match'
      customer: Optional[Dict[str, Any]] (the matched customer object)
      candidates: List[Dict[str, Any]] (ambiguous candidates)
      message: str
    Never links automatically if matches are ambiguous.
    """
    clean_name = (name or "").strip()
    clean_email = (email or "").strip().lower()

    if not clean_name and not clean_email:
        return {
            "status": "none",
            "customer": None,
            "candidates": [],
            "message": "Both name and email are empty.",
        }

    # 1. Search by DisplayName first (case-insensitive in QBO query)
    if clean_name:
        escaped_name = _escape_qbo_query_string(clean_name)
        query = f"select * from Customer where DisplayName = '{escaped_name}'"
        response = execute_qbo_request(
            connection=connection,
            endpoint=f"query?query={query}",
            method="GET",
            realm_id=realm_id,
        )
        candidates = response.get("QueryResponse", {}).get("Customer", [])

        if len(candidates) == 1:
            cust = candidates[0]
            is_active = cust.get("Active", True)
            if not is_active:
                return {
                    "status": "inactive_match",
                    "customer": cust,
                    "candidates": candidates,
                    "message": f"Customer '{clean_name}' exists in QuickBooks but is inactive.",
                }

            # If email is provided, check if it contradicts QBO customer email
            qbo_email = (
                cust.get("PrimaryEmailAddr", {}).get("Address", "") or ""
            ).strip().lower()
            if clean_email and qbo_email and clean_email != qbo_email:
                logger.warning(
                    "Customer name match found ('%s'), but emails differ ('%s' vs '%s'). Flagging as ambiguous.",
                    clean_name,
                    clean_email,
                    qbo_email,
                )
                return {
                    "status": "ambiguous",
                    "customer": None,
                    "candidates": candidates,
                    "message": f"Matching name found but email differs ('{clean_email}' vs '{qbo_email}').",
                }

            return {
                "status": "exact_match",
                "customer": cust,
                "candidates": candidates,
                "message": f"Exact customer match found for '{clean_name}'.",
            }
        elif len(candidates) > 1:
            return {
                "status": "ambiguous",
                "customer": None,
                "candidates": candidates,
                "message": f"Multiple customers found in QuickBooks with name '{clean_name}'.",
            }

    # 2. If no name match and email is provided, search by PrimaryEmailAddr
    if clean_email:
        escaped_email = _escape_qbo_query_string(clean_email)
        query = f"select * from Customer where PrimaryEmailAddr = '{escaped_email}'"
        response = execute_qbo_request(
            connection=connection,
            endpoint=f"query?query={query}",
            method="GET",
            realm_id=realm_id,
        )
        email_candidates = response.get("QueryResponse", {}).get("Customer", [])

        if len(email_candidates) == 1:
            cust = email_candidates[0]
            qbo_name = (cust.get("DisplayName") or "").strip().lower()
            if clean_name and clean_name.lower() == qbo_name:
                return {
                    "status": "exact_match",
                    "customer": cust,
                    "candidates": email_candidates,
                    "message": f"Exact match found by email and name for '{clean_name}'.",
                }
            elif clean_name and clean_name.lower() != qbo_name:
                return {
                    "status": "ambiguous",
                    "customer": None,
                    "candidates": email_candidates,
                    "message": (
                        f"Customer found by email '{clean_email}', but name differs "
                        f"('{clean_name}' vs '{cust.get('DisplayName')}')."
                    ),
                }
            else:
                return {
                    "status": "exact_match",
                    "customer": cust,
                    "candidates": email_candidates,
                    "message": f"Match found by email '{clean_email}'.",
                }
        elif len(email_candidates) > 1:
            return {
                "status": "ambiguous",
                "customer": None,
                "candidates": email_candidates,
                "message": f"Multiple customers found in QuickBooks with email '{clean_email}'.",
            }

    return {
        "status": "none",
        "customer": None,
        "candidates": [],
        "message": f"No matching customer found in QuickBooks for '{clean_name}'.",
    }


def create_qbo_customer(
    connection,
    customer_data: Dict[str, Any],
    realm_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Create a new Customer in QuickBooks Online Sandbox.
    Handles duplicate name error 6240 safely by retrieving or reactivating
    the existing QuickBooks entity rather than failing or creating duplicates.
    """
    name = (customer_data.get("name") or "").strip()
    if not name:
        raise ValueError("Customer name is required to create a QuickBooks customer.")

    email = (customer_data.get("email") or "").strip()
    phone = (customer_data.get("phone") or customer_data.get("contact") or "").strip()
    address = (customer_data.get("address") or "").strip()

    payload: Dict[str, Any] = {
        "DisplayName": name,
    }
    if email:
        payload["PrimaryEmailAddr"] = {"Address": email}
    if phone:
        payload["PrimaryPhone"] = {"FreeFormNumber": phone}
    if address:
        payload["BillAddr"] = {"Line1": address}

    try:
        response = execute_qbo_request(
            connection=connection,
            endpoint="customer",
            method="POST",
            realm_id=realm_id,
            json_data=payload,
        )
        created_customer = response.get("Customer", {})
        if not created_customer or not created_customer.get("Id"):
            raise RuntimeError("QuickBooks customer creation returned no Customer Id.")
        logger.info(
            "Successfully created QuickBooks customer '%s' (ID: %s)",
            name,
            created_customer.get("Id"),
        )
        return created_customer

    except RuntimeError as error:
        err_str = str(error)
        if "6240" in err_str or "duplicate name" in err_str.lower():
            logger.warning(
                "QuickBooks error 6240 encountered for customer '%s'. Attempting safe resolution.",
                name,
            )
            search = find_qbo_customer(
                connection=connection,
                name=name,
                email=email,
                realm_id=realm_id,
            )
            if search["status"] == "exact_match" and search.get("customer"):
                logger.info(
                    "Resolved 6240 by matching existing active QuickBooks customer (ID: %s)",
                    search["customer"].get("Id"),
                )
                return search["customer"]

            if search["status"] == "inactive_match" and search.get("customer"):
                existing = search["customer"]
                raise RuntimeError(
                    f"QuickBooks error 6240: Customer '{name}' exists in QuickBooks (ID: {existing.get('Id')}) "
                    "but is inactive. Inactive customers cannot be automatically reactivated without explicit Admin approval."
                )

            if search["status"] == "ambiguous":
                raise RuntimeError(
                    f"QuickBooks error 6240: Duplicate name exists for '{name}', but matching candidate is ambiguous."
                )

            raise RuntimeError(
                f"QuickBooks error 6240: Duplicate name exists for '{name}', but existing customer could not be safely resolved."
            )

        raise


def sync_customer_to_qbo(
    connection,
    customer: Dict[str, Any],
    realm_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Synchronize a single AquaFoods customer record to QuickBooks Online Sandbox.
    Workflow:
      1. Determine and verify the target Realm ID.
      2. If already mapped to the current Realm ID, verify with QBO API.
         If valid -> return already_synced.
         If invalid (404/deleted in QBO) -> clear mapping and re-sync.
      3. Search QBO for existing customer (DisplayName or Email).
         If exact match -> link existing ID and save mapping.
         If ambiguous -> skip automatic link and return ambiguous status.
         If not found -> create new QBO customer and save mapping.
      4. Persist mapping to PostgreSQL using update_customer_qbo_mapping().
      5. Safely update runtime in-memory list if present.
    """
    customer_id = customer.get("id")
    customer_name = (customer.get("name") or "").strip()
    customer_email = customer.get("email")

    if not customer_id or not customer_name:
        return {
            "status": "failed",
            "action": "none",
            "customer_id": customer_id,
            "error": "Customer ID and name are required for QuickBooks synchronization.",
        }

    # 1. Resolve active Realm ID
    if not realm_id:
        token_record = get_tokens(connection, decrypt=False)
        if not token_record:
            return {
                "status": "failed",
                "action": "none",
                "customer_id": customer_id,
                "error": "QuickBooks Online is not connected. No tokens found in PostgreSQL.",
            }
        active_realm_id = token_record["realm_id"].strip()
    else:
        active_realm_id = realm_id.strip()

    saved_qbo_id = customer.get("qbo_customer_id")
    saved_realm_id = customer.get("qbo_realm_id")

    # 2. Check existing mapping
    if saved_qbo_id and saved_realm_id == active_realm_id:
        try:
            resp = execute_qbo_request(
                connection=connection,
                endpoint=f"customer/{saved_qbo_id}",
                method="GET",
                realm_id=active_realm_id,
            )
            qbo_cust = resp.get("Customer", {})
            if qbo_cust and qbo_cust.get("Id") == str(saved_qbo_id):
                return {
                    "status": "already_synced",
                    "action": "verified_existing_link",
                    "customer_id": customer_id,
                    "qbo_customer_id": str(saved_qbo_id),
                    "qbo_realm_id": active_realm_id,
                    "display_name": qbo_cust.get("DisplayName", customer_name),
                }
        except RuntimeError as err:
            err_msg = str(err).lower()
            # Clear stale mapping ONLY after confirmed QBO 404 Object Not Found
            if "404" in err_msg or "object not found" in err_msg:
                logger.warning(
                    "Customer '%s' has saved QBO ID '%s' that no longer exists (404 Not Found) in Realm '%s'. Clearing invalid mapping.",
                    customer_name,
                    saved_qbo_id,
                    active_realm_id,
                )
                update_customer_qbo_mapping(connection, customer_id, None, None)
                connection.commit()
                try:
                    from ..api.routes import sync_runtime_customer_qbo_id
                    sync_runtime_customer_qbo_id(customer_id, None, None)
                except Exception:
                    pass
            else:
                return {
                    "status": "failed",
                    "action": "verify_failed",
                    "customer_id": customer_id,
                    "error": f"Failed to verify customer with QuickBooks: {err}",
                }

    # 3. Search for existing QBO customer
    try:
        search_result = find_qbo_customer(
            connection=connection,
            name=customer_name,
            email=customer_email,
            realm_id=active_realm_id,
        )
    except Exception as err:
        return {
            "status": "failed",
            "action": "search_failed",
            "customer_id": customer_id,
            "error": f"Failed while querying QuickBooks for customer: {err}",
        }

    target_qbo_customer = None
    sync_action = "none"

    if search_result["status"] == "exact_match":
        target_qbo_customer = search_result["customer"]
        sync_action = "matched_existing"
        logger.info(
            "Found existing QuickBooks customer '%s' (ID: %s) for AquaFoods customer '%s'",
            target_qbo_customer.get("DisplayName"),
            target_qbo_customer.get("Id"),
            customer_name,
        )
    elif search_result["status"] == "ambiguous":
        return {
            "status": "ambiguous",
            "action": "skipped_ambiguous",
            "customer_id": customer_id,
            "name": customer_name,
            "candidates_count": len(search_result.get("candidates", [])),
            "message": search_result.get("message", "Ambiguous matches found in QuickBooks."),
        }
    elif search_result["status"] == "inactive_match":
        inactive_cust = search_result.get("customer") or {}
        return {
            "status": "inactive_match",
            "action": "skipped_inactive",
            "customer_id": customer_id,
            "name": customer_name,
            "qbo_customer_id": inactive_cust.get("Id"),
            "message": (
                f"Customer '{customer_name}' exists in QuickBooks (ID: {inactive_cust.get('Id')}) "
                "but is currently inactive. Inactive customers cannot be automatically reactivated without explicit Admin approval."
            ),
        }
    else:
        # None: create new customer
        try:
            target_qbo_customer = create_qbo_customer(
                connection=connection,
                customer_data=customer,
                realm_id=active_realm_id,
            )
            sync_action = "created_new"
        except Exception as err:
            return {
                "status": "failed",
                "action": "creation_failed",
                "customer_id": customer_id,
                "error": f"Failed to create customer in QuickBooks: {err}",
            }

    if not target_qbo_customer or not target_qbo_customer.get("Id"):
        return {
            "status": "failed",
            "action": "sync_failed",
            "customer_id": customer_id,
            "error": "QuickBooks customer record has no valid Id.",
        }

    qbo_id = str(target_qbo_customer["Id"]).strip()

    # 4. Save mapping in database
    try:
        update_customer_qbo_mapping(
            connection=connection,
            customer_id=customer_id,
            qbo_customer_id=qbo_id,
            qbo_realm_id=active_realm_id,
        )
        connection.commit()
    except Exception as err:
        connection.rollback()
        return {
            "status": "failed",
            "action": "db_persist_failed",
            "customer_id": customer_id,
            "error": f"Failed to save customer QuickBooks mapping in database: {err}",
        }

    # 5. Synchronize in-memory runtime if available
    try:
        from ..api.routes import sync_runtime_customer_qbo_id
        sync_runtime_customer_qbo_id(customer_id, qbo_id, active_realm_id)
    except Exception:
        pass

    return {
        "status": "synced",
        "action": sync_action,
        "customer_id": customer_id,
        "qbo_customer_id": qbo_id,
        "qbo_realm_id": active_realm_id,
        "display_name": target_qbo_customer.get("DisplayName", customer_name),
    }


def sync_all_customers_to_qbo(
    connection,
    realm_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Synchronize all AquaFoods customer records to QuickBooks Online Sandbox.
    Iterates through all customers, synchronizes each one, and returns an aggregate summary.
    """
    # 1. Resolve active Realm ID
    if not realm_id:
        token_record = get_tokens(connection, decrypt=False)
        if not token_record:
            return {
                "status": "failed",
                "error": "QuickBooks Online is not connected. No tokens found in PostgreSQL.",
                "total": 0,
                "synced": 0,
                "already_synced": 0,
                "ambiguous": 0,
                "failed": 0,
                "details": [],
            }
        active_realm_id = token_record["realm_id"].strip()
    else:
        active_realm_id = realm_id.strip()

    all_customers = _load_customers(connection)

    summary: Dict[str, Any] = {
        "status": "completed",
        "realm_id": active_realm_id,
        "total": len(all_customers),
        "synced": 0,
        "already_synced": 0,
        "ambiguous": 0,
        "inactive_match": 0,
        "failed": 0,
        "details": [],
    }

    for cust in all_customers:
        try:
            result = sync_customer_to_qbo(
                connection=connection,
                customer=cust,
                realm_id=active_realm_id,
            )
        except Exception as err:
            logger.error("Unexpected error synchronizing customer %s: %s", cust.get("id"), err)
            result = {
                "status": "failed",
                "customer_id": cust.get("id"),
                "error": f"Unexpected synchronization failure for customer {cust.get('id')}: {err}",
            }

        res_status = result.get("status")
        if res_status == "synced":
            summary["synced"] += 1
        elif res_status == "already_synced":
            summary["already_synced"] += 1
        elif res_status == "ambiguous":
            summary["ambiguous"] += 1
        elif res_status == "inactive_match":
            summary["inactive_match"] += 1
        elif res_status == "failed":
            summary["failed"] += 1

        summary["details"].append(result)

    return summary


# ============================================================
# PRODUCT / QUICKBOOKS ITEM MAPPING & SYNCHRONIZATION
# ============================================================

def _sync_runtime_product_safe(product_id: str, qbo_item_id: Optional[str], qbo_realm_id: Optional[str]) -> None:
    try:
        from ..api.routes import sync_runtime_product_qbo_id
        sync_runtime_product_qbo_id(product_id, qbo_item_id, qbo_realm_id)
    except Exception:
        pass


def _resolve_active_realm_id(connection, realm_id: Optional[str] = None) -> Optional[str]:
    if realm_id and realm_id.strip():
        return realm_id.strip()
    token_record = get_tokens(connection, decrypt=False)
    if not token_record:
        return None
    return token_record["realm_id"].strip()


def list_qbo_items(
    connection,
    realm_id: Optional[str] = None,
    limit: int = 100,
    start_position: int = 1,
) -> Tuple[str, List[Dict[str, Any]]]:
    """Fetch active sellable Items from connected QuickBooks company."""
    active_realm_id = _resolve_active_realm_id(connection, realm_id)
    if not active_realm_id:
        raise RuntimeError("QuickBooks Online is not connected. No tokens found in PostgreSQL.")

    safe_limit = max(1, min(int(limit or 100), 1000))
    safe_start = max(1, int(start_position or 1))
    query = f"select * from Item where Active = true startPosition {safe_start} maxResults {safe_limit}"
    resp = execute_qbo_request(
        connection=connection,
        endpoint=f"query?query={query}",
        method="GET",
        realm_id=active_realm_id,
    )
    raw_items = resp.get("QueryResponse", {}).get("Item", [])
    safe_items = []
    for item in raw_items:
        safe_items.append({
            "id": str(item.get("Id", "")),
            "sync_token": str(item.get("SyncToken", "")),
            "name": item.get("Name", ""),
            "sku": item.get("Sku", ""),
            "type": item.get("Type", ""),
            "unit_price": float(item.get("UnitPrice", 0.0) or 0.0),
            "active": bool(item.get("Active", True)),
            "description": item.get("Description", ""),
        })
    return active_realm_id, safe_items


def find_qbo_item(
    connection,
    name: str,
    realm_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Search QuickBooks Online for an existing Item by Name."""
    clean_name = (name or "").strip()
    if not clean_name:
        return {"status": "none", "item": None, "candidates": [], "message": "Product name is empty."}

    escaped_name = _escape_qbo_query_string(clean_name)
    query = f"select * from Item where Name = '{escaped_name}'"
    resp = execute_qbo_request(
        connection=connection,
        endpoint=f"query?query={query}",
        method="GET",
        realm_id=realm_id,
    )
    candidates = resp.get("QueryResponse", {}).get("Item", [])
    if len(candidates) == 1:
        item = candidates[0]
        if not item.get("Active", True):
            return {
                "status": "inactive_match",
                "item": item,
                "candidates": candidates,
                "message": f"Item '{clean_name}' exists in QuickBooks (ID: {item.get('Id')}) but is inactive.",
            }
        return {
            "status": "exact_match",
            "item": item,
            "candidates": candidates,
            "message": f"Matched existing QuickBooks Item '{item.get('Name')}'.",
        }
    if len(candidates) > 1:
        return {
            "status": "ambiguous",
            "item": None,
            "candidates": candidates,
            "message": f"Multiple QuickBooks Items matched '{clean_name}'.",
        }
    return {"status": "none", "item": None, "candidates": [], "message": "No matching QuickBooks Item found."}


def _get_default_income_account_ref(connection, realm_id: Optional[str] = None) -> Dict[str, str]:
    """Locate an active Income account in QuickBooks required for Item creation."""
    query = "select * from Account where AccountType = 'Income' maxResults 10"
    resp = execute_qbo_request(
        connection=connection,
        endpoint=f"query?query={query}",
        method="GET",
        realm_id=realm_id,
    )
    accounts = [a for a in resp.get("QueryResponse", {}).get("Account", []) if a.get("Active", True)]
    if not accounts:
        raise RuntimeError(
            "No active Income Account found in QuickBooks company to associate with new Product Item."
        )
    preferred = next(
        (a for a in accounts if "sale" in str(a.get("Name", "")).lower()),
        accounts[0],
    )
    return {
        "value": str(preferred["Id"]),
        "name": str(preferred.get("Name", "Sales")),
    }


def create_qbo_item(
    connection,
    product_data: Dict[str, Any],
    realm_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Create a sellable NonInventory/Service Item in QuickBooks Online for an AquaFoods product."""
    name = (product_data.get("name") or "").strip()
    if not name:
        raise ValueError("Product name is required to create a QuickBooks Item.")

    income_ref = _get_default_income_account_ref(connection, realm_id=realm_id)
    unit_price = float(product_data.get("price") or 0.0)
    desc_parts = [
        p for p in [product_data.get("specification"), product_data.get("category")] if p
    ]
    payload: Dict[str, Any] = {
        "Name": name[:100],
        "Type": "NonInventory",
        "UnitPrice": round(unit_price, 2),
        "IncomeAccountRef": income_ref,
        "Taxable": False,
    }
    if desc_parts:
        payload["Description"] = " | ".join(str(x) for x in desc_parts)[:1000]
    if product_data.get("id"):
        payload["Sku"] = str(product_data["id"])[:100]

    try:
        resp = execute_qbo_request(
            connection=connection,
            endpoint="item",
            method="POST",
            realm_id=realm_id,
            json_data=payload,
        )
        created = resp.get("Item", {})
        if not created or not created.get("Id"):
            raise RuntimeError("QuickBooks API returned unexpected empty Item response.")
        return created
    except RuntimeError as err:
        err_str = str(err)
        if "6240" in err_str or "Duplicate Name Exists Error" in err_str:
            search = find_qbo_item(connection, name=name, realm_id=realm_id)
            if search["status"] == "exact_match" and search.get("item"):
                return search["item"]
        raise


def map_product_to_qbo_item(
    connection,
    product_id: str,
    qbo_item_id: Optional[str] = None,
    realm_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Explicitly map (or clear mapping for) an AquaFoods product to a verified QuickBooks Item ID.
    Admin-only workflow. Validates item existence and active status in connected QuickBooks realm.
    """
    product = get_product_by_id(connection, product_id)
    if not product:
        raise ValueError(f"AquaFoods product '{product_id}' not found.")

    clean_item_id = str(qbo_item_id).strip() if qbo_item_id is not None and str(qbo_item_id).strip() else None

    if clean_item_id is None:
        update_product_qbo_mapping(connection, product_id, None, None)
        connection.commit()
        _sync_runtime_product_safe(product_id, None, None)
        return {
            "status": "unmapped",
            "product_id": product_id,
            "qbo_item_id": None,
            "qbo_realm_id": None,
        }

    active_realm_id = _resolve_active_realm_id(connection, realm_id)
    if not active_realm_id:
        raise RuntimeError("QuickBooks Online is not connected. Please connect QuickBooks first.")

    resp = execute_qbo_request(
        connection=connection,
        endpoint=f"item/{clean_item_id}",
        method="GET",
        realm_id=active_realm_id,
    )
    qbo_item = resp.get("Item", {})
    if not qbo_item or str(qbo_item.get("Id", "")) != clean_item_id:
        raise ValueError(f"QuickBooks Item '{clean_item_id}' not found in Realm '{active_realm_id}'.")
    if not qbo_item.get("Active", True):
        raise ValueError(
            f"QuickBooks Item '{qbo_item.get('Name')}' (ID: {clean_item_id}) is inactive and cannot be mapped."
        )

    update_product_qbo_mapping(connection, product_id, clean_item_id, active_realm_id)
    connection.commit()
    _sync_runtime_product_safe(product_id, clean_item_id, active_realm_id)

    return {
        "status": "mapped",
        "product_id": product_id,
        "product_name": product.get("name"),
        "qbo_item_id": clean_item_id,
        "qbo_realm_id": active_realm_id,
        "qbo_item_name": qbo_item.get("Name", ""),
    }


def sync_product_to_qbo(
    connection,
    product: Dict[str, Any],
    realm_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Synchronize an AquaFoods product with a QuickBooks Online Item (verify, match, or create)."""
    product_id = product.get("id")
    product_name = (product.get("name") or "").strip()
    if not product_id or not product_name:
        return {
            "status": "failed",
            "action": "none",
            "product_id": product_id,
            "error": "Product ID and name are required for QuickBooks synchronization.",
        }

    active_realm_id = _resolve_active_realm_id(connection, realm_id)
    if not active_realm_id:
        return {
            "status": "failed",
            "action": "none",
            "product_id": product_id,
            "error": "QuickBooks Online is not connected. No tokens found in PostgreSQL.",
        }

    saved_qbo_id = product.get("qbo_item_id")
    saved_realm_id = product.get("qbo_realm_id")

    if saved_qbo_id and saved_realm_id == active_realm_id:
        try:
            resp = execute_qbo_request(
                connection=connection,
                endpoint=f"item/{saved_qbo_id}",
                method="GET",
                realm_id=active_realm_id,
            )
            qbo_item = resp.get("Item", {})
            if qbo_item and str(qbo_item.get("Id")) == str(saved_qbo_id) and qbo_item.get("Active", True):
                return {
                    "status": "already_synced",
                    "action": "verified_existing_link",
                    "product_id": product_id,
                    "qbo_item_id": str(saved_qbo_id),
                    "qbo_realm_id": active_realm_id,
                    "qbo_item_name": qbo_item.get("Name", product_name),
                }
        except RuntimeError as err:
            err_msg = str(err).lower()
            if "404" in err_msg or "object not found" in err_msg:
                update_product_qbo_mapping(connection, product_id, None, None)
                connection.commit()
                _sync_runtime_product_safe(product_id, None, None)
            else:
                return {
                    "status": "failed",
                    "action": "verify_failed",
                    "product_id": product_id,
                    "error": f"Failed to verify product with QuickBooks: {err}",
                }

    try:
        search_result = find_qbo_item(connection, name=product_name, realm_id=active_realm_id)
    except Exception as err:
        return {
            "status": "failed",
            "action": "search_failed",
            "product_id": product_id,
            "error": f"Failed while querying QuickBooks for item: {err}",
        }

    target_item = None
    sync_action = "none"
    if search_result["status"] == "exact_match":
        target_item = search_result["item"]
        sync_action = "matched_existing"
    elif search_result["status"] in ("ambiguous", "inactive_match"):
        return {
            "status": search_result["status"],
            "action": f"skipped_{search_result['status']}",
            "product_id": product_id,
            "name": product_name,
            "message": search_result.get("message", "Requires manual Admin mapping."),
        }
    else:
        try:
            target_item = create_qbo_item(connection, product_data=product, realm_id=active_realm_id)
            sync_action = "created_new"
        except Exception as err:
            return {
                "status": "failed",
                "action": "creation_failed",
                "product_id": product_id,
                "error": f"Failed to create QuickBooks Item: {err}",
            }

    if not target_item or not target_item.get("Id"):
        return {
            "status": "failed",
            "action": "sync_failed",
            "product_id": product_id,
            "error": "QuickBooks Item record has no valid Id.",
        }

    qbo_id = str(target_item["Id"]).strip()
    try:
        update_product_qbo_mapping(connection, product_id, qbo_id, active_realm_id)
        connection.commit()
    except Exception as err:
        connection.rollback()
        return {
            "status": "failed",
            "action": "db_persist_failed",
            "product_id": product_id,
            "error": f"Failed to persist product QuickBooks mapping: {err}",
        }

    _sync_runtime_product_safe(product_id, qbo_id, active_realm_id)
    return {
        "status": "synced",
        "action": sync_action,
        "product_id": product_id,
        "qbo_item_id": qbo_id,
        "qbo_realm_id": active_realm_id,
        "qbo_item_name": target_item.get("Name", product_name),
    }


def sync_all_products_to_qbo(
    connection,
    realm_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Synchronize all AquaFoods products to QuickBooks Online Items."""
    active_realm_id = _resolve_active_realm_id(connection, realm_id)
    if not active_realm_id:
        return {
            "status": "failed",
            "error": "QuickBooks Online is not connected. No tokens found in PostgreSQL.",
            "total": 0,
            "synced": 0,
            "already_synced": 0,
            "failed": 0,
            "details": [],
        }

    all_products = _load_products(connection)
    summary: Dict[str, Any] = {
        "status": "completed",
        "realm_id": active_realm_id,
        "total": len(all_products),
        "synced": 0,
        "already_synced": 0,
        "ambiguous": 0,
        "inactive_match": 0,
        "failed": 0,
        "details": [],
    }
    for prod in all_products:
        result = sync_product_to_qbo(connection, prod, realm_id=active_realm_id)
        st = result.get("status")
        if st in summary:
            summary[st] += 1
        summary["details"].append(result)
    return summary
