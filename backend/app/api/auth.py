import os
from datetime import datetime, timedelta, timezone
from flask import Blueprint, current_app, g, jsonify, request

from ..database.users import (
    count_admins,
    create_password_reset_token,
    create_user,
    get_password_reset_token,
    get_user_by_email,
    get_user_by_id,
    list_users,
    mark_password_reset_token_used,
    update_user_password,
    update_user_profile,
)

from ..services.auth import (
    generate_reset_token,
    generate_token,
    hash_password,
    require_auth,
    require_role,
    verify_password,
)
from ..services.database import get_db_connection
from ..services.email import send_password_reset_email
from ..services.rate_limiter import rate_limit

auth_bp = Blueprint("auth", __name__, url_prefix="/api/auth")


@auth_bp.post("/login")
@rate_limit("AUTH_LOGIN_RATE_LIMIT", default_limit="5/minute")
def login():
    """
    Authenticate user with email and password.
    Returns safe user identity and JWT bearer token.
    """
    payload = request.get_json(silent=True) or {}
    email = str(payload.get("email", "")).strip().lower()
    password = str(payload.get("password", "")).strip()

    if not email or not password:
        return jsonify({
            "error": "Email and password are required"
        }), 400

    conn = get_db_connection()
    try:
        user = get_user_by_email(conn, email)
        if not user:
            return jsonify({
                "error": "Invalid email or password"
            }), 401

        if not user.get("is_active", True):
            return jsonify({
                "error": "This account has been deactivated. Please contact an administrator."
            }), 403

        if not verify_password(user["password_hash"], password):
            return jsonify({
                "error": "Invalid email or password"
            }), 401

        safe_user = {
            "id": user["id"],
            "name": user["name"],
            "email": user["email"],
            "role": user["role"],
        }
        token = generate_token(safe_user)

        return jsonify({
            "user": safe_user,
            "token": token,
            "message": "Login successful"
        }), 200

    finally:
        conn.close()


@auth_bp.post("/logout")
def logout():
    """
    Logout endpoint. Client discards the token.
    """
    return jsonify({
        "message": "Logged out successfully"
    }), 200


@auth_bp.get("/me")
@require_auth
def get_current_user_profile():
    """
    Return currently authenticated user profile.
    """
    return jsonify({
        "user": g.current_user
    }), 200


@auth_bp.post("/forgot-password")
@rate_limit("AUTH_RESET_RATE_LIMIT", default_limit="3/minute")
def forgot_password():
    """
    Request a password reset token.
    Does not disclose whether the email address exists in the system.
    """
    payload = request.get_json(silent=True) or {}
    email = str(payload.get("email", "")).strip().lower()

    if not email:
        return jsonify({
            "error": "Email is required"
        }), 400

    generic_response = {
        "message": "If an account with that email exists, password reset instructions have been sent."
    }

    conn = get_db_connection()
    try:
        user = get_user_by_email(conn, email)
        if user and user.get("is_active", True):
            reset_token = generate_reset_token()
            expires_at = datetime.now(timezone.utc) + timedelta(hours=1)
            create_password_reset_token(conn, user["id"], reset_token, expires_at)
            send_password_reset_email(email, reset_token, user.get("name", ""))

            # Only include token in response if explicitly running in unit tests
            if current_app.config.get("TESTING"):
                generic_response["dev_token"] = reset_token

        return jsonify(generic_response), 200

    finally:
        conn.close()


@auth_bp.post("/reset-password")
def reset_password():
    """
    Reset user password using a valid, unexpired, single-use token.
    """
    payload = request.get_json(silent=True) or {}
    token = str(payload.get("token", "")).strip()
    new_password = str(payload.get("password", "")).strip()

    if not token or not new_password:
        return jsonify({
            "error": "Reset token and new password are required"
        }), 400

    if len(new_password) < 6:
        return jsonify({
            "error": "Password must be at least 6 characters in length"
        }), 400

    conn = get_db_connection()
    try:
        record = get_password_reset_token(conn, token)
        if not record:
            return jsonify({
                "error": "Invalid or expired password reset token"
            }), 400

        if record.get("used"):
            return jsonify({
                "error": "This password reset token has already been used"
            }), 400

        expires_at = record.get("expires_at")
        if not expires_at:
            return jsonify({
                "error": "Invalid or expired password reset token"
            }), 400

        if isinstance(expires_at, str):
            # Parse ISO string if stored as text
            expires_at = datetime.fromisoformat(expires_at)
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)

        if datetime.now(timezone.utc) > expires_at:
            return jsonify({
                "error": "This password reset token has expired"
            }), 400

        user_id = record["user_id"]
        new_password_hash = hash_password(new_password)
        update_user_password(conn, user_id, new_password_hash)
        mark_password_reset_token_used(conn, record["id"])

        return jsonify({
            "message": "Password reset successfully. You may now log in with your new password."
        }), 200

    finally:
        conn.close()


@auth_bp.get("/users")
@require_role("ADMIN")
def list_system_users():
    """
    Admin-only endpoint to list registered platform users.
    """
    conn = get_db_connection()
    try:
        users = list_users(conn)
        return jsonify({"users": users}), 200
    finally:
        conn.close()


@auth_bp.post("/users")
@require_role("ADMIN")
def create_system_user():
    """
    Admin-only endpoint to create a new user.
    Standard roles: SALES_PERSON, WAREHOUSE_PERSON (ADMIN only if explicitly allowed).
    """
    payload = request.get_json(silent=True) or {}
    name = str(payload.get("name", "")).strip()
    email = str(payload.get("email", "")).strip().lower()
    role = str(payload.get("role", "")).upper().strip()
    password = str(payload.get("password", "")).strip()

    if not name or not email or not password:
        return jsonify({
            "error": "Name, email, and password are required"
        }), 400

    if "@" not in email or "." not in email:
        return jsonify({
            "error": "Please provide a valid email address"
        }), 400

    allowed_roles = {"SALES_PERSON", "WAREHOUSE_PERSON"}
    if role not in allowed_roles:
        return jsonify({
            "error": f"Invalid role '{role}'. Standard user creation only allows SALES_PERSON or WAREHOUSE_PERSON. Administrators must be provisioned via create_admin.py."
        }), 400

    if len(password) < 6:
        return jsonify({
            "error": "Password must be at least 6 characters in length"
        }), 400

    conn = get_db_connection()
    try:
        existing = get_user_by_email(conn, email)
        if existing:
            return jsonify({
                "error": f"A user with email '{email}' already exists"
            }), 400

        pwd_hash = hash_password(password)
        created = create_user(
            connection=conn,
            name=name,
            email=email,
            password_hash=pwd_hash,
            role=role,
            is_active=True,
        )

        if not created:
            return jsonify({
                "error": "Failed to create user record"
            }), 500

        safe_user = {
            "id": created["id"],
            "name": created["name"],
            "email": created["email"],
            "role": created["role"],
            "is_active": created["is_active"],
            "created_at": created["created_at"],
        }
        return jsonify({
            "user": safe_user,
            "message": f"User {name} created successfully with role {role}"
        }), 201

    finally:
        conn.close()


@auth_bp.patch("/users/<user_id>")
@require_role("ADMIN")
def update_system_user(user_id):
    """
    Admin-only endpoint to update user details (name, role, is_active).
    """
    payload = request.get_json(silent=True) or {}
    name = payload.get("name")
    role = payload.get("role")
    is_active = payload.get("is_active")

    if role is not None:
        role = str(role).upper().strip()
        if role not in {"ADMIN", "SALES_PERSON", "WAREHOUSE_PERSON"}:
            return jsonify({
                "error": f"Invalid role '{role}'."
            }), 400

    conn = get_db_connection()
    try:
        target_user = get_user_by_id(conn, user_id)
        if not target_user:
            return jsonify({"error": "User not found"}), 404

        # Protect against self-deactivation or deactivating the last active admin
        if is_active is False:
            if g.current_user and g.current_user.get("id") == user_id:
                return jsonify({
                    "error": "You cannot deactivate your own account"
                }), 400

            if target_user.get("role") == "ADMIN":
                admin_count = count_admins(conn)
                if admin_count <= 1:
                    return jsonify({
                        "error": "Cannot deactivate the only active administrator in the system"
                    }), 400

        updated = update_user_profile(
            connection=conn,
            user_id=user_id,
            name=str(name).strip() if name is not None else None,
            role=role if role is not None else None,
            is_active=is_active if is_active is not None else None,
        )

        if not updated:
            return jsonify({
                "error": "Failed to update user profile"
            }), 500

        safe_user = {
            "id": updated["id"],
            "name": updated["name"],
            "email": updated["email"],
            "role": updated["role"],
            "is_active": updated["is_active"],
        }
        return jsonify({
            "user": safe_user,
            "message": "User updated successfully"
        }), 200

    finally:
        conn.close()


@auth_bp.post("/users/<user_id>/reset-password")
@require_role("ADMIN")
def admin_reset_user_password(user_id):
    """
    Admin-only endpoint to manually set or reset a user's password.
    """
    payload = request.get_json(silent=True) or {}
    new_password = str(payload.get("password", "")).strip()

    if not new_password or len(new_password) < 6:
        return jsonify({
            "error": "Password must be at least 6 characters in length"
        }), 400

    conn = get_db_connection()
    try:
        user = get_user_by_id(conn, user_id)
        if not user:
            return jsonify({"error": "User not found"}), 404

        pwd_hash = hash_password(new_password)
        update_user_password(conn, user_id, pwd_hash)
        return jsonify({
            "message": f"Password for {user['name']} has been updated successfully"
        }), 200

    finally:
        conn.close()

