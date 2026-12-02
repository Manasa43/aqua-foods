import uuid
from datetime import datetime, timezone

USER_ADMIN_MUTATION_LOCK_KEY = 728491037


def ensure_auth_schema(connection):
    """Ensure the users and password_reset_tokens tables exist."""
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL,
            is_active BOOLEAN DEFAULT TRUE,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS password_reset_tokens (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            token TEXT NOT NULL,
            expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
            used BOOLEAN DEFAULT FALSE,
            created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
        )
        """
    )

    # Ensure index on email and token for fast lookup
    connection.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_users_email ON users (email)
        """
    )
    connection.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_reset_token ON password_reset_tokens (token)
        """
    )
    connection.commit()


def get_user_by_id(connection, user_id):
    """Retrieve user by ID."""
    row = connection.execute(
        """
        SELECT id, name, email, password_hash, role, is_active, created_at, updated_at
        FROM users
        WHERE id = %s
        """,
        (user_id,)
    ).fetchone()
    return dict(row) if row else None


def get_user_by_email(connection, email):
    """Retrieve user by normalized email."""
    if not email:
        return None
    normalized_email = email.strip().lower()
    row = connection.execute(
        """
        SELECT id, name, email, password_hash, role, is_active, created_at, updated_at
        FROM users
        WHERE LOWER(email) = %s
        """,
        (normalized_email,)
    ).fetchone()
    return dict(row) if row else None


def create_user(connection, name, email, password_hash, role, is_active=True, user_id=None):
    """Create a new user."""
    uid = user_id or f"USR-{uuid.uuid4().hex[:10].upper()}"
    normalized_email = email.strip().lower()
    now = datetime.now(timezone.utc)

    connection.execute(
        """
        INSERT INTO users (id, name, email, password_hash, role, is_active, created_at, updated_at)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (email) DO UPDATE SET
            name = EXCLUDED.name,
            password_hash = EXCLUDED.password_hash,
            role = EXCLUDED.role,
            is_active = EXCLUDED.is_active,
            updated_at = EXCLUDED.updated_at
        """,
        (uid, name.strip(), normalized_email, password_hash, role.upper().strip(), is_active, now, now)
    )
    connection.commit()
    return get_user_by_email(connection, normalized_email)


def update_user_password(connection, user_id, password_hash):
    """Update user password hash."""
    now = datetime.now(timezone.utc)
    connection.execute(
        """
        UPDATE users
        SET password_hash = %s, updated_at = %s
        WHERE id = %s
        """,
        (password_hash, now, user_id)
    )
    connection.commit()


def list_users(connection, role=None):
    """List users safely (without password hashes), optionally filtered by role."""
    if role:
        normalized_role = str(role).upper().strip()
        rows = connection.execute(
            """
            SELECT id, name, email, role, is_active, created_at, updated_at
            FROM users
            WHERE UPPER(role) = %s
            ORDER BY created_at ASC
            """,
            (normalized_role,),
        ).fetchall()
    else:
        rows = connection.execute(
            """
            SELECT id, name, email, role, is_active, created_at, updated_at
            FROM users
            ORDER BY created_at ASC
            """
        ).fetchall()
    return [dict(row) for row in rows]


def update_user_profile(connection, user_id, name=None, role=None, is_active=None):
    """Update name, role, and/or is_active of a user."""
    updates = []
    params = []
    if name is not None:
        updates.append("name = %s")
        params.append(name.strip())
    if role is not None:
        updates.append("role = %s")
        params.append(role.upper().strip())
    if is_active is not None:
        updates.append("is_active = %s")
        params.append(bool(is_active))

    if not updates:
        return get_user_by_id(connection, user_id)

    updates.append("updated_at = %s")
    params.append(datetime.now(timezone.utc))

    params.append(user_id)
    sql = f"UPDATE users SET {', '.join(updates)} WHERE id = %s"
    connection.execute(sql, tuple(params))
    connection.commit()
    return get_user_by_id(connection, user_id)


def count_admins(connection):
    """Count number of active ADMIN users."""
    row = connection.execute(
        """
        SELECT COUNT(*) as count
        FROM users
        WHERE role = 'ADMIN' AND is_active = TRUE
        """
    ).fetchone()
    if not row:
        return 0
    return int(row["count"] if isinstance(row, dict) else row[0])


def update_user_safely(
    connection,
    user_id,
    actor_user_id=None,
    name=None,
    role=None,
    is_active=None,
    require_admin_target=False,
):
    """
    Atomically update a user profile while enforcing self-lockout and
    last-active-administrator guards under a transaction advisory lock.
    Returns (updated_user, error_message, status_code).
    """
    if getattr(connection, "autocommit", False):
        connection.autocommit = False

    connection.execute("SELECT pg_advisory_xact_lock(%s)", (USER_ADMIN_MUTATION_LOCK_KEY,))

    target_user = get_user_by_id(connection, user_id)
    if not target_user:
        connection.rollback()
        return None, "User not found", 404

    target_role = str(target_user.get("role", "")).upper().strip()
    target_is_admin = target_role == "ADMIN"
    target_is_active = bool(target_user.get("is_active", False))

    if require_admin_target and not target_is_admin:
        connection.rollback()
        return None, "Target user is not an administrator account", 400

    normalized_role = str(role).upper().strip() if role is not None else None

    if is_active is False:
        if actor_user_id and actor_user_id == user_id:
            connection.rollback()
            return None, "You cannot deactivate your own account", 400

        if target_is_admin and target_is_active and count_admins(connection) <= 1:
            connection.rollback()
            return None, "Cannot deactivate the only active administrator in the system", 400

    if normalized_role is not None and normalized_role != "ADMIN" and target_is_admin:
        if actor_user_id and actor_user_id == user_id:
            connection.rollback()
            return None, "You cannot change your own administrator role", 400

        if target_is_active and count_admins(connection) <= 1:
            connection.rollback()
            return None, "Cannot demote the only active administrator in the system", 400

    updated = update_user_profile(
        connection=connection,
        user_id=user_id,
        name=name,
        role=normalized_role,
        is_active=is_active,
    )
    if not updated:
        return None, "Failed to update user profile", 500

    return updated, "", 200



def create_password_reset_token(connection, user_id, token, expires_at):
    """Store a password reset token for a user."""
    token_id = f"RST-{uuid.uuid4().hex[:12].upper()}"
    now = datetime.now(timezone.utc)
    connection.execute(
        """
        INSERT INTO password_reset_tokens (id, user_id, token, expires_at, used, created_at)
        VALUES (%s, %s, %s, %s, FALSE, %s)
        """,
        (token_id, user_id, token, expires_at, now)
    )
    connection.commit()
    return token_id


def get_password_reset_token(connection, token):
    """Retrieve an active, unused password reset token."""
    row = connection.execute(
        """
        SELECT id, user_id, token, expires_at, used, created_at
        FROM password_reset_tokens
        WHERE token = %s
        ORDER BY created_at DESC
        LIMIT 1
        """,
        (token,)
    ).fetchone()
    return dict(row) if row else None


def mark_password_reset_token_used(connection, token_id):
    """Mark a password reset token as used."""
    connection.execute(
        """
        UPDATE password_reset_tokens
        SET used = TRUE
        WHERE id = %s
        """,
        (token_id,)
    )
    connection.commit()
