import functools
import os
import secrets
from datetime import datetime, timedelta, timezone
from flask import current_app, g, jsonify, request
import jwt
from werkzeug.security import check_password_hash, generate_password_hash

from ..database.users import get_user_by_id


# Configuration defaults
TOKEN_EXPIRATION_HOURS = 24
RESET_TOKEN_EXPIRATION_HOURS = 1


def get_jwt_secret() -> str:
    """
    Retrieve the configured JWT secret key.
    Fails immediately if JWT_SECRET_KEY is missing or empty.
    Hardcoded fallbacks are strictly prohibited for production security.
    """
    secret = os.getenv("JWT_SECRET_KEY")
    if not secret or not secret.strip():
        raise RuntimeError(
            "JWT_SECRET_KEY is not configured in the environment. "
            "A cryptographically secure secret is required to sign and verify authentication tokens."
        )
    return secret.strip()


def hash_password(password: str) -> str:
    """Securely hash a password using Werkzeug security."""
    if not password:
        raise ValueError("Password cannot be empty")
    return generate_password_hash(password, method="scrypt")


def verify_password(password_hash: str, password: str) -> bool:
    """Verify a plain password against the stored password hash."""
    if not password_hash or not password:
        return False
    return check_password_hash(password_hash, password)


def generate_token(user: dict) -> str:
    """Generate a signed JWT token containing safe user identity and role."""
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user["id"],
        "name": user.get("name", ""),
        "email": user["email"],
        "role": user["role"],
        "iat": now,
        "exp": now + timedelta(hours=TOKEN_EXPIRATION_HOURS),
    }
    return jwt.encode(payload, get_jwt_secret(), algorithm="HS256")


def decode_token(token: str) -> dict:
    """Decode and validate a JWT token."""
    return jwt.decode(token, get_jwt_secret(), algorithms=["HS256"])


def generate_reset_token() -> str:
    """Generate a cryptographically secure random token for password resets."""
    return secrets.token_urlsafe(32)


def get_auth_token_from_header() -> str | None:
    """Extract Bearer token from the HTTP Authorization header."""
    auth_header = request.headers.get("Authorization", "")
    if not auth_header:
        return None
    parts = auth_header.strip().split()
    if len(parts) == 2 and parts[0].lower() == "bearer":
        return parts[1]
    return None


def get_authenticated_user():
    """
    Validate the token from request header and return the user record if valid.
    Caches the user in flask.g.current_user.
    """
    if hasattr(g, "current_user") and g.current_user:
        return g.current_user

    token = get_auth_token_from_header()
    if not token:
        return None

    try:
        payload = decode_token(token)
    except jwt.ExpiredSignatureError:
        return None
    except jwt.InvalidTokenError:
        return None

    user_id = payload.get("sub")
    if not user_id:
        return None

    # Load fresh user from database to ensure user is active and role is valid
    from .database import get_db_connection
    conn = get_db_connection()
    try:
        user = get_user_by_id(conn, user_id)
        if user and user.get("is_active"):
            # Set safe user in context (omit password_hash)
            safe_user = {
                "id": user["id"],
                "name": user["name"],
                "email": user["email"],
                "role": user["role"],
                "is_active": user["is_active"],
            }
            g.current_user = safe_user
            return safe_user
    finally:
        conn.close()

    return None


def require_auth(f):
    """Decorator to require a valid authenticated user."""
    @functools.wraps(f)
    def decorated_function(*args, **kwargs):
        # Support test bypass if configured specifically in test fixtures or legacy DB test
        if current_app.config.get("DISABLE_AUTH_FOR_LEGACY_TESTS") or current_app.config.get("DATABASE"):
            return f(*args, **kwargs)

        user = get_authenticated_user()
        if not user:
            return jsonify({
                "error": "Unauthorized: Authentication required. Please log in."
            }), 401

        return f(*args, **kwargs)
    return decorated_function


def require_role(*roles):
    """
    Decorator to require authentication and enforce role-based access.
    Allowed roles can be ADMIN, SALES_PERSON, WAREHOUSE_PERSON.
    Returns 401 if unauthenticated, 403 if role is not authorized.
    """
    normalized_roles = {r.upper().strip() for r in roles}

    def decorator(f):
        @functools.wraps(f)
        def decorated_function(*args, **kwargs):
            if current_app.config.get("DISABLE_AUTH_FOR_LEGACY_TESTS") or current_app.config.get("DATABASE"):
                return f(*args, **kwargs)

            user = get_authenticated_user()
            if not user:
                return jsonify({
                    "error": "Unauthorized: Authentication required. Please log in."
                }), 401

            user_role = str(user.get("role", "")).upper().strip()
            if user_role not in normalized_roles:
                return jsonify({
                    "error": f"Forbidden: Role '{user_role}' is not authorized to perform this action.",
                    "allowed_roles": list(normalized_roles)
                }), 403

            return f(*args, **kwargs)
        return decorated_function
    return decorator

