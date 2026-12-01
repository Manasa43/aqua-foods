"""
Secure interactive / CLI script to create the first ADMIN user for AquaFoods.

Usage:
  Interactive prompt:
    python create_admin.py

  Non-interactive / automated:
    python create_admin.py --name "<Admin Name>" --email "<admin_email>" --password "<password>"
"""

import argparse
import getpass
import os
import sys
from pathlib import Path

# Add backend directory to sys.path
backend_dir = Path(__file__).resolve().parent
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

from dotenv import load_dotenv

# Load .env
load_dotenv(backend_dir / ".env")

from app.database.connection import connect, ensure_schema
from app.database.users import (
    count_admins,
    create_user,
    ensure_auth_schema,
    get_user_by_email,
    list_users,
    update_user_password,
    update_user_profile,
)
from app.services.auth import hash_password


def get_db():
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        print("[ERROR] DATABASE_URL is not configured in .env or environment.")
        sys.exit(1)
    return connect({"DATABASE_URL": database_url})


def create_admin_flow(name=None, email=None, password=None, force=False):
    conn = get_db()
    try:
        ensure_schema(conn)
        ensure_auth_schema(conn)

        existing_admin_count = count_admins(conn)
        if existing_admin_count > 0 and not force:
            print(f"[INFO] Notice: {existing_admin_count} active ADMIN user(s) already exist in the database.")

        # Interactive prompts if not supplied via arguments
        if not name:
            name = input("Name: ").strip()
        while not name:
            print("Name cannot be blank.")
            name = input("Name: ").strip()

        if not email:
            email = input("Email: ").strip()
        while not email or "@" not in email:
            print("Please enter a valid email address.")
            email = input("Email: ").strip()

        if not password:
            password = getpass.getpass("Password: ").strip()
        while not password or len(password) < 6:
            print("Password must be at least 6 characters long.")
            password = getpass.getpass("Password: ").strip()

        normalized_email = email.strip().lower()
        existing_user = get_user_by_email(conn, normalized_email)

        pwd_hash = hash_password(password)

        if existing_user:
            if existing_user.get("role") == "ADMIN":
                print(f"[INFO] Admin user '{normalized_email}' already exists.")
                update_pwd = input("Do you want to update this Admin's password? (y/N): ").strip().lower() if not force else 'y'
                if update_pwd == 'y':
                    update_user_password(conn, existing_user["id"], pwd_hash)
                    update_user_profile(conn, existing_user["id"], name=name, is_active=True)
                    print(f"[OK] Password and profile updated for Admin '{normalized_email}'.")
                else:
                    print("[INFO] No changes made.")
                return existing_user
            else:
                print(f"[INFO] User '{normalized_email}' currently has role '{existing_user.get('role')}'.")
                promote = input("Do you want to promote this user to ADMIN and update their password? (y/N): ").strip().lower() if not force else 'y'
                if promote == 'y':
                    update_user_password(conn, existing_user["id"], pwd_hash)
                    user = update_user_profile(conn, existing_user["id"], name=name, role="ADMIN", is_active=True)
                    print(f"[OK] User '{normalized_email}' successfully promoted to ADMIN.")
                    return user
                else:
                    print("[INFO] Operation cancelled.")
                    return None

        # Create brand-new admin
        user = create_user(
            connection=conn,
            name=name,
            email=normalized_email,
            password_hash=pwd_hash,
            role="ADMIN",
            is_active=True,
        )

        if not user:
            print(f"[ERROR] Failed to retrieve created admin user '{normalized_email}'.")
            return None

        print("==================================================")
        print("[OK] SUCCESS: ADMIN USER CREATED")
        print("==================================================")
        print(f"Name : {user['name']}")
        print(f"Email: {user['email']}")
        print(f"Role : {user['role']}")
        print(f"Total Admins: {count_admins(conn)}")
        print("==================================================")
        return user

    finally:
        conn.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Create the first or new ADMIN user for AquaFoods.")
    parser.add_argument("--name", help="Admin Full Name")
    parser.add_argument("--email", help="Admin Email Address")
    parser.add_argument("--password", help="Admin Password")
    parser.add_argument("--force", action="store_true", help="Force non-interactive updates if user exists")

    args = parser.parse_args()

    create_admin_flow(
        name=args.name,
        email=args.email,
        password=args.password,
        force=args.force,
    )
